"""V4 controlled distribution of Sage source groups into existing journal drafts.
No inferred invoices, bank statement lines, fiscal declarations or official postings.
"""
from collections import Counter, defaultdict
import re
from hashlib import sha256
from . import accounting_ledger as ledger
from . import collaboration as c

# One atomic workspace revision. The independent 24 MiB workspace guard still
# applies and is checked before any persistence, including on balance recovery.
MAX_DETAIL_LINES = 10000
MAX_GROUP_LINES = ledger.SAGE_LINE_LIMIT
MAX_ENTRIES = 1000


def journal_digest(entry, lines):
    """Freeze source fields, not workflow timestamps, status or retirement flags."""
    header={k:v for k,v in entry['values'].items() if k!='posting_state'}
    return sha256(c.dumps({'entry':header,'source':entry['sage_source'],
        'lines':[{'id':r['id'],'values':r['values'],'account_code':r['ledger_account_code'],'account_name':r['ledger_account_name']} for r in sorted(lines,key=lambda r:r['values']['line_number'])]}).encode()).hexdigest()


def diagnose(source, preview_limit=100, *, collect=None):
    """Report parsed lines, independently of the capped list of import blockers."""
    from .sage_intake import dec
    if type(preview_limit) is not int or not 0 <= preview_limit <= 100:
        raise ValueError('Invalid diagnostic preview length')
    groups = defaultdict(list)
    missing = []
    counts = dict(missing_piece_lines=0, imbalanced_groups=0,
                  single_account_groups=0, single_line_groups=0)
    for row in source:
        if not row['piece']:
            counts['missing_piece_lines'] += 1
            if len(missing) < preview_limit:
                missing.append({k: row[k] for k in ('source_line', 'date', 'journal')})
        else:
            groups[row['date'], row['journal'], row['piece']].append(row)
    preview = []
    anomalies = 0
    for (day, journal, piece), rows in sorted(groups.items()):
        debit = sum(r['debit'] for r in rows)
        credit = sum(r['credit'] for r in rows)
        accounts = len({r['account_code'] for r in rows})
        flags = [key for key, matches in (
            ('imbalanced_groups', debit != credit),
            ('single_account_groups', accounts == 1),
            ('single_line_groups', len(rows) == 1)) if matches]
        if not flags:
            continue
        anomalies += 1
        for flag in flags:
            counts[flag] += 1
        if len(preview) < preview_limit or collect is not None:
            item = dict(date=day, journal=journal, piece=piece, flags=flags,
                        account_count=accounts, line_count=len(rows),
                        source_lines=sorted(r['source_line'] for r in rows),
                        debit=dec(debit), credit=dec(credit), gap=dec(debit-credit))
            if len(preview) < preview_limit:
                preview.append(item)
            if collect is not None:
                collect(item)
    return dict(counts=counts, referenced_groups=len(groups),
                anomalous_referenced_groups=anomalies, group_preview=preview,
                omitted_anomalous_groups=anomalies-len(preview), missing_piece_preview=missing,
                omitted_missing_piece_lines=counts['missing_piece_lines']-len(missing))


def plan(state, summary, balance, source, *, with_diagnostic=False):
    from . import sage_reconciliation
    from .sage_intake import active, receipt, FIELDS
    co = active(state, 'core.company')[0]
    cid, year = co['id'], summary['year_id']
    issues = []
    issue_counts = Counter()
    def issue(code, detail):
        issue_counts[code] += 1
        if len(issues) < 100:
            issues.append({'code': code, 'detail': detail})
    same = [(r, m) for r in active(state, 'imports.batch') if (m:=receipt(r)) and m.get('sha256') == summary['sha256'] and r.get('year') == year]
    if summary.get('equivalent_export'):
        issue('EQUIVALENT_EXPORT', 'Journal identique sous un autre format. Reprendre le fichier original.')
    if summary.get('matching_only_change'):
        issue('MATCHING_ONLY_CHANGE', 'Seul le lettrage diffère. Utiliser le fichier original pour toute reprise détaillée.')
    recovery = None
    if same:
        if len(same) != 1 or same[0][1].get('journal_manifest'):
            issue('DUPLICATE_JOURNAL', 'Ce fichier a deja fait l’objet d’une reprise detaillee.')
        else:
            r, m = same[0]
            keys = ('period_id', 'period_start', 'period_end', 'currency', 'encoding', 'opening_code')
            if any(m.get(k) != summary.get(k) for k in keys):
                issue('RECEIPT_CONTEXT', 'Le contexte differe du premier import.')
            else:
                rec = c.record_map(state)
                sid = m['snapshot_id']; parent = rec.get(sid)
                old = {x['record_id']: x for x in m['lines_manifest']}
                current = {x['id']: x for x in active(state, 'accounting.balance_line') if x['values'].get('snapshot_id') == sid}
                if (not parent or parent[0] != 'accounting.balance_snapshot' or parent[1].get('deleted')
                    or parent[1]['values'].get('period_id') != summary['period_id'] or parent[1]['values'].get('revision') != m['new_version']
                    or set(old) != set(current)):
                    issue('RECEIPT_CHANGED', 'La balance initiale a change.')
                elif any(current[rid]['values'].get('account_id') != x['account_id'] or any(str(current[rid]['values'].get(k)) != x[k] for k in FIELDS)
                         or not rec.get(x['account_id']) or rec[x['account_id']][0] != 'accounting.account'
                         or rec[x['account_id']][1].get('deleted') or rec[x['account_id']][1]['values'].get('code') != x['account_code'] for rid,x in old.items()):
                    issue('RECEIPT_CHANGED', 'Les lignes ou comptes de la balance initiale ont change.')
                else:
                    recovery = r['id']
    if summary['blocking_counts'] or summary['invalid_accounts']:
        issue('SOURCE_INVALID', 'Corriger les anomalies de la source ou du plan.')
    if summary['currency'] != 'MAD':
        issue('CURRENCY', 'Journal controle disponible en MAD uniquement.')
    if len(source) > MAX_DETAIL_LINES:
        issue('DETAIL_LIMIT', f'La reprise detaillee accepte au maximum {MAX_DETAIL_LINES} lignes; balance seule possible.')
    for e in state['rows'].get(ledger.ENTRY, []):
        day = e['values'].get('accounting_date')
        if e.get('company') == cid and e.get('year') == year and not e.get('deleted') and isinstance(day,str) and summary['period_start'] <= day <= summary['period_end']:
            issue('OVERLAPPING_JOURNAL', 'Un journal existe deja dans ce perimetre; rapprocher avant toute reprise.'); break
    accounts = {r['values']['code']: r for r in active(state,ledger.ACCOUNT) if r.get('company') == cid and isinstance(r['values'].get('code'),str)}
    codes = set(accounts) | {x['account_code'] for x in balance}
    provisional_classes = []
    for x in balance:
        ac = x['account_code']; a = accounts.get(ac)
        if not re.fullmatch(r'[1-8][0-9]{3,15}',ac):
            issue('ACCOUNT_CODE', f'Compte incompatible avec le journal CGNC : {ac}'); continue
        if a and a['values'].get('account_class') not in (None,'',ac[0]):
            v=a['values']
            if a['status']=='draft' and v.get('source_type')=='import' and v.get('account_class')=='non_classe' and v.get('name')=='Compte provisoire '+ac and v.get('nature')=='other':
                provisional_classes.append(ac)
            else:issue('ACCOUNT_CLASS', f'Classe du compte {ac} a confirmer dans le plan comptable.')
        if any(isinstance(child,str) and child != ac and child.startswith(ac) for child in codes) or (a and any(r['values'].get('parent_id') == a['id'] for r in accounts.values())):
            issue('COLLECTIVE_ACCOUNT', f'Compte collectif non mouvementable : {ac}')
    existing = defaultdict(list)
    for j in active(state,ledger.JOURNAL):
        if j.get('company') == cid and isinstance(j['values'].get('code'),str):
            existing[j['values']['code']].append(j)
    # One blocking draft condition per proven journal/month. A monthly total
    # is not a missing voucher, and cannot be split into daily counterparties.
    monthly, central = sage_reconciliation.monthly_controls(summary, source)
    for check in monthly:
        issue('CENTRALIZED_JOURNAL',
              f'{check["month_end"]} / {check["journal"]} · centralisation rapprochée. '
              'Pour les brouillons, fournir un journal avec contrepartie par opération.')
    missing = {}; groups = defaultdict(list)
    for line in source:
        key = (line['date'],line['journal'],line['piece'])
        # Keep the original reference inventory even for a centralized journal.
        if line['piece']:
            groups[key].append(line)
        code=line['journal']; opening=code.upper()==summary['opening_code']
        closing_line = line['source_line'] in central and not line['piece']
        if (not ledger.valid_journal_code(code) or not (closing_line or ledger.text(line['piece'],120))
                or not ledger.text(line['label']) or len(line['matching_code'])>80):
            issue('GROUP_FIELDS',f'Champs incompatibles avec le journal controle, ligne {line["source_line"]}.')
        if line['debit'] % 100 or line['credit'] % 100 or (line['debit']>0)==(line['credit']>0):
            issue('JOURNAL_PRECISION',f'Ligne {line["source_line"]} : deux decimales exactes et un seul sens positif requis.')
        js=existing.get(code,[])
        if len(js)>1 or (js and (js[0]['values'].get('journal_type')=='opening' or code=='AN')!=opening):
            issue('JOURNAL_REFERENCE',f'Journal {code} ambigu ou incompatible avec le report a nouveau.')
        if not js:
            if code=='AN' and not opening:issue('JOURNAL_REFERENCE','AN est reserve aux reports a nouveau.')
            missing[code]='opening' if opening else 'general'
        if opening and line['account_code'][0] not in '12345':
            issue('OPENING_ACCOUNT',f'Compte de resultat dans les a-nouveaux : {line["account_code"]}')
    if len(groups)>MAX_ENTRIES:issue('ENTRY_LIMIT',f'Plus de {MAX_ENTRIES} groupes; reprise detaillee bloquee.')
    for (day,j,piece),ls in groups.items():
        if len(ls) > MAX_GROUP_LINES:
            issue('GROUP_SIZE_LIMIT', f'{day} / {j} / {piece or "sans pièce"} · {len(ls)} lignes. Vérifier les références dans Sage avant de réimporter.')
        if ls[0]['source_line'] in central:
            continue
        if len(ls)<2 or len({x['account_code'] for x in ls})<2 or sum(x['debit']-x['credit'] for x in ls)!=0:
            issue('UNBALANCED_GROUP',f'Groupe {day} / {j} / {piece or "sans piece"} non equilibrable ou incomplet.')
    result = {'eligible':bool(groups) and not issues, 'issues':issues,
            'max_detail_lines':MAX_DETAIL_LINES, 'max_group_lines':MAX_GROUP_LINES,
            'issue_counts':dict(issue_counts), 'omitted_issue_count':sum(issue_counts.values())-len(issues),
            'entries':len(groups),'lines':len(source),'missing_journals':sorted(missing),'journal_types':missing,'recovery_batch_id':recovery,'provisional_classes':provisional_classes}
    if with_diagnostic:
        anomalies = []
        result['group_diagnostic'] = diagnose(source, collect=anomalies.append)
        result['reconciliation'] = sage_reconciliation.preview(summary, source, anomalies, (monthly, central))
    return result, groups


def materialize(state, summary, distribution, groups, batch_id, *, period_by_group=None):
    from .sage_intake import active, new_row, dec
    cid=active(state,'core.company')[0]['id']; y=summary['year_id']; p=summary['period_id']
    journals={r['values']['code']:r['id'] for r in active(state,ledger.JOURNAL) if isinstance(r['values'].get('code'),str)}
    # Only exact legacy provisional draft accounts, explicitly authorized by caller.
    for r in active(state,ledger.ACCOUNT):
        code=r['values'].get('code')
        if code in distribution['provisional_classes']:
            r['values']['account_class']=code[0];ledger.touch(r)
    for code,kind in distribution['journal_types'].items():
        r=new_row(cid,'',{'code':code,'name':'Sage - '+code,'journal_type':kind,'source_type':'import'})
        state['rows'].setdefault(ledger.JOURNAL,[]).append(r);journals[code]=r['id']
    accounts={r['values']['code']:r['id'] for r in active(state,ledger.ACCOUNT) if isinstance(r['values'].get('code'),str)}
    rec=c.record_map(state); manifests=[]
    for i,((day,j,piece),lines) in enumerate(sorted(groups.items()),1):
        entry_period=p if period_by_group is None else period_by_group[(day,j,piece)]
        body=ledger.SageEntryInput(revision=summary['workspace_revision'],year_id=y,period_id=entry_period,journal_id=journals[j],accounting_date=day,
            piece_reference=piece,entry_number=f'SAGE-{summary["sha256"][:16]}-{i:05d}',label=lines[0]['label'],
            lines=[ledger.EntryLine(account_id=accounts[x['account_code']],label=x['label'],debit=dec(x['debit']),credit=dec(x['credit']),matching_code=x['matching_code']) for x in lines])
        entry=ledger.build_entry(state,rec,cid,body);entry['values']['source_type']='import'
        entry['sage_source']={'batch_id':batch_id,'sha256':summary['sha256'],'source_lines':[x['source_line'] for x in lines]}
        children=state['rows'][ledger.LINE][-len(lines):]
        for row in children:row['values']['source_type']='import'
        manifests.append({'entry_id':entry['id'],'line_ids':[r['id'] for r in children],'source_lines':[x['source_line'] for x in lines],'date':day,'journal':j,'piece':piece,'integrity_sha256':journal_digest(entry,children)})
        if period_by_group is not None:manifests[-1]['period_id']=entry_period
    return manifests
