"""RC02 cumulative read-only structure preflight; never connects or migrates."""
from pathlib import Path
import argparse, json, re
from tools.audit_cloud7 import build_inventory, relation_details
from tools.recipe_postgres_rc301 import PROFILES
from tools import v5_preflight as base

ROOT=Path(__file__).resolve().parents[1]
VERSION='diavifin.v5.rc02.cumulative-structure.v1'

def inventory():
    previous=base.inventory()
    inv=build_inventory()
    original=set(inv.tables)
    lots=[]
    post_alpha=[]
    def counts():
        return {'tables':len(inv.tables),'columns':sum(len(t['columns']) for t in inv.tables.values()),'foreign_keys':len(inv.fks)}
    for step in PROFILES['cloud-journal'][1]:
        if step[0]!='psql' or not step[1].startswith('integrations/neutral/v5_'): continue
        before=counts(); path=step[1]; inv.feed(ROOT/path); after=counts()
        item={'path':path,'added':{k:after[k]-before[k] for k in before}}
        if path.startswith('integrations/neutral/v5_rc054_adapter/'):
            if any(item['added'].values()):
                raise ValueError('RC05.4 role recipe unexpectedly changes the structural inventory')
            post_alpha.append(item)
        else:
            lots.append(item)
    report=inv.report(); details,errors,duplicates=relation_details(inv)
    if report['errors'] or errors or duplicates: raise ValueError('Static cumulative schema conflicts: '+str(report['errors']+errors+duplicates))
    tables=sorted(inv.tables)
    columns=sorted((t,c,base.expected_type(d),bool(re.search(r'\b(?:NOT NULL|PRIMARY KEY)\b',d,re.I))) for t in tables for c,d in inv.tables[t]['columns'].items())
    fks=sorted(set(inv.fks));keys=sorted(set((t,k) for t in tables for k in inv.tables[t]['keys']))
    ref={**previous['reference'],**counts(),'unique_key_shapes':len(keys),'views':len(inv.views),'schemas':len(inv.schemas)}
    return {**previous,'contract':VERSION,'target_release':'5.0-rc02-preflight','reference':ref,
            'baseline_reference':previous['reference'],'schemas':sorted(inv.schemas),'tables':tables,'columns':columns,'foreign_keys':fks,'keys':keys,'views':sorted(inv.views),
            'alpha_install_steps':lots,'post_alpha_recipe_steps':post_alpha,'alpha_tables':sorted(set(tables)-original),'static_fk_details':details,
            'static_errors':[],'index_prefix_review_count':sum(not x['full_index_prefix'] for x in details),
            'physical_postgresql_verified':False,'runtime_verified':False,'production_authorized':False}

def sql_header(text):
    return text.replace('-- DIAVIFIN V5.0 PREPARATION / RC22 baseline. READ ONLY.', '-- DIAVIFIN V5.0 RC02 PRE-FLIGHT / cumulative Alpha target. READ ONLY.',1).replace('-- Requires PostgreSQL 15+; all expected objects derived from the RC22 source.','-- Requires PostgreSQL 15+; expected objects derived from RC22 and ordered Alpha sources.',1)

def generate(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True); inv=inventory()
    (out/'00_DIAGNOSTIC_CUMULATIF.sql').write_text(sql_header(base.structural_sql(inv)),encoding='utf-8')
    (out/'01_DROITS_RLS_CUMULATIFS.sql').write_text(sql_header(base.permissions_sql(inv)),encoding='utf-8')
    (out/'02_REFERENCE_CUMULATIVE.json').write_text(json.dumps(inv,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return inv

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args();print(json.dumps(generate(a.output)['reference'],indent=2))
if __name__=='__main__':main()
