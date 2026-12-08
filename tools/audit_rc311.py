"""RC31.1 static crosswalk inventory; no claim of executed PostgreSQL or full migration."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.audit_rc304 import audit as previous_audit,MIGRATIONS
from tools.audit_schema import Inventory
from backend.legacy_normalization import ALIASES,FIELDS,BLOCKED_TASK,BLOCKED_MISSION
from backend.normalized_bridge import TABLES

def audit():
 old=previous_audit();inv=Inventory()
 for f in [*MIGRATIONS,'migrations/022_legacy_normalization_RC311.sql']:inv.feed(ROOT/'database'/f)
 sql=inv.report();catalog=json.loads((ROOT/'frontend/catalog.json').read_text(encoding='utf-8'));forms=catalog['forms'];missing=[];unmatched=[];mapped=[];errors=[]
 for f in forms:
  code=f['code'];target=ALIASES.get(code,code)
  if target not in inv.tables:missing.append(code);continue
  columns=set(inv.table(target)['columns']);field_map={a['key']:('job_function' if code=='local.collaborator' and a['key']=='function' else a['key']) for a in f['fields']}
  for field,col in field_map.items():
   if col not in columns:unmatched.append({'form':code,'field':field,'target':target,'column':col})
  if code in ALIASES:
   if set(field_map)!=FIELDS[code]:errors.append('legacy contract drift: '+code)
   mapped.append({'source':code,'target':target,'field_map':field_map,'runtime_status':'synthetic_dry_run_and_disposable_projection_prepared','unsupported_nonempty_fields':sorted(BLOCKED_TASK) if code=='workflow.task' else sorted(BLOCKED_MISSION) if code=='workflow.mission' else []})
 expected=(not sql['errors'] and not sql['company_fk_review'] and not missing and not unmatched and not errors and old['structural_checks_passed'])
 return {'version':'3.0 RC31.1','scope':'static declarations and explicit alias contract','normalized_sql':sql,'pilot_tables':old['pilot_tables'],'catalog':{'forms':len(forms),'forms_with_direct_table':sum(f['code'] in inv.tables for f in forms),'forms_with_declared_target':len(forms)-len(missing),'unmapped_forms':missing,'unmatched_fields':unmatched,'alias_crosswalk':mapped},'bridge':{'existing_tables':len(TABLES),'opt_in_extension_tables':len(ALIASES),'combined_candidate_tables':len(set(TABLES)|set(ALIASES.values())),'full_normalized_migration':False,'runtime_reader_unchanged':True},'api':old['api'],'contract_errors':errors,'structural_checks_passed':expected,'postgresql_executed':False,'production_authorized':False}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path);a=p.parse_args();r=audit();s=json.dumps(r,ensure_ascii=False,indent=2)+'\n'
 if a.output:
  with a.output.open('x',encoding='utf-8') as f:f.write(s)
 else:print(s,end='')
 sys.exit(not r['structural_checks_passed'])
