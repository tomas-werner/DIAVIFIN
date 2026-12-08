"""RC22 documentary reporting and simulation projection; no recalculation/activation."""
import copy
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, analysis_projection as ap, unified_projection as u, unified_read as reader
from backend import import_projection as ip
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H

DEF,RESULT,SIM,DASH=ap.REPORTING_SPECS
DEPENDENCIES='["DF_SALES","000001"]'
MANIFEST='{"source_id":"000012","value":9007199254740993.1234567890123456789,"flag":true}'
CONFIG='{"metrics":["SALES","USR_TEST"],"custom":[{"key":"USR_TEST","label":"Test","unit":"amount","expr":"SALES/2"}]}'


def add_reporting(state):
    rows=state['rows']
    if not any(r['id']=='fin-scenario' for r in rows.get('planning.scenario',[])):
        rows.setdefault('planning.scenario',[]).append(row('fin-scenario',dict(code='FIN01',label='Recette',scenario_type='base',revision=1,start_date='2026-01-01',end_date='2026-12-31'),'co','fy'))
    rows[DEF]=[row('kpi-def',dict(code='000007',label='Indicateur fictif',unit='MAD',formula_description='Source documentaire',source_dependencies=DEPENDENCIES,engine_key='sales',version_no=2,valid_from='2026-01-01',valid_until='2026-12-31'),'co')]
    rows[RESULT]=[row('kpi-result',dict(period_id='wrong-period',kpi_definition_id='kpi-def',scenario_id='fin-scenario',value='-1234.1234',calculation_status='estimated',engine_version='synthetic-v1',input_manifest=MANIFEST,calculated_at='2026-03-01T10:11:12.123456+01:00',explanation='Estimation historique'),'co','fy')]
    rows[SIM]=[row('sim-run',dict(scenario_id='fin-scenario',method='monte_carlo',parameters='{"iterations":10,"amount":1.1234567890123456789}',iterations=10,random_seed='-9007199254740993',engine_version='synthetic-v1',input_manifest=MANIFEST,results='{"distribution":[1.1234567890123456789,2],"note":"000002"}',run_at='2026-03-01T09:11:12.123456Z',state='completed'),'co','fy')]
    rows[DASH]=[row('dashboard-template',dict(code='DASH_TEST',label='Modele fictif',revision=2,config=CONFIG),'co')]
    return state


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor']; current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current(); state=add_reporting(copy.deepcopy(raw['state']))
        # Shared dashboards are reviewer-only, including on the pilot API.
        dashboard=state['rows'].pop(DASH)[0]
        e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        raw=current();body={'base_revision':raw['revision'],'changes':[{'form_code':DASH,'record':dashboard,'expected_revision':None}]}
        assert e.patch(url+'/records',headers=H,json=body).status_code==403
        a.patch(url+'/records',headers=H,json=body).raise_for_status()
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);report=p['report']['analysis_history']
        assert report['counts']==dict.fromkeys(ap.REPORTING_SPECS,1),report
        assert not report['excluded'] and not report['kpis_recalculated'] and not report['simulations_executed'] and not report['dashboard_configuration_activated']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report']
        assert e.get(url+'/unified-projection').status_code==403
        cases=[
            (DEF,'source_dependencies','{}','invalid_or_unsupported_value'),
            (DEF,'source_dependencies','[NaN]','invalid_or_unsupported_value'),
            (DEF,'valid_until','2025-12-31','invalid_or_unsupported_value'),
            (DEF,'version_no',0,'invalid_or_unsupported_value'),
            (RESULT,'kpi_definition_id','missing','reference_not_projected'),
            (RESULT,'period_id','missing','reference_not_projected'),
            (RESULT,'scenario_id','missing','reference_not_projected'),
            (RESULT,'value','0.00001','invalid_or_unsupported_value'),
            (RESULT,'value',None,'invalid_or_unsupported_value'),
            (RESULT,'calculation_status','insufficient_data','invalid_or_unsupported_value'),
            (RESULT,'calculated_at','2026-03-01T10:11:12','invalid_or_unsupported_value'),
            (RESULT,'calculated_at','2026-03-01T10:11:12.1234567Z','invalid_or_unsupported_value'),
            (RESULT,'calculated_at','2026-03-01T10:11:12+01:99','invalid_or_unsupported_value'),
            (RESULT,'calculated_at','2026-03-01T10:11:12-00:00','invalid_or_unsupported_value'),
            (RESULT,'calculated_at',None,'invalid_or_unsupported_value'),
            (RESULT,'input_manifest','{"a":1,"a":2}','invalid_or_unsupported_value'),
            (RESULT,'source_document_id','unmapped','document_reference'),
            (SIM,'method','unsupported','invalid_or_unsupported_value'),
            (SIM,'parameters','[]','invalid_or_unsupported_value'),
            (SIM,'iterations',0,'invalid_or_unsupported_value'),
            (SIM,'random_seed',9007199254740993,'invalid_or_unsupported_value'),
            (SIM,'random_seed','9223372036854775808','invalid_or_unsupported_value'),
            (SIM,'results','{"a":Infinity}','invalid_or_unsupported_value'),
            (SIM,'run_at','2026-03-01T09:11:12','invalid_or_unsupported_value'),
            (DASH,'config','{"metrics":[],"custom":[]}','invalid_or_unsupported_value'),
            (DASH,'code','BAD','invalid_or_unsupported_value'),
            (DASH,'created_by','unmapped','user_reference'),
        ]
        for form,field,value,reason in cases:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][field]=value
            rep=u.prepare(bad,wid,rev)['report']['analysis_history']
            assert rep['excluded'].get(form+'.'+reason)==1,(form,field,rep)
            assert form not in rep['counts']
        bad=copy.deepcopy(s);bad['rows'][DEF][0]['values'].update(valid_from='2027-01-01',valid_until='2027-12-31')
        assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(RESULT+'.invalid_or_unsupported_value')==1
        for form in ap.REPORTING_SPECS:
            bad=copy.deepcopy(s);bad['rows'][form][0]['company']='other'
            assert u.prepare(bad,wid,rev)['report']['analysis_history']['excluded'].get(form+'.scope')==1
        for form in (DEF,DASH):
            bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][form][0]);dup['id']='duplicate-'+form;bad['rows'][form].append(dup)
            try:u.prepare(bad,wid,rev);raise AssertionError('Duplicate target key accepted')
            except ValueError as exc:assert 'identite cible ambigue' in str(exc)
        unknown=copy.deepcopy(s);unknown['rows'][RESULT][0]['values'].update(calculation_status='insufficient_data',value=None)
        unknown['rows'][SIM][0]['values'].update(random_seed=None,run_at=None,results=None,state='queued')
        missing={r['table']:r['values'] for r in u.prepare(unknown,wid,rev)['analysis_history']['rows']}
        assert missing[RESULT]['value'] is None and missing[SIM]['run_at'] is None and missing[SIM]['results'] is None
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][t]==1 for t in ap.REPORTING_SPECS)
                assert ip.equal_json(conn.execute(text('SELECT input_manifest FROM reporting.kpi_result')).scalar_one(),MANIFEST)
                assert conn.execute(text('SELECT calculated_at FROM reporting.kpi_result')).scalar_one()=='2026-03-01T09:11:12.123456+00:00'
                assert Decimal(conn.execute(text('SELECT value FROM reporting.kpi_result')).scalar_one())==Decimal('-1234.1234')
                assert conn.execute(text('SELECT random_seed FROM planning.simulation_run')).scalar_one()==-9007199254740993
                assert ip.equal_json(conn.execute(text('SELECT config FROM reporting.dashboard_template')).scalar_one(),CONFIG)
                for sql in ("UPDATE reporting.kpi_definition SET source_dependencies='[]'", "UPDATE reporting.kpi_result SET kpi_definition_id=999", "UPDATE reporting.kpi_result SET input_manifest='{}'", "UPDATE reporting.kpi_result SET calculated_at='2026-03-01T09:11:12.123457+00:00'", "UPDATE reporting.kpi_result SET validation_status='approved'", "UPDATE planning.simulation_run SET random_seed=0", "UPDATE planning.simulation_run SET results='{}'", "UPDATE reporting.dashboard_template SET config='{}'", "UPDATE reporting.dashboard_template SET created_by=999", "INSERT INTO reporting.dashboard_template(id,company_id) VALUES(999,1)"):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                print('PASS RC22 reporting readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==s and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS 4 reporting forms; 33 invalid/ambiguous source cases, 10 target alterations; no recalculation or official posting')

if __name__=='__main__':main()
