"""Documentary fiscal rule validation and selection. No legal inference or I/O."""

class FiscalRuleError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def fail(message, status=422):
    raise FiscalRuleError(message, status)


def check_mode(mode, rate):
    if (mode=='rate') != (rate is not None):
        raise ValueError('Taux explicite requis en mode taux ; aucun taux en mode documentaire.')


def validate_rules(rules, start, end, parse_date):
    seen=set()
    for rule in rules:
        key=(rule.tax_type,rule.code)
        a,z=parse_date(rule.valid_from),parse_date(rule.valid_until)
        if key in seen or not a or not z or not start<=a<=z<=end:
            fail('Regle fiscale dupliquee par impot/code ou dates hors profil.')
        seen.add(key)


def select_rule(profile, day, tax_type, code, direction=None):
    if tax_type=='TVA':
        if direction not in ('sale','purchase'):fail('Preciser achat ou vente pour la TVA.')
        rules=[r for r in profile['rules'] if r['code']==code]
    else:
        if direction is not None:fail('Sens achat/vente reserve a la TVA.')
        rules=[r for r in profile.get('fiscal_rules',[]) if r['tax_type']==tax_type and r['code']==code]
    if len(rules)!=1:fail('Regle non documentee dans la version applicable ; aucun repli automatique.',409)
    rule=rules[0]
    if not rule['valid_from']<=day<=rule['valid_until'] or (tax_type=='TVA' and rule['direction'] not in (direction,'both')):
        fail('Regle hors date ou sens ; aucun repli automatique.',409)
    return rule
