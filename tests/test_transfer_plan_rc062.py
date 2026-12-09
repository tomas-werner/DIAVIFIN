"""RC06.2: real synthetic pilot, offline transform graph, exact amounts and refusals."""
import copy
from decimal import Decimal
from datetime import date
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import v5_rc062_transfer as t
from tools.v5_rc061_migration import mapping
from backend import collaboration as c
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_unified_projection_rc312 import setup
from tests.test_operational_bi_v4rc8 import populate
from tests.test_records import H,row
from tests.test_commercial_projection_rc21 import fixture


def main(output=None,example=None):
    checks=[]
    def check(name,truth):
        assert truth,name
        checks.append(name)
    def rejects(name,fn,*args):
        try:fn(*args)
        except (ValueError,TypeError,KeyError,ArithmeticError,sqlite3.IntegrityError,OSError,RuntimeError):checks.append(name)
        else:raise AssertionError(name)
    schema=mapping()
    check('typed decimal exact',t.encoded(Decimal('900.1250'))==['decimal','900.1250'])
    check('leading zeros kept',t.encoded('000012')==['text','000012'])
    check('null/false/zero distinct',len({t.canonical(t.encoded(v)) for v in (None,False,0,'0','')})==5)
    check('date typed',t.encoded(date(2026,1,1))==['date','2026-01-01'])
    check('numeric normalization exact',t.same_value('1.2500',Decimal('1.25'))=='exact_normalization')
    check('rounding difference retained',t.same_value('1.2501',Decimal('1.25'))=='changed_preserve_original')
    rejects('nonfinite decimal',t.encoded,Decimal('NaN'))
    rejects('nonfinite float',t.encoded,float('inf'))
    check('typed date normalization',t.same_value('2026-01-01',date(2026,1,1))=='exact_normalization')
    check('bool cannot be integer',t.same_value(True,1)=='changed_preserve_original')
    nodes=[('A',1,'core.company','a'),('A',1,'core.period','b'),('B',1,'core.company','c'),('A',2,'core.company','d')]
    edge=('A',1,'core.period','b','company_id','core.company','a')
    check('generic stage verified',t.stage_check(nodes,[edge])['reference_edges']==1)
    rejects('duplicate staging identity',t.stage_check,nodes+[nodes[0]],[edge])
    rejects('duplicate staging edge',t.stage_check,nodes,[edge,edge])
    rejects('missing parent',t.stage_check,nodes,[edge[:-1]+('unknown',)])
    rejects('cross workspace parent',t.stage_check,nodes,[edge[:-1]+('c',)])
    rejects('cross revision parent',t.stage_check,nodes,[edge[:-1]+('d',)])
    rejects('wrong target table',t.stage_check,nodes,[edge[:-2]+('core.period','a')])
    rejects('null stage identity',t.stage_check,nodes+[('A',1,'core.company',None)],[])
    cyc=[{'token':'a','references':{'p':{'token':'b'}}},{'token':'b','references':{'p':{'token':'a'}}},{'token':'c','references':{'p':{'token':'b'}}},{'token':'d','references':{}}]
    order=t.dependency_order(cyc)
    check('cycle and downstream explicitly blocked',order['layers']==[['d']] and order['blocked_by_cycle_or_dependency']==['a','b','c'])
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{'DIAVIFIN_RECIPE_NO_DOTENV':'1','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0'},clear=True):
        root=Path(td); private=root/'private';private.mkdir(mode=0o700)
        try:
            a,e,o,wid,url,eid=setup(td,analytic=True);raw=a.get(url).json(); state=raw['state'];rev=raw['revision']
            p=t.prepare_workspace(state,wid,rev,schema);by_id={r['source_id']:r for r in p['records']}
            check('source unchanged in memory',state==a.get(url).json()['state'])
            check('one approved entry three lines',p['ledger']['entries']==1 and p['ledger']['lines']==3)
            check('exact journal totals',Decimal(p['ledger']['debit'])==Decimal(p['ledger']['credit'])==Decimal('1200'))
            check('official ledger not used',all(r['target_table'] not in ('accounting.journal_entry','accounting.journal_line') for r in p['records']))
            check('draft entry excluded',p['row_counts']['ledger_excluded_preserve']==3)
            check('no invented target IDs',all(r['target_id'] is None for r in p['records']))
            check('late invoice axis preserved',by_id['inv-a']['references']['project_id']['source_id']=='project' and by_id['inv-a']['references']['cost_center_id']['source_id']=='parent')
            check('invoice line generated amounts',by_id['la']['target_values']['gross_amount']==['decimal','1200.0000'])
            check('line analytical axis',by_id['la']['references']['cost_center_id']['source_id']=='child')
            check('source ID retained separately',by_id['la']['references']['invoice_id']['token']==by_id['inv-a']['token'])
            check('entry parent source key',all(r['references']['source_entry_id']['key_kind']=='source_entry_key' for r in p['records'] if r['target_table']=='ledger_projection.line'))
            check('no approval transfer',not p['source_approvals_transferred'] and by_id['inv-a']['target_values']['validation_status']==['text','draft'])
            check('monetary checks include invoice payment ledger',p['monetary_controls']['rows_by_kind']['invoice_lines']==4 and p['monetary_controls']['rows_by_kind']['approved_ledger_lines']==3 and p['monetary_controls']['rows_by_kind']['treasury.payment']==2)
            check('all fields classified',sum(p['field_counts'].values())==sum(len(r['values']) for rows in state['rows'].values() for r in rows))
            check('all staged references',p['staging']['reference_edges']==sum(len(r['references']) for r in p['records']))
            check('dependency frontier covers all',sum(map(len,p['dependencies']['layers']))+len(p['dependencies']['blocked_by_cycle_or_dependency'])==len(p['records']))
            check('customization manifests',set(p['state_sections_to_preserve'])==set(state)-{'rows'} and all(k in p['state_sections_to_preserve'] for k in ('customFields','formulas','views','workflow')))
            changed=copy.deepcopy(state);changed['rows']['core.company'][0]['values']['custom_unmapped']='Private custom sentinel'
            changed['rows']['core.company'][0]['values']['trade_name']='  Marque  '
            q=t.prepare_workspace(changed,wid,rev,schema);company=next(r for r in q['records'] if r['source_id']=='co')
            check('custom source field retained only',company['field_dispositions']['custom_unmapped']['action']=='retained_unmapped_field' and 'Private custom sentinel' not in t.canonical(q))
            check('trimmed source not counted exact',company['field_dispositions']['trade_name']['action']=='changed_preserve_original')
            changed=copy.deepcopy(state);changed['rows']['core.company'].append({**changed['rows']['core.company'][0],'deleted':True})
            rejects('duplicate archived ID',t.prepare_workspace,changed,wid,rev,schema)
            changed=copy.deepcopy(state);changed['rows']['operations.invoice'][0]['values']['party_id']='project'
            rejects('wrong source reference',t.prepare_workspace,changed,wid,rev,schema)
            changed=copy.deepcopy(state);changed['rows']['operations.invoice_line'][0]['values']['tax_rate']='3'
            rejects('invalid tax rate',t.prepare_workspace,changed,wid,rev,schema)
            changed=copy.deepcopy(state);changed['rows']['operations.invoice_line'][0]['values']['quantity']='0'
            rejects('invalid quantity',t.prepare_workspace,changed,wid,rev,schema)
            changed=copy.deepcopy(state);changed['rows']['core.cost_center'][0]['values']['parent_id']='child'
            rejects('cycle rejected by actual analytic engine',t.prepare_workspace,changed,wid,rev,schema)
            second=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Private fictive second workspace sentinel'}).raise_for_status().json()['id']
            second_state=c.empty_state();second_state['rows']['core.company']=[row('co',dict(code='SECOND',legal_name='Private fictive company sentinel',country_code='MA',currency_code='MAD',accounting_standard='CGNC'))]
            a.put('/api/collab/workspaces/'+second,headers=H,json={'revision':0,'state':second_state}).raise_for_status()
            empty=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Empty fictive workspace'}).raise_for_status().json()['id']
            c._engine.dispose();c._engine=None
            source=backup(root/'source.sqlite3',private/'frozen.sqlite3');before=fingerprint(source)
            result=t.prepare(source); ds={d['workspace_id']:d for d in result['workspaces']}; s=t.summary(result)
            check('three frozen dossiers',s['workspace_count']==3 and s['prepared_workspaces']==2 and s['blocked_workspaces']==1)
            check('empty dossier blocked',ds[empty]['status']=='blocked_preserve')
            check('same source ID distinct dossier tokens',next(r['token'] for r in ds[wid]['records'] if r['source_id']=='co')!=ds[second]['records'][0]['token'])
            check('revision scoped key',t.token(wid,rev,'core.company','co')!=t.token(wid,rev+1,'core.company','co'))
            check('all records classified globally',sum(s['row_counts'].values())==sum(len(d['records'])+len(d['preserved_rows']) for d in ds.values()))
            check('18 table hashes, sessions separate',s['preserved_storage_tables']==18 and 'pilot_sessions' not in result['preserved_table_hashes'])
            check('source untouched',fingerprint(source)==before==result['source_sha256'])
            check('no normalized writes',not result['postgresql_executed'] and not result['production_authorized'] and result['normalized_rows_written']==0 and not result['source_backup_verified'])
            check('public count summary excludes identities',all(x not in t.canonical(s) for x in (wid,second,'Private fictive')))
            check('exact independent regeneration',t.verify(source,result)['verified'])
            tampered=copy.deepcopy(result);tampered['production_authorized']=True
            rejects('changed plan digest',t.verify,source,tampered)
            tampered['plan_sha256']=t.digest({k:v for k,v in tampered.items() if k!='plan_sha256'})
            rejects('rehashed tampered plan',t.verify,source,tampered)
            planfile=private/'plan.json';cmd=[sys.executable,'-m','tools.v5_rc062_transfer','prepare','--source',str(source),'--plan',str(planfile)]
            check('CLI refuses missing acknowledgements',subprocess.run(cmd,capture_output=True).returncode==1 and not planfile.exists())
            cmd+=['--offline-copy','--confidential-plan']
            check('CLI reports blocked workspace distinct exit',subprocess.run(cmd,capture_output=True).returncode==2)
            check('private plan equals in-process plan',json.loads(planfile.read_text())==result)
            check('private mode',os.name!='posix' or planfile.stat().st_mode&0o077==0)
            verifycmd=cmd.copy();verifycmd[3]='verify';check('CLI verification',subprocess.run(verifycmd,capture_output=True).returncode==0)
            check('CLI refuses overwrite',subprocess.run(cmd,capture_output=True).returncode==1 and json.loads(planfile.read_text())==result)
            link=private/'link.sqlite3';link.symlink_to(source);rejects('source symlink refused',t.prepare,link)
            rejects('relative source refused',t.prepare,Path('frozen.sqlite3'))
            wal=Path(str(source)+'-wal');wal.write_bytes(b'nonempty');rejects('nonempty WAL refused',t.prepare,source);wal.unlink()
            if os.name=='posix':
                source.chmod(0o644);rejects('public source refused',t.prepare,source);source.chmod(0o600)
                planfile.chmod(0o644);check('public plan refused',subprocess.run(verifycmd,capture_output=True).returncode==1);planfile.chmod(0o600)
            bad=backup(source,private/'tampered.sqlite3')
            with sqlite3.connect(bad) as db:db.execute("UPDATE pilot_records SET payload='{}'")
            rejects('tampered register refused',t.prepare,bad)
            check('source untouched after failures',fingerprint(source)==before)
        finally:
            if c._engine is not None:c._engine.dispose();c._engine=None
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{'DIAVIFIN_RECIPE_NO_DOTENV':'1','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0'},clear=True):
        try:
            db,ids,clients,wid,url,adm=populate(td);raw=clients['admin'].get(url).json()
            imported=t.prepare_workspace(raw['state'],wid,raw['revision'],schema)
            bank=[r for r in imported['records'] if r['target_table']=='treasury.bank_transaction']
            check('imported bank cheque zeros preserved',any(r['target_values']['cheque_number']==['text','000012'] for r in bank))
            check('balance exact source check',imported['monetary_controls']['rows_by_kind']['balance_lines']==3)
            check('bank exact source check',imported['monetary_controls']['rows_by_kind']['bank_transactions']==3)
            check('no draft ledger totals',Decimal(imported['ledger']['debit'])==0 and imported['ledger']['entries']==0)
            from tests.test_commercial_projection_v4rc22 import add_commercial
            from tests.test_governance_projection_v4rc22 import add_governance
            from tests.test_property_projection_v4rc22 import add_property
            from tests.test_analysis_projection_v4rc22 import add_analysis
            a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
            for entry in current()['state']['rows']['accounting.journal_entry']:
                for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                    who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
            raw=current();broad=t.prepare_workspace(add_analysis(add_property(add_governance(add_commercial(copy.deepcopy(raw['state']))))),wid,raw['revision'],schema)
            check('83 multi-sector candidate rows',broad['row_counts']=={'projection_candidate':83})
            check('189 multi-sector references',broad['staging']['reference_edges']==189)
            bb={r['source_id']:r for r in broad['records']}
            check('land title exact',bb['property-unit']['target_values']['land_title']==['text','000012/07'])
            check('aid payment references',bb['property-payment']['references']['sale_id']['source_id']=='property-sale')
            check('large integer exact',bb['shareholder']['target_values']['shares']==['integer','9007199254740993'])
            check('risk boolean preserved',bb['control']['target_values']['active']==['boolean',False])
        finally:
            if c._engine is not None:c._engine.dispose();c._engine=None
    # A separate synthetic source plan exercises actual commercial allocations.
    commercial=t.prepare_workspace(fixture('RC062'), 'FIXTURE-COMMERCE', 2, schema)
    check('commercial allocations carried',sum(r['target_table']=='operations.payment_allocation' for r in commercial['records'])==2 and sum(r['target_table']=='operations.credit_allocation' for r in commercial['records'])==1)
    print('PASS RC06.2:',len(checks),'checks;',s['row_counts'],'fields',s['field_counts'],'references',s['staged_references'])
    if output:Path(output).write_text(json.dumps({'count':len(checks),'checks':checks,'synthetic_summary':s,'additional_imported_fixture':{'row_counts':imported['row_counts'],'monetary_controls':imported['monetary_controls']},'additional_commercial_fixture':{'row_counts':commercial['row_counts'],'monetary_controls':commercial['monetary_controls']},'additional_multisector_fixture':{'row_counts':broad['row_counts'],'staging':broad['staging']}},indent=2,ensure_ascii=False)+'\n')
    if example:Path(example).write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')

if __name__=='__main__':main(*sys.argv[1:])
