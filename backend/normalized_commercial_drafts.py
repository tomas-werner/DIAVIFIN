"""RC02.4 transaction rehearsal: exact commercial source -> draft journal.
Memory-only SQLite, no HTTP, no approval, no posting. The caller must supply
an authenticated fixture login and own the outer transaction. PostgreSQL DDL
is a separate rollback-only candidate; there is no production write adapter.
"""
from decimal import Decimal
import json
import re
from sqlalchemy import text
from . import normalized_commercial_proposals as p

LINK='cloud4.commercial_draft_link'
ENTRY='accounting.journal_entry'
LINE='accounting.journal_line'


def _guard(conn):
    p.guard(conn)
    if conn.dialect.name!='sqlite':p.fail('Creation limitee a SQLite en memoire')
    # SQLAlchemy may have only a logical transaction (SQLite legacy mode).
    # A savepoint must never become the outer committing transaction.
    if not conn.connection.driver_connection.in_transaction:
        p.fail('Transaction physique externe obligatoire')


def _actor(conn,company,login):
    p.ident(company);p.string(login,80)
    rows=conn.execute(text('''SELECT u.id FROM cloud4.login_scope s
        JOIN core.app_user u ON u.id=s.user_id AND u.active=1
        JOIN core.company c ON c.id=:co AND c.active=1
        JOIN core.company_access a ON a.organization_id=c.organization_id AND a.company_id=c.id AND a.user_id=u.id
        JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
        WHERE s.login_name=:login AND m.active=1 AND a.role_code='analyst' '''),{'co':company,'login':login}).scalars().all()
    if len(rows)!=1:p.fail('Societe ou droit analyste refuse')
    return p.ident(rows[0])


def _insert(conn,table,row):
    # Only module-owned fixed identifiers and columns reach this helper.
    cols=','.join(row);params=','.join(':'+k for k in row)
    return conn.execute(text(f'INSERT INTO {table} ({cols}) VALUES ({params}) RETURNING id'),row).scalar_one()


def _snapshot(conn,company,preview,actor):
    kind=preview['source_kind'];sid=preview['source_id']
    header={'company_id':company,'journal_id':preview['journal_id'],'period_id':preview['period_id'],
        'entry_number':f"V5D-{'I' if kind=='invoice' else 'P'}-{sid}",
        'accounting_date':preview['accounting_date'],'piece_date':preview['accounting_date'],
        'piece_reference':preview['source_reference'],'label':p.string(('Facture ' if kind=='invoice' else 'Reglement ')+preview['source_reference']),
        'posting_state':'draft','source_type':'calculated','source_document_id':preview['source_document_id'],
        'validation_status':'draft','created_by':actor,'updated_by':actor,'row_version':1,'deleted_at':None}
    # Avoid discarding payment identification. Due dates/foreign currency are
    # deliberately not inferred. Invoice credit note identity is in the source.
    payref=cheque=value_date=None
    if kind=='payment':
        r=conn.execute(text('SELECT payment_date,payment_reference,cheque_number FROM treasury.payment WHERE company_id=:co AND id=:sid'),{'co':company,'sid':sid}).mappings().one()
        header['piece_date']=p.day(r['payment_date']).isoformat();payref=r['payment_reference'];cheque=r['cheque_number'];value_date=preview['accounting_date']
    lines=[]
    for i,r in enumerate(preview['lines'],1):
        lines.append({'company_id':company,'line_number':i,'account_id':r['account_id'],'auxiliary_code':r['auxiliary_code'],'label':r['label'],
            'debit':r['debit'],'credit':r['credit'],'value_date':value_date,'project_id':r['project_id'],'cost_center_id':r['cost_center_id'],
            'payment_reference':payref,'cheque_number':cheque,'source_type':'calculated','source_document_id':preview['source_document_id'],
            'validation_status':'draft','created_by':actor,'updated_by':actor,'row_version':1,'deleted_at':None})
    return header,lines


def _readback(conn,company,eid,header,lines):
    # Select all lines, even soft-deleted ones; unexpected mutation fails closed.
    h=conn.execute(text(f'SELECT {",".join(header)} FROM {ENTRY} WHERE company_id=:co AND id=:eid'),{'co':company,'eid':eid}).mappings().one_or_none()
    if h is None or dict(h)!=header:p.fail('Entete brouillon divergente ou modifiee')
    actual=conn.execute(text(f'SELECT {",".join(lines[0])} FROM {LINE} WHERE company_id=:co AND entry_id=:eid ORDER BY line_number'),{'co':company,'eid':eid}).mappings().all()
    if len(actual)!=len(lines):p.fail('Nombre de lignes divergent')
    for stored,expected in zip(actual,lines):
        row=dict(stored)
        for k in ('debit','credit'):
            # Exact text amounts in the SQLite test fixture (no float conversion).
            row[k]=str(p.money(row[k]))
        if row!=expected:p.fail('Ligne brouillon divergente ou modifiee')


def create_draft(conn,authorized_company_id,authenticated_login,request,expected_sha256):
    """Re-read and compare preview, then atomically create or replay its draft.
    No caller-controlled actor, entry number, line payload or state. Replay is
    permitted only for the same author, configuration, source and readback.
    Any failure rolls back the inner savepoint; caller owns commit/rollback.
    """
    _guard(conn)
    if not isinstance(expected_sha256,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_sha256):p.fail('Empreinte de previsualisation requise')
    company=p.ident(authorized_company_id)
    if not isinstance(request,dict) or request.get('kind') not in ('invoice','payment'):p.fail('Type de source invalide')
    sid=p.ident(request.get('source_id'));kind=request['kind'];src_col='invoice_id' if kind=='invoice' else 'payment_id'
    with conn.begin_nested():
        actor=_actor(conn,company,authenticated_login)
        link=conn.execute(text(f'SELECT id,entry_id,author_id,preview_sha256,source_sha256,source_revision,payload FROM {LINK} WHERE company_id=:co AND {src_col}=:sid'),{'co':company,'sid':sid}).mappings().one_or_none()
        if link is not None and (link['author_id']!=actor or link['preview_sha256']!=expected_sha256):p.fail('Lien existant: auteur ou empreinte incompatible')
        preview=p._preview(conn,company,request,own_draft_id=link['entry_id'] if link else None)
        if preview['sha256']!=expected_sha256:p.fail('Previsualisation obsolete ou alteree')
        header,lines=_snapshot(conn,company,preview,actor)
        payload=json.dumps(preview,sort_keys=True,ensure_ascii=False,separators=(',',':'))
        if link is not None:
            if link['payload']!=payload or link['source_sha256']!=preview['source_digest'] or link['source_revision']!=preview['source_revision']:p.fail('Provenance divergente')
            eid=link['entry_id'];lid=link['id'];replayed=True
        else:
            eid=_insert(conn,ENTRY,header)
            for row in lines:_insert(conn,LINE,{**row,'entry_id':eid})
            lid=_insert(conn,LINK,{'company_id':company,'invoice_id':sid if kind=='invoice' else None,'payment_id':sid if kind=='payment' else None,'entry_id':eid,'author_id':actor,'preview_sha256':expected_sha256,'source_sha256':preview['source_digest'],'source_revision':preview['source_revision'],'payload':payload})
            replayed=False
        stored=conn.execute(text(f'SELECT company_id,invoice_id,payment_id,entry_id,author_id,preview_sha256,source_sha256,source_revision,payload FROM {LINK} WHERE id=:lid AND company_id=:co'),{'lid':lid,'co':company}).mappings().one_or_none()
        expected_link={'company_id':company,'invoice_id':sid if kind=='invoice' else None,'payment_id':sid if kind=='payment' else None,'entry_id':eid,'author_id':actor,'preview_sha256':expected_sha256,'source_sha256':preview['source_digest'],'source_revision':preview['source_revision'],'payload':payload}
        if stored is None or dict(stored)!=expected_link:p.fail('Liaison commerciale divergente')
        _readback(conn,company,eid,header,lines)
        return {'schema':'diavifin.v5.rc024.commercial-draft-receipt.v1','company_id':company,'link_id':lid,'entry_id':eid,'source_kind':kind,'source_id':sid,'entry_number':header['entry_number'],'preview_sha256':expected_sha256,'line_count':len(lines),'total_debit':str(sum((Decimal(r['debit']) for r in lines),Decimal(0))),'total_credit':str(sum((Decimal(r['credit']) for r in lines),Decimal(0))),'state':'draft','replayed':replayed,'recipe_only':True,'posting_authorized':False,'production_authorized':False}
