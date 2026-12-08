"""Read-only RC30.4 static relationship and API inventory. No database connection.
Counts declared DDL only; does not execute PostgreSQL, verify RLS or certify security.
"""
import argparse,json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.audit_schema import Inventory
from backend.server import app
from backend.collaboration import meta
from backend.normalized_bridge import TABLES,VALUE_COLUMNS,REFERENCE_COLUMNS
from fastapi.routing import APIRoute

MIGRATIONS=['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql','migrations/016_normalized_integrity_RC12.sql','migrations/017_accounting_relations_RC24.sql','migrations/018_sage_security_RC25.sql','migrations/019_ledger_bridge_RC26.sql','migrations/020_integrity_RC261.sql','migrations/021_business_relations_RC262.sql']
def dependencies(d):
 return {getattr(d.call,'__name__','')} | set().union(*(dependencies(x) for x in d.dependencies))
def audit():
 inv=Inventory()
 for name in MIGRATIONS:inv.feed(ROOT/'database'/name)
 sql=inv.report();catalog=json.loads((ROOT/'frontend/catalog.json').read_text(encoding='utf-8'));forms=catalog['forms'];codes=[f['code'] for f in forms];families={f['code'] for f in catalog['families']}
 missing=[{'form':f['code'],'field':a['key']} for f in forms if f['code'] in inv.tables for a in f['fields'] if a['key'] not in inv.table(f['code'])['columns']]
 local=[f['code'] for f in forms if f['code'] not in inv.tables]
 invalid_catalog=[f['code'] for f in forms if f['family'] not in families or len({a['key'] for a in f['fields']})!=len(f['fields'])]
 invalid_catalog += [k for k,n in Counter(codes).items() if n>1]
 invalid_bridge=[]
 for name in TABLES:
  if name not in inv.tables or not (VALUE_COLUMNS[name]|set(REFERENCE_COLUMNS[name]))<=set(inv.table(name)['columns']):invalid_bridge.append(name)
  for field,target in REFERENCE_COLUMNS[name].items():
   if target not in inv.tables:invalid_bridge.append(name+'.'+field)
 routes=[r for r in app.routes if isinstance(r,APIRoute)]
 pairs=Counter((m,r.path) for r in routes for m in r.methods)
 protected=[r for r in routes if r.path.startswith(('/api/collab/','/api/ops/')) and r.path not in ('/api/collab/login','/api/collab/logout')]
 missing_auth=[r.path for r in protected if not dependencies(r.dependant)&{'require_user','require_admin'}]
 # Only these two exact GET routes are public; any additional method must remain protected.
 public=[r for r in routes if r.path in {'/api/health','/api/public-config'} and r.methods=={'GET'}]
 aux=[r for r in routes if r.path.startswith('/api/') and not r.path.startswith(('/api/collab/','/api/ops/')) and r not in public]
 missing_aux=[r.path for r in aux if 'auxiliary_access' not in dependencies(r.dependant)]
 duplicate=[{'method':m,'path':p} for (m,p),n in pairs.items() if n>1]
 return {'version':'3.0 RC30.4','scope':'static declarations; no database execution or penetration test','normalized_sql':sql,'pilot_tables':len(meta.tables),'catalog':{'modules':len(catalog['modules']),'families':len(families),'forms':len(forms),'fields':sum(len(f['fields']) for f in forms),'forms_with_sql_table':len(forms)-len(local),'local_or_unmapped_forms':local,'unmatched_fields':missing,'invalid_catalog':invalid_catalog},'bridge':{'tables':list(TABLES),'count':len(TABLES),'invalid_reference_contracts':invalid_bridge,'full_normalized_migration':False},'api':{'route_definitions':len(routes),'protected_collaboration_and_ops_routes':len(protected),'auxiliary_routes':len(aux),'public_read_only_routes':sorted(r.path for r in public),'duplicate_method_paths':duplicate,'missing_auth_dependency':missing_auth,'missing_auxiliary_dependency':missing_aux,'ui_routes':len([r for r in routes if not r.path.startswith('/api/')])},'structural_checks_passed':not any([sql['errors'],sql['company_fk_review'],invalid_catalog,invalid_bridge,duplicate,missing_auth,missing_aux]),'postgresql_executed':False,'production_authorized':False}
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path);args=p.parse_args();r=audit();s=json.dumps(r,ensure_ascii=False,indent=2)+'\n'
 if args.output:
  with args.output.open('x',encoding='utf-8') as f:f.write(s)
 else:print(s)
 sys.exit(not r['structural_checks_passed'])
