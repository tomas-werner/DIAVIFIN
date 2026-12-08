"""Synthetic API recipe for the RC22 generic saved-record grid."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c, grid_query as g
from backend.server import app
from tests.test_records import row

H = {'X-DIAVIFIN-Request': 'workspace'}
BASE = '/api/collab'
PW = 'Synthetic-grid-1!'


def main():
    with tempfile.TemporaryDirectory() as td:
        os.environ['DIAVIFIN_DATABASE_URL'] = 'sqlite:///' + str(Path(td) / 'grid.sqlite3')
        admin, viewer, other = [c.create_account('grid-' + n, 'Synthetic ' + n, PW, n == 'admin') for n in ('admin', 'viewer', 'other')]
        def login(n):
            t = TestClient(app)
            t.post(BASE + '/login', headers=H, json={'login': 'grid-' + n, 'password': PW}).raise_for_status()
            return t
        a, v, o = [login(n) for n in ('admin', 'viewer', 'other')]
        wid = a.post(BASE + '/admin/workspaces', headers=H, json={'label': 'Synthetic grid'}).json()['id']
        adm = BASE + '/admin/workspaces/' + wid
        url = BASE + '/workspaces/' + wid
        a.put(adm + '/members', headers=H, json={'user_id': viewer, 'role': 'viewer'}).raise_for_status()
        state = c.empty_state()
        state['rows'] = {
            'core.company': [row('co', {'code': 'SYN', 'legal_name': 'Synthetic'})],
            'core.fiscal_year': [row('fy', {'label': '2026', 'start_date': '2026-01-01', 'end_date': '2026-12-31'}, 'co')],
            'core.project': [row('p1', {'code':'P1','name':'Étude alpha','budget':'9007199254740992.0001','start_date':'2026-01-01'}, 'co'),
                             row('p2', {'code':'P2','name':'Etude beta','budget':'9007199254740992.0002','start_date':'2026-02-01'}, 'co'),
                             row('p3', {'code':'P3','name':'Autre','budget':'0','start_date':'2026-03-01'}, 'co'),
                             row('p4', {'code':'P4','name':'Autre'}, 'co'),
                             row('p5', {'code':'P5','name':'Etude delta','budget':'9007199254740992.0002'}, 'co')],
            'core.establishment': [row('s1', {'code':'E1','name':'A','active':False}, 'co'), row('s2', {'code':'E2','name':'B','active':True}, 'co')],
        }
        a.put(url, headers=H, json={'revision':0,'state':state}).raise_for_status()
        before=a.get(url).json()
        def query(t=v, expect=200, headers=H, **params):
            r=t.post(url+'/records/query',headers=headers,json=params)
            assert r.status_code==expect,(r.status_code,r.text,expect)
            return r.json()
        def ids(**kw):
            return [x['record']['id'] for x in query(**kw)['records']]
        assert query(form_code='core.project',limit=2)['total']==5
        assert ids(form_code='core.project',field='name',operator='contains',value='ETUDE')==['p1','p2','p5']
        q=query(form_code='core.project',field='budget',operator='gt',value='9007199254740992,0001',sort_field='budget',descending=True,details=True,limit=1)
        assert q['total']==2 and q['records'][0]['record']['id']=='p2' and q['records'][0]['exact_values']['budget']=='9007199254740992.0002'
        assert ids(form_code='core.project',field='budget',operator='gt',value='9007199254740992.0001',sort_field='budget',descending=True,offset=1,limit=1,expected_workspace_revision=q['workspace_revision'])==['p5']
        assert ids(form_code='core.project',sort_field='budget',descending=True)==['p2','p5','p1','p3','p4']
        assert ids(form_code='core.project',field='budget',operator='empty')==['p4']
        assert ids(form_code='core.project',field='budget',operator='eq',value='0')==['p3']
        assert ids(form_code='core.project',field='start_date',operator='gte',value='2026-02-01')==['p2','p3']
        assert ids(form_code='core.establishment',field='active',operator='eq',value='false')==['s1']
        assert ids(form_code='core.project',field='budget',operator='ne',value='0')==['p1','p2','p5']
        # Existing GET stays compatible; query is read-only and leaves source unchanged.
        assert a.get(url+'/records',params={'form_code':'core.project','limit':1}).json()['total']==5
        assert a.get(url).json()==before
        for bad in [dict(field='name',operator='contains',value='x'),dict(form_code='core.project',field='unknown',operator='eq',value='x'),dict(form_code='core.project',field='budget',operator='contains',value='1'),dict(form_code='core.project',field='budget',operator='eq',value='NaN'),dict(form_code='core.project',field='start_date',operator='eq',value='2026-02-30'),dict(form_code='core.project',field='budget',operator='empty',value='0'),dict(form_code='core.project',sort_field='unknown'),dict(form_code='core.project',descending=True),dict(form_code='core.project',field='budget',operator='eq',value='1 OR 1=1'),dict(form_code='core.project',limit=201)]:
            query(expect=422,**bad)
        original_cap=g.MAX_CANDIDATES
        try:
            g.MAX_CANDIDATES=2
            query(expect=413,form_code='core.project',field='budget',operator='eq',value='0')
        finally:g.MAX_CANDIDATES=original_cap
        query(t=o,expect=404,form_code='core.project')
        query(headers={},expect=403,form_code='core.project')
        query(expect=409,form_code='core.project',expected_workspace_revision=0)
        # Access revocation must apply before any returned fields or counts.
        a.put(adm+'/members/'+viewer+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.project':['name']},'approved_only':False}).raise_for_status()
        query(expect=403,form_code='core.project',field='name',operator='contains',value='Etude')
        assert a.get(url).json()==before
        # Filter semantics distinguish malformed legacy values from missing values.
        assert g.matches('broken','amount','not_empty',None)
        assert not g.matches('broken','amount','ne',g.typed('amount','1',query=True))
        print('PASS grid API: exact decimal comparison, text accents, zero/null, dates, booleans, stable sort/page, schema rejection, read policy, stale revision, unchanged source')
        c._engine.dispose();c._engine=None

if __name__=='__main__':
    main()
