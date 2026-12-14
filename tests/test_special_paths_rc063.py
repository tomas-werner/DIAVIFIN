"""RC06.3 special-path coverage, binding refusals and real frozen read-only proof."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import v5_rc063_special as s, v5_rc062_transfer as t
from tools.v5_rc061_migration import mapping
from backend import collaboration as c, migration_preservation as mp, normalized_journal_rehearsal as j
from backend.recovery_drill import fingerprint
from tests.test_federated_transaction_rehearsal_v4rc22 import secondary_source, overlay
from tests.test_combined_transaction_rehearsal_v4rc22 import fixture
from tests.test_operational_bi_v4rc8 import populate
from tests.test_accounting_cutover_preflight_v4rc22 import fixture as preflight_fixture
from tests.test_mission_projection_v4rc22 import add_mission
from tests.test_report_snapshot_migration_v4rc22 import fixture as report_fixture
from tests.test_records import H


def main(output=None):
    checks=[]
    def check(name,ok):
        assert ok,name
        checks.append(name)
    def reject(name,fn,*a):
        try:fn(*a)
        except (ValueError,TypeError,KeyError,ArithmeticError,OSError):checks.append(name)
        else:raise AssertionError(name)
    env={'PATH':os.environ.get('PATH',''),'DIAVIFIN_RECIPE_NO_DOTENV':'1','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0'}
    with patch.dict(os.environ,env,clear=True):
        # True frozen register with authenticated report receipts; no SQL target.
        with tempfile.TemporaryDirectory() as td:
            dest,wid,*_=report_fixture(td);before=fingerprint(dest)
            p=s.prepare(dest);z=s.summary(p)
            check('nine pathways present even when empty',len(z['special_forms'])==9)
            from tools import v5_rc065_freeze as freeze
            base=t.prepare(dest)
            coverage=freeze.migration_coverage(base,p)
            check('coverage includes every standard form', (coverage['catalogue_forms'],coverage['catalogue_fields'])==(115,1645))
            cf={v['form']:v for v in coverage['forms']}
            check('frozen report rows counted once',cf[s.reports.FORM]['special_rows']==2 and cf[s.reports.FORM]['special_candidates']==2 and cf[s.reports.FORM]['base_candidates']==0)
            totals=coverage['totals']
            check('coverage total source reconciliation',totals['source_rows']==sum(base['row_counts'].values())==totals['base_candidates']+totals['special_candidates']+totals['preserved_without_candidate'])
            check('no source identifiers or write certification',wid not in t.canonical(coverage) and not coverage['full_migration_verified'])
            damaged=copy.deepcopy(p);damaged['row_evidence'][0]['row_token']='0'*64
            reject('reject substituted special token with identical count',freeze.migration_coverage,base,damaged)
            damaged=copy.deepcopy(p);damaged['row_evidence'][0]['source_row_sha256']='0'*64
            reject('reject changed special source digest',freeze.migration_coverage,base,damaged)
            damaged=copy.deepcopy(p);damaged['special_forms'][s.reports.FORM]['candidate_source_rows']+=1
            reject('reject inconsistent per-form counts',freeze.migration_coverage,base,damaged)
            damaged=copy.deepcopy(base);d=next(d for d in damaged['workspaces'] if d['records']);d['dependencies']['layers']=[]
            reject('reject incomplete dependency frontier',freeze.migration_coverage,damaged,p)
            check('two native frozen report receipts',z['special_forms'][s.reports.FORM]['candidate_source_rows']==2 and z['native_evidence_counts']['historical_report_receipts_checked']==2)
            check('all 18 persistent tables retained',z['preserved_storage_tables']==18 and 'pilot_sessions' not in p['preserved_storage_tables'])
            check('native register fingerprint unchanged',p['source_unchanged'] and before==fingerprint(dest)==p['source_sha256'])
            check('candidate is never a migration',z['normalized_rows_written']==0 and not z['postgresql_executed'] and not z['production_authorized'])
            check('no raw identifiers or labels in aggregate',wid not in t.canonical(z))
            check('reproducible frozen source proof',s.verify(dest,p)['verified'])
            tam=copy.deepcopy(p);tam['approval_replayed']=True
            reject('tampered digest',s.verify,dest,tam)
            tam['plan_sha256']=t.digest({k:v for k,v in tam.items() if k!='plan_sha256'})
            reject('rehashed tampered evidence',s.verify,dest,tam)
            bad={'source_sha256':'0'*64,'workspaces':{},'intercompany':None}
            reject('stale binding envelope refused',s.prepare,dest,bad)
            path=dest.parent/'special.json';cmd=[sys.executable,'-m','tools.v5_rc063_special','prepare','--source',str(dest),'--plan',str(path)]
            check('CLI refuses missing acknowledgements',subprocess.run(cmd,capture_output=True).returncode==1 and not path.exists())
            cmd+=['--offline-copy','--confidential-plan']
            check('CLI prepares private proof',subprocess.run(cmd,capture_output=True).returncode==0 and json.loads(path.read_text())==p)
            check('private mode',os.name!='posix' or path.stat().st_mode&0o077==0)
            check('CLI refuses overwrite',subprocess.run(cmd,capture_output=True).returncode==1)
            verifycmd=cmd.copy();verifycmd[3]='verify'
            check('CLI verify succeeds',subprocess.run(verifycmd,capture_output=True).returncode==0)
            wal=Path(str(dest)+'-wal');wal.write_bytes(b'nonempty');reject('WAL refused',s.prepare,dest);wal.unlink()
            check('no source writes after CLI',fingerprint(dest)==before)
            frozen_summary=z
        # Combined historical synthetic fixture: all nine paths, two companies.
        secondary,other=secondary_source()
        with tempfile.TemporaryDirectory() as td:
            _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
            try:
                for ent in current()['state']['rows'][j.ENTRY]:
                    for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                        who.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
                raw=current();rev=raw['revision'];state=preflight_fixture(add_mission(copy.deepcopy(raw['state'])),wid,rev)
                snap,b=fixture(state,wid,rev);snap,gb=overlay(snap,wid,secondary,other)
                # This overlay is a unit fixture, not a full verified source copy.
                snap['sessions']=0
                def base_for(x):
                    ds=[t.prepare_workspace(v['state'],w,v['revision'],mapping()) for w,v in sorted(x['workspaces'].items())]
                    base={'source_sha256':'a'*64,'workspaces':ds}
                    return {**base,'plan_sha256':t.digest(base)}
                base=base_for(snap);binding={'source_sha256':'a'*64,'workspaces':{wid:b},'intercompany':gb}
                baseline=copy.deepcopy(snap)
                full=s.inventory(snap,base,'a'*64,binding);forms=full['special_forms']
                check('all nine paths populated',all(v['source_rows']>0 for v in forms.values()))
                check('nine paths reconcile source counts',all(v['source_rows']==v['candidate_source_rows']+v['preserved_without_candidate'] for v in forms.values()))
                check('all source tokens unique',len({v['row_token'] for v in full['row_evidence']})==full['special_rows'])
                check('all base exclusions covered',full['special_rows']==sum(r['source_form'] in s.SEPARATE for d in base['workspaces'] for r in d['preserved_rows']))
                check('work log explicitly bound',forms[s.identities.FORM]['candidate_source_rows']==1)
                check('vault metadata explicitly bound',forms[s.documents.FORM]['candidate_source_rows']==1)
                check('review history explicitly bound',forms[s.reviews.FORM]['candidate_source_rows']==1)
                check('company bound by explicit token',forms[s.interco.FORM]['candidate_source_rows']==1)
                check('bank allocations all or nothing',forms[s.journal.RECON]['candidate_source_rows']==1)
                check('report provenance preserved',forms[s.reports.FORM]['candidate_source_rows']==2)
                check('analysis basis never activated',not full['source_selection_activated'])
                check('source snapshot unchanged',snap==baseline)
                check('no native secrets exported',not full['credentials_exported'] and not full['permissions_transferred'] and not full['storage_migrated'] and not full['approval_replayed'])
                check('no binding values in report',all(v not in t.canonical(full) for v in ('synthetic-pilot-user','rc22-synthetic-worklog','primary-token','synthetic-document-id')))
                unbound=s.inventory(snap,base,'a'*64)
                check('no implicit local or intercompany binding',all(unbound['special_forms'][f]['candidate_source_rows']==0 for f in (s.identities.FORM,s.documents.FORM,s.reviews.FORM,s.interco.FORM)))
                check('unbound rows remain fully covered',unbound['special_rows']==full['special_rows'])
                bad=copy.deepcopy(binding);bad['workspaces']['unknown']={}
                reject('foreign workspace binding',s.inventory,snap,base,'a'*64,bad)
                bad=copy.deepcopy(binding);bad['workspaces'][wid]['document_metadata']['source_digest']='0'*64
                reject('stale vault binding',s.inventory,snap,base,'a'*64,bad)
                bad=copy.deepcopy(binding);bad['workspaces'][wid]['review_history']['links'][0]['external_subject']=bad['workspaces'][wid]['work_log']['links'][0]['external_subject']
                reject('cross-path actor alias refused',s.inventory,snap,base,'a'*64,bad)
                bad=copy.deepcopy(base);bad['workspaces'][0]['revision']+=1
                reject('base revision mismatch',s.inventory,snap,bad,'a'*64,binding)
                bad=copy.deepcopy(base);d=next(d for d in bad['workspaces'] if d['workspace_id']==wid);r=next(r for r in d['preserved_rows'] if r['source_form']==s.documents.FORM);d['preserved_rows'].remove(r)
                reject('base omission refused',s.inventory,snap,bad,'a'*64,binding)
                d['preserved_rows'].append(r);d['records'].append(r)
                reject('double migration scheduling refused',s.inventory,snap,bad,'a'*64,binding)
                bad=copy.deepcopy(base);d=next(d for d in bad['workspaces'] if d['workspace_id']==wid);next(r for r in d['preserved_rows'] if r['source_form']==s.documents.FORM)['source_sha256']='0'*64
                reject('base row tamper refused',s.inventory,snap,bad,'a'*64,binding)
                users={};subjects={};s._identity_pair(users,subjects,'u','subject')
                reject('same user cannot bind to two subjects',s._identity_pair,users,subjects,'u','other')
                reject('two users cannot bind to one subject',s._identity_pair,users,subjects,'v','subject')
                # Corrupt the source of a bound vault row; no automatic migration candidate.
                bad=copy.deepcopy(snap);bad['document_inventory']['documents'][0]['scope']='reviewers'
                b2=copy.deepcopy(binding);b2['workspaces'][wid]['document_metadata']['source_digest']=s.documents.digest(bad,wid)
                p2=s.inventory(bad,base,'a'*64,b2)
                check('reviewer-only vault row preserved',p2['special_forms'][s.documents.FORM]['candidate_source_rows']==0 and p2['native_evidence_counts']['restricted_documents']==1)
                check('original source revision unchanged',current()['revision']==rev)
            finally:
                if c._engine is not None:c._engine.dispose();c._engine=None
    result={'version':'5.0 RC06.3','checks':checks,'checks_passed':len(checks),'synthetic_overlay':s.summary(full),'synthetic_unbound':s.summary(unbound),'verified_frozen_fixture':frozen_summary,'postgresql_executed':False,'production_authorized':False}
    if output:Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('PASS RC06.3:',len(checks),'checks; special rows',full['special_rows'],'candidates',full['candidate_source_rows'],'target',full['candidate_target_rows'])
    return result

if __name__=='__main__':main(sys.argv[1] if len(sys.argv)>1 else None)
