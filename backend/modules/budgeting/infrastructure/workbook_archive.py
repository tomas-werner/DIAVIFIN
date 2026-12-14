"""Private AES-GCM archive for exact source workbook bytes in the disposable recipe."""
import hashlib
import hmac
import json
import os
import stat

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ..application.recipe_contract import RecipeFailure, require

MAX_BYTES=4*1024*1024


def load_explicit_key(env):
    # Reuse the existing 32-byte archive key format, never the default path.
    require(env.get('DIAVIFIN_RECIPE_WORKBOOK_ARCHIVE')=='1')
    path=env.get('DIAVIFIN_ARCHIVE_KEY_FILE')
    require(path and os.path.isabs(path))
    try:
        fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        with os.fdopen(fd,'rb') as f:
            st=os.fstat(f.fileno())
            require(stat.S_ISREG(st.st_mode))
            if os.name=='posix':
                require(st.st_uid==os.geteuid() and st.st_mode & 0o077==0)
            key=f.read(33)
        require(len(key)==32)
        return key
    except OSError:
        raise RecipeFailure() from None


def aad(body,operation):
    return json.dumps(['diavifin.workbook.archive.v1',str(body.company_id),str(body.scenario_id),
                       operation,body.request_key,body.source_sha256,body.source_bytes],
                      ensure_ascii=True,separators=(',',':')).encode('ascii')


def validate_source(body):
    raw=body.source_raw
    require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES and len(raw)==body.source_bytes
            and hmac.compare_digest(hashlib.sha256(raw).hexdigest(),body.source_sha256))


def encrypt(body,operation,key):
    validate_source(body)
    require(type(key) is bytes and len(key)==32)
    nonce=os.urandom(12)
    return hashlib.sha256(key).hexdigest(),nonce,AESGCM(key).encrypt(nonce,body.source_raw,aad(body,operation))


def verify(body,operation,key,row):
    """Authenticate readback against exact input, not a provider acknowledgement."""
    try:
        require(isinstance(row,(tuple,list)) and len(row)==3)
        key_id,nonce,ciphertext=row
        require(isinstance(key_id,str) and hmac.compare_digest(key_id,hashlib.sha256(key).hexdigest()))
        require(type(nonce) is bytes and len(nonce)==12 and type(ciphertext) is bytes
                and len(ciphertext)==body.source_bytes+16)
        raw=AESGCM(key).decrypt(nonce,ciphertext,aad(body,operation))
        require(len(raw)==body.source_bytes and hmac.compare_digest(hashlib.sha256(raw).hexdigest(),body.source_sha256)
                and hmac.compare_digest(raw,body.source_raw))
    except Exception:
        raise RecipeFailure() from None
    return {'scope':'normalized_recipe_sql','encryption':'AES-256-GCM','readback_verified':True,
            'sha256':body.source_sha256,'bytes':body.source_bytes,'cloud_verified':False}


def mirror_after_commit(row,env):
    """Optional recipe-only ciphertext mirror; never send source or SQL metadata.

    The caller invokes this only after verified SQL readback AND commit.
    A failed or disabled mirror does not invalidate the committed SQL receipt.
    Replays use the stored nonce/ciphertext, not a fresh encryption.
    """
    if env.get('DIAVIFIN_RECIPE_WORKBOOK_CLOUD_MIRROR')!='1':
        return False
    try:
        from backend.infrastructure.providers import cloudinary as provider
        cfg=provider.config(env)
        if cfg is None:
            return False
        payload=provider.envelope(row[1],row[2])
        mirror=provider.CloudinaryMirror(cfg)
        # Read first: an exact existing copy is sufficient, including after
        # an interrupted response. Never overwrite an existing asset.
        try:
            if hmac.compare_digest(mirror.read_verified(payload),payload):
                return True
        except provider.MirrorError:
            pass
        if mirror.put_verified(payload)!='verified':
            return False
        return hmac.compare_digest(mirror.read_verified(payload),payload)
    except Exception:
        # The SQL transaction is already committed. Do not expose a provider
        # exception, signed URL or credentials, or misreport a SQL rollback.
        return False
