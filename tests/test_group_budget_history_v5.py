"""Isolated table/ACL contract; does not change the live 19-table schema."""
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from sqlalchemy import MetaData, Table, Column, String, create_engine, insert, update
from backend import group_budget_history as h, statement_builder as sb


class GroupHistoryTest(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://')
        m=MetaData()
        users=Table('pilot_users',m,Column('id',String(36),primary_key=True))
        self.table=h.register(m);m.create_all(self.engine)
        with self.engine.begin() as conn:conn.execute(insert(users).values(id='actor'))
        self.scope=[dict(workspace_id=w,company_id='company-'+w,budget_scenario_id='b',
            forecast_scenario_id='f',actual_through_period_id='p',budget_scope='working') for w in ('a','b')]
        self.assumptions=dict(portfolio=dict(members=[dict({k:v for k,v in x.items() if k!='company_id'},revision=1) for x in self.scope]),
            gross_digest='a'*64,confirm_reciprocity=True,matches=[{'reference':'synthetic'}])
        self.user={'id':'actor'}

    def tearDown(self):
        self.engine.dispose()

    def report(self,amount):
        row=dict(horizon='full_horizon',category='charges',budget_entered=amount,
            actual_entered=None,forecast_entered='110',rolling_forecast_entered=None,
            actual_delta=None,forecast_delta='10',rolling_delta=None)
        r=dict(kind='group_budget_adjusted',production_authorized=False,tables=dict(
            Source=[dict(gross_digest='a'*64,reciprocity_declared=True)],
            Members=[dict(x,revision=1) for x in self.scope],Matches=[{'reference':'synthetic'}],
            GrossGroupTotals=[dict(row,budget_entered='100')],NetGroupTotals=[row]))
        r['digest']=sb.digest(r);return r

    def append(self,conn,n,amount):
        report=self.report(amount)
        return h.append_locked(conn,self.table,self.assumptions,report,'Synthetic',n,report['digest'],'actor')

    def test_chain_and_comparison(self):
        with self.engine.begin() as conn:
            first=self.append(conn,0,'90')
            second=self.append(conn,1,'80')
            self.assertEqual(second['previous_digest'],first['receipt_digest'])
            with self.assertRaises(HTTPException) as exc:self.append(conn,0,'70')
            self.assertEqual(exc.exception.status_code,409)
            with patch.object(h,'authorize') as guard:
                history=h.history(conn,self.table,self.scope,self.user,None)
                self.assertEqual(history['head_version'],2)
                self.assertEqual(h.load(conn,self.table,self.scope,1,self.user,None)['report'],self.report('90'))
                comp=h.compare(conn,self.table,self.scope,1,2,self.user,None)
                self.assertEqual(guard.call_count,3)
                net={x['metric']:x for x in comp['rows'] if x['table']=='NetGroupTotals'}
                self.assertEqual(net['budget_entered']['delta'],'-10')
                self.assertIsNone(net['actual_entered']['delta'])
            conn.execute(update(self.table).where(self.table.c.version_no==1).values(payload='{}'))
            with self.assertRaises(HTTPException) as exc:h.chain(conn,self.table,self.scope)
            self.assertEqual(exc.exception.status_code,503)

    def test_all_members_and_write_policy(self):
        with self.engine.begin() as conn:
            def access(_,wid,user):
                return {'company_id':'company-'+wid},'viewer' if wid=='b' else 'editor'
            with patch.object(h.c,'lock_workspace',side_effect=access) as access_mock,patch.object(h.c,'lock_accounts'),patch.object(h.c,'live_session') as session,patch.object(h.wa,'get_policy',return_value={'families':{'17':['create']}}):
                h.authorize(conn,self.scope,self.user,None)
                self.assertEqual([x.args[1] for x in access_mock.call_args_list],['a','b'])
                session.assert_called_once()
                with self.assertRaises(HTTPException) as exc:h.authorize(conn,self.scope,self.user,None,write=True)
                self.assertEqual(exc.exception.status_code,403)
            def denied(_,wid,user):
                if wid=='b':raise HTTPException(404,'Forbidden')
                return {'company_id':'company-a'},'editor'
            with patch.object(h.c,'lock_workspace',side_effect=denied):
                with self.assertRaises(HTTPException) as exc:h.history(conn,self.table,self.scope,self.user,None)
                self.assertEqual(exc.exception.status_code,404)
            with patch.object(h.c,'lock_workspace',side_effect=lambda _,wid,user:({'company_id':'company-'+wid},'editor')),patch.object(h.wa,'get_policy',return_value={'families':{'04':['create']}}):
                with self.assertRaises(HTTPException) as exc:h.authorize(conn,self.scope,self.user,None,write=True)
                self.assertEqual(exc.exception.status_code,403)
