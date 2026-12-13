"""Pure internal scoring policy; no calibrated credit decision."""
from fractions import Fraction

CATALOG={
 'LIQ_GENERALE':('Liquidite generale','x','Liquidite'), 'LIQ_REDUITE':('Liquidite reduite','x','Liquidite'),
 'LIQ_IMMEDIATE':('Liquidite immediate','x','Liquidite'), 'TN':('Tresorerie nette','currency','Liquidite'),
 'AUTONOMIE':('Autonomie financiere','pct','Solvabilite'), 'ENDETTEMENT':('Dette brute / capitaux propres','x','Endettement'),
 'GEARING':('Dette nette / capitaux propres','x','Endettement'), 'CP':('Capitaux propres','currency','Solvabilite'),
 'MARGE_EBE':('Marge EBE','pct','Rentabilite'), 'MARGE_REX':('Marge exploitation','pct','Rentabilite'),
 'MARGE_NETTE':('Marge nette','pct','Rentabilite'), 'ROA_FIN':('ROA de cloture','pct','Rentabilite'),
 'ROE_FIN':('ROE de cloture','pct','Rentabilite'), 'FRNG':('Fonds de roulement','currency','Equilibre financier')}
class PolicyError(ValueError):
    pass


def fail(message):
    raise PolicyError(message)


def validate_policy(policy):
    seen=set();weights=Fraction(0)
    for r in policy.criteria:
        if r.code not in CATALOG or r.code in seen:fail('Critere inconnu ou duplique : '+r.code)
        seen.add(r.code);w=Fraction(r.weight_pct);f=Fraction(r.favorable);a=Fraction(r.adverse)
        if not 0<w<=100:fail('Ponderation strictement positive requise : '+r.code)
        if (r.direction=='higher_better' and f<=a) or (r.direction=='lower_better' and f>=a):fail('Seuils incompatibles avec le sens : '+r.code)
        weights+=w
    if weights!=100:fail('Somme exacte des ponderations : 100 % requis.')

def risk_points(value, direction, favorable_threshold, adverse_threshold):
    if value is None:
        return None
    favorable=value>=favorable_threshold if direction=='higher_better' else value<=favorable_threshold
    adverse=value<=adverse_threshold if direction=='higher_better' else value>=adverse_threshold
    return 0 if favorable else 100 if adverse else 50
