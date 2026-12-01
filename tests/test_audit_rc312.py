"""Static source and compiled bundle checks; no claim of executed PostgreSQL."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.audit_rc312 import audit
r=audit();assert r['structural_checks_passed'],r['errors']
assert r['catalog']['forms']==r['catalog']['forms_with_declared_target']==115
assert (r['normalized_sql']['tables'],r['normalized_sql']['foreign_keys'],r['pilot_tables'])==(147,720,19)
assert r['bridge']['combined_business_reference_tables']==31
assert all(not x['missing'] for x in r['bridge']['column_contracts'])
assert all(x['exists'] for x in r['frontend']['page_routes']) and all(x['syntax_ok'] for x in r['frontend']['js_checks'])
assert any(x['path'].endswith('/unified-projection') for x in r['frontend']['workspace_path_checks'])
assert not r['api']['missing_auth_dependency'] and not r['api']['duplicate_method_paths'] and not r['api']['duplicate_operation_ids']
assert not r['postgresql_executed'] and not r['production_authorized'] and not r['bridge']['full_normalized_migration']
print('PASS RC31.2 DDL columns and explicit routes, literal links, frontend and backend syntax, authenticated API dependencies; dynamic URLs not exhaustively audited')
