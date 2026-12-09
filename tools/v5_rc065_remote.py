"""Verified encrypted backup mirror. Content-addressed raw authenticated objects.
Explicit operator action only. No credentials, plaintext, deletion or public URLs.
"""
import argparse, hashlib, hmac, json, os, re, secrets, tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from backend.backup_job import private_dir, validate_paths, fsync_dir, digest
from backend.encrypted_backup import read_key, open_backup
from backend.cloudinary_storage import config, CloudinaryMirror
from backend.cloud_config import load_project_env
from .v5_rc065_pg import private_file, output_path, _write, verify_dump

PART = 8 * 1024 * 1024
MAX_PARTS = 4096
SCHEMA = 'diavifin.backup-mirror.rc065.v1'
MAX_MANIFEST = 1024 * 1024
HASH = re.compile('[0-9a-f]{64}')


def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(x): return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def auth(body,key):
    mac_key=hmac.digest(key,b'diavifin-rc065-manifest-key-v1','sha256')
    return hmac.new(mac_key,canonical(body),hashlib.sha256).hexdigest()


class Remote:
    def __init__(self,cfg):
        if cfg is None or not cfg[0].endswith(('-recette','_recette')): raise ValueError('Dedicated recipe namespace required.')
        self.mirror=CloudinaryMirror(cfg); self.namespace=self.mirror.namespace
        self.mirror.ping()
    def pid(self,kind,identifier):
        if kind not in {'part','manifest'} or not HASH.fullmatch(identifier): raise ValueError('Invalid remote identifier.')
        return f'{self.namespace}/backup_rc065/{kind}/{identifier}.bin'
    def get(self,kind,identifier,limit):
        pid=self.pid(kind,identifier)
        url,_=self.mirror.utils.cloudinary_url(pid,resource_type='raw',type='authenticated',sign_url=True,secure=True)
        if urlsplit(url).scheme!='https':raise ValueError('HTTPS required.')
        with urlopen(url,timeout=60) as response:
            raw=response.read(limit+1)
        if not raw or len(raw)>limit or sha(raw)!=identifier:raise ValueError('Remote checksum or size mismatch.')
        return raw
    def put(self,kind,raw):
        import io
        identifier=sha(raw);pid=self.pid(kind,identifier)
        response=self.mirror.uploader.upload(io.BytesIO(raw),resource_type='raw',type='authenticated',public_id=pid,overwrite=False,timeout=60)
        # If already present, validate the original through an authenticated readback.
        if response.get('public_id')!=pid or response.get('resource_type')!='raw' or response.get('type')!='authenticated':
            raise ValueError('Unexpected cloud asset response.')
        if self.get(kind,identifier,len(raw))!=raw:raise ValueError('Remote readback mismatch.')
        return identifier


def verify_archive(path,scratch):
    if path.suffix=='.dfb':
        with tempfile.TemporaryDirectory(prefix='mirror-check-',dir=scratch) as td:
            r=open_backup(path,Path(td)/'isolated.sqlite3',scratch=td)
            return {'authenticated':True,'pilot_restore_verified':True,'sessions_revoked':r['revoked_sessions']}
    if path.suffix=='.pgdfb':return verify_dump(path,scratch)
    raise ValueError('Only verified .dfb or .pgdfb archives are allowed.')


def parse_manifest(raw,key):
    if len(raw)>MAX_MANIFEST:raise ValueError('Oversized manifest.')
    m=json.loads(raw)
    if set(m)!={'body','hmac'} or not isinstance(m['body'],dict) or not isinstance(m['hmac'],str) or not hmac.compare_digest(auth(m['body'],key),m['hmac']):raise ValueError('Manifest authentication failed.')
    b=m['body']
    if set(b)!={'schema','kind','sha256','bytes','parts','created_utc'} or b['schema']!=SCHEMA or b['kind'] not in {'.dfb','.pgdfb'} or not HASH.fullmatch(b['sha256']):raise ValueError('Invalid manifest.')
    parts=b['parts']
    if not isinstance(parts,list) or not 1<=len(parts)<=MAX_PARTS:raise ValueError('Invalid part count.')
    for i,p in enumerate(parts):
        if set(p)!={'sha256','bytes'} or not HASH.fullmatch(p['sha256']) or type(p['bytes']) is not int or not 0<p['bytes']<=PART or (i<len(parts)-1 and p['bytes']!=PART):raise ValueError('Invalid part entry.')
    if type(b['bytes']) is not int or sum(p['bytes'] for p in parts)!=b['bytes']:raise ValueError('Invalid archive size.')
    dt=datetime.fromisoformat(b['created_utc'])
    if dt.tzinfo is None or dt>datetime.now(timezone.utc):raise ValueError('Invalid archive date.')
    return b


def publish(path,scratch,remote):
    path=private_file(path);_,scratch,_=validate_paths(path.parent,scratch)
    # Copy first into a private working directory, then verify exact bytes sent.
    if not 0<path.stat().st_size<=PART*MAX_PARTS:raise ValueError('Archive exceeds supported mirror size.')
    with tempfile.TemporaryDirectory(prefix='mirror-push-',dir=scratch) as td:
        staged=Path(td)/('source'+path.suffix);h=hashlib.sha256();size=0
        with path.open('rb') as src,_write(staged) as dst:
            for chunk in iter(lambda:src.read(PART),b''):
                size+=len(chunk)
                if size>PART*MAX_PARTS:raise ValueError('Archive exceeded mirror size.')
                dst.write(chunk);h.update(chunk)
        proof=verify_archive(staged,Path(td));parts=[]
        with staged.open('rb') as src:
            for chunk in iter(lambda:src.read(PART),b''):
                identifier=sha(chunk)
                if remote.put('part',chunk)!=identifier or remote.get('part',identifier,len(chunk))!=chunk:raise ValueError('Part readback mismatch.')
                parts.append({'sha256':identifier,'bytes':len(chunk)})
        # Deterministic manifest for a given archive (file mtime from source is not trusted).
        # A fresh manifest is fine; chunks themselves are idempotent.
        b={'schema':SCHEMA,'kind':path.suffix,'sha256':h.hexdigest(),'bytes':size,'parts':parts,'created_utc':datetime.now(timezone.utc).isoformat()}
        raw=canonical({'body':b,'hmac':auth(b,read_key())});identifier=sha(raw)
        if remote.put('manifest',raw)!=identifier or remote.get('manifest',identifier,MAX_MANIFEST)!=raw:raise ValueError('Manifest readback mismatch.')
    return {'status':'remote_ciphertext_verified','recovery_id':identifier,'archive_sha256':b['sha256'],'parts':len(parts),'bytes':size,**proof,'production_authorized':False}


def recover(identifier,destination,scratch,remote):
    if not HASH.fullmatch(identifier):raise ValueError('Invalid recovery ID.')
    dst=output_path(destination);_,scratch,_=validate_paths(dst.parent,scratch)
    raw=remote.get('manifest',identifier,MAX_MANIFEST)
    if sha(raw)!=identifier:raise ValueError('Manifest checksum mismatch.')
    b=parse_manifest(raw,read_key())
    if dst.suffix!=b['kind']:raise ValueError('Archive extension mismatch.')
    with tempfile.TemporaryDirectory(prefix='.mirror-stage-',dir=dst.parent) as sd:
        stage=Path(sd)/('recovered'+b['kind']);h=hashlib.sha256()
        with _write(stage) as f:
            for p in b['parts']:
                chunk=remote.get('part',p['sha256'],p['bytes'])
                if len(chunk)!=p['bytes'] or sha(chunk)!=p['sha256']:raise ValueError('Part mismatch.')
                f.write(chunk);h.update(chunk)
            f.flush();os.fsync(f.fileno())
        if stage.stat().st_size!=b['bytes'] or h.hexdigest()!=b['sha256']:raise ValueError('Archive mismatch.')
        proof=verify_archive(stage,scratch)
        os.link(stage,dst);fsync_dir(dst.parent)
    return {'status':'recovered_and_verified','recovery_id':identifier,'archive_sha256':b['sha256'],'parts':len(b['parts']),'bytes':b['bytes'],**proof,'production_authorized':False}


def receipt(journal,result):
    d=private_dir(journal);name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-'+secrets.token_hex(8)+'.json'
    with _write(d/name) as f:
        f.write(canonical(result)+b'\n');f.flush();os.fsync(f.fileno())
    fsync_dir(d)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['publish','recover']);p.add_argument('--archive',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True);p.add_argument('--journal',type=Path,required=True);p.add_argument('--recovery-id');p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--apply',action='store_true',required=True)
    a=p.parse_args()
    try:
        private_dir(a.journal);load_project_env();remote=Remote(config())
        if a.action=='publish':
            if a.recovery_id:raise ValueError('Unexpected recovery ID.')
            result=publish(a.archive,a.scratch,remote)
        else:result=recover(a.recovery_id or '',a.archive,a.scratch,remote)
        receipt(a.journal,result);print(json.dumps(result,indent=2));return 0
    except Exception as exc:
        # Cloudinary SDK errors may expose credentials or signed URLs: log type only.
        result={'status':'failed','error_type':type(exc).__name__,'production_authorized':False}
        try:receipt(a.journal,result)
        except Exception:pass
        print(json.dumps(result));return 1

if __name__=='__main__':raise SystemExit(main())
