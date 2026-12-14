"""Exact RC15 financial calculations, with an explicit statement layout.
No database, HTTP, source verification or authorization in the domain.
"""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

Q=Decimal('0.0001')

class AnalysisError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def fail(message, status=422):
    raise AnalysisError(message, status)


def fmt(v):
    if v is None:return None
    n=v.quantize(Q,rounding=ROUND_HALF_UP)
    return format(n if n else Decimal('0').quantize(Q),'f')

def round_exact(value):
    """Round a rational value to four decimals, half away from zero."""
    if value is None:return None
    x=Fraction(value);q,r=divmod(abs(x.numerator)*10000,x.denominator)
    if r*2>=x.denominator:q+=1
    return ('-' if x<0 and q else '')+str(q//10000)+'.'+str(q%10000).zfill(4)

def exact_value(row):
    n=Fraction(row['numerator']);d=row['denominator']
    return n if d is None else n/Fraction(d)*row['multiplier'] if Fraction(d)>0 else None

def calculation(num,den=None,multiplier=1):
    result={'numerator':format(num,'f'),'denominator':None if den is None else format(den,'f'),'multiplier':multiplier}
    result['value']=round_exact(exact_value(result))
    return result

def compare(current,previous):
    a,_,aa=current;b,_,ba=previous
    reasons=[]
    if a['company_id']!=b['company_id'] or a['currency']!=b['currency']:reasons.append('Société ou devise différente.')
    if b['period_end']>=a['period_start']:reasons.append('Période précédente non antérieure et distincte.')
    if a['full_year']!=b['full_year'] or a['period_start'][5:]!=b['period_start'][5:] or a['period_end'][5:]!=b['period_end'][5:]:reasons.append('Périodes non comparables (annuel/intermédiaire ou dates différentes).')
    x={r['account_code']:r['bucket'] for r in aa};y={r['account_code']:r['bucket'] for r in ba};changes=sorted(k for k in x.keys()&y.keys() if x[k]!=y[k]);added=sorted(x.keys()-y.keys());removed=sorted(y.keys()-x.keys())
    if changes:reasons.append('Affectations de comptes modifiées : retraitement comparatif requis.')
    return dict(eligible=not reasons,reasons=reasons,mapping_changed=changes,accounts_added=added,accounts_removed=removed,note='Même société et devise, dates homologues et classification commune. Les changements de périmètre et de méthode restent à vérifier par l’analyste.')

def compare_annual(new,old):
    comp=compare(new,old)
    consecutive=date.fromisoformat(new[0]['period_start'])-date.fromisoformat(old[0]['period_end'])==timedelta(days=1)
    if not consecutive:
        comp['eligible']=False;comp['reasons'].append('Exercices non consecutifs : variation annuelle suspendue.')
    changed=set(comp['accounts_added'])|set(comp['accounts_removed'])
    comp.update(consecutive=consecutive,scope_changed=bool(changed),changed_buckets=sorted({a['bucket'] for a in new[2]+old[2] if a['account_code'] in changed}))
    return comp


def build_rules(B, DERIVED):
    """Use the caller-supplied RC15 mapping; keep one source of taxonomy."""
    def buckets(keys):
        out=set()
        for key in keys:
            if key in B:out.add(key)
            elif key in DERIVED:out.update(buckets(DERIVED[key]))
            elif key in B.values():out.add(next(k for k,v in B.items() if v==key))
            else:raise ValueError('Unknown dependency '+key)
        return sorted(out)

    def metrics(statements):
        v={x['line_code']:Decimal(x['amount']) for x in statements};out=[]
        def get(k):return v[B.get(k,k)]
        def emit(key,label,group,unit,formula,keys,num,reason=None,den=None):
            out.append(dict(code=key,label=label,group=group,unit=unit,formula=formula,source_lines=[B.get(k,k) for k in keys],buckets=buckets(keys),reason=reason,**calculation(num,den,100 if unit=="pct" else 1)))
        def direct(key,label,group,source):emit(key,label,group,'currency',source,[source],get(source))
        def linear(key,label,group,formula,positive,negative=()):
            n=sum((get(k) for k in positive),Decimal(0))-sum((get(k) for k in negative),Decimal(0));emit(key,label,group,'currency',formula,[*positive,*negative],n);return n
        def ratio(key,label,group,unit,formula,n,d,keys):
            reason=None if d>0 else ('Dénominateur nul : non calculable.' if d==0 else 'Dénominateur négatif : non interprétable.')
            emit(key,label,group,unit,formula,keys,n,reason,den=d)
        for key,label,source in [('CA','Chiffre d’affaires HT','DF_SALES'),('MARGE','Marge commerciale','DF_TRADE_MARGIN'),('PROD','Production','DF_PRODUCTION'),('VA','Valeur ajoutée','RC15_VA'),('EBE','Excédent brut d’exploitation','RC15_EBE'),('REX','Résultat d’exploitation','RC15_OP_RESULT'),('RFIN','Résultat financier','RC15_FIN_RESULT'),('RNC','Résultat non courant','RC15_NC_RESULT'),('RN','Résultat net','RC15_NET_RESULT')]:direct(key,label,'Performance',source)
        for key,label,source in [('ACTIF','Total actif','RC15_TOTAL_ASSETS'),('CP','Capitaux propres','DF_EQUITY'),('DETTE','Dettes de financement','DEBT')]:direct(key,label,'Structure',source)
        frng=linear('FRNG','Fonds de roulement net global','Structure','Capitaux propres + dettes de financement + autres financements permanents − actif immobilisé net',('DF_EQUITY','DEBT','STABLE_OTHER'),('FIXED',))
        bfre=linear('BFRE','BFR exploitation','Structure','Stocks + clients + autres actifs exploitation − fournisseurs − autres passifs exploitation',('STOCK','CLIENT','OCA'),('SUPPLIER','OCL'))
        bfrhe=linear('BFRHE','BFR hors exploitation','Structure','Actifs circulants hors exploitation − passifs circulants hors exploitation',('NOCA',),('NOCL',))
        bfr=linear('BFR','Besoin en fonds de roulement','Structure','BFRE + BFRHE',('STOCK','CLIENT','OCA','NOCA'),('SUPPLIER','OCL','NOCL'))
        tn=linear('TN','Trésorerie nette','Structure','Trésorerie-actif − trésorerie-passif',('CASH_A',),('CASH_L',))
        netdebt=linear('DETTE_NETTE','Dette financière nette (indicative)','Structure','Dettes de financement + trésorerie-passif − trésorerie-actif',('DEBT','CASH_L'),('CASH_A',))
        if frng-bfr!=tn:fail('Contrôle FRNG − BFR = trésorerie nette non satisfait.',409)
        sales=get('DF_SALES');assets=get('RC15_TOTAL_ASSETS');cp=get('DF_EQUITY');curr=('STOCK','CLIENT','OCA','NOCA','CASH_A');short=('SUPPLIER','OCL','NOCL','CASH_L');ca=sum(get(k) for k in curr);cl=sum(get(k) for k in short)
        for key,label,source in [('TAUX_VA','Taux de valeur ajoutée','RC15_VA'),('MARGE_EBE','Marge EBE','RC15_EBE'),('MARGE_REX','Marge d’exploitation','RC15_OP_RESULT'),('MARGE_NETTE','Marge nette','RC15_NET_RESULT')]:ratio(key,label,'Rentabilité','pct',source+' / chiffre d’affaires × 100',get(source),sales,[source,'DF_SALES'])
        ratio('AUTONOMIE','Autonomie financière','Solvabilité','pct','Capitaux propres / total actif × 100',cp,assets,['DF_EQUITY','RC15_TOTAL_ASSETS'])
        ratio('ENDETTEMENT','Dette financière brute / capitaux propres','Solvabilité','x','(Dettes de financement + trésorerie-passif) / capitaux propres',get('DEBT')+get('CASH_L'),cp,['DEBT','CASH_L','DF_EQUITY'])
        ratio('GEARING','Dette nette / capitaux propres','Solvabilité','x','Dette financière nette / capitaux propres',netdebt,cp,['DEBT','CASH_L','CASH_A','DF_EQUITY'])
        ratio('LIQ_GENERALE','Liquidité générale (indicative)','Liquidité','x','(Actif circulant + trésorerie-actif) / (passif circulant + trésorerie-passif)',ca,cl,[*curr,*short])
        ratio('LIQ_REDUITE','Liquidité réduite (indicative)','Liquidité','x','(Actifs circulants + trésorerie-actif − stocks) / passifs circulants et trésorerie-passif',ca-get('STOCK'),cl,[*curr,*short])
        ratio('LIQ_IMMEDIATE','Liquidité immédiate (indicative)','Liquidité','x','Trésorerie-actif / passifs circulants et trésorerie-passif',get('CASH_A'),cl,['CASH_A',*short])
        ratio('ROA_FIN','Rentabilité nette sur actif de clôture','Rentabilité','pct','Résultat net / actif de clôture × 100 (non annualisé)',get('RC15_NET_RESULT'),assets,['RC15_NET_RESULT','RC15_TOTAL_ASSETS'])
        ratio('ROE_FIN','Rentabilité nette sur capitaux propres de clôture','Rentabilité','pct','Résultat net / capitaux propres de clôture × 100 (non annualisé)',get('RC15_NET_RESULT'),cp,['RC15_NET_RESULT','DF_EQUITY'])
        return out

    def vertical(statements):
        vals={x['line_code']:Decimal(x['amount']) for x in statements};out=[]
        for x in statements:
            t=x['statement_type'];den='RC15_TOTAL_ASSETS' if t=='balance_sheet' else 'DF_SALES';d=vals[den];n=vals[x['line_code']]
            out.append(dict(code=x['line_code'],label=x['line_label'],group='Verticale bilan' if t=='balance_sheet' else 'Verticale CPC / ESG',unit='pct',formula=x['line_code']+' / '+den+' × 100',source_lines=[x['line_code'],den],buckets=buckets([x['line_code'],den]),**calculation(n,d,100),reason=None if d>0 else ('Dénominateur nul : non calculable.' if d==0 else 'Dénominateur négatif : non interprétable.')))
        return out

    def coverage(statements,accounts):
        lines={x['line_code']:x for x in statements}
        if len(lines)!=len(statements) or set(lines)!=set(B.values())|set(DERIVED):fail('Lignes de synthèse manquantes ou dupliquées.',409)
        groups={k:[] for k in B};ids=set();codes=set();records=set()
        for a in accounts:
            if a['bucket'] not in groups or not a['account_id'] or not a['record_id'] or not a['account_code'] or a['account_id'] in ids or a['account_code'] in codes or a['record_id'] in records or a['amount'] is None or not a['rule_id']:fail('Traçabilité des comptes incomplète ou dupliquée.',409)
            ids.add(a['account_id']);codes.add(a['account_code']);records.add(a['record_id']);groups[a['bucket']].append(a)
        out={}
        for key,group in groups.items():
            line=lines[B[key]];amount=sum((Fraction(a['amount']) for a in group),Fraction(0));origin='mapped' if group else 'zero_confirmed'
            if amount!=Fraction(line['amount']) or line.get('origin')!=origin:fail('Rubrique non rapprochée des comptes : '+key,409)
            out[key]={'line_code':B[key],'amount':line['amount'],'account_count':len(group),'origin':origin}
        return out

    def enrich(rows,statements,accounts):
        cov=coverage(statements,accounts);lines={x['line_code']:x for x in statements}
        for r in rows:
            dependencies=[cov[k] for k in r['buckets']]
            r['source_line_values']=[{'code':k,'amount':lines[k]['amount'],'origin':lines[k]['origin']} for k in dict.fromkeys(r['source_lines'])]
            r['mapped_account_count']=sum(x['account_count'] for x in dependencies)
            r['zero_confirmed_buckets']=[k for k in r['buckets'] if cov[k]['origin']=='zero_confirmed']
            r['calculation_status']=('zero_denominator' if Fraction(r['denominator'])==0 else 'negative_denominator') if r['value'] is None else 'calculated'
        return {'buckets':list({'bucket':k,**v} for k,v in cov.items()),'mapped_accounts':len(accounts),'mapped_buckets':sum(v['origin']=='mapped' for v in cov.values()),'zero_confirmed_buckets':sum(v['origin']=='zero_confirmed' for v in cov.values()),'calculated':sum(r['calculation_status']=='calculated' for r in rows),'not_calculable':sum(r['calculation_status']!='calculated' for r in rows),'independent_document_check':False,'note':'Rapprochement arithmétique des rubriques primitives avec les comptes mappés. Les zéros sans comptes sont confirmés par le déclarant RC15, non vérifiés indépendamment.'}

    return buckets, metrics, vertical, coverage, enrich
