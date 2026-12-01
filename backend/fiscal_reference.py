"""RC32.3A: dated documentary fiscal rule lookup. No legal rate engine.
The current accounting profile is the immutable container; no fallback to a
prior profile or prior year, no tax determination and no posting.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
        if (self.mode=='rate') != (self.rate is not None):
            raise ValueError('Taux explicite requis en mode taux ; aucun taux en mode documentaire.')
        return self


def validate_rules(rules,start,end):
    from . import accounting_reference as ar,business_cycle as b
    seen=set()
    for rule in rules:
        key=(rule.tax_type,rule.code)
        a,z=b.iso(rule.valid_from),b.iso(rule.valid_until)
        if key in seen or not a or not z or not start<=a<=z<=end:
            ar.fail('Regle fiscale dupliquee par impot/code ou dates hors profil.')
        seen.add(key)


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
    if tax_type=='TVA':
        if direction not in ('sale','purchase'):ar.fail('Preciser achat ou vente pour la TVA.')
        rules=[r for r in p['rules'] if r['code']==code]
    else:
        if direction is not None:ar.fail('Sens achat/vente reserve a la TVA.')
        rules=[r for r in p.get('fiscal_rules',[]) if r['tax_type']==tax_type and r['code']==code]
    if len(rules)!=1:ar.fail('Regle non documentee dans la version applicable ; aucun repli automatique.',409)
    rule=rules[0]
    if not rule['valid_from']<=day<=rule['valid_until'] or (tax_type=='TVA' and rule['direction'] not in (direction,'both')):
        ar.fail('Regle hors date ou sens ; aucun repli automatique.',409)
    return {'company_id':cid,'year_id':year,'date':day,'tax_type':tax_type,'code':code,
            'direction':direction,'profile_id':row['id'],'profile_version':receipt['version'],
            'profile_sha256':receipt['sha256'],'rule':rule,'rule_sha256':ar.digest(rule),
            'legal_applicability_verified':False,'tax_return_eligible':False,
            'note':'Selection documentaire uniquement. Verifier base, seuils, conditions, textes applicables et justificatifs. Aucun calcul fiscal ni ecriture.'}
