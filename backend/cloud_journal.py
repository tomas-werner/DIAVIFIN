"""Cloud4 restricted normalized journal client; isolated synthetic recipe only.
No HTTP route and no connection to the pilot or production ledger.
"""
import argparse
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
from contextlib import contextmanager
from sqlalchemy.exc import DBAPIError
from .cloud_config import ROOT, load_project_env, database_url
from .pg_recipe_url import recipe_url


class JournalRecipeError(ValueError):
    pass


def target_url(env=None):
    env = os.environ if env is None else env
    if env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise JournalRecipeError('Accord de recette synthetique requis.')
    target = recipe_url(env.get('DIAVIFIN_CLOUD4_DATABASE_URL', ''))
    if not re.fullmatch(r'diavifin_test_normalized_cloud4(?:_[a-z0-9]+)?', target.database):
        raise JournalRecipeError('Base cloud4 distincte obligatoire.')
    for value in (database_url(env), env.get('DIAVIFIN_RESTORE_DATABASE_URL'), env.get('DIAVIFIN_NORMALIZED_DATABASE_URL')):
        if value and not value.startswith('sqlite:') and recipe_url(value).database == target.database:
            raise JournalRecipeError('Cible cloud4 confondue avec une autre base.')
    return target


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


COMMANDS={
    'submit': 'SELECT cloud4.submit(:company_id,:request_id,:journal_id,:period_id,:accounting_date,:entry_number,:label,CAST(:lines AS jsonb))',
    'amend': 'SELECT cloud4.amend(:company_id,:request_id,:version,:label,CAST(:lines AS jsonb))',
    'inspect': 'SELECT cloud4.inspect(:company_id,:request_id)',
    'decide': 'SELECT cloud4.decide(:company_id,:request_id,:version,:decision,:reason)',
    'close-period': 'SELECT cloud4.close_period(:company_id,:period_id,:reason)',
}


# Bypass generic SQLAlchemy initialization, which fails for the restricted
# journal login. Keep the approved URL, bound SQL, and one atomic transaction.
def _decode_json(value):
    return json.loads(value, parse_float=Decimal)


@contextmanager
def _connection(target):
    import psycopg
    from psycopg.types.json import set_json_loads
    args=target.translate_connect_args(username='user',database='dbname')
    args.update(target.query)
    try:
        # psycopg commits on success, rolls back on exception, and closes.
        with psycopg.connect(**args,connect_timeout=5,autocommit=False) as conn:
            set_json_loads(_decode_json, conn)
            yield conn
    except psycopg.Error as exc:
        # Preserve the existing DBAPIError contract without exposing parameters.
        raise DBAPIError.instance(None,None,exc,psycopg.Error,hide_parameters=True) from None


def execute(action,params,env=None):
    target=target_url(env)
    command=COMMANDS[action]
    required=set(re.findall(r'(?<!:):([A-Za-z_][A-Za-z_0-9]*)',command))
    if set(params)!=required:
        raise JournalRecipeError('Parametres de commande invalides.')
    bound=re.sub(r'(?<!:):([A-Za-z_][A-Za-z_0-9]*)',r'%(\1)s',command)
    stage='cloud4_connect'
    try:
        with _connection(target) as conn:
            stage='cloud4_search_path'
            conn.execute("SET LOCAL search_path=pg_catalog")
            stage='cloud4_statement_timeout'
            conn.execute("SET LOCAL statement_timeout='30s'")
            stage='cloud4_lock_timeout'
            conn.execute("SET LOCAL lock_timeout='10s'")
            stage='cloud4_identity_guard'
            info=conn.execute("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_cloud4_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication,rolcanlogin FROM pg_catalog.pg_roles WHERE rolname=session_user").fetchone()
            if info is None or info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:10]) or not info[10]:
                raise JournalRecipeError('Login operateur individuel non privilegie requis.')
            # Catalog inspection does not depend on USAGE of the public schema.
            stage='cloud4_pilot_guard'
            if conn.execute("SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND left(c.relname,6)='pilot_')").fetchone()[0]:
                raise JournalRecipeError('Registre pilote interdit.')
            stage='cloud4_sql_command'
            value=conn.execute(bound,params).fetchone()[0]
            stage='cloud4_commit'
    except DBAPIError as exc:
        # Only a fixed stage label; do not attach SQL, parameters or driver text.
        exc.recipe_stage=stage
        raise
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recipe-only',action='store_true',required=True)
    sub=parser.add_subparsers(dest='action',required=True)
    submit=sub.add_parser('submit');submit.add_argument('--input',type=Path,required=True)
    amend=sub.add_parser('amend');amend.add_argument('--input',type=Path,required=True)
    inspect=sub.add_parser('inspect');inspect.add_argument('--company',type=int,required=True);inspect.add_argument('--request',required=True)
    decide=sub.add_parser('decide');decide.add_argument('--company',type=int,required=True);decide.add_argument('--request',required=True);decide.add_argument('--version',type=int,required=True);decide.add_argument('--decision',choices=['approve','reject'],required=True);decide.add_argument('--reason',required=True)
    close=sub.add_parser('close-period');close.add_argument('--company',type=int,required=True);close.add_argument('--period',type=int,required=True);close.add_argument('--reason',required=True)
    a=parser.parse_args()
    try:
        load_project_env(ROOT/'.env')
        if a.action in ('submit','amend'):
            if not a.input.is_file() or a.input.stat().st_size>512_000: raise JournalRecipeError('Fichier de recette invalide.')
            params=(parse_submission if a.action=='submit' else parse_amendment)(a.input.read_text(encoding='utf-8'))
        else:
            params={'company_id':a.company}
            if a.action in ('inspect','decide'):params['request_id']=a.request
            if a.action=='decide':params.update(version=a.version,decision=a.decision,reason=a.reason)
            if a.action=='close-period':params.update(period_id=a.period,reason=a.reason)
        result=execute(a.action,params)
        # Synthetic data only. Inspect prints the exact submission to local terminal.
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':result},ensure_ascii=False,default=str))
        return 0
    except Exception as exc:
        # No driver exception values, credentials or user payload in failure logs.
        print('Cloud4: echec '+type(exc).__name__+'. Verifier la demande et la recette; apres erreur reseau verifier inspect avant nouvelle tentative.',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
