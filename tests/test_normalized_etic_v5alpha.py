"""ETIC contract and optional isolated physical recipe. All amounts are synthetic."""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_etic as m
from test_normalized_funding_v5alpha import fixture


def make_fixture(extras=False):
    scope,annual=fixture(extras=extras)
    q=dict(company_id=1,fiscal_year_id=2025,confirm_general_cgnc=True,review_reference='Synthetic annual review',declarations=[],notes={},guarantees=[],commitments=[],commitments_review_document_id=None)
    report,_,_,_=m.funding.archived(scope,annual)
    for t in report['account_trace']:
        f=m.family(t['account_code'])
        if f is None:continue
        section,sign=f;row={k:'0.00' for k in m.fields(section)}
        od,oc,md,mc,cd,cc=[m.cents(t[k]) for k in m.ledger.AMOUNTS]
        if section in m.ROLL:
            ins,outs=m.ROLL[section];row[ins[0]]=m.money(md if sign==1 else mc);row[outs[0]]=m.money(mc if sign==1 else md)
        else:row['within_year']=m.money((cd-cc)*sign)
        q['declarations'].append(dict(account_id=t['account_id'],section=section,amounts=row,document_id=11))
    q['notes']={'methods':dict(status='documented',text='Synthetic historical cost method',document_id=11),'derogations':dict(status='not_applicable',text='Synthetic review: none',document_id=11)}
    q['guarantees']=[dict(guarantee_id=91,document_id=12)]
    q['commitments']=[dict(reference='SYN-01',kind='purchase_commitment',direction='given',amount='500.00',document_id=11,description='Synthetic purchase contract'),dict(reference='SYN-02',kind='sale_commitment',direction='received',amount='600.00',document_id=11,description='Synthetic sales contract')]
    q['commitments_review_document_id']=11
    raw=dict(recipe_only=True,company_id=1,fiscal_year_id=2025,cutoff='2025-12-31',annual=annual,documents=[dict(document_id=11,company_id=1,sha256='a'*64,issued_on='2026-01-05'),dict(document_id=12,company_id=1,sha256='b'*64,issued_on='2025-01-01')],guarantees=[dict(guarantee_id=91,company_id=1,direction='given',amount='1000.00',currency='MAD',start_date='2025-01-01',expiry_date='2026-01-01',document_id=12,row_version=2,guarantee_type='Synthetic guarantee')])
    return q,raw


def offline():
    count=0
    def reject(f):
        nonlocal count
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):count+=1;return
        raise AssertionError('Invalid ETIC contract accepted')
    q,raw=make_fixture();r=m.build(q,raw);rows={x['account_id']:x for x in r['rows']}
    assert r['complete_etic'] is False and r['published'] is False and r['production_authorized'] is False
    assert all(x['status']=='reconciled' for x in rows.values())
    assert rows[2]['closing']=='30000.00' and rows[9]['closing']=='5000.00' and rows[3]['closing']=='30000.00' and rows[4]['closing']=='25000.00'
    assert r['guarantees']['selected_totals']=={'given':'1000.00','received':'0.00'} and r['other_commitments']['declared_totals']=={'given':'500.00','received':'600.00'}
    assert r['guarantees']['historical_snapshot_verified'] is False and r['other_commitments']['completeness_verified'] is False
    assert next(n for n in r['notes'] if n['code']=='subsequent_events')['status']=='missing'
    assert next(s for s in r['sections'] if s['section']=='provisions')['status']=='no_source_account'
    assert r==m.build(q,raw) and r['digest']==m.st.digest({k:v for k,v in r.items() if k!='digest'})
    z=deepcopy(q);z['declarations'][0]['amounts']['acquisitions']='31000.00';z['declarations'][0]['amounts']['disposals']='1000.00';a=m.build(z,raw)['rows'][0];assert a['status']=='unexplained_difference' and a['closing_gap']=='0.00' and a['movement_in_gap']=='1000.00' and a['movement_out_gap']=='1000.00'
    z=deepcopy(q);z['declarations']=z['declarations'][1:];assert m.build(z,raw)['rows'][0]['status']=='missing_declaration'
    z=deepcopy(q);a=next(x for x in z['declarations'] if x['section']=='creances');a['amounts'].update(within_year='25000.00',unknown='5000.00');assert next(x for x in m.build(z,raw)['rows'] if x['section']=='creances')['status']=='unknown_maturity'
    z=deepcopy(q);a=next(x for x in z['declarations'] if x['section']=='dettes');a['amounts']['within_year']='24000.00';assert next(x for x in m.build(z,raw)['rows'] if x['section']=='dettes')['closing_gap']=='-1000.00'
    z=deepcopy(raw);z['documents'][0]['sha256']='c'*64;assert m.build(q,z)['digest']!=r['digest']
    q2,raw2=make_fixture(True);rows2={x['account_id']:x for x in m.build(q2,raw2)['rows']};assert rows2[2]['closing']=='29500.00' and rows2[2]['movement_out']=='500.00' and rows2[29]['closing']=='100.00' and rows2[30]['closing']=='420.00' and rows2[30]['movement_in']=='500.00' and rows2[30]['movement_out']=='80.00'
    assert all(x['status']=='reconciled' for x in rows2.values())
    for k,v in [('company_id',True),('company_id',0),('fiscal_year_id',False),('confirm_general_cgnc',1),('confirm_general_cgnc',False),('review_reference',''),('review_reference','a\n'),('declarations',{}),('declarations',q['declarations']*2),('notes',[]),('notes',{'unknown':{}}),('guarantees',q['guarantees']*2),('commitments',q['commitments']*2),('commitments_review_document_id',True),('extra',1)]:reject(lambda:m.build({**q,k:v},raw))
    for k,v in [('account_id',False),('account_id',99999),('account_id',1),('section','dettes'),('section','unknown'),('document_id',False),('document_id',999),('amounts',{}),('extra',1)]:
        z=deepcopy(q);z['declarations'][0][k]=v;reject(lambda:m.build(z,raw))
    for v in ['-1.00','1','01.00','1.001',1,True,'NaN','1e2']:
        z=deepcopy(q);z['declarations'][0]['amounts']['acquisitions']=v;reject(lambda:m.build(z,raw))
    for k,v in [('status','approved'),('text',''),('document_id',False),('document_id',999),('extra',1)]:
        z=deepcopy(q);z['notes']['methods'][k]=v;reject(lambda:m.build(z,raw))
    for k,v in [('reference',' syn-02 '),('reference',''),('kind','guarantee'),('direction','both'),('amount','0.00'),('amount','-1.00'),('document_id',999),('description',''),('extra',1)]:
        z=deepcopy(q);z['commitments'][0][k]=v;reject(lambda:m.build(z,raw))
    for k,v in [('recipe_only',False),('company_id',2),('company_id',True),('fiscal_year_id',2026),('cutoff','2025-12-30'),('annual',{}),('documents',[]),('documents',raw['documents']*2),('guarantees',[]),('extra',1)]:reject(lambda:m.build(q,{**raw,k:v}))
    for k,v in [('document_id',True),('document_id',12),('company_id',2),('sha256','invalid'),('issued_on','2026-02-30'),('storage_key','private')]:
        z=deepcopy(raw);z['documents'][0][k]=v;reject(lambda:m.build(q,z))
    for k,v in [('guarantee_id',999),('guarantee_id',True),('company_id',2),('direction','both'),('amount','0.00'),('amount','1.001'),('currency','EUR'),('start_date','2026-01-01'),('expiry_date','2025-12-30'),('document_id',11),('row_version',0),('guarantee_type',''),('extra',1)]:
        z=deepcopy(raw);z['guarantees'][0][k]=v;reject(lambda:m.build(q,z))
    z=deepcopy(q);z['guarantees'][0]['document_id']=11;reject(lambda:m.build(z,raw))
    reject(lambda:m.parse('{"company_id":1,"company_id":2}'));reject(lambda:m.parse('{"company_id":NaN}'));reject(lambda:m.execute(json.dumps(q),{}))
    assert m.parse(json.dumps(q))==q
    sql=(ROOT/'integrations/neutral/v5_etic/01_INSTALL_RECETTE.sql').read_text()
    for token in ('SECURITY DEFINER SET search_path=pg_catalog','cloud4.actor','cloud4.lock_company','cloud4.funding_source','d.company_id=p_company','g.company_id=p_company','g.source_document_id=ANY(p_documents)','REVOKE ALL ON FUNCTION','diavifin_test_normalized_cloud4','GRANT EXECUTE','g.amount=round(g.amount,2)'):
        assert token in sql
    assert 'CREATE TABLE' not in sql and 'storage_key' not in sql
    print(f'PASS offline: {count} invalid ETIC contracts rejected; gross movements, residuals, documentary scope and selected guarantees; SQL static only.')
    return count


def postgres():
    import psycopg
    from psycopg import sql
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        co,org=c.execute("SELECT id,organization_id FROM core.company WHERE code='V5_RES_A'").fetchone();other=one(c,"SELECT id FROM core.company WHERE code='V5_RES_B'")
        fy,nxt=[x[0] for x in c.execute('SELECT id FROM core.fiscal_year WHERE company_id=%s ORDER BY start_date',(co,)).fetchall()]
        cutoff=one(c,'SELECT end_date FROM core.fiscal_year WHERE id=%s',(fy,))
        docids=[]
        for company in (co,other):
            docids.append(one(c,"INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256,issued_on) VALUES(%s,'ETIC','Synthetic','synthetic.txt',%s,%s,%s) RETURNING id",(company,'synthetic-etic-'+str(company),'a'*64,cutoff)))
        gid=one(c,"INSERT INTO treasury.guarantee(company_id,guarantee_type,direction,amount,currency_code,start_date,source_document_id,validation_status) VALUES(%s,'Synthetic','given',10.00,'MAD',%s,%s,'validated') RETURNING id",(co,cutoff,docids[0]))
        for login,scope in [('v5etic_reader',co),('v5etic_outside',other)]:
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_v5_etic_reader TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid));c.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,'auditor')",(org,uid));c.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,'auditor')",(org,scope,uid))
    def query(login,year,docs,guarantees):
        with psycopg.connect(**{**admin,'user':login,'password':password}) as c:return one(c,'SELECT cloud4.etic_source(%s,%s,%s::bigint[],%s::bigint[])',(co,year,docs,guarantees))
    raw=query('v5etic_reader',fy,[docids[0]],[gid]);q=dict(company_id=co,fiscal_year_id=fy,confirm_general_cgnc=True,review_reference='Synthetic review',declarations=[],notes={'methods':dict(status='documented',text='Synthetic methods',document_id=docids[0])},guarantees=[dict(guarantee_id=gid,document_id=docids[0])],commitments=[],commitments_review_document_id=None);r=m.build(q,raw)
    assert r['guarantees']['selected_totals']['given']=='10.00' and r['documents'][0]['document_id']==docids[0] and r['published'] is False
    for login,year,docs,guarantees in [('v5etic_outside',fy,[docids[0]],[gid]),('v5etic_reader',nxt,[docids[0]],[]),('v5etic_reader',fy,[docids[1]],[]),('v5etic_reader',fy,[],[gid]),('v5etic_reader',fy,[docids[0],docids[0]],[]),('v5etic_reader',fy,[docids[0]],[gid,gid])]:
        try:query(login,year,docs,guarantees)
        except psycopg.Error:continue
        raise AssertionError('Invalid access, year or evidence accepted')
    for statement in ('SELECT * FROM documents.document','SELECT * FROM treasury.guarantee','SELECT cloud4.funding_source(%s,%s)'):
        try:
            with psycopg.connect(**{**admin,'user':'v5etic_reader','password':password}) as c:c.execute(statement,(co,fy) if '%s' in statement else ())
        except psycopg.Error:continue
        raise AssertionError('Unexpected direct access')
    print('PASS physical: approved annual source, selected document and guarantee, company isolation and direct access denial')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
