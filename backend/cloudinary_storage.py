"""Optional authenticated mirror of AES-GCM ciphertext, never plaintext or SQL metadata.
SQL remains authoritative. No URL is returned to a browser. No remote deletion.
"""
import hashlib
import hmac
import io
import os
import re
from urllib.parse import urlsplit, unquote
from urllib.request import urlopen

MAGIC = b'DIAVIFIN-VAULT-MIRROR-1\x00'
MAX_PAYLOAD = 20 * 1024 * 1024 + len(MAGIC) + 12 + 16


class MirrorError(RuntimeError):
    pass


def config(env=None):
    env = os.environ if env is None else env
    enabled = env.get('DIAVIFIN_CLOUD_MIRROR', '0')
    if enabled not in {'0', '1'}:
        raise MirrorError('DIAVIFIN_CLOUD_MIRROR doit valoir 0 ou 1.')
    if enabled == '0':
        return None
    namespace = env.get('DIAVIFIN_CLOUD_NAMESPACE', '').strip()
    if not re.fullmatch(r'[a-zA-Z0-9_-]{3,64}', namespace):
        raise MirrorError('Namespace Cloudinary invalide ou manquant.')
    name, key, secret = (env.get(n, '').strip() for n in ('CLOUDINARY_CLOUD_NAME','CLOUDINARY_API_KEY','CLOUDINARY_API_SECRET'))
    if not any((name, key, secret)) and env.get('CLOUDINARY_URL'):
        try:
            u = urlsplit(env['CLOUDINARY_URL'])
            if u.scheme != 'cloudinary' or u.path not in {'','/'} or u.query or u.fragment or u.port:
                raise ValueError
            name, key, secret = u.hostname or '', unquote(u.username or ''), unquote(u.password or '')
        except Exception:
            raise MirrorError('CLOUDINARY_URL invalide.') from None
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', name) or not key or not secret:
        raise MirrorError('Identifiants Cloudinary incomplets.')
    return (namespace, name, key, secret)


def envelope(nonce, ciphertext):
    nonce, ciphertext = bytes(nonce), bytes(ciphertext)
    if len(nonce) != 12 or not 16 < len(ciphertext) <= 20*1024*1024+16:
        raise MirrorError('Enveloppe chiffree invalide.')
    return MAGIC + nonce + ciphertext


def asset_id(namespace, payload):
    return namespace + '/vault/' + hashlib.sha256(payload).hexdigest() + '.bin'


class CloudinaryMirror:
    def __init__(self, cfg):
        self.namespace, name, key, secret = cfg
        try:
            import cloudinary
            # All requests explicitly use the intended account. Do not configure any public upload preset.
            cloudinary.config(cloud_name=name, api_key=key, api_secret=secret, secure=True)
            from cloudinary import uploader, utils
            self.uploader, self.utils = uploader, utils
        except Exception:
            raise MirrorError('SDK Cloudinary indisponible ou configuration invalide.') from None

    def ping(self):
        """Read-only authenticated Admin API diagnostic, no asset upload."""
        try:
            from cloudinary import api
            response = api.ping(timeout=10)
            if response.get('status') != 'ok':
                raise MirrorError('Diagnostic Cloudinary negatif.')
        except Exception:
            raise MirrorError('Diagnostic Cloudinary echoue : verifier compte, identifiants et reseau.') from None
        return True

    def put_verified(self, payload):
        if not payload.startswith(MAGIC) or not len(MAGIC)+28 < len(payload) <= MAX_PAYLOAD:
            raise MirrorError('Enveloppe chiffree invalide.')
        pid = asset_id(self.namespace, payload)
        try:
            response = self.uploader.upload(io.BytesIO(payload), resource_type='raw', type='authenticated', public_id=pid, overwrite=False, timeout=20)
            if (response.get('public_id') != pid or response.get('resource_type') != 'raw' or
                response.get('type') != 'authenticated' or int(response.get('bytes', -1)) != len(payload)):
                raise MirrorError('Reponse Cloudinary incoherente.')
            # Signed backend-only delivery of exactly the authenticated raw asset.
            url, _ = self.utils.cloudinary_url(pid, resource_type='raw', type='authenticated', sign_url=True, secure=True, version=response.get('version'))
            if urlsplit(url).scheme != 'https':
                raise MirrorError('HTTPS requis.')
            with urlopen(url, timeout=20) as remote:
                actual = remote.read(len(payload) + 1)
            if not hmac.compare_digest(hashlib.sha256(actual).digest(), hashlib.sha256(payload).digest()):
                raise MirrorError('Empreinte distante incorrecte.')
        except Exception:
            # SDK/HTTP exceptions may contain signed URLs or credentials: do not log them.
            raise MirrorError('Copie distante non verifiee ; reessayer avec cloud_sync.') from None
        return 'verified'


def mirror_document(nonce, ciphertext):
    try:
        cfg = config()
        if cfg is None:
            return 'disabled'
        return CloudinaryMirror(cfg).put_verified(envelope(nonce, ciphertext))
    except MirrorError:
        return 'pending'
