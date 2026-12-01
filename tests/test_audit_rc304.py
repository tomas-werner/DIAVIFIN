"""RC30.4 static checks; unresolved mappings are reported, not silently approved."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.audit_rc304 import audit
r=audit();assert r['structural_checks_passed'],r['api'];s=r['normalized_sql'];assert (s['tables'],s['foreign_keys'],r['pilot_tables'])==(145,713,19)
assert r['catalog']['forms']==115 and r['catalog']['forms_with_sql_table']==110
assert r['catalog']['unmatched_fields']==[{'form':'workflow.task','field':'collaborator_id'}]
assert r['bridge']['count']==19 and not r['bridge']['full_normalized_migration']
assert r['production_authorized'] is False and r['postgresql_executed'] is False
print('PASS RC30.4 static relationship, form, bridge and API route inventory; known gaps retained')
