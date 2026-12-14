"""V5 catalogue readiness: reproducible, offline inventory; no DB or business data.

Distinguish declared SQL relations, pilot grid capabilities, explicit navigation,
and the historical normalized-service contract. None of these proves runtime
authorization, data migration completeness, or business acceptance.
"""
import argparse
import ast
import json
from collections import Counter, defaultdict
from pathlib import Path
from tools import v5_form_contract, v5_rc02_audit
from backend import form_center, remote_grid, grid_query

ROOT=Path(__file__).resolve().parents[1]
VERSION='diavifin.v5.form-readiness.v1'


def workspace_pages():
    tree=ast.parse((ROOT/'backend/server.py').read_text(encoding='utf-8'))
    result=set()
    for node in ast.walk(tree):
        if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
        for d in node.decorator_list:
            if not isinstance(d,ast.Call) or not isinstance(d.func,ast.Attribute) or d.func.attr!='get' or not d.args:continue
            if not isinstance(d.func.value,ast.Name) or d.func.value.id!='app':continue
            path=d.args[0]
            if not isinstance(path,ast.Constant) or not isinstance(path.value,str):continue
            parts=path.value.split('/')
            if len(parts)==4 and parts[1]=='workspace' and parts[2].startswith('{') and parts[2].endswith('}'):
                result.add(parts[3])
    return result


def build():
    contract=v5_form_contract.build()
    inventory=v5_rc02_audit.inventory()
    historical=form_center.reference()
    catalogue=grid_query.catalog()
    live={f['code']:f for f in catalogue['forms']}
    reference={f['form_code']:f for f in contract['forms']}
    if set(reference)!=set(live) or set(reference)!=set(historical):
        raise ValueError('Form catalogue identities differ')
    columns={(t,k):(ty,nn) for t,k,ty,nn in inventory['columns']}
    fks=defaultdict(list)
    for fk in inventory['static_fk_details']:
        for column in fk['columns']:
            fks[(fk['source'],column)].append(fk)
    divergences=defaultdict(list)
    for d in contract['known_frontend_divergences']:
        divergences[(d['form'],d['field'])].append(d)
    routes=workspace_pages()
    navigation_keys=set(form_center.WINDOWS)|set(form_center.RELATED_WINDOWS)
    register_only=set(form_center.REGISTER_ONLY)
    if not (navigation_keys|register_only)<=set(reference):
        raise ValueError('Navigation references unknown form')
    if navigation_keys&register_only or any(live[code].get('company') for code in register_only):
        raise ValueError('Reference-only disposition conflicts with company workflow')
    report=[];relations=Counter()
    for code,form in live.items():
        ref=reference[code]
        metadata={x['key']:x for x in ref['fields']}
        fields,editable,creatable=remote_grid.field_contract({},form)
        if set(metadata)!=set(fields):
            raise ValueError('Field identities differ: '+code)
        window=form_center.WINDOWS.get(code)
        related=[dict(path=path,label=label,route_declared=path in routes) for path,label in form_center.RELATED_WINDOWS.get(code,())]
        if len({x['path'] for x in related})!=len(related) or any(window and x['path']==window[0] for x in related):
            raise ValueError('Duplicate navigation route: '+code)
        rows=[]
        for key,x in fields.items():
            meta=metadata[key];col=meta['sql_field'];table=ref['sql_form']
            if columns.get((table,col))!=(meta['sql_type'],meta['sql_not_null']):
                raise ValueError('SQL column contract differs: '+table+'.'+col)
            links=fks[(table,col)]
            if x['type']!='relation':state='not_relation'
            elif links:state='declared_fk'
            elif (code,key)==('workflow.review_event','record_id'):state='polymorphic_reference_review'
            else:state='missing_fk_review'
            relations[state]+=1
            rows.append(dict(field_key=key,label=x['label'],input_type=x['type'],sql_column=col,
                sql_type=meta['sql_type'],sql_not_null=meta['sql_not_null'],frontend_required=bool(x.get('required')),
                frontend_readonly=bool(x.get('readonly')),historical_seed_missing=meta['seed_missing'],
                historical_metadata_divergences=divergences[(code,key)],relation_state=state,
                foreign_keys=[dict(target=k['target'],source_columns=k['columns'],target_columns=k['referenced_columns'],
                    company_scoped=k['company_scoped'],full_index_prefix=k['full_index_prefix']) for k in links],
                pilot_grid_create=key in creatable,pilot_grid_edit=key in editable,
                historical_normalized_read=meta['historical_http_read_column'],
                historical_normalized_draft_create=meta['v5_draft_create_column'],
                runtime_verified=False))
        actions=[]
        if ref['seed_missing'] or any(x['historical_seed_missing'] or x['historical_metadata_divergences'] for x in rows):
            actions.append('compare_metadata_on_target')
        if any(x['relation_state'] in ('polymorphic_reference_review','missing_fk_review') for x in rows):
            actions.append('verify_reference_integrity_and_scope')
        mode=form_center.navigation_mode(code)
        if mode=='unclassified':actions.append('review_navigation_and_required_workflow')
        if mode=='register_only':actions.append('verify_reference_register_access_and_scope')
        if window and window[0] not in routes:actions.append('repair_navigation_route')
        if any(not x['route_declared'] for x in related):actions.append('repair_related_navigation_route')
        if historical[code]!=ref:actions.append('reconcile_stored_contract')
        actions.extend(('inventory_specialized_services_and_projection','verify_normalized_read_write_and_permissions','runtime_recipe'))
        report.append(dict(form_code=code,label=form['label'],family=form['family'],sql_table=ref['sql_form'],
            historical_metadata_missing=ref['seed_missing'],stored_contract_matches=historical[code]==ref,
            dedicated_window=window[0] if window else None,
            dedicated_route_declared=bool(window and window[0] in routes),
            related_windows=related,navigation_mode=mode,register_only_reason=form_center.REGISTER_ONLY.get(code),
            historical_explicit_services=ref['explicit_services'],pilot_grid_create_fields=list(creatable),
            pilot_grid_edit_fields=list(editable),fields=rows,remaining_checks=actions,runtime_verified=False))
    families=[]
    for f in catalogue['families']:
        selected=[x for x in report if x['family']==f['code']]
        families.append(dict(family=f['code'],label=f['label'],forms=len(selected),
            fields=sum(len(x['fields']) for x in selected),
            dedicated_windows=sum(x['dedicated_window'] is not None for x in selected),
            declared_window_routes=sum(x['dedicated_route_declared'] for x in selected),
            historical_explicit_service_forms=sum(bool(x['historical_explicit_services']) for x in selected),
            pilot_grid_create_forms=sum(bool(x['pilot_grid_create_fields']) for x in selected),
            historical_missing_forms=sum(x['historical_metadata_missing'] for x in selected),
            historical_missing_fields=sum(y['historical_seed_missing'] for x in selected for y in x['fields'])))
    summary=dict(forms=len(report),fields=sum(len(f['fields']) for f in report),
        families=len(families),declared_relation_fields=relations['declared_fk'],
        relation_fields_without_static_fk=relations['polymorphic_reference_review']+relations['missing_fk_review'],
        polymorphic_reference_review=relations['polymorphic_reference_review'],
        dedicated_windows=sum(f['dedicated_window'] is not None for f in report),
        declared_window_routes=sum(f['dedicated_route_declared'] for f in report),
        navigation_forms=sum(bool(f['dedicated_window'] or f['related_windows']) for f in report),
        register_only_forms=sum(f['navigation_mode']=='register_only' for f in report),
        unclassified_navigation_forms=sum(f['navigation_mode']=='unclassified' for f in report),
        navigation_reviewed_forms=sum(f['navigation_mode'] in ('specialized','register_only') for f in report),
        related_navigation_forms=sum(bool(f['related_windows']) for f in report),
        related_navigation_links=sum(len(f['related_windows']) for f in report),
        declared_related_navigation_routes=sum(x['route_declared'] for f in report for x in f['related_windows']),
        historical_explicit_service_forms=sum(bool(f['historical_explicit_services']) for f in report),
        pilot_grid_create_forms=sum(bool(f['pilot_grid_create_fields']) for f in report),
        pilot_grid_edit_forms=sum(bool(f['pilot_grid_edit_fields']) for f in report),
        historical_missing_forms=sum(f['historical_metadata_missing'] for f in report),
        historical_missing_fields=sum(x['historical_seed_missing'] for f in report for x in f['fields']),
        historical_metadata_divergences=len(contract['known_frontend_divergences']),
        stored_contract_drift_forms=sum(not f['stored_contract_matches'] for f in report),
        runtime_verified_forms=0)
    if sum(relations.values())!=summary['fields'] or sum(f['fields'] for f in families)!=summary['fields']:
        raise ValueError('Catalogue coverage incomplete')
    return dict(contract=VERSION,scope='static_source_inventory',summary=summary,families=families,forms=report,
        notes=['Historical metadata gaps describe the checked-in baseline, not the current Neon catalogue.',
               'Historical explicit services are a limited RC02.2 inventory, not all current specialized services.',
               'Navigation and pilot field contracts do not prove access or normalized transactional writes.',
               'SQL foreign keys are declared in the static cumulative reference; physical constraints and RLS still require verification.',
               'Polymorphic review_event references require schema/table allowlisting, record existence and company-scope checks.',
               'All forms still require runtime and final business acceptance.'],
        physical_postgresql_verified=False,runtime_verified=False,production_authorized=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True,help='New JSON file, never overwrite')
    args=parser.parse_args()
    report=build()
    with args.output.open('x',encoding='utf-8') as out:
        json.dump(report,out,ensure_ascii=False,indent=2);out.write('\n')
    print(json.dumps(report['summary'],ensure_ascii=False))


if __name__=='__main__':main()
