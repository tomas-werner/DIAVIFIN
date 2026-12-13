"""Exact journal submission and amendment contracts, independent of persistence."""
from datetime import date
from decimal import Decimal
import json
import re

class JournalRecipeError(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise JournalRecipeError('Cle JSON dupliquee.')
        result[k] = v
    return result


def bad_constant(_):
    raise JournalRecipeError('Nombre JSON non fini.')


def parse_submission(raw):
    """Keep decimal exact; reject ambiguous JSON before SQL. SQL remains authoritative."""
    if len(raw.encode('utf-8')) > 512_000:
        raise JournalRecipeError('Fichier de saisie trop volumineux.')
    obj = json.loads(raw, parse_float=Decimal, parse_constant=bad_constant, object_pairs_hook=unique_object)
    return validate_submission(obj)


def validate_submission(obj):
    """Validate a decoded submission without losing exact JSON decimal values."""
    keys = {'company_id','request_id','journal_id','period_id','accounting_date','entry_number','label','lines'}
    if not isinstance(obj, dict) or set(obj) != keys:
        raise JournalRecipeError('Champs de saisie invalides.')
    for key in ('company_id','journal_id','period_id'):
        if type(obj[key]) is not int or not 1 <= obj[key] < 10**18:
            raise JournalRecipeError('Identifiant invalide.')
    for key,limit in [('request_id',80),('entry_number',80),('label',240)]:
        if not isinstance(obj[key],str) or not 1 <= len(obj[key].strip()) or len(obj[key])>limit or '\0' in obj[key]:
            raise JournalRecipeError('Texte de saisie invalide.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',obj['request_id']):
        raise JournalRecipeError('Identifiant de demande invalide.')
    if not isinstance(obj['accounting_date'],str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',obj['accounting_date']):
        raise JournalRecipeError('Date ISO requise.')
    obj['accounting_date']=date.fromisoformat(obj['accounting_date'])
    obj['lines']=parse_lines(obj['lines'])
    return obj


def parse_lines(raw_lines):
    if not isinstance(raw_lines,list) or not 2 <= len(raw_lines) <= 500:
        raise JournalRecipeError('Nombre de lignes invalide.')
    lines=[]
    td=tc=Decimal(0); accounts=set()
    for line in raw_lines:
        if not isinstance(line,dict) or set(line)!={'account_id','label','debit','credit'} or type(line['account_id']) is not int or not 1<=line['account_id']<10**18:
            raise JournalRecipeError('Ligne invalide.')
        if not isinstance(line['label'],str) or not line['label'].strip() or len(line['label'])>240 or '\0' in line['label']:
            raise JournalRecipeError('Libelle ligne invalide.')
        amounts=[]
        for key in ('debit','credit'):
            val=line[key]
            if type(val) not in (int,Decimal):
                raise JournalRecipeError('Montant decimal JSON requis.')
            val=Decimal(val)
            if not val.is_finite() or not 0<=val<10**16 or val.as_tuple().exponent < -2 and val!=val.quantize(Decimal('.01')):
                raise JournalRecipeError('Montant MAD invalide.')
            amounts.append(val.quantize(Decimal('.01')))
        d,c=amounts
        if (d>0)==(c>0):
            raise JournalRecipeError('Une seule contrepartie monetaire par ligne.')
        td+=d;tc+=c;accounts.add(line['account_id'])
        lines.append('{"account_id":'+str(line['account_id'])+',"label":'+json.dumps(line['label'],ensure_ascii=True)+',"debit":'+format(d,'f')+',"credit":'+format(c,'f')+'}')
    if td!=tc or len(accounts)<2:
        raise JournalRecipeError('Ecriture desequilibree ou contrepartie manquante.')
    return '['+','.join(lines)+']'


def parse_amendment(raw):
    """A correction preserves the original request and all line identities."""
    if len(raw.encode('utf-8')) > 512_000:
        raise JournalRecipeError('Fichier de saisie trop volumineux.')
    obj=json.loads(raw,parse_float=Decimal,parse_constant=bad_constant,object_pairs_hook=unique_object)
    if not isinstance(obj,dict) or set(obj)!={'company_id','request_id','version','label','lines'}:
        raise JournalRecipeError('Champs de correction invalides.')
    if type(obj['company_id']) is not int or not 1<=obj['company_id']<10**18:
        raise JournalRecipeError('Identifiant invalide.')
    if type(obj['version']) is not int or not 1<=obj['version']<2**31:
        raise JournalRecipeError('Version invalide.')
    if not isinstance(obj['request_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',obj['request_id']):
        raise JournalRecipeError('Identifiant de demande invalide.')
    if not isinstance(obj['label'],str) or not obj['label'].strip() or len(obj['label'])>240 or '\0' in obj['label']:
        raise JournalRecipeError('Libelle de correction invalide.')
    obj['lines']=parse_lines(obj['lines'])
    return obj
