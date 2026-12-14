"""Optional authenticated mirror of AES-GCM ciphertext, never plaintext or SQL metadata.
SQL remains authoritative. No URL is returned to a browser. No remote deletion.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import re
from urllib.parse import urlsplit, unquote
from urllib.request import urlopen
from backend.document_limits import MAX_DOCUMENT_BYTES

MAGIC = b'DIAVIFIN-VAULT-MIRROR-1\x00'
MAX_PAYLOAD = MAX_DOCUMENT_BYTES + len(MAGIC) + 12 + 16
# 6 MiB encrypted bytes become 8 MiB Base64, below the 10 MiB raw asset
# ceiling even after the fixed text envelope. Never encode plaintext.
PART_BYTES = 6 * 1024 * 1024
TEXT_HEADER = b'DIAVIFIN-ENCRYPTED-BASE64-1\n'
TEXT_LIMIT = len(TEXT_HEADER) + 4 * ((PART_BYTES + 2) // 3) + 1
MANIFEST_LIMIT = 4096
TRANSPORTS = {'binary-v1', 'base64-parts-v1'}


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
    transport = env.get('DIAVIFIN_CLOUD_TRANSPORT', 'binary-v1')
    if transport not in TRANSPORTS:
        raise MirrorError('Transport Cloudinary invalide.')
    # Preserve the existing four-element legacy configuration contract.
    return (namespace, name, key, secret) if transport == 'binary-v1' else (namespace, name, key, secret, transport)


def envelope(nonce, ciphertext):
    nonce, ciphertext = bytes(nonce), bytes(ciphertext)
    if len(nonce) != 12 or not 16 < len(ciphertext) <= MAX_DOCUMENT_BYTES+16:
        raise MirrorError('Enveloppe chiffree invalide.')
    return MAGIC + nonce + ciphertext


def asset_id(namespace, payload):
    return namespace + '/vault/' + hashlib.sha256(payload).hexdigest() + '.bin'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical_manifest(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def text_part(data):
    if not 0 < len(data) <= PART_BYTES:
        raise MirrorError('Taille de partie invalide.')
    return TEXT_HEADER + base64.b64encode(data) + b'\n'


def decode_part(encoded, size, expected):
    if not 0 < size <= PART_BYTES or len(encoded) != len(TEXT_HEADER) + 4 * ((size + 2) // 3) + 1:
        raise MirrorError('Taille de partie distante invalide.')
    if not encoded.startswith(TEXT_HEADER) or not encoded.endswith(b'\n'):
        raise MirrorError('Enveloppe textuelle invalide.')
    data = base64.b64decode(encoded[len(TEXT_HEADER):-1], validate=True)
    if len(data) != size or text_part(data) != encoded or not hmac.compare_digest(digest(data), expected):
        raise MirrorError('Empreinte de partie incorrecte.')
    return data


class CloudinaryMirror:
    def __init__(self, cfg):
        if len(cfg) not in (4, 5):
            raise MirrorError('Configuration Cloudinary invalide.')
        self.namespace, name, key, secret = cfg[:4]
        self.transport = cfg[4] if len(cfg) == 5 else 'binary-v1'
        if self.transport not in TRANSPORTS:
            raise MirrorError('Transport Cloudinary invalide.')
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

    def _prefix(self, prefix, identifier, limit):
        if prefix not in {'vault', 'backup_rc065/part', 'backup_rc065/manifest'}:
            raise MirrorError('Type de stockage non autorise.')
        if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{64}', identifier):
            raise MirrorError('Identifiant de stockage invalide.')
        if type(limit) is not int or not 0 < limit <= MAX_PAYLOAD:
            raise MirrorError('Limite de lecture invalide.')
        return self.namespace + '/' + prefix + '/' + identifier

    def _read_raw(self, pid, limit, timeout, version=None):
        opts = dict(resource_type='raw', type='authenticated', sign_url=True, secure=True)
        if version is not None:
            opts['version'] = version
        url, _ = self.utils.cloudinary_url(pid, **opts)
        if urlsplit(url).scheme != 'https':
            raise MirrorError('HTTPS requis.')
        with urlopen(url, timeout=timeout) as remote:
            data = remote.read(limit + 1)
        if not 0 < len(data) <= limit:
            raise MirrorError('Taille distante invalide.')
        return data

    def _put_raw(self, pid, data, timeout):
        response = self.uploader.upload(io.BytesIO(data), resource_type='raw',
                                        type='authenticated', public_id=pid,
                                        overwrite=False, timeout=timeout)
        if (response.get('public_id') != pid or response.get('resource_type') != 'raw' or
            response.get('type') != 'authenticated' or int(response.get('bytes', -1)) != len(data)):
            raise MirrorError('Reponse Cloudinary incoherente.')
        actual = self._read_raw(pid, len(data), timeout, response.get('version'))
        if not hmac.compare_digest(digest(actual), digest(data)):
            raise MirrorError('Empreinte distante incorrecte.')

    def _read_blob(self, prefix, identifier, limit, timeout):
        root = self._prefix(prefix, identifier, limit)
        if self.transport == 'binary-v1':
            data = self._read_raw(root + '.bin', limit, timeout)
        else:
            root += '/b64-v1'
            raw = self._read_raw(root + '/manifest.txt', MANIFEST_LIMIT, timeout)
            manifest = json.loads(raw.decode('ascii'))
            if (not isinstance(manifest, dict) or set(manifest) != {'schema', 'sha256', 'bytes', 'parts'} or
                canonical_manifest(manifest) != raw or manifest['schema'] != 'diavifin.encrypted-parts.v1' or
                manifest['sha256'] != identifier or type(manifest['bytes']) is not int or
                not 0 < manifest['bytes'] <= limit or not isinstance(manifest['parts'], list)):
                raise MirrorError('Manifeste distant invalide.')
            total = manifest['bytes']
            count = (total + PART_BYTES - 1) // PART_BYTES
            if len(manifest['parts']) != count:
                raise MirrorError('Nombre de parties invalide.')
            data = bytearray()
            for i, part_hash in enumerate(manifest['parts']):
                if not isinstance(part_hash, str) or not re.fullmatch(r'[0-9a-f]{64}', part_hash):
                    raise MirrorError('Empreinte de partie invalide.')
                size = min(PART_BYTES, total - i * PART_BYTES)
                bound = len(TEXT_HEADER) + 4 * ((size + 2) // 3) + 1
                encoded = self._read_raw(root + '/part-%04d.txt' % i, bound, timeout)
                data.extend(decode_part(encoded, size, part_hash))
            data = bytes(data)
            if len(data) != total:
                raise MirrorError('Taille reconstituee invalide.')
        if not hmac.compare_digest(digest(data), identifier):
            raise MirrorError('Empreinte globale incorrecte.')
        return data

    def read_blob(self, prefix, identifier, limit, timeout=30):
        try:
            return self._read_blob(prefix, identifier, limit, timeout)
        except Exception:
            # Never include SDK errors, credentials or signed delivery URLs.
            raise MirrorError('Lecture distante non verifiee.') from None

    def put_blob(self, prefix, data, timeout=30):
        """For encrypted vault envelopes, encrypted backup parts and authenticated manifests."""
        try:
            identifier = digest(data)
            root = self._prefix(prefix, identifier, len(data))
            if self.transport == 'binary-v1':
                self._put_raw(root + '.bin', data, timeout)
            else:
                root += '/b64-v1'
                hashes = []
                for i, offset in enumerate(range(0, len(data), PART_BYTES)):
                    part = data[offset:offset + PART_BYTES]
                    hashes.append(digest(part))
                    encoded = text_part(part)
                    if len(encoded) > TEXT_LIMIT:
                        raise MirrorError('Limite textuelle depassee.')
                    self._put_raw(root + '/part-%04d.txt' % i, encoded, timeout)
                manifest = canonical_manifest({'schema': 'diavifin.encrypted-parts.v1',
                                               'sha256': identifier, 'bytes': len(data), 'parts': hashes})
                if len(manifest) > MANIFEST_LIMIT:
                    raise MirrorError('Manifeste trop volumineux.')
                # Publish the manifest only after every part was verified.
                self._put_raw(root + '/manifest.txt', manifest, timeout)
                # Reconstruct through the same independent read path used for recovery.
                if self._read_blob(prefix, identifier, len(data), timeout) != data:
                    raise MirrorError('Reconstitution distante incorrecte.')
            return identifier
        except Exception:
            # A partial upload may remain. Retrying is content-addressed, never overwrite.
            raise MirrorError('Copie distante non verifiee ; reessayer avec cloud_sync.') from None

    def read_verified(self, payload):
        if not payload.startswith(MAGIC) or not len(MAGIC)+28 < len(payload) <= MAX_PAYLOAD:
            raise MirrorError('Enveloppe chiffree invalide.')
        return self.read_blob('vault', digest(payload), len(payload))

    def put_verified(self, payload):
        if not payload.startswith(MAGIC) or not len(MAGIC)+28 < len(payload) <= MAX_PAYLOAD:
            raise MirrorError('Enveloppe chiffree invalide.')
        self.put_blob('vault', payload, timeout=20)
        return 'verified'


def mirror_document(nonce, ciphertext):
    try:
        cfg = config()
        if cfg is None:
            return 'disabled'
        return CloudinaryMirror(cfg).put_verified(envelope(nonce, ciphertext))
    except MirrorError:
        return 'pending'
