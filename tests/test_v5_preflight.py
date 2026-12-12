"""Static generator tests. No PostgreSQL or real external services."""
import csv
import json
import re
import sys
import tempfile
from pathlib import Path
from html.parser import HTMLParser
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import v5_preflight as p, v5_checklist as c
from tools.recipe_postgres_rc301 import PROFILES


def main():
    inv=p.inventory()
    assert inv['reference']=={'tables':150,'columns':2402,'foreign_keys':727,'unique_key_shapes':346,'views':28,'schemas':20,'forms':115,'form_fields':1645}
    assert p.expected_type('char(3) NOT NULL')=='character(3)'
    assert p.expected_type('varchar(15)')=='character varying(15)'
    assert p.expected_type('timestamptz NOT NULL')=='timestamp with time zone'
    assert p.expected_type('core.nonnegative_money')=='core.nonnegative_money'
    try:p.expected_type('unknown_type')
    except ValueError:pass
    else:raise AssertionError('Unknown type accepted')
    assert len({tuple((a,tuple(b),d,tuple(e))) for a,b,d,e in inv['foreign_keys']})==727
    assert len({(f['form_code'],f['target_table']) for f in inv['forms']})==115
    assert sum(f['sql_catalog_seed']=='missing' for f in inv['forms'])==8
    assert all(f['runtime_acceptance']=='not_validated' and not f['business_signoff'] for f in inv['forms'])
    for sql in (p.structural_sql(inv),p.permissions_sql(inv)):
        assert 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;' in sql and sql.rstrip().endswith('ROLLBACK;')
        assert not re.search(r'(?im)^\s*(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE|GRANT|REVOKE|COMMIT|DO|CALL)\b',sql)
        assert 'pg_catalog' in sql
    structural=p.structural_sql(inv)
    for check in ('type_mismatch','fk_missing','fk_not_validated','unique_key_missing','declared_not_null_missing','extra_fk','blocking_differences'):
        assert "'"+check+"'" in structural
    assert 'WITH ORDINALITY' in structural and 'i.indisvalid AND i.indisready' in structural
    assert 'configuration.form_preference' in structural
    with tempfile.TemporaryDirectory() as td:
        d=Path(td); p.generate(d); one={x.name:x.read_bytes() for x in d.iterdir()};p.generate(d)
        assert one=={x.name:x.read_bytes() for x in d.iterdir()}
        with (d/'03_RECETTE_115_FORMULAIRES.csv').open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f,delimiter=';'))
        assert len(rows)==115 and sum(int(x['fields']) for x in rows)==1645
        plan=c.generate(d); ids=[t['id'] for ph in plan['phases'] for t in ph['tasks']]
        assert len(ids)==len(set(ids))==plan['tasks_total'] and all(t['status']=='remaining' for ph in plan['phases'] for t in ph['tasks'])
        assert not plan['production_authorized'] and plan['planned_recipes']['postgresql_profiles']==len(PROFILES)
        # Preserve the accepted profile baseline; new profiles may extend it.
        # The generated plan above must still match the exact current registry.
        required_profiles = {
            'normalized', 'legacy', 'unified',
            'v4-migration', 'budget-unified', 'cloud-projection',
            'cloud-journal', 'bridge', 'projection',
            'commercial', 'pilot', 'pilot-repository',
            'access-matrix', 'acl', 'team',
            'transfer', 'proposals', 'workflow',
            'workflow-cloud10', 'reporting', 'annual',
            'etic-review', 'funding-table', 'annual-continuity',
            'fiscal-reference', 'framework-readiness', 'chart',
            'delegation', 'external-batches', 'partial-disposal',
            'adjustment-review', 'adjustment-lock', 'year-end',
            'year-end-loss', 'income-tax-review', 'tax-calendar',
            'fiscal-risk-calendar', 'fiscal-risk-vat', 'fiscal-risk-is',
            'fiscal-risk-ras', 'withholding-review', 'vat-declaration-review',
            'vat-timing', 'financial-diagnostic', 'financial-scoring',
            'direction-cockpit', 'group-scope', 'valuation-review',
            'financial-quality', 'advanced-finance', 'vat-review',
            'db-runtime', 'security-admin', 'group-budget-history',
            'group-budget-api', 'v5-sage-incremental', 'v5-actual-allocation',
        }
        missing_profiles = required_profiles - set(PROFILES)
        assert not missing_profiles, 'Missing PostgreSQL profiles: ' + ', '.join(sorted(missing_profiles))
        text=(d/'V5.0_CHECKLIST.html').read_text(encoding='utf-8')
        assert len(re.findall(r'data-id="V5-',text))==len(ids) and len(re.findall(r'data-proof="V5-',text))==len(ids)
        assert 'production_authorized:false' in text and 'Aucun GO automatique' in text
        assert (d/'V5.0_CHECKLIST.md').read_text(encoding='utf-8').count('- [ ] **V5-')==len(ids)
        assert json.loads((d/'V5.0_PLAN.json').read_text())==plan
    print('PASS 150 tables, 2402 columns, 727 ordered FKs, 346 distinct unique key shapes, 115 form matrix, deterministic read-only SQL, V5 acceptance checklist; PostgreSQL not executed')

if __name__=='__main__':main()
