"""RC32.2E: annual reconciliation of explicit RC27.5 accounting adjustments.
No inference from analytical adjustments, manual postings or source balances.
"""
from collections import defaultdict
from . import accounting_ledger as l, closing_operations as op, statement_builder as s

METHOD = 'comptable_debit_positif'


def scoped_sources(rec, cid, year):
    return sorted((r for code, r in rec.values() if code == op.ADJ and l.active(r)
                   and r.get('company') == cid and r.get('year') == year), key=lambda r:r['id'])


def source_seal(rec, cid, year):
    # New locks protect explicit adjustment sources, not unrelated analytical adjustments.
    return s.digest([r for r in scoped_sources(rec, cid, year) if l.val(r, 'method') == METHOD])


def report(rec, cid, year):
    sources = scoped_sources(rec, cid, year)
    fy = l.row(l.FY, rec, year, cid)
    start, end = l.iso(l.val(fy, 'start_date')), l.iso(l.val(fy, 'end_date'))
    entries, lines = l.group(rec)
    linked, reversals = defaultdict(list), defaultdict(list)
    for e in entries.values():
        if e.get('company') != cid or e.get('year') != year:
            continue
        m = e.get(op.MARK)
        if isinstance(m, dict) and m.get('kind') == 'adjustment':
            linked[m.get('source_id')].append(e)
        if e.get('ledger_reversal_of'):
            reversals[e['ledger_reversal_of']].append(e)
    rows = []
    def result(src, state, message, delta=None, es=()):
        rows.append({'source_id':src['id'], 'account_id':l.val(src,'account_id'),
                     'source_status':src['status'], 'delta':s.fmt(delta), 'state':state,
                     'entry_ids':sorted(e['id'] for e in es), 'message':message})
    for src in sources:
        es = linked.pop(src['id'], [])
        if l.val(src, 'method') != METHOD:
            result(src, 'invalid' if es else 'out_of_scope',
                   'Proposition liee a une source non comptable.' if es else 'Methode hors perimetre du moteur RC27.5.', es=es)
            continue
        delta = None
        try:
            p = l.row(l.PERIOD, rec, l.val(src,'period_id'), cid, year)
            ps, pe = l.iso(l.val(p,'start_date')), l.iso(l.val(p,'end_date'))
            if not all((start,end,ps,pe)) or not start <= ps <= pe <= end or l.val(p,'fiscal_year_id') != year:
                l.fail('Periode source incoherente.')
            account = l.row(l.ACCOUNT, rec, l.val(src,'account_id'), cid)
            delta = op.signed(l.val(src,'adjusted_amount')) - op.signed(l.val(src,'original_amount'))
            l.amount(str(abs(delta)))
            if not l.text(l.val(src,'reason'),1000) or (l.val(src,'delta') not in (None,'') and op.signed(l.val(src,'delta')) != delta):
                l.fail('Delta ou justification source incoherent.')
            if src['status'] != 'approved':
                result(src,'source_pending','Source comptable non approuvee.',delta,es);continue
            if len(es)>1 or (not delta and es):
                result(src,'invalid','Nombre de propositions incompatible avec le delta.',delta,es);continue
            if not delta:
                result(src,'zero','Ajustement approuve sans mouvement requis.',delta);continue
            if not es:
                result(src,'missing','Aucune proposition controlee active. Rapprochement requis.',delta);continue
            e=es[0];m=e[op.MARK];cfg=m['configuration']
            req=op.Request(revision=0,**cfg)
            other=l.row(l.ACCOUNT,rec,req.counterpart_account_id,cid)
            if (req.kind!='adjustment' or req.source_id!=src['id'] or req.year_id!=year or req.period_id!=p['id'] or
                req.adjustment_type not in op.KINDS or not req.confirm_documented or not req.confirm_no_sage_duplicate or
                req.confirm_postclosing or other['id']==account['id'] or
                m.get('schema')!=op.ENGINE or m.get('sha256')!=s.digest({k:v for k,v in m.items() if k!='sha256'}) or
                m.get('source_sha256')!=s.digest({'adjustment':src,'accounts':[account,other]}) or
                any(l.val(e,k)!=getattr(req,k) for k in ('period_id','journal_id','accounting_date','entry_number','piece_reference'))):
                l.fail('Provenance ou source modifiee.')
            j,opening,_=l.validate_entry(rec,e,lines[e['id']]);ls=lines[e['id']]
            net={l.val(x,'account_id'):l.amount(l.val(x,'debit'))-l.amount(l.val(x,'credit')) for x in ls}
            if opening or l.val(j,'journal_type')!='general' or len(ls)!=2 or net!={account['id']:delta,other['id']:-delta} or any(l.val(x,k) for x in ls for k in l.AXES):
                l.fail('Lignes comptables incompatibles avec la source.')
            if e['status']!='approved':
                result(src,'entry_pending','Proposition non approuvee.',delta,es);continue
            rev=reversals.get(e['id'],[])
            if rev:
                result(src,'reversed' if any(x['status']=='approved' for x in rev) else 'reversal_pending',
                       'Contrepassation du meme exercice : rapprochement requis.',delta,es+rev);continue
            result(src,'matched','Source et proposition approuvee concordantes.',delta,es)
        except (l.HTTPException,ValueError,TypeError,KeyError,ArithmeticError):
            result(src,'invalid','Source, preuve ou lignes incoherentes : rapprochement requis.',delta,es)
    # Active proposals cannot disappear merely because their source was retired.
    for sid,es in sorted(linked.items(),key=lambda x:str(x[0])):
        rows.append({'source_id':sid,'account_id':None,'source_status':None,'delta':None,'state':'orphan','entry_ids':sorted(e['id'] for e in es),'message':'Source active absente du perimetre annuel.'})
    safe={'matched','zero','out_of_scope'}
    counts={k:sum(r['state']==k for r in rows) for k in sorted({r['state'] for r in rows})}
    return {'rows':rows,'counts':counts,'blocking_count':sum(r['state'] not in safe for r in rows),
            'source_sha256':source_seal(rec,cid,year),
            'scope':'Ajustements explicites RC27.5, contrepassations du meme exercice. Hors perimetre distinct; ni exhaustivite des regularisations ni rapprochement Sage.'}
