"""Synthetic frozen source + independent normalized readback. No real PG."""
import copy,json,sys,tempfile
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import preference_identity_preflight as pi, collaboration as c, migration_preservation as mp
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import H


def reject(fn,*args):
    try:fn(*args)
    except (ValueError,FileExistsError):return
    raise AssertionError('Expected rejection')


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=populate(td)
        a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        state=current()
        c._engine.dispose();c._engine=None
        folder=Path(td)/'frozen';folder.mkdir(mode=0o700);source=folder/'source.sqlite3';backup(db,source);source.chmod(0o600)
        before=fingerprint(source);snap=mp.full_snapshot(source)
        path=folder/'binding.json';report=pi.draft_binding(source,wid,path)
        assert report['source_unchanged'] and report['active_members']==3 and path.stat().st_mode&0o077==0
        reject(pi.draft_binding,source,wid,path)
        raw=json.loads(path.read_text());assert len(raw['links'])==3
        raw['target_company_id']='1';raw['links']=[{'pilot_user_id':ids['editor'],'external_subject':'synthetic-subject-01','expected_target_roles':['analyst']}]
        plan=pi.prepare(snap,raw)
        for mutate in [lambda x:x.update(source_digest='0'*64),lambda x:x.update(target_company_id='01'),lambda x:x.update(target_company_id=1),lambda x:x['links'][0].update(pilot_user_id=ids['outside']),lambda x:x['links'].append(copy.deepcopy(x['links'][0])),lambda x:x['links'][0].update(expected_target_roles=['analyst','analyst']),lambda x:x['links'][0].update(extra='not allowed')]:
            bad=copy.deepcopy(raw);mutate(bad);reject(pi.prepare,snap,bad)
        def target(engine):
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE core.app_user(id INTEGER PRIMARY KEY,external_subject TEXT NOT NULL UNIQUE,active INTEGER NOT NULL)'))
                conn.execute(text('CREATE TABLE core.organization_member(organization_id INTEGER,user_id INTEGER,role_code TEXT,active INTEGER,PRIMARY KEY(organization_id,user_id,role_code))'))
                conn.execute(text('CREATE TABLE core.company_access(organization_id INTEGER,company_id INTEGER,user_id INTEGER,role_code TEXT,PRIMARY KEY(company_id,user_id,role_code))'))
                if 'active' not in [r[1] for r in conn.exec_driver_sql('PRAGMA core.table_info(company)')]:conn.execute(text('ALTER TABLE core.company ADD COLUMN active INTEGER DEFAULT 1'))
                conn.execute(text("INSERT INTO core.app_user VALUES(101,'synthetic-subject-01',1)"))
                conn.execute(text("INSERT INTO core.organization_member VALUES(1,101,'analyst',1),(1,101,'admin',1)"))
                conn.execute(text("INSERT INTO core.company_access VALUES(1,1,101,'analyst')"))
                result=pi.verify(conn,plan)
                assert result['verified_bindings']==1 and result['unbound_active_members']==2 and not result['preferences_written'] and not result['production_authorized']
                encoded=json.dumps(result);assert all(x not in encoded for x in ids.values()) and 'synthetic-subject' not in encoded
                for stmt in ("UPDATE core.app_user SET active=0", "UPDATE core.organization_member SET active=0 WHERE role_code='analyst'", "UPDATE core.company SET active=0", "DELETE FROM core.company_access", "INSERT INTO core.company_access VALUES(1,1,101,'admin')", "UPDATE pilot_bridge.projection_manifest SET source_revision=source_revision+1", "UPDATE pilot_bridge.source_map SET row_sha256='wrong' WHERE target_table='core.company'"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(stmt));reject(pi.verify,conn,plan);sp.rollback()
                reject(pi.verify,conn,{**plan,'expected_company':2})
                assert pi.verify(conn,plan)==result
        local_transaction_adapter(state['state'],wid,state['revision'],target)
        assert fingerprint(source)==before
        print('PASS explicit private template, frozen source, target provenance, active company and user, exact roles, unbound counts, 15 rejection cases; no identity or permission transfer')

if __name__=='__main__':main()
