"""Normalized PostgreSQL draft adapter, strictly local CI recipe, NOT mounted.

The scope is supplied by the trusted fixture. It is not a request DTO and
does not authenticate a pilot user. No credentials or identity mapping are
inferred from a browser. The caller owns a single transaction. SQL functions
have no runtime grants; deployment requires a separate identity/ACL review.
"""
from dataclasses import dataclass
import json
import os
from psycopg.pq import TransactionStatus
from . import market_detail_design as md
from . import market_certificate_rc073 as calc

@dataclass(frozen=True)
class Scope:
    company_id:int
    contract_id:int
    scenario_id:int
    period_id:int
    actor_id:int

    def params(self):
        values=(self.company_id,self.contract_id,self.scenario_id,self.period_id,self.actor_id)
        for v in values:calc.integer(v)
        return values

def _gate(conn):
    if (os.getenv('GITHUB_ACTIONS')!='true' or
        os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or
        conn.info.host!='127.0.0.1' or conn.info.dbname!='diavifin_test_normalized' or
        conn.info.user!='diavifin_test' or conn.info.port!=5432 or
        conn.info.transaction_status!=TransactionStatus.INTRANS):
        raise RuntimeError('Transaction de recette PostgreSQL isolee requise')

def _one(conn,sql,args):
    _gate(conn)
    row=conn.execute(sql,args).fetchone()
    if not row or not isinstance(row[0],dict):raise ValueError('Resultat de recette invalide')
    return row[0]

def context(conn,scope):
    data=_one(conn,'SELECT market_draft_rc073.source_context(%s,%s,%s,%s,%s)',scope.params())
    for key,value in zip(('company_id','contract_id','scenario_id','cutoff_period_id'),scope.params()):
        if data.get(key)!=value:raise ValueError('Perimetre divergent')
    return data

def prepare(conn,scope,payload):
    """Recalculate from a strict snapshot and a DB-derived normalized scope."""
    src=context(conn,scope)
    snap=md.Snapshot.model_validate(payload)
    # This digest is the normalized scope proof, not a pilot workspace digest.
    # Do not present the source's contract version as a pilot revision to the UI.
    isolated=dict(digest=src['source_digest'],revision=src['contract_row_version'],
                  cutoff=src['cutoff'],contracts=[dict(id=str(scope.contract_id),
                    reference=src['contract_reference'],start_date=src['contract_start'],
                    recorded_currency=src['currency'])])
    result=md.preview(isolated,str(scope.contract_id),snap,src['source_digest'])
    return src,snap,result['report']

def save(conn,scope,payload,expected_version,expected_source_digest):
    if type(expected_version) is not int or expected_version<0:raise ValueError('Version invalide')
    src,snap,report=prepare(conn,scope,payload)
    if src['source_digest']!=expected_source_digest:raise ValueError('Sources modifiees')
    raw=json.dumps(snap.model_dump(),ensure_ascii=False,separators=(',',':'),allow_nan=False)
    if len(raw.encode('utf-8'))>1000000:raise ValueError('Brouillon trop volumineux')
    saved=_one(conn,'SELECT market_draft_rc073.append_snapshot(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)',
               scope.params()+(expected_version,src['contract_row_version'],src['scenario_row_version'],
                               src['source_digest'],raw))
    if (saved.get('version_no')!=expected_version+1 or saved.get('state')!='draft' or
        saved.get('production_authorized') is not False):raise ValueError('Recu divergent')
    return dict(receipt=saved,report=report,source=src,recipe_only=True,
                simulation_only=True,production_authorized=False)

def history(conn,scope,before=None,limit=25):
    return _one(conn,'SELECT market_draft_rc073.list_snapshots(%s,%s,%s,%s,%s,%s,%s)',
                scope.params()+(before,limit))

def load(conn,scope,version):
    data=_one(conn,'SELECT market_draft_rc073.load_snapshot(%s,%s,%s,%s,%s,%s)',scope.params()+(version,))
    # Validate shape again on retrieval. A historical snapshot is NOT
    # automatically recalculated or rebased when its sources have changed.
    md.Snapshot.model_validate(data['snapshot'])
    return data
