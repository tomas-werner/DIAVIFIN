"""Audit and explicitly retry the existing encrypted document mirror from a frozen pilot copy.
All SQL and vault metadata remain authoritative. No publication of plaintext or database mutation.
"""
import argparse, hashlib, json, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from sqlalchemy import select
from backend.cloudinary_storage import CloudinaryMirror, config, envelope, asset_id
from backend.cloud_config import load_project_env
from backend.document_vault import documents, decrypt
from backend.archive_key import load_key
from backend.backup_job import validate_paths, digest, private_dir
from backend.pilot_transfer import verified_source
from .v5_rc065_pg import private_file
from .v5_rc065_remote import receipt


class DocumentRemote:
    def __init__(self,cfg):
        if cfg is None or not cfg[0].endswith(('-recette','_recette')):raise ValueError('Dedicated recipe namespace required.')
        self.mirror=CloudinaryMirror(cfg);self.namespace=self.mirror.namespace;self.mirror.ping()
    def read(self,payload):
        pid=asset_id(self.namespace,payload)
        url,_=self.mirror.utils.cloudinary_url(pid,resource_type='raw',type='authenticated',sign_url=True,secure=True)
        if urlsplit(url).scheme!='https':raise ValueError('HTTPS required.')
        with urlopen(url,timeout=30) as response:return response.read(len(payload)+1)
    def put(self,payload):return self.mirror.put_verified(payload)


def audit(source,scratch,journal,remote,apply=False):
    source=private_file(source);journal,scratch,source=validate_paths(journal,scratch,source)
    # No automatic checkpoint or write against any live source.
    if any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Frozen source without sidecars required.')
    before=digest(source);rows=[];counts={'verified':0,'retried_verified':0,'pending':0}
    with verified_source(source,scratch=scratch) as (conn,_):
        key=load_key()
        with conn.execute(select(documents).execution_options(stream_results=True,max_row_buffer=1)).mappings() as result:
            for row in result:
                decrypt(row,key);payload=envelope(row['nonce'],row['ciphertext']);identifier=hashlib.sha256(payload).hexdigest()
                try:
                    if remote.read(payload)!=payload:raise ValueError('Remote mismatch.')
                    status='verified'
                except Exception:
                    status='pending'
                    if apply:
                        try:
                            if remote.put(payload)!='verified' or remote.read(payload)!=payload:raise ValueError('Remote retry mismatch.')
                            status='retried_verified'
                        except Exception:pass
                counts[status]+=1;rows.append({'encrypted_asset_sha256':identifier,'status':status})
    unchanged=digest(source)==before and not any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal'))
    report={'status':'verified' if unchanged and not counts['pending'] else 'blocked','scope':'frozen_pilot_document_mirror','apply':apply,'counts':counts,'documents':rows,'source_unchanged':unchanged,'production_authorized':False}
    receipt(journal,report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True);p.add_argument('--journal',type=Path,required=True);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    try:
        load_project_env();r=audit(a.source,a.scratch,a.journal,DocumentRemote(config()),a.apply)
        print(json.dumps({k:v for k,v in r.items() if k!='documents'},indent=2));return int(r['status']!='verified')
    except Exception as exc:
        r={'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}
        try:receipt(a.journal,r)
        except Exception:pass
        print(json.dumps(r));return 1

if __name__=='__main__':raise SystemExit(main())
