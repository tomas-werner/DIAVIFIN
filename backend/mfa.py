"""RC5: RFC 6238 TOTP (SHA-1, 6 digits, 30 s). Trusted OS-console provisioning.
No HTTP enrollment/reset. Credentials encrypted with a domain-separated key.
"""
import argparse, base64, hashlib, hmac, re, secrets, struct, sys, time
from getpass import getpass
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidTag
from sqlalchemy import select, insert, delete, update
from fastapi import HTTPException
from .archive_key import load_key


def key():
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'diavifin/mfa/totp/v1').derive(load_key())


from .modules.identity.domain.totp import code_at, matching_counter


def aad(uid):return b'diavifin/totp/v1:'+uid.encode('ascii')


def encrypt_secret(uid, secret):
    if len(secret)!=20:raise ValueError('Secret TOTP invalide.')
    nonce=secrets.token_bytes(12)
    return nonce,AESGCM(key()).encrypt(nonce,secret,aad(uid))


def decrypt_secret(row):
    try:
        secret=AESGCM(key()).decrypt(bytes(row['nonce']),bytes(row['ciphertext']),aad(row['user_id']))
    except InvalidTag as e:raise ValueError('Cle ou integrite MFA incorrecte.') from e
    if len(secret)!=20:raise ValueError('Secret TOTP invalide.')
    return secret


def verify_login(conn,uid,code,now,mandatory):
    from . import collaboration as c
    row=conn.execute(select(c.mfa_credentials).where(c.mfa_credentials.c.user_id==uid)).mappings().first()
    if not row:
        if mandatory:raise HTTPException(403,'MFA requis. Contacter l’administrateur pour l’activation locale.')
        return
    try:secret=decrypt_secret(row)
    except (ValueError,OSError) as e:raise HTTPException(503,'Service MFA indisponible. Contacter l’administrateur.') from e
    counter=matching_counter(secret,code,now,row['last_counter'])
    if counter is None:raise HTTPException(401,'Code de vérification incorrect ou déjà utilisé.')
    result=conn.execute(update(c.mfa_credentials).where(c.mfa_credentials.c.user_id==uid,c.mfa_credentials.c.last_counter<counter).values(last_counter=counter))
    if result.rowcount!=1:raise HTTPException(401,'Code de vérification déjà utilisé.')


def enroll(login,password,secret,code,now=None,*,engine=None):
    """Only called by trusted console; require password and possession proof."""
    from . import collaboration as c
    counter=matching_counter(secret,code,time.time() if now is None else now)
    if counter is None:raise ValueError('Code TOTP incorrect; activation annulée.')
    with (engine if engine is not None else c.engine()).begin() as conn:
        u=conn.execute(select(c.users).where(c.users.c.login==c.clean_login(login),c.users.c.active==True)).mappings().first()
        if not u or not c.check_password(password,u['password']):raise ValueError('Compte ou mot de passe invalide.')
        # Same user-row lock as login/password changes. Enrollment and login cannot race.
        if conn.execute(update(c.users).where(c.users.c.id==u['id'],c.users.c.active==True,c.users.c.password==u['password']).values(active=c.users.c.active)).rowcount!=1:raise ValueError('Compte modifié; recommencer.')
        if conn.execute(select(c.mfa_credentials.c.user_id).where(c.mfa_credentials.c.user_id==u['id'])).scalar_one_or_none():raise ValueError('MFA déjà activé; réinitialisation locale nécessaire.')
        nonce,ciphertext=encrypt_secret(u['id'],secret)
        conn.execute(insert(c.mfa_credentials).values(user_id=u['id'],nonce=nonce,ciphertext=ciphertext,last_counter=counter,created=int(time.time())))
        conn.execute(delete(c.sessions).where(c.sessions.c.user_id==u['id']))
        c.admin_event(conn,u['id'],'mfa_enroll',u['id'])


def reset(login,*,engine=None):
    """Privileged OS-console recovery; no HTTP reset endpoint."""
    from . import collaboration as c
    with (engine if engine is not None else c.engine()).begin() as conn:
        uid=conn.execute(select(c.users.c.id).where(c.users.c.login==c.clean_login(login))).scalar_one_or_none()
        if not uid:raise ValueError('Compte inconnu.')
        conn.execute(update(c.users).where(c.users.c.id==uid).values(active=c.users.c.active))
        conn.execute(delete(c.mfa_credentials).where(c.mfa_credentials.c.user_id==uid))
        conn.execute(delete(c.sessions).where(c.sessions.c.user_id==uid))
        # The subject is not the operator; explicit event name distinguishes OS recovery.
        c.admin_event(conn,uid,'mfa_reset_os_console',uid)


def main():
    p=argparse.ArgumentParser(description='Gestion TOTP depuis une console OS de confiance; jamais via HTTP.')
    p.add_argument('command',choices=['enroll','reset']);p.add_argument('--login');a=p.parse_args()
    from . import collaboration as c
    if c.settings.registry:
        # A newly assigned user may still need MFA before HTTP startup is allowed.
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise SystemExit('Console privée interactive requise.')
        from .private_registry import checked_engine
        engine=checked_engine(maintenance=True)
        try:
            return _manage(a,c,engine)
        finally:
            engine.dispose()
    return _manage(a,c,c.engine())


def _manage(a,c,engine):
    a.login=c.clean_login(a.login or input('Identifiant du compte : '))
    if a.command=='reset':
        if input('Confirmer la reinitialisation locale de '+a.login+' (REINITIALISER) : ')!='REINITIALISER':raise SystemExit('Annulé.')
        reset(a.login,engine=engine);print('MFA réinitialisé. Sessions révoquées. Réenrôler immédiatement.');return
    enroll_console(a.login,engine)


def enroll_console(login, engine):
    from . import collaboration as c
    login = c.clean_login(login)
    key() # fail before displaying any secret
    password=getpass('Mot de passe du compte : ')
    with engine.connect() as conn:
        u=conn.execute(select(c.users).where(c.users.c.login==c.clean_login(login),c.users.c.active==True)).mappings().first()
        if not u or not c.check_password(password,u['password']):raise SystemExit('Compte ou mot de passe invalide.')
        if conn.execute(select(c.mfa_credentials.c.user_id).where(c.mfa_credentials.c.user_id==u['id'])).scalar_one_or_none():raise SystemExit('MFA déjà activé.')
    secret=secrets.token_bytes(20)
    print('Dans votre application d’authentification : TOTP, SHA-1, 6 chiffres, 30 secondes.')
    print('Nom du compte : DIAVIFIN / '+login)
    print('Clé à saisir manuellement (confidentielle) : '+base64.b32encode(secret).decode('ascii'))
    enroll(login,password,secret,getpass('Code à 6 chiffres : '),engine=engine)
    print('MFA activé. Sessions révoquées. Attendre le prochain code pour se connecter.')

if __name__=='__main__':main()
