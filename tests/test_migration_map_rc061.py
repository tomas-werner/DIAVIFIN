"""Static contract and private diagnostic against real synthetic pilot snapshots."""
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import v5_rc061_migration as m
from backend import collaboration as c, migration_preservation as mp
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_operational_bi_v4rc8 import populate
from tests.test_records import H, row


def main(output=None):
    checks = []
    def check(name, condition):
        assert condition, name
        checks.append(name)
    def rejects(name, fn, *args):
        try: fn(*args)
        except (ValueError, OSError, RuntimeError): checks.append(name)
        else: raise AssertionError(name)
    report = m.mapping(); s = report['summary']; ref = report['reference']
    check('deterministic mapping', report == m.mapping())
    inv=m.inventory()
    check('RC05.4 role step distinct from Alpha schema',len(inv['alpha_install_steps'])==17 and len(inv['post_alpha_recipe_steps'])==1 and not any(inv['post_alpha_recipe_steps'][0]['added'].values()))
    check('reference counts', (ref['tables'], ref['columns'], ref['foreign_keys']) == (162, 2507, 778))
    check('standard forms unique', len({x['form'] for x in report['forms']}) == 115)
    check('fields unique', len({(x['form'],x['field']) for x in report['fields']}) == 1645)
    check('complete source coverage', sum(x['field_count'] for x in report['forms']) == 1645)
    check('form path classes', (s['conditional_forms'],s['approved_subset_forms'],s['separate_forms']) == (104,2,9))
    check('metadata delta forms', s['missing_form_metadata'] == 8)
    check('metadata delta fields', s['missing_field_metadata'] == 52)
    check('pilot tables classified', s['pilot_tables'] == 19 and len({x['table'] for x in report['pilot_tables']}) == 19)
    check('sessions revoke', next(x for x in report['pilot_tables'] if x['table']=='pilot_sessions')['disposition']=='revoke_on_restore_never_replay')
    check('no migration promise', not report['production_authorized'] and not report['postgresql_executed'] and report['rows_migrated']==0)
    forms = {x['form']:x for x in report['forms']}
    check('entry not official ledger', forms['accounting.journal_entry']['projection_destination']=='ledger_projection.entry')
    check('line not official ledger', forms['accounting.journal_line']['projection_destination']=='ledger_projection.line')
    check('separate no target insertion', all(x['projection_destination'] is None for x in report['forms'] if x['projection_contract']=='preserve_only'))
    check('identity-bound form', forms['workflow.work_log']['disposition']=='identity_bound_history')
    check('documents metadata only', forms['documents.document']['disposition']=='document_metadata_only')
    check('reconciliation rollback only', forms['treasury.reconciliation']['disposition']=='rollback_only_reconciliation')
    check('no field transfer proof', not any(x['value_transfer_verified'] for x in report['fields']))
    check('legacy field alias', any(x['form']=='local.collaborator' and x['field']=='function' and x['target_column']=='job_function' for x in report['fields']))
    check('foreign key on ledger field', any(x['form']=='accounting.journal_line' and x['field']=='account_id' and any(y['target_table']=='accounting.account' for y in x['foreign_keys']) for x in report['fields']))
    groups = report['dependency_groups']; owners = {t:(i,g['level']) for i,g in enumerate(groups) for t in g['tables']}
    check('all target tables in SCC', len(owners)==162 and sum(len(g['tables']) for g in groups)==162)
    check('parent before child across SCC', all(owners[a][0]==owners[b][0] or owners[a][1]>owners[b][1] for a,_,b,_ in report['foreign_keys']))
    check('cycles explicitly marked', s['cyclic_components']==8 and any(set(g['tables'])=={'core.company','core.sector_directory'} and g['cyclic'] for g in groups))
    check('self reference marked', any(g['tables']==['accounting.account'] and g['cyclic'] for g in groups))
    rejects('invalid foreign key endpoint',m.dependency_groups,['x'], [('x',['a'],'missing',['b'])])
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{'DIAVIFIN_RECIPE_NO_DOTENV':'1','DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0'},clear=True):
        root=Path(td); sources=root/'sources'; reports=root/'reports';sources.mkdir(mode=0o700);reports.mkdir(mode=0o700)
        try:
            db,ids,clients,wid,url,adm=populate(td); a=clients['admin']
            second=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Private synthetic label sentinel'}).raise_for_status().json()['id']
            state=c.empty_state(); state['rows']['core.company']=[row('co',dict(code='SECOND',legal_name='Private synthetic company sentinel',country_code='MA',currency_code='MAD',accounting_standard='CGNC'))]
            a.put('/api/collab/workspaces/'+second,headers=H,json={'revision':0,'state':state}).raise_for_status()
            a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Empty synthetic dossier'}).raise_for_status()
            c._engine.dispose(); c._engine=None
            source=backup(db,sources/'frozen.sqlite3'); before=fingerprint(source)
            result=m.diagnose(source); original=mp.full_snapshot(source)
            check('real frozen source unchanged', fingerprint(source)==before==result['source_sha256'] and result['source_unchanged'])
            check('three workspaces incl empty', result['workspace_count']==3 and result['plans_prepared']==2 and result['plans_blocked']==1)
            check('same record id across workspaces counted separately',result['rows_by_form']['core.company']['projection_candidate']==2)
            check('all records classified', result['record_count']==original['integrity']['records']==sum(result['record_counts'].values()))
            check('all forms reconciled',result['record_count']==sum(sum(v.values()) for v in result['rows_by_form'].values()))
            check('all storage tables accounted except sessions',len(result['preserved_storage_table_counts'])==18 and result['sessions_to_revoke_on_restore']==original['sessions'])
            check('unapproved ledger excluded',result['record_counts'].get('ledger_excluded_preserve',0)>0)
            check('no IDs or names disclosed', all(x not in json.dumps(result) for x in ('Private synthetic',wid,second)))
            check('diagnostic not backup nor migration',not result['source_backup_verified'] and result['rows_migrated']==0 and not result['production_authorized'])
            with patch.object(mp.cut,'inventory',side_effect=ValueError('secret invalid value sentinel')):
                blocked=m.diagnose(source)
            check('failed plans preserve all records',blocked['plans_blocked']==3 and blocked['record_counts']=={'blocked_preserve':result['record_count']})
            check('no raw failure values','secret invalid value sentinel' not in json.dumps(blocked))
            link=sources/'linked.sqlite3';link.symlink_to(source); rejects('reject symlink',m.diagnose,link)
            rejects('reject relative path',m.diagnose,Path('frozen.sqlite3'))
            if os.name=='posix':
                source.chmod(0o644); rejects('reject public source',m.diagnose,source);source.chmod(0o600)
            wal=Path(str(source)+'-wal');wal.write_bytes(b'uncommitted');rejects('reject nonempty sidecar',m.diagnose,source);wal.unlink()
            altered=backup(source,sources/'tampered.sqlite3')
            with sqlite3.connect(altered) as conn: conn.execute("UPDATE pilot_records SET payload='{}'")
            rejects('reject source register tampering',m.diagnose,altered)
            cmd=[sys.executable,'-m','tools.v5_rc061_migration','diagnose','--source',str(source),'--output',str(reports/'report.json')]
            check('cli requires explicit offline opt-in',subprocess.run(cmd,capture_output=True).returncode==1 and not (reports/'report.json').exists())
            check('cli private diagnostic',subprocess.run(cmd+['--offline-copy'],capture_output=True).returncode==0)
            out=reports/'report.json';check('cli exact result',json.loads(out.read_text())==result)
            check('private output mode',os.name!='posix' or out.stat().st_mode&0o077==0)
            check('cli refuses overwrite',subprocess.run(cmd+['--offline-copy'],capture_output=True).returncode==1 and json.loads(out.read_text())==result)
            check('source still intact after rejection paths',fingerprint(source)==before)
        finally:
            if c._engine is not None:c._engine.dispose(); c._engine=None
    print('PASS RC06.1:',len(checks),'checks; synthetic frozen-copy diagnostic:',result['record_counts'])
    if output:
        Path(output).write_text(json.dumps({'checks':checks,'count':len(checks),'synthetic_diagnostic':result},ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':main(sys.argv[1] if len(sys.argv)>1 else None)
