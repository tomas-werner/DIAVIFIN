"""End-to-end synthetic group budget: authorized two-company monthly grain."""
import copy
import io
import json
import os
import sys
import tempfile
import zipfile
from decimal import Decimal as D
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from backend import collaboration as c
from backend.server import app
from tests.test_records import H,row

BASE='/api/collab/group-budget'


def run_restart_recipe(engine,payload=None):
    """Run the full application in a new interpreter, on the same test DB."""
    import subprocess
    # Do not let a real project .env, Cloudinary configuration or runtime DSN
    # leak into the child. Only the already-guarded synthetic target is passed.
    env={k:v for k,v in os.environ.items()
         if not k.startswith('DIAVIFIN_') and k not in ('DATABASE_URL','CLOUDINARY_URL')}
    env.update(DIAVIFIN_RECIPE_NO_DOTENV='1',DIAVIFIN_SYNTHETIC_PILOT='1',
               DIAVIFIN_GROUP_BUDGET_REOPEN_RECIPE='1',
               DIAVIFIN_CLOUD_MIRROR='0',
               DIAVIFIN_DB_MODE=engine.dialect.name,
               DIAVIFIN_DATABASE_URL=engine.url.render_as_string(hide_password=False))
    if engine.dialect.name=='postgresql':
        env['DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST']='1'
    if payload is None:
        for mode,ok in [('--check',False),('--add-history',True),('--check',True),('--add-history',False)]:
            proc=subprocess.run([sys.executable,'-m','backend.group_budget_recipe',mode],
                text=True,capture_output=True,timeout=120,cwd=str(Path(__file__).resolve().parents[1]),env=env)
            assert (proc.returncode==0)==ok,(mode,proc.returncode,proc.stderr[:160])
            if ok:
                proof=json.loads(proc.stdout)
                assert proof['tables_verified']==20 and proof['group_budget_versions_verified']==0
                assert not proof['production_authorized'] and not proof['operational_activation']
            else:
                assert not proc.stdout and 'Recette locale refusée' in proc.stderr
        return
    subprocess.run([sys.executable,'-m','tests.test_group_budget_v5','--candidate-reopen-child'],
                   input=json.dumps(payload),text=True,check=True,timeout=120,
                   cwd=str(Path(__file__).resolve().parents[1]),env=env)


def restart_recipe_child():
    """One-shot test entry point, not a network server or production launcher."""
    from backend import group_budget_recipe as recipe, group_budget_schema as gs
    for override in [{'DIAVIFIN_SYNTHETIC_PILOT':'0'},{'DIAVIFIN_RECIPE_NO_DOTENV':'0'},
                     {'DIAVIFIN_CLOUD_MIRROR':'1'},{'DATABASE_URL':'unexpected'},
                     {'DIAVIFIN_DB_MODE':'auto'},{'DIAVIFIN_DEPLOYMENT_MODE':'tls-pilot'}]:
        try:recipe.target({**os.environ,**override})
        except ValueError:pass
        else:raise AssertionError('Unsafe recipe accepted')
    payload=json.load(sys.stdin)
    history_path=BASE+'/intercompany/history'
    def history_mounted():
        return any(getattr(r,'path',None)==history_path for r in app.routes)
    assert c._engine is None and not history_mounted()
    with recipe.connection_pool() as engine:
        # Never publish an engine or mount a route before the complete
        # candidate has been verified, including all independent audit markers.
        if payload['corrupt']:
            try:recipe.open_candidate(engine,serve=True)
            except ValueError:pass
            else:raise AssertionError('Corrupt candidate accepted on restart')
            assert c._engine is None and not history_mounted()
            print('PASS full-server restart rejected before mounting history')
            return
        proof=recipe.open_candidate(engine)
        assert proof==dict(tables_verified=20,group_budget_versions_verified=2,
                           production_authorized=False,operational_activation=False)
        # Bind only within this separate synthetic test interpreter. The normal
        # backend.server and collaboration bootstrap remain unchanged.
        assert c._engine is None and not history_mounted()
        assert recipe.open_candidate(engine,serve=True)==proof
        assert history_mounted() and c._engine is engine
        with TestClient(app) as reader:
            hs=payload['scope']
            assert reader.post(history_path,headers=H,json=hs).status_code==401
            reader.post('/api/collab/login',headers=H,json={
                'login':'gb-viewer','password':'Synthetic-group-budget-1!'}).raise_for_status()
            assert reader.get('/api/collab/me').json()['admin'] is False
            assert reader.post(history_path,json=hs).status_code==403
            history=reader.post(history_path,headers=H,json=hs)
            history.raise_for_status()
            assert history.headers['cache-control']=='no-store'
            assert history.headers['x-content-type-options']=='nosniff'
            value=history.json()
            assert value['head_version']==2 and value['can_save'] is False
            assert value['versions'][0]['receipt_digest']==payload['head_digest']
            loaded=reader.post(BASE+'/intercompany/load',headers=H,json=dict(hs,version_no=1))
            loaded.raise_for_status()
            assert loaded.json()['report']['digest']==payload['first_report_digest']
            compare=reader.post(BASE+'/intercompany/compare',headers=H,
                                json=dict(hs,base_version=1,target_version=2))
            compare.raise_for_status()
            assert compare.json()==payload['comparison']
            assert reader.post(BASE+'/intercompany/save',headers=H,
                               json=payload['save']).status_code==403
            reader.post('/api/collab/logout',headers=H).raise_for_status()
            assert reader.post(history_path,headers=H,json=hs).status_code==401
        assert gs.verify_candidate_engine(engine)==proof
        print('PASS full-server restart: login, history, comparison, write refusal and logout')



def main(postgres=False):
    with tempfile.TemporaryDirectory() as td:
        if postgres:
            from backend.pg_recipe_url import recipe_url
            from backend.group_budget_schema import supported_recipe_version
            from sqlalchemy import create_engine, inspect, text
            if os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':
                raise ValueError('Explicit isolated PostgreSQL recipe required')
            pg=os.environ['DIAVIFIN_TEST_DATABASE_URL']
            u=recipe_url(pg)
            if u.host not in ('127.0.0.1','localhost','::1') or u.database!='diavifin_test_rc301_group_budget_api':
                raise ValueError('Dedicated local group budget API recipe database required')
            probe=create_engine(u,hide_parameters=True)
            try:
                with probe.connect() as conn:
                    name,version,encoding=conn.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding')")).one()
                    if (name!=u.database or not supported_recipe_version(version) or encoding!='UTF8' or inspect(conn).get_table_names(schema='public')):
                        raise ValueError('Fresh PostgreSQL 16 or 18 recipe required')
            finally:probe.dispose()
            os.environ['DIAVIFIN_DATABASE_URL']=pg
        else:
            os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'group-budget.sqlite3')
        pw='Synthetic-group-budget-1!'
        clients={}
        for login in ('admin','viewer','outsider'):
            uid=c.create_account('gb-'+login,login,pw,login=='admin')
            client=TestClient(app)
            client.post('/api/collab/login',headers=H,json={'login':'gb-'+login,'password':pw}).raise_for_status()
            clients[login]=(uid,client)
        a,v,o=[clients[k][1] for k in ('admin','viewer','outsider')]
        sels=[];urls=[]
        for i in (1,2):
            co='co'+str(i);pid='march'+str(i);wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic '+str(i)}).json()['id']
            url='/api/collab/workspaces/'+wid;urls.append(url)
            a.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':clients['viewer'][0],'role':'viewer'}).raise_for_status()
            state=c.empty_state()
            def rr(rid,values):return row(rid,values,co,'fy')
            def line(rid,sid,kind,account,amount):
                return rr(rid,dict(scenario_id=sid,period_id=pid,account_id=account,plan_type=kind,amount=amount,currency_code='MAD',fx_rate_to_base='1'))
            state['rows']={
                'core.company':[row(co,dict(code='S'+str(i),legal_name='Synthetic '+str(i),currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
                'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),co)],
                'core.period':[rr(pid,dict(fiscal_year_id='fy',label='March',period_type='month',start_date='2026-03-01',end_date='2026-03-31'))],
                'accounting.account':[row('expense',dict(code='6111000000',name='Expense',account_class='6',nature='expense',active=True),co),
                    row('sales',dict(code='7111000000',name='Sales',account_class='7',nature='income',active=True),co)],
                'planning.scenario':[rr('budget',dict(code='B',label='Budget',scenario_type='base',revision=1,start_date='2026-03-01',end_date='2026-03-31')),
                    rr('forecast',dict(code='F',label='Forecast',scenario_type='base',revision=1,start_date='2026-03-01',end_date='2026-03-31'))],
                'planning.budget_line':[line('b1','budget','budget','expense',str(100*i)),
                    line('f1','forecast','forecast','expense',str(110*i)),
                    line('b2','budget','budget','sales',str(-1000*i))]}
            if i==1:state['rows']['planning.budget_line'].append(line('f2','forecast','forecast','sales','-1200'))
            a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
            sels.append(dict(workspace_id=wid,entity_key=co,revision=a.get(url).json()['revision'],
                budget_scenario_id='budget',forecast_scenario_id='forecast',actual_through_period_id=pid,budget_scope='working'))
        q=dict(group_label='Synthetic group',scope_reference='Synthetic only',confirm_scope=True,confirm_policies=True,members=sels)
        def post(body=q,who=v,status=200,path='/report'):
            r=who.post(BASE+path,headers=H,json=body)
            assert r.status_code==status,(r.status_code,r.text[:1000])
            return r
        before=[a.get(u).json()['revision'] for u in urls]
        data=post().json();tables=data['tables']
        assert len(tables['Members'])==2 and len(tables['Periods'])==1
        assert {r['source_period_id'] for r in tables['BudgetDetail']}=={'march1','march2'}
        totals={r['category']:r for r in tables['GroupTotals'] if r['horizon']=='full_horizon'}
        charges=totals['charges'];products=totals['products']
        assert D(charges['budget_entered'])==D(300) and D(charges['forecast_delta'])==D(30)
        assert D(charges['forecast_delta_pct'])==D(10)
        assert charges['actual_entered'] is None and charges['rolling_forecast_entered'] is None
        assert D(products['budget_entered'])==D(3000) and D(products['forecast_entered'])==D(1200)
        assert products['forecast_members']==1 and products['member_count']==2
        assert D(products['forecast_delta'])==D(-200) and D(products['forecast_delta_pct'])==D(-20)
        assert data['production_authorized'] is False
        assert post(dict(q,members=sels[::-1])).json()['digest']==data['digest']
        assert [a.get(u).json()['revision'] for u in urls]==before
        x=dict(q,expected_digest=data['digest'],format='xlsx')
        w=load_workbook(io.BytesIO(post(x,path='/export').content),data_only=True)
        assert 'GroupTotals' in w.sheetnames and 'BudgetDetail' in w.sheetnames
        with zipfile.ZipFile(io.BytesIO(post(dict(x,format='csv'),path='/export').content)) as zz:
            assert json.loads(zz.read('manifest.json'))['kind']=='group_budget'
        post(dict(x,expected_digest='0'*64),status=409,path='/export')
        post(q,who=o,status=404)
        post(dict(q,members=[sels[0],sels[0]]),status=422)
        post(dict(q,confirm_scope=False),status=422)
        bad=copy.deepcopy(q);bad['members'][1]['revision']-=1;post(bad,status=409)
        bad=copy.deepcopy(q);bad['members'][1]['budget_scope']='approved';post(bad,status=422)
        req=dict(portfolio=q,gross_digest=data['digest'],matches=[],confirm_reciprocity=False)
        blank=post(req,path='/intercompany/report').json()
        lines=blank['tables']['AdjustedDetail']
        sale=next(r for r in lines if r['workspace_id']==sels[0]['workspace_id'] and r['account_id']=='sales')
        expense=next(r for r in lines if r['workspace_id']==sels[1]['workspace_id'] and r['account_id']=='expense')
        pair=dict(reference='Internal synthetic 1',kind='operating',basis='budget',
            revenue_line_key=sale['line_key'],expense_line_key=expense['line_key'],
            revenue_amount='75',expense_amount='75',revenue_evidence='sale-1',expense_evidence='purchase-1')
        matched=dict(req,matches=[pair],confirm_reciprocity=True)
        adj=post(matched,path='/intercompany/report').json()
        net={r['category']:r for r in adj['tables']['NetGroupTotals'] if r['horizon']=='full_horizon'}
        assert D(net['charges']['budget_entered'])==D(225)
        assert D(net['products']['budget_entered'])==D(2925)
        assert D(net['charges']['forecast_entered'])==D(330)
        assert net['charges']['actual_entered'] is None
        assert D(net['products']['budget_entered'])-D(net['charges']['budget_entered'])==D(2700)
        mismatch=post(dict(matched,matches=[dict(pair,expense_amount='74')]),path='/intercompany/report').json()
        assert mismatch['tables']['Matches'][0]['status']=='difference_not_eliminated'
        assert D(mismatch['tables']['Matches'][0]['eliminated'])==D(0)
        for bad in (dict(matched,confirm_reciprocity=False),dict(matched,matches=[dict(pair,revenue_amount='201',expense_amount='201')]),
                    dict(matched,matches=[dict(pair,basis='actual')]),dict(matched,matches=[pair,dict(pair,reference='Duplicate proof')])):
            post(bad,status=422,path='/intercompany/report')
        post(dict(matched,gross_digest='0'*64),status=409,path='/intercompany/report')
        post(matched,who=o,status=404,path='/intercompany/report')
        exported=dict(matched,expected_digest=adj['digest'],format='xlsx')
        w=load_workbook(io.BytesIO(post(exported,path='/intercompany/export').content),data_only=True)
        assert 'Matches' in w.sheetnames and 'NetGroupTotals' in w.sheetnames
        post(dict(exported,expected_digest='0'*64),status=409,path='/intercompany/export')
        assert [a.get(u).json()['revision'] for u in urls]==before
        # Mount the staged routes only in this isolated test, after a real
        # additive migration. The operational application does not mount them.
        from backend import group_budget_schema as gs, group_budget_history as gh
        from backend.group_budget_history_api import make_router
        from sqlalchemy import delete, insert, select
        scope=sorted([dict(workspace_id=s['workspace_id'],company_id=next(x['company_id'] for x in data['tables']['Members'] if x['workspace_id']==s['workspace_id']),
            budget_scenario_id=s['budget_scenario_id'],forecast_scenario_id=s['forecast_scenario_id'],
            actual_through_period_id=s['actual_through_period_id'],budget_scope=s['budget_scope']) for s in sels],key=lambda x:x['workspace_id'])
        post(dict(members=scope),status=404,path='/intercompany/history')
        c.engine().dispose()
        run_restart_recipe(c.engine())
        table=gs.candidate_metadata().tables[gh.TABLE]
        app.include_router(make_router(table))
        hs=dict(members=scope)
        empty=post(hs,path='/intercompany/history').json()
        assert empty['head_version']==0 and empty['can_save'] is False
        assert post(hs,who=a,path='/intercompany/history').json()['can_save'] is True
        sv=dict(adjustment=matched,reference='Synthetic group V1',expected_version=0,preview_digest=adj['digest'])
        post(sv,status=403,path='/intercompany/save')
        post(sv,who=o,status=404,path='/intercompany/save')
        post(dict(sv,preview_digest='0'*64),who=a,status=409,path='/intercompany/save')
        # A family policy on just one member must prevent the whole save.
        policy='/api/collab/admin/workspaces/'+sels[1]['workspace_id']+'/members/'+clients['admin'][0]+'/write-policy'
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        post(sv,who=a,status=403,path='/intercompany/save')
        assert post(hs,who=a,path='/intercompany/history').json()['can_save'] is False
        a.put(policy,headers=H,json=dict(restricted=False,families={},special=[])).raise_for_status()
        first=post(sv,who=a,path='/intercompany/save').json()
        assert first['receipt']['version_no']==1 and first['scope']==scope
        post(sv,who=a,status=409,path='/intercompany/save')
        loaded=post(dict(hs,version_no=1),path='/intercompany/load').json()
        assert loaded['report']==adj and loaded['assumptions']==matched
        assert loaded['source_freshness_verified'] is False
        changed=dict(matched,matches=[dict(pair,revenue_amount='50',expense_amount='50')])
        report2=post(changed,path='/intercompany/report').json()
        second=post(dict(sv,adjustment=changed,reference='Synthetic group V2',expected_version=1,preview_digest=report2['digest']),who=a,path='/intercompany/save').json()
        assert second['receipt']['previous_digest']==first['receipt']['receipt_digest']
        hist=post(hs,path='/intercompany/history')
        assert hist.headers['cache-control']=='no-store' and hist.json()['head_version']==2
        comp=post(dict(hs,base_version=1,target_version=2),path='/intercompany/compare').json()
        net=next(x for x in comp['rows'] if x['table']=='NetGroupTotals' and x['category']=='charges' and x['horizon']=='full_horizon' and x['metric']=='budget_entered')
        assert D(net['delta'])==D(25)
        exp='/intercompany/compare-export'
        compare_query=dict(hs,base_version=1,target_version=2,format='xlsx',
            base_digest=comp['base']['receipt_digest'],target_digest=comp['target']['receipt_digest'])
        file=post(compare_query,path=exp)
        assert file.headers['cache-control']=='no-store'
        wb=load_workbook(io.BytesIO(file.content),read_only=True,data_only=True)
        assert wb['Differences'].max_row==len(comp['rows'])+1
        assert list(wb['Versions'].values)[1][3]==compare_query['base_digest']
        wb.close()
        with zipfile.ZipFile(io.BytesIO(post(dict(compare_query,format='csv'),path=exp).content)) as z:
            assert 'Differences.csv' in z.namelist()
        post(dict(compare_query,target_digest='0'*64),status=409,path=exp)
        post(dict(compare_query,target_version=3),status=404,path=exp)
        post(dict(hs,base_version=1,target_version=1),status=422,path='/intercompany/compare')
        # Open the already-migrated fixture through a new engine and a fresh,
        # isolated API instance. No automatic migration or operational route
        # activation. The production FastAPI application is not restarted.
        from fastapi import FastAPI
        from sqlalchemy import create_engine, event
        from unittest.mock import patch
        prior=c.engine()
        prior.dispose()
        reopened=create_engine(prior.url,hide_parameters=True)
        if not postgres:
            @event.listens_for(reopened,'connect')
            def candidate_sqlite(dbapi_connection,_):
                cursor=dbapi_connection.cursor()
                try:cursor.execute('PRAGMA foreign_keys=ON')
                finally:cursor.close()
        try:
            proof=gs.verify_candidate_engine(reopened)
            assert proof==dict(tables_verified=20,group_budget_versions_verified=2,
                              production_authorized=False,operational_activation=False)
            fresh_app=FastAPI()
            fresh_app.include_router(make_router(gs.candidate_metadata().tables[gh.TABLE]))
            with patch.object(c,'_engine',reopened):
                with TestClient(fresh_app,base_url=str(v.base_url),cookies=dict(v.cookies)) as reader:
                    history=post(hs,who=reader,path='/intercompany/history').json()
                    assert history['head_version']==2 and history['can_save'] is False
                    assert history['versions'][0]['receipt_digest']==second['receipt']['receipt_digest']
                    assert post(dict(hs,version_no=1),who=reader,path='/intercompany/load').json()['report']==adj
                    assert post(dict(hs,base_version=1,target_version=2),who=reader,path='/intercompany/compare').json()==comp
                    post(sv,who=reader,status=403,path='/intercompany/save')
                with TestClient(fresh_app,base_url=str(v.base_url)) as anonymous:
                    post(hs,who=anonymous,status=401,path='/intercompany/history')
        finally:reopened.dispose()
        # Rehearse a real Python process restart, with the full application
        # lifespan and middleware, a new engine and a fresh authenticated session.
        run_restart_recipe(c.engine(),dict(corrupt=False,scope=hs,
            head_digest=second['receipt']['receipt_digest'],first_report_digest=adj['digest'],
            comparison=comp,save=sv))
        # One-company access is insufficient, including when a version is known.
        a.put('/api/collab/admin/workspaces/'+sels[0]['workspace_id']+'/members',headers=H,json={'user_id':clients['outsider'][0],'role':'viewer'}).raise_for_status()
        post(hs,who=o,status=404,path='/intercompany/history')
        post(compare_query,who=o,status=404,path=exp)
        post(dict(hs,version_no=1),who=o,status=404,path='/intercompany/load')
        # A missing head is detected by the independent audit journal. Save
        # the synthetic receipt so physical readback can verify the repaired fixture.
        with c.engine().begin() as conn:
            removed=dict(conn.execute(select(table).where(table.c.version_no==2)).mappings().one())
            conn.execute(delete(table).where(table.c.version_no==2))
        post(hs,status=503,path='/intercompany/history')
        post(compare_query,status=503,path=exp)
        post(dict(hs,version_no=1),status=503,path='/intercompany/load')
        # A fresh process must also reject the corrupted candidate before any
        # engine is made available or history routes are installed.
        run_restart_recipe(c.engine(),dict(corrupt=True))
        with c.engine().begin() as conn:
            conn.execute(insert(table).values(**removed))
            assert gh.verify_audit(conn,table,scope)==2
        assert post(hs,path='/intercompany/history').json()['head_version']==2
        assert [a.get(u).json()['revision'] for u in urls]==before
        a.put('/api/collab/admin/workspaces/'+sels[1]['workspace_id']+'/members/'+clients['viewer'][0]+'/read-policy',
            headers=H,json={'mode':'filtered','approved_only':True,'forms':{'planning.budget_line':['amount']}}).raise_for_status()
        post(q,status=403)
        post(hs,status=403,path='/intercompany/history')
        post(compare_query,status=403,path=exp)
        print('PASS group budget: aligned dates, partial coverage, exact exports, history access and revision gates; dialect='+c.engine().dialect.name)


if __name__=='__main__':
    if sys.argv[1:]==['--candidate-reopen-child']:restart_recipe_child()
    else:main('--postgres' in sys.argv)
