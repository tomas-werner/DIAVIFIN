"""Synthetic policy; no claimed sector calibration or production rating."""
import csv,io,sys,tempfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_financial_diagnostic_rc324b import setup
from tests.test_business_integration_rc7 import H,grant
from backend import financial_scoring as fs, financial_analysis as fa, collaboration as c

def policy():
    return {'name':'Recette synthetique','sector':'Fictif','version':'TEST-1','reference':'Convention de test, non validee','criteria':[
        {'code':'MARGE_NETTE','direction':'higher_better','favorable':'70','adverse':'60','weight_pct':'40','justification':'Seuil fictif'},
        {'code':'TN','direction':'higher_better','favorable':'900','adverse':'100','weight_pct':'35','justification':'Seuil fictif'},
        {'code':'DETTE_INVALIDE','direction':'lower_better','favorable':'0','adverse':'1','weight_pct':'25','justification':'Seuil fictif'}]}

def valid_policy():
    p=policy();p['criteria'][2].update(code='ENDETTEMENT',favorable='0',adverse='1');return p

def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,cur,prior,old=setup(td);a,v,e,o=[cl[x] for x in ('admin','viewer','editor','outside')];rev=a.get(url).json()['revision'];q={'revision':rev,'receipt_id':cur,'policy':valid_policy()};base=url+'/financial-scoring'
        def post(action,body,client=v,status=200):
            r=client.post(base+'/'+action,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1000]);return r
        d=post('report',q).json();m={r['code']:r for r in d['criteria']};assert m['MARGE_NETTE']['value']=='60.0000' and m['MARGE_NETTE']['risk_points']==100
        assert m['TN']['risk_points']==50 and m['ENDETTEMENT']['risk_points']==0,[(r['code'],r['value'],r['risk_points']) for r in d['criteria']]
        assert d['score']=='57.5000' and d['coverage_weight_pct']=='100.0000' and not d['decision_eligible'] and not d['source_approved']
        assert a.get(url).json()['revision']==rev
        assert post('report',q).json()['digest']==d['digest']
        exp=post('export',{**q,'expected_digest':d['digest'],'dataset':'csv'});rows=list(csv.DictReader(io.StringIO(exp.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==3 and rows[0]['global_score']=='57.5000' and rows[0]['policy_sha256']==d['policy_digest']
        assert post('export',{**q,'expected_digest':d['digest'],'dataset':'json'}).json()==d
        changed=copy.deepcopy(q);changed['policy']['criteria'][2]['code']='LIQ_GENERALE';changed['policy']['criteria'][2].update(direction='higher_better',favorable='2',adverse='1');incomplete=post('report',changed).json();assert incomplete['score'] is None and incomplete['coverage_weight_pct']=='75.0000' and incomplete['criteria'][2]['risk_points'] is None
        # Exact classification before rounding, inclusive boundary, no automatic reweight.
        prev=post('report',{**q,'receipt_id':prior}).json();assert prev['criteria'][0]['risk_points']==50
        boundary=copy.deepcopy(q);boundary['receipt_id']=old;boundary['policy']['criteria'][0]['favorable']='66.6667';b=post('report',boundary).json()['criteria'][0];assert b['value']=='66.6667' and b['risk_points']==50
        injection=copy.deepcopy(q);injection['policy']['name']='=1+1';inj=post('report',injection).json();ix=post('export',{**injection,'expected_digest':inj['digest'],'dataset':'csv'});assert list(csv.DictReader(io.StringIO(ix.text.lstrip('\ufeff')),delimiter=';'))[0]['policy_name']=="'=1+1"
        for mut in (lambda p:p['criteria'][0].update(weight_pct='39.9999'),lambda p:p['criteria'][0].update(weight_pct='0'),lambda p:p['criteria'][0].update(favorable='60'),lambda p:p['criteria'][0].update(code='TN'),lambda p:p['criteria'][0].update(code='NOPE'),lambda p:p['criteria'][0].update(favorable='NaN'),lambda p:p.update(reference=''),lambda p:p['criteria'][0].update(weight_pct=40)):
            bad=copy.deepcopy(q);mut(bad['policy']);post('report',bad,status=422)
        post('report',q,client=o,status=404);post('report',{**q,'revision':rev-1},status=409);post('export',{**q,'expected_digest':'a'*64},status=409);post('export',{**changed,'expected_digest':d['digest']},status=409)
        grant(a,adm,ids['editor']);post('report',{**q,'revision':a.get(url).json()['revision']},client=e,status=403)
    print('PASS RC32.4C: three exact risk bands, 57.5 weighted score, incomplete 75% coverage without reweight, policy validation, two exports, revision/access and no write.')
if __name__=='__main__':main()
