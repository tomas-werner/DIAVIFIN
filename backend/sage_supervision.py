"""Cloud5: read-only supervision of existing neutral Sage exchanges.
No native connector, network call, new accounting record, or automatic resend.
"""
from collections import defaultdict, Counter
from decimal import Decimal
import base64, csv, io, json, re
from hashlib import sha256
from typing import Literal
from .modules.accounting.application import balance_csv
from fastapi import APIRouter, Depends, HTTPException, Request as HttpRequest, Response
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError
from . import collaboration as c, accounting_ledger as l, sage_exchange as sx, sage_intake

router = APIRouter(prefix='/api/collab', tags=['sage-supervision'])
Z = Decimal(0)
FIELDS = balance_csv.FIELDS
RETURN_FIELDS = ('date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date')
MAX_ACCOUNTS = 2000
AMOUNT = r'^\d{1,16}(?:\.\d{1,2})?$'


class ReturnScope(l.StrictModel):
    revision: StrictInt = Field(ge=0, le=2147483646)
    package_id: StrictStr = Field(min_length=1, max_length=128)
    package_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')


class ReturnPreview(ReturnScope):
    lines: list[sx.ReturnedLine] = Field(min_length=1, max_length=sx.MAX_LINES)


MAX_RETURN_BYTES=1024*1024
RETURN_COLUMNS=('source_line_id','external_entry_id','external_line_id',*RETURN_FIELDS)


class ReturnFilePreview(ReturnScope):
    file_text: StrictStr = Field(min_length=1,max_length=MAX_RETURN_BYTES)


class ReturnFileCommit(ReturnFilePreview):
    preview_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    evidence_reference: StrictStr = Field(min_length=1,max_length=500)
    confirm_independent_return: StrictBool


def parse_return_file(text):
    """Neutral semicolon CSV, exact string IDs, no inference or locale conversion."""
    try: raw=text.encode('utf-8')
    except UnicodeError:l.fail('Encodage UTF-8 invalide.')
    if len(raw)>MAX_RETURN_BYTES:l.fail('Retour CSV limite a 1 Mio.',413)
    if '\x00' in text:l.fail('Caractere NUL interdit.')
    reader=csv.reader(io.StringIO(text.removeprefix('\ufeff'),newline=''),delimiter=';',strict=True)
    rows=[]
    try:
        cols=next(reader,[])
        if len(cols)!=len(RETURN_COLUMNS) or set(cols)!=set(RETURN_COLUMNS):l.fail('Entetes CSV neutres exactes requises.')
        for values in reader:
            if len(rows)>=sx.MAX_LINES:l.fail('Retour limite a 1000 lignes.',413)
            if len(values)!=len(cols) or any(any(ord(ch)<32 or ord(ch)==127 for ch in v) for v in values):l.fail(f'Ligne CSV {reader.line_num} invalide.')
            try:rows.append(sx.ReturnedLine.model_validate(dict(zip(cols,values))))
            except ValidationError:l.fail(f'Ligne CSV {reader.line_num} : format ou montant invalide.')
    except csv.Error:l.fail('Structure CSV invalide.')
    if not rows:l.fail('Retour CSV vide.')
    return rows,sha256(raw).hexdigest()



class BalanceLine(l.StrictModel):
    external_code: StrictStr = Field(pattern=sx.CODE)
    opening_debit: StrictStr = Field(pattern=AMOUNT)
    opening_credit: StrictStr = Field(pattern=AMOUNT)
    movement_debit: StrictStr = Field(pattern=AMOUNT)
    movement_credit: StrictStr = Field(pattern=AMOUNT)
    closing_debit: StrictStr = Field(pattern=AMOUNT)
    closing_credit: StrictStr = Field(pattern=AMOUNT)


class BalanceScope(l.StrictModel):
    revision: StrictInt = Field(ge=0, le=2147483646)
    year_id: StrictStr = Field(min_length=1, max_length=128)
    period_id: StrictStr = Field(min_length=1, max_length=128)
    target_dossier: StrictStr = Field(pattern=sx.CODE)
    mapping_reference: StrictStr = Field(min_length=1, max_length=500)
    evidence_reference: StrictStr = Field(min_length=1, max_length=500)
    confirm_independent: StrictBool
    confirm_coverage: StrictBool
    accounts: list[sx.Mapping] = Field(default_factory=list, max_length=MAX_ACCOUNTS)


class BalancePreview(BalanceScope):
    lines: list[BalanceLine] = Field(min_length=1, max_length=MAX_ACCOUNTS)


class BalanceFile(BalanceScope):
    csv_base64: StrictStr = Field(min_length=1, max_length=balance_csv.ENCODED_LIMIT)
    confirm_identical_codes: StrictBool = False


class JournalFile(BalanceScope):
    compare_pieces: StrictBool = False
    journals: list[sx.Mapping] = Field(default_factory=list,max_length=100)
    journal_base64: StrictStr = Field(min_length=1, max_length=4*((sage_intake.MAX_BYTES+2)//3))
    encoding: Literal['cp850', 'windows1252', 'utf8']
    opening_code: StrictStr = Field(min_length=1, max_length=20)
    confirm_identical_codes: StrictBool = False


BalanceInput = BalanceFile | BalancePreview | JournalFile


class BalanceExport(l.StrictModel):
    selection: BalanceInput
    report_sha256: StrictStr = Field(pattern=r'^[a-f0-9]{64}$')
    format: Literal['xlsx', 'csv']



def decimal_dict(values):
    return {k: format(v, '.2f') for k, v in zip(FIELDS, values)}


def evidence_digest(result):
    return {**result, 'sha256': sx.digest(result)}


def registry(rec):
    try:
        return sx.verify_receipts(rec)
    except ValueError:
        l.fail('Registre Sage incoherent : bloquer les echanges et demander un controle.', 409)


def destination(rec, cid, target, requested):
    # Historical dossier cannot change in this preview; also respect external reference receipts.
    from .external_adapter import receipts
    *_, dossiers = receipts(rec)
    if target.get(cid, requested) != requested or dossiers.get((cid, 'sage'), requested) != requested:
        l.fail('Dossier Sage incompatible avec les correspondances historiques.', 409)


def overview(rec, cid):
    packages, acks, reserved, targets, _ = registry(rec)
    from .external_adapter import receipts
    events, decisions, _, _, dossiers = receipts(rec)
    es, ls = l.group(rec)
    acknowledged={eid for pid,(r,m) in packages.items() if pid in acks and r['company']==cid for eid in m['entry_hashes']}
    years = []
    for code, row in rec.values():
        if code == l.FY and l.active(row) and row['company'] == cid:
            y = row['id']
            entries = [e for e in es.values() if e['company'] == cid and e['year'] == y]
            posted = [e for e in entries if e['status'] == 'approved']
            lots = [(pid, p) for pid, (r, p) in packages.items() if r['company'] == cid and r['year'] == y]
            confirmed = sum(len(p['entry_hashes']) for pid, p in lots if pid in acks)
            waiting = sum(len(p['entry_hashes']) for pid, p in lots if pid not in acks)
            periods = [{'id': r['id'], 'label': l.val(r, 'label'), 'end': l.val(r, 'end_date')}
                       for k, r in rec.values() if k == l.PERIOD and l.active(r) and r['company'] == cid and r['year'] == y
                       and l.val(r, 'start_date') == l.val(row, 'start_date') and l.iso(l.val(r, 'end_date')) and l.iso(l.val(row, 'end_date')) and l.iso(l.val(r, 'end_date')) <= l.iso(l.val(row, 'end_date'))]
            states=Counter(sx.exportability(e,es,reserved,acknowledged) for e in posted)
            years.append({'id': y, 'label': l.val(row, 'label'), 'periods': sorted(periods, key=lambda x: (x['end'], x['id'])),
                          'approved': len(posted), 'pending': len(entries)-len(posted), 'unreserved': sum((cid,e['id']) not in reserved for e in posted),
                          'waiting_return': waiting, 'reconciled': confirmed, 'exportable':states['exportable'],
                          'sage_imported':states['sage_imported'], 'blocked_reversal':states['blocked_reversal']})
    lots = []
    for pid, (r, p) in sorted(packages.items()):
        if r['company'] != cid:
            continue
        total = sum((Decimal(x['debit']) for x in p['lines']), Z)
        ack = acks.get(pid)
        lots.append({'id': pid, 'year_id': r['year'], 'sha256': p['sha256'], 'entries': len(p['entry_hashes']), 'lines': len(p['lines']),
                     'debit': format(total, '.2f'), 'state': 'reconciled_attested' if ack else 'prepared_unconfirmed',
                     'next_action': 'retain_receipt_no_resend' if ack else 'verify_external_state_before_any_retry'})
    inbound = Counter()
    for rid, event in events.items():
        if event['company_id'] == cid and event['event']['system'] == 'sage':
            inbound[decisions[rid]['decision'] if rid in decisions else 'pending'] += 1
    mappings={k:v for r,m in packages.values() if r['company']==cid for k,v in m['accounts']}
    references=sorted([{'source_id':r['id'],'local_code':l.val(r,'code'),'external_code':mappings.get(r['id'])} for k,r in rec.values() if k==l.ACCOUNT and l.active(r) and r['company']==cid], key=lambda x:(str(x['local_code']),x['source_id']))
    return {'years': sorted(years,key=lambda x:x['id']), 'lots': lots,
            'account_references': references[:MAX_ACCOUNTS], 'account_reference_count':len(references),
            'balance_csv_columns': balance_csv.COLUMNS,
            'target_dossier': targets.get(cid) or dossiers.get((cid,'sage')),
            'inbound_reference_events': {k: inbound[k] for k in ('pending','attest_match','reject')},
            'native_connector_active': False, 'official_posting': False,
            'note': 'Lots prepares ne prouvent pas une transmission. Ne jamais reemettre sans verification externe.'}


def return_preview(rec, cid, actor, req):
    packages, acks, _, _, used = registry(rec)
    if req.package_id not in packages or packages[req.package_id][0]['company'] != cid:
        l.fail('Lot introuvable.',404)
    _, pkg = packages[req.package_id]
    if req.package_id in acks:
        l.fail('Lot deja rapproche : aucune nouvelle emission.',409)
    if pkg['actor_id'] == actor:
        l.fail('Controleur distinct du preparateur requis.',403)
    if req.package_sha256 != pkg['sha256']:
        l.fail('Empreinte de lot obsolete ou incorrecte.',409)
    expected = {x['source_line_id']:x for x in pkg['lines']}
    seen = set(); external_lines = set(); source_entries = {}; external_entries = {}; issues = []
    def add(code, sid, field=None):
        issues.append({'code':code,'source_line_id':sid,'field':field})
    for line in req.lines:
        x = line.model_dump(); sid = x['source_line_id']; y = expected.get(sid)
        if sid in seen:
            add('duplicate_source_line',sid)
        seen.add(sid)
        if not y:
            add('unknown_source_line',sid)
            continue
        for field in ('debit','credit'):
            try: x[field] = l.fmt(l.amount(x[field]))
            except HTTPException: add('invalid_amount',sid,field)
        for field in RETURN_FIELDS:
            if x[field] != y[field]: add('field_mismatch',sid,field)
        src, ext = y['source_entry_id'], x['external_entry_id']
        key = (ext,x['external_line_id'])
        if key in external_lines: add('duplicate_external_line',sid)
        external_lines.add(key)
        if source_entries.setdefault(src,ext)!=ext or external_entries.setdefault(ext,src)!=src:
            add('ambiguous_entry_mapping',sid)
        if (cid,pkg['target_dossier'],ext) in used: add('external_entry_already_used',sid)
    for sid in sorted(set(expected)-seen): add('missing_source_line',sid)
    # The original reconciliation service remains the authoritative validator.
    if not issues:
        sx.check_return(pkg,[x.model_dump() for x in req.lines])
    return evidence_digest({'revision':req.revision,'package_id':req.package_id,'package_sha256':pkg['sha256'],
                            'ready_for_independent_attestation':not issues,'issue_count':len(issues),'issues':issues[:2000],
                            'issues_truncated':len(issues)>2000,'expected_lines':len(expected),'received_lines':len(req.lines),
                            'received_sha256':sx.digest([x.model_dump() for x in req.lines]),'saved':False,'official_posting':False,
                            'next_action':'review_and_attest_using_existing_endpoint' if not issues else 'investigate_external_state_do_not_resend'})


def _balance_dates(rec, cid, req):
    co=l.row(l.COMPANY,rec,cid,cid); fy=l.row(l.FY,rec,req.year_id,cid); p=l.row(l.PERIOD,rec,req.period_id,cid,req.year_id)
    ys,ye,ps,pe=map(l.iso,(l.val(fy,'start_date'),l.val(fy,'end_date'),l.val(p,'start_date'),l.val(p,'end_date')))
    if not all((ys,ye,ps,pe)) or not ys==ps<=pe<=ye or l.val(p,'fiscal_year_id')!=fy['id'] or l.val(co,'currency_code')!='MAD':
        l.fail('Periode cumulative de l exercice et devise MAD requises.')
    return fy, ps, pe


def balance_preview(rec, cid, req):
    fy,ps,pe = _balance_dates(rec, cid, req)
    if not l.text(req.mapping_reference,500) or not l.text(req.evidence_reference,500): l.fail('Justificatifs obligatoires.')
    from .accounting_reference import require_general_model
    require_general_model(rec,cid,fy['id'],ps,pe)
    packages,acks,reserved,targets,_=registry(rec)
    destination(rec,cid,targets,req.target_dossier)
    historical = {k:v for r,m in packages.values() if r['company']==cid for k,v in m['accounts']}
    proposed = {}
    for x in req.accounts:
        l.row(l.ACCOUNT,rec,x.source_id,cid)
        if x.source_id in proposed or historical.get(x.source_id,x.external_code)!=x.external_code:
            l.fail('Mapping duplique ou historique modifie.',409)
        proposed[x.source_id]=x.external_code
    mapping={**historical,**proposed}
    if len(set(mapping.values()))!=len(mapping): l.fail('Mapping compte un a un obligatoire.',409)
    external = {}
    for x in req.lines:
        if x.external_code in external: l.fail('Compte externe duplique.',409)
        vals=[Decimal(getattr(x,k)) for k in FIELDS]
        od,oc,md,mc,cd,cc=vals
        if (od and oc) or (cd and cc) or od-oc+md-mc!=cd-cc:
            l.fail('Balance externe : solde initial/final net ou equation invalide.')
        external[x.external_code]=vals
    # Independent coverage is a declaration, not inferred from matching totals.
    blockers=[]
    if not req.confirm_independent or not req.confirm_coverage: blockers.append('coverage_or_independence_not_confirmed')
    es,ls=l.group(rec); local=defaultdict(lambda:[Z]*4); pending=posted=legacy=unconfirmed=0
    evidence=[]
    attested={eid for pid,(r,m) in packages.items() if pid in acks and r['company']==cid for eid in m['entry_hashes']}
    for eid,e in sorted(es.items()):
        if e['company']!=cid or e['year']!=fy['id']: continue
        dt=l.iso(l.val(e,'accounting_date'))
        if dt and dt>pe: continue
        _,opening,_=l.validate_entry(rec,e,ls[eid]); evidence.append([eid,sx.hash_entry(e,ls[eid])])
        if e['status']!='approved': pending+=1; continue
        posted+=1
        for line in ls[eid]:
            b=local[l.val(line,'account_id')];i=0 if opening else 2
            b[i]+=l.amount(l.val(line,'debit'));b[i+1]+=l.amount(l.val(line,'credit'))
        if eid not in attested: unconfirmed+=1
    for _,(code,r) in rec.items():
        if not l.active(r) or r.get('company')!=cid or r.get('year')!=fy['id']: continue
        if code==l.ENTRY and not l.managed(r):
            dt=l.iso(l.val(r,'accounting_date'))
            if dt is None or dt<=pe: legacy+=1
        elif code==l.LINE and l.sid(l.val(r,'entry_id')) not in es:
            parent=rec.get(l.sid(l.val(r,'entry_id')));dt=l.iso(l.val(parent[1],'accounting_date')) if parent and parent[0]==l.ENTRY else None
            if dt is None or dt<=pe: legacy+=1
    if len(local)>MAX_ACCOUNTS: l.fail('Balance locale superieure a 2000 comptes.',413)
    if not posted: blockers.append('no_posted_entries')
    if pending: blockers.append('pending_local_entries')
    if legacy: blockers.append('uncontrolled_history')
    rows=[]; consumed=set(); local_total=[Z]*6; external_total=[Z]*6
    local_codes=Counter(l.val(r,'code') for k,r in rec.values() if k==l.ACCOUNT and l.active(r) and r['company']==cid)
    for aid,(od,oc,md,mc) in sorted(local.items()):
        a=l.row(l.ACCOUNT,rec,aid,cid); code=l.val(a,'code'); ext=mapping.get(aid)
        op=od-oc; cl=op+md-mc; vals=[max(op,Z),max(-op,Z),md,mc,max(cl,Z),max(-cl,Z)]
        local_total=[x+y for x,y in zip(local_total,vals)]
        remote=external.get(ext); gap=[x-y for x,y in zip(vals,remote)] if remote is not None else None
        if remote is not None: consumed.add(ext)
        state='unmapped_local' if ext is None else 'missing_external' if remote is None else 'match' if not any(gap) else 'gap'
        if local_codes[code]!=1: state='ambiguous_local_code'
        rows.append({'account_id':aid,'local_code':code,'external_code':ext,'state':state,'local':decimal_dict(vals),
                     'external':decimal_dict(remote) if remote is not None else None,'difference':decimal_dict(gap) if gap is not None else None})
    for code,vals in sorted(external.items()):
        external_total=[x+y for x,y in zip(external_total,vals)]
        if code not in consumed:
            rows.append({'account_id':None,'local_code':None,'external_code':code,'state':'external_only','local':None,'external':decimal_dict(vals),'difference':None})
    if any(external_total[i]!=external_total[i+1] for i in (0,2,4)): blockers.append('external_balance_unbalanced')
    if any(local_total[i]!=local_total[i+1] for i in (0,2,4)): blockers.append('local_balance_unbalanced')
    if any(r['state']!='match' for r in rows): blockers.append('unmatched_accounts_or_amounts')
    result={'revision':req.revision,'company_id':cid,'year_id':req.year_id,'period_id':req.period_id,'target_dossier':req.target_dossier,
            'currency':'MAD','start':str(ps),'end':str(pe),'mapping_reference':req.mapping_reference,'evidence_reference':req.evidence_reference,
            'posted_entries':posted,'pending_entries':pending,'uncontrolled_records':legacy,'posted_not_attested_in_sage':unconfirmed,
            'rows':rows,'local_totals':decimal_dict(local_total),'external_totals':decimal_dict(external_total),'blockers':blockers,
            'match_on_declared_scope':not blockers,'source_sha256':sx.digest(evidence),'request_sha256':sx.digest(req.model_dump()),
            'saved':False,'official_posting':False,'note':'Rapprochement indicatif; ni preuve de transfert, ni certification, ni ecriture automatique. Les absences ne valent pas zero.'}
    return evidence_digest(result)


@router.get('/workspaces/{wid}/sage-exchange/supervision')
def get_supervision(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);sx.permission(conn,wid,user,role)
        return {'revision':sp['revision'],**overview(c.record_map(json.loads(sp['state'])),sp['company_id'])}


@router.post('/workspaces/{wid}/sage-exchange/return-preview',dependencies=[Depends(c.write_guard)])
def preview_return(wid:str,req:ReturnPreview,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);sx.permission(conn,wid,user,role,True)
        return return_preview(rec,sp['company_id'],user['id'],req)


def _journal_balance(rec, cid, body):
    """Build an independent trial balance without entering the import workflow."""
    fy, start, end = _balance_dates(rec, cid, body)
    if not body.opening_code.strip() or body.opening_code != body.opening_code.strip():
        l.fail('Vérifiez le code du journal d’ouverture.')
    try:
        raw = base64.b64decode(body.journal_base64, validate=True)
    except ValueError:
        l.fail('Fichier tabulé illisible.')
    detail = []
    info, accounts = sage_intake.parse(raw, body.encoding, start, end, body.opening_code, detail)
    if not info['eligible']:
        issue = info['issues'][0]
        where = f"Ligne {issue['line']}" if issue['line'] else 'Journal'
        l.fail(f"{where} — {issue['code']}. Consultez les contrôles dans Import Sage.")
    if info['missing_piece'] or info['unbalanced_piece_groups']:
        l.fail(f"Pièces manquantes sur {info['missing_piece']} lignes. "
               f"Groupes déséquilibrés — {info['unbalanced_piece_groups']}. "
               "Vérifiez les références dans Import Sage.")
    for form, row in rec.values():
        if form=='imports.batch' and row.get('company')==cid and row.get('year')==fy['id']:
            if (sage_intake.receipt(row) or {}).get('sha256')==info['sha256']:
                l.fail('Ce fichier a déjà été importé dans cet exercice. Utilisez une extraction indépendante.',409)
    # Check each posting in ten-thousandths. Fractions can cancel in a total.
    for item in detail:
        if not re.fullmatch('[0-9]{10}', item['account_code']):
            l.fail(f"Ligne {item['source_line']} — compte de dix chiffres requis.")
        if item['debit'] % 100 or item['credit'] % 100:
            l.fail(f"Ligne {item['source_line']} — fraction de centime. Aucun arrondi automatique.")
    lines = [dict(external_code=a['account_code'], **{k:format(Decimal(a[k]),'.2f') for k in FIELDS})
             for a in accounts]
    source = {k:info[k] for k in ('encoding','opening_code','lines','accounts','opening_lines',
                                  'piece_groups','first_date','last_date','blank_reported_balance')}
    return detail, lines, dict(input_format='sage_i7_tsv', file_sha256=info['sha256'],
                       input_rows=info['lines'], journal_source=source)


def _compare_pieces(rec,cid,body,report,detail):
    """Compare multisets, preserving split lines, reversals and opening movements."""
    packages,*_=registry(rec)
    journals={k:v for r,m in packages.values() if r['company']==cid for k,v in m['journals']}
    proposed=set()
    for pair in body.journals:
        l.row(l.JOURNAL,rec,pair.source_id,cid)
        if pair.source_id in proposed or journals.get(pair.source_id,pair.external_code)!=pair.external_code:
            l.fail('Journal dupliqué ou correspondance historique modifiée.',409)
        journals[pair.source_id]=pair.external_code
        proposed.add(pair.source_id)
    if len(set(journals.values()))!=len(journals):
        l.fail('Chaque journal doit posséder un code externe distinct.',409)
    accounts={r['account_id']:r['external_code'] for r in report['rows'] if r['account_id']}
    local,external=Counter(),Counter()
    entries,lines=l.group(rec)
    missing=set()
    unresolved=0
    for eid,entry in sorted(entries.items()):
        if (entry['company']!=cid or entry['year']!=body.year_id or entry['status']!='approved'
                or l.val(entry,'accounting_date')>report['end']):
            continue
        _,opening,_=l.validate_entry(rec,entry,lines[eid])
        jid=l.val(entry,'journal_id')
        journal=journals.get(jid)
        piece=l.val(entry,'piece_reference')
        if not journal:missing.add(jid)
        for line in lines[eid]:
            account=accounts.get(l.val(line,'account_id'))
            if not journal or not account or not l.text(piece,500):
                unresolved+=1
                continue
            key=(l.val(entry,'accounting_date'),journal,piece,account,opening,
                 l.amount(l.val(line,'debit')),l.amount(l.val(line,'credit')))
            local[key]+=1
    for item in detail:
        if not l.text(item['piece'],500) or not l.text(item['journal'],40):
            l.fail('Référence de pièce ou journal illisible pour le contrôle détaillé.')
        key=(item['date'],item['journal'],item['piece'],item['account_code'],
             item['journal'].upper()==body.opening_code.upper(),
             Decimal(item['debit'])/10000,Decimal(item['credit'])/10000)
        external[key]+=1
    gaps=[]
    for key in sorted(local.keys()|external.keys()):
        if local[key]==external[key]:continue
        day,journal,piece,account,opening,debit,credit=key
        gaps.append(dict(date=day,journal=journal,piece=piece,account=account,opening=opening,
            debit=format(debit,'.2f'),credit=format(credit,'.2f'),
            local_count=local[key],external_count=external[key]))
    if unresolved:report['blockers'].append('unresolved_piece_lines')
    if gaps:report['blockers'].append('piece_differences')
    report['match_on_declared_scope']=not report['blockers']
    report['piece_check']=dict(matched_lines=sum((local&external).values()),
        local_only=sum((local-external).values()),external_only=sum((external-local).values()),
        unresolved=unresolved,missing_journals=sorted(missing),gap_count=len(gaps),
        gaps_sha256=sx.digest(gaps),preview=gaps[:50],
        journals=[dict(source_id=k,external_code=v) for k,v in sorted(journals.items())])
    return gaps


def _balance_report(rec, cid, body, *, export_gaps=None):
    if isinstance(body, BalancePreview):
        return balance_preview(rec, cid, body)
    if isinstance(body, JournalFile):
        if body.journals and not body.compare_pieces:l.fail('Activez la comparaison par pièce.')
        detail, lines, source = _journal_balance(rec, cid, body)
    else:
        try:
            lines, file_hash = balance_csv.parse(body.csv_base64, MAX_ACCOUNTS)
        except balance_csv.BalanceError as exc:
            l.fail(str(exc), exc.status)
        source = dict(input_format='csv_10_utf8', file_sha256=file_hash, input_rows=len(lines))
    scope = body.model_dump(include=set(BalanceScope.model_fields))
    if any(not re.fullmatch('[0-9]{10}', x.external_code) for x in body.accounts):
        l.fail('Le fichier exige des correspondances à dix chiffres.')
    added = []
    if body.confirm_identical_codes:
        packages, *_ = registry(rec)
        existing = {k:v for r,m in packages.values() if r['company']==cid for k,v in m['accounts']}
        existing.update((x.source_id,x.external_code) for x in body.accounts)
        occupied = set(existing.values())
        codes = defaultdict(list)
        for form,row in rec.values():
            if form==l.ACCOUNT and row.get('company')==cid and l.active(row):
                codes[l.val(row,'code')].append(row['id'])
        for line in lines:
            code = line['external_code']
            # No padding, numerical coercion, inference from labels or change
            # to an already declared pair. Ambiguity never creates a mapping.
            if code in occupied or len(codes[code]) != 1 or codes[code][0] in existing:
                continue
            added.append(dict(source_id=codes[code][0], external_code=code))
        if len(scope['accounts']) + len(added) > MAX_ACCOUNTS:
            l.fail('Trop de correspondances pour cette balance.',413)
        scope['accounts'].extend(added)
    request = BalancePreview(**scope, lines=lines)
    result = balance_preview(rec, cid, request)
    result.pop('sha256')
    result.update(**source,
                  identical_codes_confirmed=body.confirm_identical_codes,
                  identical_pairs=added)
    if isinstance(body,JournalFile) and body.compare_pieces:
        gaps=_compare_pieces(rec,cid,body,result,detail)
        if export_gaps is not None:export_gaps.extend(gaps)
    return evidence_digest(result)


def _checked_balance(wid, req, request, user, *, export_gaps=None):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request)
        sx.permission(conn,wid,user,role,True)
        return _balance_report(rec,sp['company_id'],req,export_gaps=export_gaps)


@router.post('/workspaces/{wid}/sage-exchange/balance-preview',dependencies=[Depends(c.write_guard)])
def preview_balance(wid:str,req:BalanceInput,request:HttpRequest,response:Response,
                    user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    return _checked_balance(wid,req,request,user)


@router.post('/workspaces/{wid}/sage-exchange/balance-export',dependencies=[Depends(c.write_guard)])
def export_balance(wid:str,req:BalanceExport,request:HttpRequest,user=Depends(c.require_user)):
    from .review_exports import balance_download
    gaps=[]
    result = _checked_balance(wid,req.selection,request,user,export_gaps=gaps)
    if req.report_sha256 != result['sha256']:
        l.fail('La comparaison a changé. Recalculez les écarts.',409)
    return balance_download(wid,result,req.format,piece_gaps=gaps)


def file_preview(rec,cid,actor,req):
    rows,file_hash=parse_return_file(req.file_text)
    scope=ReturnPreview(revision=req.revision,package_id=req.package_id,package_sha256=req.package_sha256,lines=rows)
    report=return_preview(rec,cid,actor,scope)
    report.pop('sha256')
    report.update(return_format='neutral-csv-v1',text_sha256=file_hash)
    # Bind the diagnostic to the reviewer, exact text, lot and workspace revision.
    report['preview_sha256']=sx.digest({'actor_id':actor,'report':report})
    return report,rows


@router.post('/workspaces/{wid}/sage-exchange/return-file-preview',dependencies=[Depends(c.write_guard)])
def preview_return_file(wid:str,req:ReturnFilePreview,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);sx.permission(conn,wid,user,role,True)
        report,_=file_preview(rec,sp['company_id'],user['id'],req)
        return report


@router.post('/workspaces/{wid}/sage-exchange/return-file-reconcile',dependencies=[Depends(c.write_guard)])
def reconcile_return_file(wid:str,req:ReturnFileCommit,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);sx.permission(conn,wid,user,role,True)
        report,rows=file_preview(rec,sp['company_id'],user['id'],req)
        if not report['ready_for_independent_attestation'] or report['preview_sha256']!=req.preview_sha256:
            l.fail('Retour divergent ou apercu obsolete : refaire le diagnostic.',409)
        body=sx.Reconcile(revision=req.revision,package_id=req.package_id,package_sha256=req.package_sha256,
                          evidence_reference=req.evidence_reference,confirm_independent_return=req.confirm_independent_return,lines=rows)
        return sx.reconcile_locked(conn,sp,role,user,state,rec,body,file_sha256=report['text_sha256'])
