"""RC16 real pilot lifecycle + provenance; no PostgreSQL or official posting claim."""
import json
from pathlib import Path
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select, update, delete
from backend import collaboration as c, import_followup as follow
from backend.import_center import PARTY_HEADER
from tests.test_operational_bi_v4rc8 import populate
from tests.test_sage_distribution_v4 import RAW_SALE, RAW_CENTS, prep_mapping, request, post
from tests.test_sage_intake_rc11 import setup, H
from tools.audit_cloud7 import build_inventory


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=populate(td)
        e,a,v,o=(clients[n] for n in ('editor','admin','viewer','outside'))
        base=url+'/import-center';route=base+'/followup'
        def current():return e.get(url).raise_for_status().json()
        def report(client=v,params=None,status=200):
            r=client.get(route,params=params);assert r.status_code==status,(r.status_code,r.text[:300]);return r.json()
        r=report();rev=current()['revision'];s=r['summary'];assert r['revision']==rev and len(r['forms'])==s['catalog_forms']==115
        assert s['records']==44 and s['populated_forms']==19 and s['distinct_linked_records']==33
        assert s['center_content']=={'unchanged':15} and r['lot_count']==5
        assert s['projection_contracts']=={'conditional_candidate':104,'preserve_only':9,'approved_journal_subset':2}
        sql=build_inventory();assert all(f['sql_target'] in sql.tables for f in r['forms'])
        assert len({f['form'] for f in r['forms']})==115
        assert sum(f['rows'] for f in r['forms'])==s['records']
        assert report(params={'offset':1,'limit':1,'expected_revision':rev})['lots']==r['lots'][1:2]
        report(o,status=404);report(params={'expected_revision':rev-1},status=409)
        assert current()['revision']==rev
        # A new extra, unreferenced party can be modified and archived without
        # changing the immutable receipt. The exact creation event is still proven.
        b=dict(revision=rev,kind='parties',year_id='fy',source_reference='Extra synthetic party',csv_text=';'.join(PARTY_HEADER)+'\nX999;Test libre;1;0;;\n')
        p=e.post(base+'/preview',headers=H,json=b).raise_for_status().json()
        saved=e.post(base+'/commit',headers=H,json={**b,'preview_sha256':p['preview_sha256'],'confirm_source':True}).raise_for_status().json()
        rid=saved['id'];detail=lambda:v.get(base+'/receipts/'+rid).raise_for_status().json()['records'][0]
        x=detail();assert x['creation_event_verified'] and x['content_state']=='unchanged' and x['identical_to_creation']
        key=x['id'];st=current();party=next(z for z in st['state']['rows']['operations.party'] if z['id']==key);party['values']['legal_name']='Test libre modifie'
        e.patch(url+'/records',headers=H,json={'base_revision':st['revision'],'changes':[dict(form_code='operations.party',record=party,expected_revision=st['row_revisions'][key])]}).raise_for_status()
        assert detail()['content_state']=='changed' and not detail()['identical_to_creation']
        st=current();party=next(z for z in st['state']['rows']['operations.party'] if z['id']==key);party['deleted']='2026-03-01T00:00:00Z'
        e.patch(url+'/records',headers=H,json={'base_revision':st['revision'],'changes':[dict(form_code='operations.party',record=party,expected_revision=st['row_revisions'][key])]}).raise_for_status()
        assert detail()['deleted'];report(params={'expected_revision':rev},status=409)
        # Approval of invoices affects status but not original business content.
        for client,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
            st=current();changes=[]
            for form in ('operations.invoice','operations.invoice_line','operations.invoice_due'):
                for rr in st['state']['rows'][form]:
                    rr['status']=status;changes.append(dict(form_code=form,record=rr,expected_revision=st['row_revisions'][rr['id']]))
            client.patch(url+'/records',headers=H,json={'base_revision':st['revision'],'changes':changes}).raise_for_status()
        r=report();invoice=next(x for x in r['lots'] if x['kind']=='invoices');assert invoice['content']=={'unchanged':7} and invoice['lifecycle']=={'approved':7}
        assert r['summary']['center_content']=={'unchanged':15,'changed':1};party=next(f for f in r['forms'] if f['form']=='operations.party');assert party['rows']==3 and party['active']==2 and party['lifecycle']['archived']==1
        # Old event corruption is not a valid creation proof, even if the latest event is intact.
        ev=c.record_events;where=(ev.c.workspace_id==wid)&(ev.c.record_id==key)&(ev.c.action=='create')
        with c.engine().begin() as conn:
            orig=conn.execute(select(ev.c.payload).where(where)).scalar_one();bad=json.loads(orig);bad['values']['legal_name']='ALTERED'
            conn.execute(update(ev).where(where).values(payload=c.dumps(bad)))
        report(status=409)
        with c.engine().begin() as conn:conn.execute(update(ev).where(where).values(payload=orig))
        # Missing original historical event must not be presented as unchanged.
        with c.engine().begin() as conn:conn.execute(delete(ev).where(where))
        assert detail()['content_state']=='history_unavailable' and not detail()['creation_event_verified']
        assert report()['summary']['center_content']['history_unavailable']==1
        a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.journal_line':['debit']}}).raise_for_status()
        report(status=403)
        c._engine.dispose();c._engine=None
        print('PASS RC16: 115 declared forms, 44 pilot records, 33 distinct links, 15 creation events; lifecycle approval versus content change, archive, historical corruption/missing proof, revision and access guards.')
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm=setup(td);e,a=cl['editor'],cl['admin']
        prep_mapping(e,a,url)
        p=request(e,url,raw=RAW_SALE).json();old=post(e,url,RAW_SALE,p,detailed='false')
        p=request(e,url,raw=RAW_SALE).json();new=post(e,url,RAW_SALE,p,auto_statements='true',confirm_preclosing='true')
        assert new['statements']['status']=='created'
        r=e.get(url+'/import-center/followup').raise_for_status().json()
        assert r['summary']['receipt_channels']=={'sage':2,'statement_builder':1}
        forms={x['form']:x for x in r['forms']}
        assert forms['accounting.balance_snapshot']['distinct_linked']==1
        assert forms['accounting.statement_line']['distinct_linked']==43
        assert forms['accounting.journal_line']['distinct_linked']==4
        assert r['summary']['distinct_linked_records']==sum(f['distinct_linked'] for f in forms.values())
        assert old['snapshot_id']==new['snapshot_id']
        c._engine.dispose();c._engine=None
        print('PASS RC16: Sage recovery does not double count balance; 43 sealed analytical rows linked; source freshness remains separate.')

if __name__=='__main__':main()
