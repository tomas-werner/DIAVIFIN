"""RC17 operator diagnostics. Offline by default; no production authorization.
The optional canary writes one synthetic encrypted object in an isolated namespace.
No database changes, no credentials or signed URLs in reports.
"""
import argparse
import importlib.util
import json
import os
import secrets
from .cloud_config import ROOT, load_project_env
from .cloudinary_storage import CloudinaryMirror, config, envelope
from .project_config import configuration_report
from .cloud6_preflight import assess_postgres
from .release import RELEASE


def assess(env=None, *, network=False, canary=False, postgres_assessor=None, mirror_factory=None):
    env=os.environ if env is None else env
    if canary and not network:
        raise ValueError('Canary requires explicit network consent.')
    report={'release':RELEASE,'scope':'integration_recipe_only','network_requested':network,
            'configuration':{'status':'not_checked'},
            'postgresql':{'status':'not_requested'},
            'cloudinary':{'status':'not_requested','ping_verified':False,'synthetic_upload_verified':False,'remote_object_may_remain':False},
            'sage':{'native_connector_verified':False,'mode':'controlled_file_exchange'},
            'powerbi':{'desktop_verified':False,'service_verified':False,'mode':'operational_csv_bundle'},
            'production_authorized':False}
    try:
        local=configuration_report(env)
        report['configuration']={'status':'valid','database':local['database'],
              'archive_key_available':local['archive_key_available'],'backup_key_available':local['backup_key_available'],
              'cloudinary_configured':local['cloudinary_configured']}
    except Exception as exc:
        report['configuration']={'status':'invalid','error_type':type(exc).__name__}
        return report
    pg=local['database']=='postgresql'; mirror=local['cloudinary_configured']
    report['postgresql']['status']='configured_not_tested' if pg else 'not_configured'
    report['cloudinary']['status']='configured_not_tested' if mirror else 'not_configured'
    report['dependencies']={m:importlib.util.find_spec(m) is not None for m in ('psycopg','cloudinary')}
    if not network:return report
    if pg:
        try:
            detail=(postgres_assessor or assess_postgres)(env)
            # Keep diagnostics aggregate-only; never propagate arbitrary strings from a driver.
            report['postgresql']={'status':'passed' if detail['diagnostic_passed'] is True else 'failed',
                'checks':{k:v for k,v in detail.get('checks',{}).items() if isinstance(v,bool)},
                'coverage':{k:v for k,v in (detail.get('coverage') or {}).items() if type(v) is int}}
        except Exception as exc:
            report['postgresql']={'status':'failed','error_type':type(exc).__name__}
    if mirror:
        m=report['cloudinary']
        try:
            cfg=config(env)
            make=mirror_factory or CloudinaryMirror
            client=make(cfg)
            if client.ping() is not True:raise RuntimeError('Ping failed')
            m.update(status='ping_passed',ping_verified=True)
            if canary:
                # Separate namespace, no existing vault documents or keys read.
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                namespace=cfg[0][:55]+'-rc17test'
                key=AESGCM.generate_key(bit_length=256);nonce=secrets.token_bytes(12)
                data=b'DIAVIFIN RC17 synthetic connectivity probe; no customer data.'
                encrypted=AESGCM(key).encrypt(nonce,data,None)
                if AESGCM(key).decrypt(nonce,encrypted,None)!=data:raise RuntimeError('Local canary invalid')
                client=make((namespace,*cfg[1:]))
                # Even a failed verification might have created the object.
                m['remote_object_may_remain']=True
                if client.put_verified(envelope(nonce,encrypted))!='verified':raise RuntimeError('Canary failed')
                m.update(status='synthetic_roundtrip_passed',synthetic_upload_verified=True)
        except Exception as exc:
            m.update(status='failed',error_type=type(exc).__name__)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--network',action='store_true',help='Explicit read-only cloud diagnostics')
    p.add_argument('--cloudinary-canary',action='store_true',help='One encrypted synthetic upload; remote object is not deleted')
    p.add_argument('--confirm-synthetic-upload',action='store_true')
    a=p.parse_args()
    if a.cloudinary_canary!=a.confirm_synthetic_upload or (a.cloudinary_canary and not a.network):
        p.error('Synthetic upload requires --network --cloudinary-canary --confirm-synthetic-upload')
    os.chdir(ROOT)
    try:
        load_project_env();report=assess(network=a.network,canary=a.cloudinary_canary)
    except Exception as exc:
        report={'release':RELEASE,'configuration':{'status':'invalid','error_type':type(exc).__name__},'production_authorized':False}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    ok=report['configuration']['status']=='valid'
    if a.network:
        ok=ok and report.get('postgresql',{}).get('status')=='passed' and report.get('cloudinary',{}).get('status') in ('ping_passed','synthetic_roundtrip_passed')
    if a.cloudinary_canary:ok=ok and report.get('cloudinary',{}).get('synthetic_upload_verified') is True
    return 0 if ok else 1

if __name__=='__main__':raise SystemExit(main())
