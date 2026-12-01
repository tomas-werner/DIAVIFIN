"""Source-driven permanent asset cards, documentary movements and journal proposals."""
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from backend import collaboration as c, asset_register as ar
from backend.asset_import import ASSET_HEADER, MOVEMENT_HEADER
from backend.import_center import verify_receipts
from backend.restore_copy import restore_copy
from tests.test_asset_register_rc273 import setup_assets, H

ASSETS = ';'.join(ASSET_HEADER) + '\nNEW-001;Machine de test;Materiel;2355;F1;2026-01-03;2026-01-15;1300;100;12;linear_monthly;0;0\nNEW-002;Actif historique;Materiel;2355;;2025-01-01;2025-01-05;1000;0;24;linear_monthly;500;0\n'
MOVEMENTS = ';'.join(MOVEMENT_HEADER) + '\nNEW-002;2026-02-10;disposal;500;450;Piece cession fictive\n'

def main():
    with tempfile.TemporaryDirectory() as td:
        db, ids, cl, wid, url, adm, ac, journals = setup_assets(td)
        a, e, v, o = (cl[k] for k in ('admin', 'editor', 'viewer', 'outside'))
        base = url + '/import-center'
        def state(): return e.get(url).json()
        def body(kind, csv):
            x = dict(revision=state()['revision'], kind=kind, year_id='fy', source_reference='Source fictive ' + kind, csv_text=csv)
            if kind == 'asset_movements': x['period_id'] = 'period'
            return x
        def post(action, data, status=200, client=e):
            r = client.post(base + '/' + action, headers=H, json=data)
            assert r.status_code == status, (r.status_code, r.text[:1000])
            return r.json()
        def commit(data):
            p = post('preview', data)
            return post('commit', dict(data, preview_sha256=p['preview_sha256'], confirm_source=True))
        b = body('assets', ASSETS)
        post('preview', b, 403, v); post('preview', b, 404, o)
        for wrong in [ASSETS.replace('1300;100','1300.001;100'), ASSETS.replace('1300;100','100;1300'),
                      ASSETS.replace(';2355;F1',';2311;F1'), ASSETS.replace(';2355;F1',';2355;C1'),
                      ASSETS.replace('2026-01-15','2025-01-15'), ASSETS.replace('2026-01-15','2027-01-15'),
                      ASSETS.replace(';12;linear_monthly',';601;linear_monthly'), ASSETS.replace('NEW-002','new-001')]:
            r=e.post(base+'/preview',headers=H,json=dict(b,csv_text=wrong));assert r.status_code in (409,422),r.text
        p = post('preview', b); assert p['counts']['create'] == 2
        post('commit', dict(b, preview_sha256='0'*64, confirm_source=True), 409)
        assert commit(b)['created'] == {ar.ASSET:2}
        post('preview', body('assets', ASSETS), 409)
        post('preview', body('assets', ASSETS.replace('Machine de test','Machine modifiee')),409)
        curr = state(); new = {r['values']['asset_code']:r for r in curr['state']['rows'][ar.ASSET] if r['values']['asset_code'].startswith('NEW-')}
        assert new['NEW-001']['year'] == '' and new['NEW-001']['values']['supplier_id'] == 'supplier'
        assert all(r['status']=='draft' for r in new.values())
        post('preview',body('asset_movements',MOVEMENTS),422)
        for client, status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            curr=state();changes=[]
            for r in curr['state']['rows'][ar.ASSET]:
                if r['id'] in {x['id'] for x in new.values()}:
                    r['status']=status;changes.append(dict(form_code=ar.ASSET,record=r,expected_revision=curr['row_revisions'][r['id']]))
            client.patch(url+'/records',headers=H,json=dict(base_revision=curr['revision'],changes=changes)).raise_for_status()
        items={r['code']:r for r in e.get(url+'/asset-register').json()['assets']}
        assert items['NEW-001']['proposal_eligible'] and not items['NEW-002']['proposal_eligible']
        aid=new['NEW-001']['id'];schedule=e.get(url+'/asset-register/'+aid+'/schedule').json()['schedule']
        assert len(schedule)==12 and schedule[-1]['theoretical_nbv']=='100.0000'
        assert sum(Decimal(r['amount']) for r in schedule)==Decimal('1200')
        m=body('asset_movements',MOVEMENTS)
        for wrong in (MOVEMENTS.replace('NEW-002','INEXISTANT'), MOVEMENTS.replace('2026-02-10','2027-02-10'),MOVEMENTS.replace(';450;',';;'),MOVEMENTS.replace(';disposal;',';addition;')):
            response=e.post(base+'/preview',headers=H,json=dict(m,csv_text=wrong));assert response.status_code in (409,422),response.text
        assert commit(m)['created']=={ar.MOVEMENT:1}
        post('preview',body('asset_movements',MOVEMENTS.replace('Piece cession fictive','Autre libelle')),409)
        curr=state();mov=next(r for r in curr['state']['rows'][ar.MOVEMENT] if r['values']['asset_id']==new['NEW-002']['id']);assert mov['status']=='draft' and mov['year']=='fy'
        assert mov['values']['sale_proceeds']=='450.0000' and mov['values']['period_id']=='period'
        assert len(verify_receipts(c.record_map(curr['state'])))==2
        assert not any(r.get(ar.MARK) for r in curr['state']['rows'].get('accounting.journal_entry',[]))
        with c.engine().connect() as conn:
            indexed={r[0] for r in conn.execute(select(c.record_index.c.record_id).where(c.record_index.c.workspace_id==wid))}
            assert {aid,new['NEW-002']['id'],mov['id']}<=indexed
        req=dict(revision=curr['revision'],asset_id=aid,month='2026-01',year_id='fy',period_id='period',journal_id=journals['OD'],expense_account_id=ac['6193'],accumulated_account_id=ac['28355'],entry_number='DOT-NEW-01',piece_reference='SOURCE-FICTIVE',convention_reference='Convention de test documentee',confirm_full_month=True,confirm_no_duplicate=True,confirm_previous_months=True)
        p=e.post(url+'/asset-register/preview',headers=H,json=req);p.raise_for_status();p=p.json();assert p['proof']['amount']=='100.0000'
        q=e.post(url+'/asset-register/proposals',headers=H,json=dict(req,preview_sha256=p['proof']['sha256']));q.raise_for_status();assert q.json()['status']=='draft' and not q.json()['official_posting']
        assert restore_copy(db,Path(td)/'restored.sqlite3')['status']=='verified_isolated_candidate'
        c._engine.dispose();c._engine=None
    print('PASS V4 RC5: two asset cards, one disposal movement, permanent/year grain, exact schedule, balanced depreciation draft, SQL index, receipt, rights and restoration.')

if __name__=='__main__': main()
