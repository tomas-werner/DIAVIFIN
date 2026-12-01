"""Static schema inventory only; this does NOT execute PostgreSQL or PL/pgSQL."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.audit_schema import Inventory,parts
files=['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql','migrations/016_normalized_integrity_RC12.sql','migrations/017_accounting_relations_RC24.sql','migrations/018_sage_security_RC25.sql','migrations/019_ledger_bridge_RC26.sql','migrations/020_integrity_RC261.sql']
inv=Inventory()
for f in files:inv.feed(ROOT/'database'/f)
r=inv.report();assert not r['errors'],r['errors']
assert r['tables']==144 and r['foreign_keys']==709,(r['tables'],r['foreign_keys'])
assert ('operations.payment_allocation',('company_id','invoice_id','invoice_due_id'),'operations.invoice_due',('company_id','invoice_id','id')) in inv.fks
assert ('ledger_projection.seal',('workspace_id','company_id','revision'),'ledger_projection.snapshot',('workspace_id','company_id','revision')) in inv.fks
assert ('core.rc261_integrity_guard',('company_id',),'core.company',('id',)) in inv.fks
for f in ['migrations/020_integrity_RC261.sql','RC261_integrity_test.sql']:assert parts((ROOT/'database'/f).read_text())
print('PASS RC26.1: static table and FK inventory, parent keys and SQL statement splitting; no PostgreSQL runtime claims')
