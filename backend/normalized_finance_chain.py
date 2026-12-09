"""RC05.3 offline financial chain: replay annual workpapers, compare and anchor FP&A.
Only synthetic authorized in-memory SQLite forecast sources. No database writes,
physical archival provenance, certification, or publication.
"""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
from . import normalized_financial_package as annual, normalized_statements as st
from . import normalized_ledger_report as ledger, normalized_fpa as fpa
from . import normalized_commercial_proposals as p

SCHEMA='diavifin.v5.rc053.finance-chain.v1'
require=st.require


def ratio(n,d,percent=False):
    if d<=0:return None
    with localcontext() as ctx:
        ctx.prec=60
        return format((Decimal(n)/Decimal(d)*(100 if percent else 1)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f')


def indicators(report):
    b,c,e,m,v=(report[k] for k in ('bilan','cpc','esg','financial_masses','buckets'))
    def n(group,k):return ledger.cents(group[k],True)
    sales=n(c,'sales');equity=n(b,'equity_including_result');assets=n(b,'total_assets')
    cl=n(b,'current_liabilities_ex_cash')+n(b,'cash_liabilities')
    ca=n(b,'current_assets_ex_cash')+n(b,'cash_assets')
    return {'sales':c['sales'],'net_result':c['net_result'],'ebe':e['gross_operating_surplus'],
            'FRNG':m['FRF'],'BFR':m['BFG'],'TN':m['TN'],
            'net_margin_pct':ratio(n(c,'net_result'),sales,True),
            'ebe_margin_pct':ratio(n(e,'gross_operating_surplus'),sales,True),
            'operating_margin_pct':ratio(n(c,'operating_result'),sales,True),
            'current_ratio':ratio(ca,cl),'quick_ratio':ratio(ca-n(v,'STOCK'),cl),
            'equity_assets_pct':ratio(equity,assets,True),
            'net_result_closing_equity_pct':ratio(n(c,'net_result'),equity,True),
            'debt_equity_pct':ratio(n(v,'DEBT'),equity,True),
            'financial_expenses_coverage':ratio(n(c,'operating_result'),n(c,'financial_expenses'))}


def opening_bridge(report):
    """Exact five-variable simplified opening; refuse unmapped stable funding.
    Net cash is the net treasury position, not the gross bank balance. Refuse
    cash liabilities because the forecast debt engine cannot model their service.
    """
    b,v,m=report['bilan'],report['buckets'],report['financial_masses']
    require(ledger.cents(v['STABLE_OTHER'],True)==0,'Other stable funding needs a separate reviewed forecast classification')
    require(ledger.cents(v['CASH_L'],True)==0,'Treasury liabilities need a reviewed forecast debt model')
    out={'OPEN_FIXED':b['fixed_assets_net'],'OPEN_BFR':m['BFG'],'OPEN_CASH':m['TN'],
         'OPEN_DEBT':v['DEBT'],'OPEN_EQUITY':b['equity_including_result']}
    d={k:ledger.cents(x,True) for k,x in out.items()}
    require(d['OPEN_FIXED']>=0 and d['OPEN_DEBT']>=0 and d['OPEN_FIXED']+d['OPEN_BFR']+d['OPEN_CASH']==d['OPEN_DEBT']+d['OPEN_EQUITY'],'Incompatible simplified opening')
    return out


def continuity(current,previous):
    """Indicative account-code continuity, including prior result carried to 1191/1199.
    Does not establish that a physical opening or closing journal was approved.
    """
    if previous is None:return None
    old={};new={}
    for x in previous['account_trace']:
        code=x['account_code']
        if code[0] in '12345':old[code]=old.get(code,0)+ledger.cents(x['closing_debit'])-ledger.cents(x['closing_credit'])
    result=ledger.cents(previous['cpc']['net_result'],True)
    if result:
        code='1191' if result>0 else '1199';old[code]=old.get(code,0)-result
    for x in current['account_trace']:
        code=x['account_code']
        if code[0] in '12345':new[code]=new.get(code,0)+ledger.cents(x['opening_debit'])-ledger.cents(x['opening_credit'])
    rows=[{'account_code':k,'expected_debit_minus_credit':st.money(old.get(k,0)),
           'opening_debit_minus_credit':st.money(new.get(k,0)),
           'difference':st.money(new.get(k,0)-old.get(k,0))} for k in sorted(old.keys()|new.keys()) if new.get(k,0)!=old.get(k,0)]
    return {'status':'differences_to_review' if rows else 'no_difference_in_supplied_codes',
            'differences':rows,'physical_opening_verified':False,
            'note':'Indicative account-code check with prior result in 1191/1199; approved transfers, actual closing and opening journals not authenticated.'}


def build(c,company,login,scenario_id,period_ids,*,request,sources,bundle,forecast_request,parent=None):
    # Authorize on the synthetic forecast connection before inspecting archive inputs.
    src=fpa.prepare(c,company,login,scenario_id,period_ids)
    annual.verify(bundle,request,sources,parent)
    require(bundle['company_id']==company and bundle['currency']=='MAD','Cross-company annual archive')
    reports=bundle['reports'];cur=reports['statements'];prev=reports['previous']['statements'] if reports['previous'] else None
    # Annual scope is archived and the scenario must start immediately after cutoff.
    require(src['drivers'][0][0]==ledger.iso(bundle['cutoff'])+timedelta(days=1),'Forecast must start immediately after annual cutoff')
    expected=opening_bridge(cur)
    require(all(src['opening'][k]==Decimal(v) for k,v in expected.items()),'Forecast opening differs from archived financial statements')
    forecast=fpa.report(c,company,login,scenario_id,period_ids,forecast_request)
    require(forecast['source_sha256']==src['sha'],'Forecast source changed')
    # The historical archive is supplied, not read from the forecast database.
    historic=sources['current']['annual']['result']['plan']['source']['ledger']
    totals={k:st.money(sum(ledger.cents(x[k]) for x in historic['balance'])) for k in ledger.AMOUNTS}
    require(totals['movement_debit']==totals['movement_credit'] and totals['closing_debit']==totals['closing_credit'],'Ledger totals mismatch')
    ci=indicators(cur);pi=indicators(prev) if prev else None
    comparison=None
    if pi is not None:
        comparison={k:{'current':ci[k],'previous':pi[k],
                    'difference':st.money(ledger.cents(ci[k],True)-ledger.cents(pi[k],True)),
                    'variation_pct':ratio(ledger.cents(ci[k],True)-ledger.cents(pi[k],True),ledger.cents(pi[k],True),True)} for k in ('sales','net_result','ebe','FRNG','BFR','TN')}
    cont=continuity(cur,prev)
    flags=[]
    for key,code in [('net_result','LOSS'),('TN','NEGATIVE_NET_TREASURY'),('FRNG','NEGATIVE_WORKING_CAPITAL')]:
        if ledger.cents(ci[key],True)<0:flags.append(code)
    if cur['bilan']['equity_including_result'].startswith('-') or cur['bilan']['equity_including_result']=='0.00':flags.append('NONPOSITIVE_EQUITY')
    if cont is not None and cont['differences']:flags.append('OPENING_CONTINUITY_REVIEW')
    if any(Decimal(x['summary']['peak_need'])>0 for x in forecast['cases']):flags.append('FORECAST_FUNDING_NEED')
    out={'schema':SCHEMA,'company_id':company,'fiscal_year_id':bundle['fiscal_year_id'],'currency':'MAD',
         'cutoff':bundle['cutoff'],'recipe_only':True,'production_authorized':False,'published':False,
         'postgresql_runtime_verified':False,'annual_package_sha256':bundle['package_sha256'],
         'annual_source_sha256':bundle['annual_source_sha256'],'forecast_source_sha256':forecast['source_sha256'],
         'ledger_control':{'entries':len({x['entry_id'] for x in historic['ledger']}),'lines':len(historic['ledger']),
                           'accounts':len(historic['balance']),'totals':totals,'balance':historic['balance']},
         'annual_reports':reports,'historical_indicators':ci,'comparative_indicators':pi,'comparison':comparison,
         'continuity':cont,'diagnostic_flags':flags,
         'forecast_opening':{'status':'matches_supplied_archive','values':expected,'physical_opening_verified':False},
         'forecast':forecast,'annual_blockers':bundle['blockers'],
         'limitations':['Annual archive supplied and replayed, not authenticated against the forecast database.',
                        'FP&A opening is simplified; no automatic posting or allocation of result.',
                        'Historical comparisons do not prove continuity; zero residual does not prove completeness.',
                        'Ratios descriptive; closing equity denominator; coverage uses total financial expenses, not interest alone.',
                        'Forecast assumptions remain declarative; no funding guarantee or regulatory publication.']}
    out['sha256']=st.digest(out);return out


def verify(report,c,company,login,scenario_id,period_ids,**kwargs):
    require(isinstance(report,dict) and report.get('sha256')==st.digest({k:v for k,v in report.items() if k!='sha256'}),'Invalid finance chain digest')
    expected=build(c,company,login,scenario_id,period_ids,**kwargs)
    require(expected==report,'Finance chain replay differs')
    return True
