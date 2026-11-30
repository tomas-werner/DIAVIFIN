"""RC4: dry-run and test-only transfer of five normalized financial tables.
No live synchronization, production writes, approval transfer, or silent coercion.
Input is a verified SQLite snapshot. Target must be an empty disposable PG DB.
"""
import argparse,collections,hashlib,json,os,re,sqlite3,tempfile
from datetime import date
from contextlib import closing
from decimal import Decimal,InvalidOperation
from pathlib import Path
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from .backup import backup
from .restore_copy import verify

TABLES=('core.company','core.fiscal_year','core.period','accounting.statement_snapshot','accounting.statement_line')
CURRENCIES={'MAD','EUR','USD','GBP'}
SECTORS={'REAL_ESTATE','CONSTRUCTION','INDUSTRY','TRADE','SERVICES','HOLDING','OTHER'}

def req(v,k):
    s=v.get(k)
    if not isinstance(s,str) or not s.strip() or '\x00' in s:raise ValueError(f'{k}: valeur obligatoire.')
    return s.strip()
def opt(v,k):
    s=v.get(k)
    if s is None or s=='':return None
    return req(v,k)
def dt(v,k,optional=False):
    s=opt(v,k) if optional else req(v,k)
    if s is None:return None
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):raise ValueError(f'{k}: date ISO attendue.')
    return date.fromisoformat(s)
def amt(v,k,optional=False,positive=False):
    x=v.get(k)
    if x is None or x=='':
        if optional:return None
        raise ValueError(f'{k}: montant manquant.')
    if isinstance(x,bool) or not re.fullmatch(r'[+-]?\d+(?:\.\d{1,4})?',str(x)):raise ValueError(f'{k}: montant décimal (4 décimales maximum).')
    try:d=Decimal(str(x))
    except InvalidOperation as e:raise ValueError(f'{k}: montant invalide.') from e
    if abs(d)>=Decimal('10000000000000000') or (positive and d<0):raise ValueError(f'{k}: montant hors domaine.')
    return d

def posint(v,k):
    x=v.get(k)
    if isinstance(x,bool) or not re.fullmatch(r'[0-9]+',str(x)) or not 1<=int(x)<=2147483647:raise ValueError(f'{k}: entier positif attendu.')
    return int(x)
def enum(v,k,choices):
    s=req(v,k)
    if s not in choices:raise ValueError(f'{k}: valeur non reconnue.')
    return s

def prepare(state,wid,revision):
    active={code:[r for r in state['rows'].get(code,[]) if not r.get('deleted')] for code in TABLES}
    if len(active['core.company'])!=1:raise ValueError('Un seul dossier société actif est requis.')
    co=active['core.company'][0];company_id=co['id'];result=[];omitted=collections.Counter();excluded=collections.Counter()
    for code,rs in state['rows'].items():
        if code not in TABLES:excluded[code]+=sum(not r.get('deleted') for r in rs)
    used=set();refs={};seen=set()
    def add(code,row,values,consumed,refcols=()):
        if row['id'] in used:raise ValueError('ID pilote dupliqué.')
        if code!='core.company' and row.get('company')!=company_id:raise ValueError('Contexte société incohérent.')
        used.add(row['id']);refs[row['id']]=(code,values,row)
        for k,v in row['values'].items():
            if k not in consumed and v not in (None,''):omitted[f'{code}.{k}']+=1
        raw=json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
        result.append({'table':code,'source_id':row['id'],'source_status':row.get('status','unknown'),'sha256':hashlib.sha256(raw).hexdigest(),'values':values,'references':dict(refcols)})
    def unique(key):
        if key in seen:raise ValueError('Clé métier dupliquée : '+key[0])
        seen.add(key)
    def ref(rid,code):
        if rid not in refs or refs[rid][0]!=code:raise ValueError('Référence source absente ou hors société : '+code)
        return refs[rid][1],refs[rid][2]
    v=co['values'];country=req(v,'country_code');currency=enum(v,'currency_code',CURRENCIES)
    if not re.fullmatch('[A-Z]{2}',country):raise ValueError('Code pays ISO attendu.')
    d={'code':req(v,'code'),'legal_name':req(v,'legal_name'),'country_code':country,'currency_code':currency,'accounting_standard':req(v,'accounting_standard')}
    for k in ('trade_name','legal_form','ice','tax_identifier','trade_register','trade_register_city','cnss_number','sector_code','main_activity','secondary_activity','headquarters_address','city'):
        d[k]=opt(v,k)
    if d['ice'] and not re.fullmatch(r'\d{15}',d['ice']):raise ValueError('ICE invalide.')
    if d['sector_code'] and d['sector_code'] not in SECTORS:raise ValueError('Secteur non présent dans le référentiel initial.')
    d['creation_date']=dt(v,'creation_date',True);d['capital']=amt(v,'capital',True,True);d['paid_up_capital']=amt(v,'paid_up_capital',True,True)
    if d['capital'] is not None and d['paid_up_capital'] is not None and d['paid_up_capital']>d['capital']:raise ValueError('Capital libéré supérieur au capital.')
    if 'active' in v and not isinstance(v['active'],bool):raise ValueError('Statut actif invalide.')
    d['active']=v.get('active',True)
    add('core.company',co,d,set(d))
    for r in active['core.fiscal_year']:
        v=r['values'];d={'label':req(v,'label'),'start_date':dt(v,'start_date'),'end_date':dt(v,'end_date'),'closed':False}
        if d['start_date']>d['end_date']:raise ValueError('Exercice inversé.')
        unique(('year',d['label']));add('core.fiscal_year',r,d,{'label','start_date','end_date'},[('company_id',company_id)])
    for r in active['core.period']:
        v=r['values'];fy=req(v,'fiscal_year_id');y,_=ref(fy,'core.fiscal_year')
        d={'label':req(v,'label'),'period_type':enum(v,'period_type',{'month','quarter','year','custom'}),'start_date':dt(v,'start_date'),'end_date':dt(v,'end_date'),'closed':False}
        if not y['start_date']<=d['start_date']<=d['end_date']<=y['end_date'] or r.get('year')!=fy:raise ValueError('Période hors exercice.')
        unique(('period',fy,d['period_type'],d['start_date'],d['end_date']));add('core.period',r,d,{'label','period_type','start_date','end_date','fiscal_year_id'},[('company_id',company_id),('fiscal_year_id',fy)])
    for r in active['accounting.statement_snapshot']:
        v=r['values'];pid=req(v,'period_id');_,p=ref(pid,'core.period')
        if r.get('year')!=p.get('year'):raise ValueError('Version hors exercice.')
        d={'label':req(v,'label'),'revision':posint(v,'revision'),'status':'draft','source_type':'import'}
        unique(('snapshot',pid,d['revision']));add('accounting.statement_snapshot',r,d,{'label','revision','period_id'},[('company_id',company_id),('period_id',pid)])
    for r in active['accounting.statement_line']:
        v=r['values'];sid=req(v,'snapshot_id');_,snap=ref(sid,'accounting.statement_snapshot')
        if r.get('year')!=snap.get('year'):raise ValueError('Rubrique hors exercice.')
        d={'statement_type':enum(v,'statement_type',{'balance_sheet','income_statement','esg','funding_table','cash_flow','etic','off_balance'}),'line_code':req(v,'line_code'),'line_label':req(v,'line_label'),'amount':amt(v,'amount'),'unit':req(v,'unit'),'side':opt(v,'side'),'gross_amount':amt(v,'gross_amount',True),'allowance_amount':amt(v,'allowance_amount',True,True),'comment':opt(v,'comment'),'source_type':'import','validation_status':'draft'}
        if d['side'] and d['side'] not in {'asset','liability','equity','income','expense','other'}:raise ValueError('Sens de rubrique invalide.')
        if d['unit']!=currency:raise ValueError('Unité différente de la devise : conversion non prévue.')
        unique(('line',sid,d['statement_type'],d['line_code']));add('accounting.statement_line',r,d,set(d)-{'source_type','validation_status'}|{'snapshot_id'},[('company_id',company_id),('snapshot_id',sid)])
    return {'workspace_id':wid,'source_revision':revision,'rows':result,'summary':{'eligible':dict(collections.Counter(r['table'] for r in result)),'excluded_forms':dict(excluded),'omitted_nonempty_fields':dict(omitted),'deleted_excluded':sum(bool(r.get('deleted')) for rs in state['rows'].values() for r in rs),'sage_import_batches_excluded':len(state.get('imports',[])),'approvals_transferred':False}}

def read_plan(source,wid):
    with tempfile.TemporaryDirectory(prefix='diavifin-bridge-') as td:
        snapshot=Path(td)/'source.sqlite3';backup(Path(source),snapshot)
        with closing(sqlite3.connect(snapshot)) as c:
            verify(c);r=c.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()
            if not r:raise ValueError('Dossier source introuvable.')
            return prepare(json.loads(r['state']),wid,r['revision'])

def apply_test(plan,url,org_code):
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not (u.database or '').startswith('diavifin_test_'):
        raise ValueError('Base PostgreSQL jetable diavifin_test_* et accord explicite requis.')
    engine=create_engine(u)
    try:
        with engine.begin() as c:
            c.execute(text('LOCK TABLE core.organization IN ACCESS EXCLUSIVE MODE'))
            if c.execute(text('SELECT count(*) FROM core.organization')).scalar_one()!=0:raise ValueError('Base cible non vide.')
            c.execute(text('CREATE SCHEMA pilot_bridge'))
            c.execute(text('CREATE TABLE pilot_bridge.source_map (workspace_id text NOT NULL, source_revision integer NOT NULL, source_id text NOT NULL, target_table text NOT NULL, target_id bigint NOT NULL, source_status text NOT NULL, row_sha256 char(64) NOT NULL, PRIMARY KEY(workspace_id,source_id), UNIQUE(target_table,target_id))'))
            org=c.execute(text('INSERT INTO core.organization(code,name) VALUES (:code,:name) RETURNING id'),{'code':org_code,'name':'Recette synthétique DIAVIFIN'}).scalar_one();ids={}
            for row in plan['rows']:
                table=row['table']
                if table not in TABLES:raise ValueError('Table non autorisée.')
                values=dict(row['values']);values.update({k:ids[rid] for k,rid in row['references'].items()})
                if table=='core.company':values['organization_id']=org
                # All identifiers originate exclusively from prepare(), not source values.
                sql=f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join(':'+k for k in values)}) RETURNING id"
                target=c.execute(text(sql),values).scalar_one();ids[row['source_id']]=target
                c.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:wid,:rev,:sid,:tab,:tid,:status,:sha)'),{'wid':plan['workspace_id'],'rev':plan['source_revision'],'sid':row['source_id'],'tab':table,'tid':target,'status':row['source_status'],'sha':row['sha256']})
            return {'status':'synthetic_import_committed','mapped':len(ids),**plan['summary']}
    finally:engine.dispose()

def main():
    p=argparse.ArgumentParser(description='Préparer un transfert de cinq tables normalisées (recette uniquement).');p.add_argument('--source',required=True,type=Path);p.add_argument('--workspace',required=True);p.add_argument('--apply-synthetic',action='store_true');p.add_argument('--organization-code',default='DIAVIFIN_RECIPE');a=p.parse_args()
    plan=read_plan(a.source,a.workspace)
    report=apply_test(plan,os.environ['DIAVIFIN_TEST_DATABASE_URL'],a.organization_code) if a.apply_synthetic else {'status':'dry_run_no_target_write',**plan['summary']}
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
