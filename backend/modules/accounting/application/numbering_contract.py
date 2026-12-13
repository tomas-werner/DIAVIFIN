"""Pure accounting request and receipt validation for the isolated recipe."""
from datetime import date
import json
import re
from decimal import Decimal
from ..domain import journal_rules as base

KEYS = {'company_id','request_id','journal_id','period_id','accounting_date','label','lines'}


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>512_000:
        raise ValueError('Invalid input size')
    obj=json.loads(raw,parse_float=Decimal,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(obj,dict) or set(obj)!=KEYS:
        raise ValueError('Automatic numbering does not accept a supplied number')
    args=base.validate_submission({**obj,'entry_number':'AUTO'})
    del args['entry_number']
    if not re.fullmatch(r'v5auto_[A-Za-z0-9_-]{1,73}',args['request_id']):raise ValueError('Use a v5auto_ request identifier')
    if not date(1900,1,1)<=args['accounting_date']<=date(2199,12,31):raise ValueError('Invalid accounting date')
    return args


def check_result(args,result):
    if not isinstance(result,dict) or set(result)!={'entry_id','request_id','entry_number','version','state','replayed','payload','recipe_only'}:
        raise ValueError('Invalid receipt structure')
    number=result['entry_number']
    if not isinstance(number,str) or not re.fullmatch(r'V5A-[0-9]{12}',number) or number.endswith('-000000000000'):
        raise ValueError('Invalid allocated number')
    if type(result['entry_id']) is not int or not 1<=result['entry_id']<10**18 or type(result['version']) is not int or not 1<=result['version']<2**31:
        raise ValueError('Invalid entry identity or version')
    if result['request_id']!=args['request_id'] or result['recipe_only'] is not True or type(result['replayed']) is not bool or result['state'] not in ('submitted','approved','rejected'):
        raise ValueError('Invalid receipt state')
    if not result['replayed'] and (result['state']!='submitted' or result['version']!=1):raise ValueError('Unexpected new entry state')
    p=result['payload']
    if not isinstance(p,dict) or set(p)!={'journal_id','period_id','accounting_date','entry_number','label','lines'}:
        raise ValueError('Invalid readback payload')
    if any(type(p[k]) is not int or p[k]!=args[k] for k in ('journal_id','period_id')) or p['accounting_date']!=args['accounting_date'].isoformat() or p['entry_number']!=number or p['label']!=args['label']:
        raise ValueError('Mismatching entry readback')
    if json.loads(base.parse_lines(p['lines']),parse_float=Decimal)!=json.loads(args['lines'],parse_float=Decimal):raise ValueError('Mismatching line readback')
    return result
