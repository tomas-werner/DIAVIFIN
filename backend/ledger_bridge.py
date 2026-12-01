"""RC26: explicit operator publication of approved pilot entries to a versioned SQL projection.
Pilot remains canonical. No official SQL posting, no remote write from HTTP, no Sage merge.
"""
import argparse
import json
import os
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine, select, text
from sqlalchemy.pool import NullPool
from sqlalchemy.engine import make_url
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from . import collaboration as c
from . import accounting_ledger as ledger
from .normalized_bridge import state_digest
from .normalized_read import serial

router=APIRouter(prefix='/api/collab',tags=['ledger-projection'])
GROUP='diavifin_ledger_projection_reader'

def only_one(conn, sql, params):
    found=conn.execute(text(sql),params).mappings().all()
    if len(found)!=1: raise ValueError('Référence SQL absente ou ambiguë : vérifier le référentiel cible.')
    return found[0]


def approved_plan(state, source_company):
    """Use exactly the pilot's controlled records. Revalidate historical approved entries.
    No inclusion of legacy journal rows, Sage, drafts or unapproved reversals.
    """
    rec=c.record_map(state)
    company=ledger.row(ledger.COMPANY,rec,source_company,source_company)
    es,ls=ledger.group(rec)
    entries=[];lines=[];reversals=set()
    approved={eid for eid,e in es.items() if e['status']=='approved'}
    for eid in sorted(approved):
        e=es[eid]
        if e['company']!=source_company: raise ValueError('Périmètre source incohérent.')
        j,_,_=ledger.validate_entry(rec,e,ls[eid],False)
        v=e['values'];y=ledger.row(ledger.FY,rec,e['year'],source_company)
        p=ledger.row(ledger.PERIOD,rec,v['period_id'],source_company,e['year'])
        reversal=e.get('ledger_reversal_of') or None
        if reversal:
            if reversal not in approved or reversal==eid or reversal in reversals or es[reversal].get('ledger_reversal_of'): raise ValueError('Contrepassation source incohérente.')
            opposite=Counter((l['values']['account_id'],ledger.amount(l['values']['credit']),ledger.amount(l['values']['debit']),tuple(l['values'].get(k) or '' for k in ledger.AXES)) for l in ls[reversal])
            actual=Counter((l['values']['account_id'],ledger.amount(l['values']['debit']),ledger.amount(l['values']['credit']),tuple(l['values'].get(k) or '' for k in ledger.AXES)) for l in ls[eid])
            if opposite!=actual: raise ValueError('Contrepassation non symétrique.')
            reversals.add(reversal)
        entries.append(dict(source_entry_id=eid,journal_code=j['values']['code'],fiscal_year_label=y['values']['label'],year_start=y['values']['start_date'],year_end=y['values']['end_date'],period_start=p['values']['start_date'],period_end=p['values']['end_date'],period_type=p['values']['period_type'],accounting_date=v['accounting_date'],entry_number=v['entry_number'],piece_reference=v['piece_reference'],label=v['label'],reversal_of=reversal))
        for l in sorted(ls[eid],key=lambda l:l['values']['line_number']):
            w=l['values'];a=ledger.row(ledger.ACCOUNT,rec,w['account_id'],source_company)
            lines.append(dict(source_entry_id=eid,source_line_id=l['id'],line_number=w['line_number'],account_code=a['values']['code'],account_name=l.get('ledger_account_name') or a['values']['name'],label=w['label'],debit=ledger.amount(w['debit']),credit=ledger.amount(w['credit']),auxiliary_code=w.get('auxiliary_code') or '',cheque_number=w.get('cheque_number') or '',matching_code=w.get('matching_code') or '',**{k:w.get(k) or None for k in ledger.AXES if w.get(k)}))
    if len(lines)>150000: raise ValueError('Projection trop volumineuse ; découpage requis.')
    return dict(company_code=company['values']['code'],company_name=company['values']['legal_name'],currency=company['values']['currency_code'],entries=entries,lines=lines,entry_count=len(entries),line_count=len(lines),total_debit=sum((l['debit'] for l in lines),Decimal(0)),total_credit=sum((l['credit'] for l in lines),Decimal(0)))


def insert_row(conn,table,row):
    # Table/column names supplied only by fixed internal code, values bound.
    cols=','.join(row);params=','.join(':'+k for k in row)
    conn.execute(text(f'INSERT INTO ledger_projection.{table} ({cols}) VALUES ({params})'),{k:str(v) if isinstance(v,Decimal) and conn.dialect.name=='sqlite' else v for k,v in row.items()})


def publish(conn,wid,source_company,revision,digest,plan,*,dry_run=False,dimension_ids=None):
    """Caller holds a target transaction. One snapshot or none; no mutation of official ledger."""
    if dimension_ids is None and any(line.get(k) for line in plan['lines'] for k in ledger.AXES):
        raise ValueError('Axes analytiques présents : utiliser la projection commune RC32.1D ; publication historique interdite.')
    if conn.dialect.name=='postgresql':
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        conn.execute(text("SET LOCAL statement_timeout='120s'"))
        conn.execute(text('SET LOCAL search_path=pg_catalog,public'))
        info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int")).one()
        if not re.fullmatch(r'diavifin_test_[A-Za-z0-9_]+',info[0]) or info[1]<150000: raise ValueError('Cible PostgreSQL de recette 15+ requise.')
        if not conn.execute(text("SELECT to_regclass('ledger_projection.seal') IS NOT NULL")).scalar_one(): raise ValueError('Migration 020 RC26.1 requise.')
    lock=' FOR UPDATE' if conn.dialect.name=='postgresql' else ''
    binding=only_one(conn,'SELECT company_id,source_company_id FROM ledger_projection.binding WHERE workspace_id=:wid'+lock,{'wid':wid})
    if binding['source_company_id']!=source_company: raise ValueError('Société source non autorisée pour ce dossier.')
    cid=binding['company_id'];scope={'workspace_id':wid,'company_id':cid,'revision':revision}
    target=only_one(conn,'SELECT code,legal_name,currency_code FROM core.company WHERE id=:cid AND active',{'cid':cid})
    if (target['code'],target['legal_name'],target['currency_code'])!=(plan['company_code'],plan['company_name'],plan['currency']): raise ValueError('Identité de société cible différente : arrêt sans écriture.')
    previous=conn.execute(text('SELECT revision,source_sha256,entry_count,line_count,total_debit,total_credit FROM ledger_projection.snapshot WHERE workspace_id=:wid ORDER BY revision DESC LIMIT 1'),{'wid':wid}).mappings().first()
    if previous and previous['revision']>revision: raise ValueError('Révision source obsolète.')
    counts={k:plan[k] for k in ('entry_count','line_count','total_debit','total_credit')}
    if previous and previous['revision']==revision:
        if conn.execute(text('SELECT count(*) FROM ledger_projection.seal WHERE workspace_id=:workspace_id AND company_id=:company_id AND revision=:revision'),scope).scalar_one()!=1: raise ValueError('Projection non scellée.')
        if previous['source_sha256']!=digest or any(Decimal(str(previous[k]))!=Decimal(str(v)) for k,v in counts.items()): raise ValueError('Révision identique avec contenu différent.')
        if dimension_ids is None:
            verify_snapshot_rows(conn, {'wid':wid,'cid':cid,'rev':revision}, previous, plan)
        return {'status':'already_published','revision':revision,**counts}
    e_rows=[];l_rows=[];journal_ids={};period_ids={};account_ids={}
    for entry in plan['entries']:
        e=entry.copy();jc=e['journal_code'];year=e['fiscal_year_label'];ys=e.pop('year_start');ye=e.pop('year_end');ps=e.pop('period_start');pe=e.pop('period_end');pt=e.pop('period_type');key=(year,ys,ye,ps,pe,pt)
        if jc not in journal_ids: journal_ids[jc]=only_one(conn,'SELECT id FROM accounting.journal WHERE company_id=:cid AND code=:code AND deleted_at IS NULL',dict(cid=cid,code=jc))['id']
        if key not in period_ids: period_ids[key]=only_one(conn,'SELECT p.id FROM core.period p JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id) WHERE p.company_id=:cid AND y.label=:year AND y.start_date=:ys AND y.end_date=:ye AND p.start_date=:ps AND p.end_date=:pe AND p.period_type=:pt',dict(cid=cid,year=year,ys=ys,ye=ye,ps=ps,pe=pe,pt=pt))['id']
        e_rows.append({**scope,**e,'journal_id':journal_ids[jc],'period_id':period_ids[key]})
    for line in plan['lines']:
        code=line['account_code']
        if code not in account_ids: account_ids[code]=only_one(conn,'SELECT id FROM accounting.account WHERE company_id=:cid AND code=:code AND deleted_at IS NULL',dict(cid=cid,code=code))['id']
        row={**scope,**{k:v for k,v in line.items() if k not in ledger.AXES},'account_id':account_ids[code]}
        if dimension_ids is not None:
            for k,t in ledger.AXES.items():
                rid=line.get(k);target_id=dimension_ids.get(rid) if rid else None
                if rid and target_id is None:raise ValueError('Axe analytique non projeté.')
                if rid and conn.execute(text(f'SELECT count(*) FROM {t} WHERE company_id=:c AND id=:i'),dict(c=cid,i=target_id)).scalar_one()!=1:raise ValueError('Axe analytique cible hors société.')
                row[k]=target_id
        l_rows.append(row)
    if not dry_run:
        insert_row(conn,'snapshot',{**scope,'source_sha256':digest,**counts})
        for e in e_rows: insert_row(conn,'entry',e)
        for l in l_rows: insert_row(conn,'line',l)
        insert_row(conn,'seal',scope)
    return {'status':'dry_run' if dry_run else 'published','revision':revision,**counts}


def source(wid, user=None):
    with c.engine().begin() as conn:
        if user is not None: space,_=c.indexed_read(conn,wid,user)
        else: space=only_one(conn,'SELECT id,company_id,revision,state FROM pilot_workspaces WHERE id=:wid',{'wid':wid})
        return space['company_id'],space['revision'],json.loads(space['state'])


def reader_url(wid):
    if os.getenv('DIAVIFIN_ENABLE_LEDGER_PROJECTION')!='1': raise ValueError('Projection non activée.')
    path=Path(os.environ['DIAVIFIN_LEDGER_READER_CONFIG'])
    if not path.is_file() or path.stat().st_size>65536 or (os.name=='posix' and path.stat().st_mode&0o077): raise ValueError('Configuration privée requise.')
    url=make_url(json.loads(path.read_text(encoding='utf-8'))[wid])
    if url.drivername!='postgresql+psycopg' or not re.fullmatch(r'diavifin_test_[A-Za-z0-9_]+',url.database or '') or not url.username or not url.host or set(url.query)-{'sslmode','sslrootcert'} or (url.host not in ('localhost','127.0.0.1','::1') and url.query.get('sslmode')!='verify-full'): raise ValueError('Connexion de recette non autorisée.')
    return url


def check_reader(conn,wid):
    role=conn.execute(text('SELECT rolname,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication,rolcanlogin FROM pg_roles WHERE rolname=session_user')).mappings().one()
    if not role['rolcanlogin'] or any(role[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication')):raise ValueError('Login non autorisé.')
    parents=conn.execute(text("SELECT rolname FROM pg_roles WHERE rolname<>session_user AND pg_has_role(session_user,oid,'MEMBER')")).scalars().all()
    if set(parents)!={GROUP}:raise ValueError('Rôle lecteur exclusif requis.')
    if conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace n ON n.oid=cl.relnamespace WHERE n.nspname='ledger_projection' AND pg_has_role(session_user,cl.relowner,'MEMBER')")).scalar_one():raise ValueError('Le lecteur ne doit pas être propriétaire.')
    if conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace n ON n.oid=cl.relnamespace WHERE n.nspname='ledger_projection' AND cl.relkind='r' AND cl.relname IN ('reader_scope','snapshot','entry','line','seal') AND cl.relrowsecurity")).scalar_one()!=5:raise ValueError('RLS requis.')
    return only_one(conn,'SELECT workspace_id,company_id FROM ledger_projection.reader_scope WHERE role_name=session_user AND workspace_id=:wid',{'wid':wid})['company_id']


# Keep the proof scoped to the historical journal reader. Analytical axes and
# domain reference IDs are verified by the separate unified-read recipe.
ENTRY_PROOF_FIELDS = ('source_entry_id','journal_code','fiscal_year_label',
                      'accounting_date','entry_number','piece_reference','label','reversal_of')
LINE_PROOF_FIELDS = ('source_line_id','source_entry_id','line_number','account_code',
                     'account_name','label','debit','credit','auxiliary_code',
                     'cheque_number','matching_code')


def proof_value(field, value):
    if field in ('debit', 'credit'):
        amount = Decimal(str(value))
        if not amount.is_finite():
            raise ValueError('Montant SQL non fini.')
        return amount
    if field == 'accounting_date':
        return str(value)
    return value


def verify_snapshot_rows(conn, scope, manifest, plan):
    """Compare every projected entry and line against the approved pilot plan.

    Called inside the same target read transaction as the paginated query.
    Counts, amounts and the manifest alone cannot detect swapped accounts,
    changed labels or changed source identities with unchanged totals.
    """
    for key in ('entry_count','line_count','total_debit','total_credit'):
        if Decimal(str(manifest[key])) != Decimal(str(plan[key])):
            raise ValueError('Manifeste SQL divergent.')
    verified = {}
    for table, fields, source_rows in (
        ('entry', ENTRY_PROOF_FIELDS, plan['entries']),
        ('line', LINE_PROOF_FIELDS, plan['lines']),
    ):
        identity = fields[0]
        expected = {r[identity]: r for r in source_rows}
        if len(expected) != len(source_rows):
            raise ValueError('Identite source dupliquee.')
        sql = (f"SELECT {','.join(fields)} FROM ledger_projection.{table} "
               "WHERE workspace_id=:wid AND company_id=:cid AND revision=:rev")
        # Only fixed internal field/table constants are interpolated; scope is bound.
        result = conn.execute(text(sql), scope).mappings()
        try:
            for actual in result:
                row = expected.pop(actual[identity], None)
                if row is None or any(proof_value(k, actual[k]) != proof_value(k, row[k]) for k in fields):
                    raise ValueError('Contenu du journal SQL divergent.')
        finally:
            result.close()
        if expected:
            raise ValueError('Lignes ou ecritures SQL manquantes.')
        verified[table + '_rows_verified'] = len(source_rows)
    return {'status':'verified', 'coverage':'historical_approved_journal_fields', **verified}


def read_snapshot(conn,wid,revision,digest,company_id,offset,limit,*,plan):
    scope={'wid':wid,'cid':company_id,'rev':revision}
    row=conn.execute(text('SELECT revision,source_sha256,entry_count,line_count,total_debit,total_credit,created_at FROM ledger_projection.snapshot s WHERE workspace_id=:wid AND company_id=:cid AND revision=:rev AND EXISTS (SELECT 1 FROM ledger_projection.seal z WHERE (z.workspace_id,z.company_id,z.revision)=(s.workspace_id,s.company_id,s.revision))'),scope).mappings().first()
    if row is None or row['source_sha256']!=digest: raise HTTPException(409,'Projection absente ou obsolète : publier la révision actuelle.')
    try:
        evidence = verify_snapshot_rows(conn, scope, row, plan)
    except (ValueError, ArithmeticError, KeyError, TypeError):
        raise HTTPException(409,'Projection SQL divergente : aucune ligne ne peut etre affichee. Republier une recette verifiee.') from None
    items=conn.execute(text('''SELECT e.accounting_date,e.fiscal_year_label,e.journal_code,e.entry_number,e.piece_reference,e.reversal_of,l.source_entry_id,l.line_number,l.account_code,l.account_name,l.label,l.debit,l.credit
    FROM ledger_projection.line l JOIN ledger_projection.entry e ON (e.workspace_id,e.company_id,e.revision,e.source_entry_id)=(l.workspace_id,l.company_id,l.revision,l.source_entry_id)
    WHERE l.workspace_id=:wid AND l.company_id=:cid AND l.revision=:rev ORDER BY e.accounting_date,e.source_entry_id,l.line_number LIMIT :limit OFFSET :offset'''),{**scope,'limit':limit,'offset':offset}).mappings().all()
    clean=lambda r:{k:serial(v) for k,v in r.items()}
    return {'source':'pilot_approved_projection','source_of_truth':'pilot_register','production_authorized':False,'official_posting':False,'reconciliation':evidence,'snapshot':clean(row),'items':[clean(r) for r in items],'offset':offset,'limit':limit}


def read_target(wid, revision, digest, plan, offset, limit):
    """Only a private, role-scoped recipe connection can supply the readback."""
    engine=None
    try:
        url=reader_url(wid)
        engine=create_engine(url,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':4})
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            conn.execute(text("SET LOCAL statement_timeout='5s'"))
            conn.execute(text("SET LOCAL lock_timeout='2s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,to_regclass('public.pilot_records') IS NOT NULL")).one()
            if info[0]!=url.database or info[1]<150000 or info[2]!=url.username or info[2]!=info[3] or info[4]:
                raise ValueError('Cible de recette distincte requise.')
            target=check_reader(conn,wid)
            return read_snapshot(conn,wid,revision,digest,target,offset,limit,plan=plan)
    except HTTPException:raise
    except Exception:raise HTTPException(503,'Projection SQL de recette non disponible ou non configurée.') from None
    finally:
        if engine is not None:engine.dispose()


@router.get('/workspaces/{wid}/ledger-projection')
def projection(wid:str,response:Response,offset:int=Query(0,ge=0,le=150000),limit:int=Query(50,ge=1,le=100),expected_revision:int|None=Query(None,ge=0,le=2147483647),expected_sha256:str|None=Query(None,pattern=r'^[0-9a-f]{64}$'),user=Depends(c.require_user)):
    cid,revision,state=source(wid,user);digest=state_digest(state)
    if (expected_revision is None)!=(expected_sha256 is None):
        raise HTTPException(422,'Revision et empreinte attendues doivent etre fournies ensemble.')
    if expected_revision is not None and (expected_revision,expected_sha256)!=(revision,digest):
        raise HTTPException(409,'Source modifiee depuis la page precedente. Actualiser.')
    try:
        plan=approved_plan(state,cid)
    except (ValueError, HTTPException, KeyError, TypeError, ArithmeticError):
        raise HTTPException(409,'Journal pilote non projectable. Verifier les references et les ecritures.') from None
    if any(line.get(k) for line in plan['lines'] for k in ledger.AXES):
        raise HTTPException(409,'Lecteur SQL historique non compatible avec les axes analytiques. Consulter le journal analytique du pilote.')
    result=read_target(wid,revision,digest,plan,offset,limit)
    cid2,rev2,state2=source(wid,user)
    if (cid2,rev2,state_digest(state2))!=(cid,revision,digest):raise HTTPException(409,'Source modifiée pendant la lecture. Actualiser.')
    response.headers['Cache-Control']='no-store'
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--workspace',required=True);parser.add_argument('--publish',action='store_true');args=parser.parse_args()
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':parser.error('Autorisation explicite de recette requise.')
    try:
        from .pilot_transfer import recipe_url
        if not os.getenv('DIAVIFIN_LEDGER_WRITER_URL'): raise ValueError('URL cible requise.')
        url=recipe_url(os.environ['DIAVIFIN_LEDGER_WRITER_URL']);cid,rev,state=source(args.workspace);digest=state_digest(state);plan=approved_plan(state,cid)
        engine=create_engine(url,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
        with engine.begin() as conn:
            result=publish(conn,args.workspace,cid,rev,digest,plan,dry_run=not args.publish)
            cid2,rev2,s2=source(args.workspace)
            if (cid2,rev2,state_digest(s2))!=(cid,rev,digest):raise ValueError('Source modifiée pendant la publication.')
        engine.dispose();print(json.dumps(result,default=str,ensure_ascii=False))
    except Exception as exc:
        # Never display DSN or sensitive row content from database errors.
        print('Publication interrompue ; vérifier le périmètre, la révision, le référentiel SQL et les droits. Type : '+type(exc).__name__);raise SystemExit(1) from None

if __name__=='__main__':main()
