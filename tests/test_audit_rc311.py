"""Static crosswalk and migration proposal inventory, not PostgreSQL certification."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.audit_rc311 import audit
r=audit();assert r['structural_checks_passed'],r['contract_errors'];s=r['normalized_sql'];assert (s['tables'],s['foreign_keys'],r['pilot_tables'])==(147,717,19)
assert r['catalog']['forms_with_declared_target']==r['catalog']['forms']==115
assert r['catalog']['forms_with_direct_table']==110 and not r['catalog']['unmatched_fields'] and not r['catalog']['unmapped_forms']
assert r['bridge']['combined_candidate_tables']==26 and r['bridge']['existing_tables']==19 and not r['bridge']['full_normalized_migration']
assert not r['api']['missing_auth_dependency'] and not r['postgresql_executed'] and not r['production_authorized']
print('PASS RC31.1 crosswalk: 115 declared SQL targets; 147 tables, 717 FK; no runtime certification')
