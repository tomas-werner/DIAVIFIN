"""RC32.3A: dated documentary fiscal rule lookup. No legal rate engine.
The current accounting profile is the immutable container; no fallback to a
prior profile or prior year, no tax determination and no posting.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .modules.taxation.domain import fiscal_rules as _rules

TaxType = Literal['TVA','IS','RAS','IR','OTHER']
OtherTax = Literal['IS','RAS','IR','OTHER']
RATE_PATTERN = r'^(0(?:\.[0-9]{1,4})?|1(?:\.0{1,4})?)$'

class FiscalRule(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    tax_type:OtherTax
    code:str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    mode:Literal['rate','documentary']
    rate:str|None=Field(default=None,pattern=RATE_PATTERN)
    valid_from:str=Field(min_length=10,max_length=10)
    valid_until:str=Field(min_length=10,max_length=10)
    scope:str=Field(min_length=1,max_length=500)
    basis:str=Field(min_length=1,max_length=500)
    legal_reference:str=Field(min_length=1,max_length=500)

    @model_validator(mode='after')
    def check_mode(self):
        _rules.check_mode(self.mode,self.rate)
        return self


def validate_rules(rules,start,end):
    from . import accounting_reference as ar,business_cycle as b
    try:
        return _rules.validate_rules(rules,start,end,b.iso)
    except _rules.FiscalRuleError as exc:
        ar.fail(str(exc),exc.status)


def resolve(rec,cid,year,day,tax_type,code,direction=None):
    from . import accounting_reference as ar,business_cycle as b
    ar.verify_profiles(rec)
    fy=ar.record(rec,year,'core.fiscal_year',cid)
    dt=b.iso(day);start,end=b.iso(ar.val(fy,'start_date')),b.iso(ar.val(fy,'end_date'))
    if not dt or str(dt)!=day or not start or not end or not start<=dt<=end:
        ar.fail('Date fiscale hors exercice ou invalide.')
    # Do not accept a second active fiscal year covering the same date.
    for k,r in rec.values():
        if k!='core.fiscal_year' or r['id']==year or r.get('company')!=cid or not ar.active(r):continue
        a,z=b.iso(ar.val(r,'start_date')),b.iso(ar.val(r,'end_date'))
        if a and z and a<=dt<=z:ar.fail('Exercices chevauchants : selection fiscale ambigue.',409)
    chosen=ar.effective_profile(rec,cid,year,day,day)
    if not chosen:ar.fail('Aucun profil fiscal documente pour cette date.',409)
    row,receipt=chosen;p=receipt['profile']
    try:
        rule=_rules.select_rule(p,day,tax_type,code,direction)
    except _rules.FiscalRuleError as exc:
        ar.fail(str(exc),exc.status)
    return {'company_id':cid,'year_id':year,'date':day,'tax_type':tax_type,'code':code,
            'direction':direction,'profile_id':row['id'],'profile_version':receipt['version'],
            'profile_sha256':receipt['sha256'],'rule':rule,'rule_sha256':ar.digest(rule),
            'legal_applicability_verified':False,'tax_return_eligible':False,
            'note':'Selection documentaire uniquement. Verifier base, seuils, conditions, textes applicables et justificatifs. Aucun calcul fiscal ni ecriture.'}
