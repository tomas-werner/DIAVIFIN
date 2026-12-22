"""RC01: audit the frozen Alpha source and generate the form integration matrix.
No database/network access; no user records. Not a production acceptance test.
"""
from pathlib import Path, PurePosixPath
from collections import Counter
import argparse, csv, hashlib, json, re
from tools.reconcile_catalog_rc22 import contract
from tools.v5_preflight import inventory
from backend import normalized_read, normalized_references, normalized_accounting_setup, normalized_commercial_references
from backend.grid_query import catalog

ROOT=Path(__file__).resolve().parents[1]
DIR=ROOT/'docs/patrimoine'
ALLOWED_CHANGES={'README.md','tools/package_release.py','run_recipe.py'}


def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def baseline(root=ROOT):
    manifest=root/'docs/patrimoine/BASELINE_ALPHA.sha256'
    expected={}
    for line in manifest.read_text(encoding='utf-8').splitlines():
        match=re.fullmatch(r'([0-9a-f]{64})  (.+)',line)
        if not match: raise ValueError('Malformed baseline')
        checksum,name=match.groups(); p=PurePosixPath(name)
        if p.is_absolute() or '..' in p.parts or '\\' in name or p.as_posix()!=name or name in expected:
            raise ValueError('Unsafe or duplicate baseline entry')
        expected[name]=checksum
    unchanged=[]; changed=[]; missing=[]
    for name,checksum in sorted(expected.items()):
        p=root/name
        if not p.is_file() or any(q.is_symlink() for q in (p,*p.parents) if q!=root and root in q.parents):
            missing.append(name)
        elif digest(p)!=checksum: changed.append(name)
        else: unchanged.append(name)
    return {'baseline_files':len(expected),'unchanged_count':len(unchanged),'changed':changed,'missing':missing,
            'approved_changes':sorted(ALLOWED_CHANGES),'unexpected_changes':sorted(set(changed)-ALLOWED_CHANGES),
            'baseline_manifest_sha256':digest(manifest),'preserved':not missing and set(changed)<=ALLOWED_CHANGES}


def form_matrix():
    inv=inventory(); con=contract()
    missing=Counter(r[0] for r in con['new_fields']); modules=catalog()['modules']
    rows=[]
    for f in inv['forms']:
        table=f['target_table']; services=[]
        read=table in normalized_read.COLUMNS
        if read: services.append('backend/normalized_read.py')
        if table in normalized_references.FORMS: services.append('backend/normalized_references.py')
        if table in {normalized_commercial_references.WAREHOUSE,normalized_commercial_references.PARTY,normalized_commercial_references.ITEM}:
            services.append('backend/normalized_commercial_references.py')
        if table in normalized_accounting_setup.FORMS: services.append('backend/normalized_accounting_setup.py')
        # Only explicit allowlists count. Other specialized engines may exist; no
        # guessed association or claim that a form is fully wired.
        scope='projection HTTP historique (lecture)' if read else ''
        if len(services)>int(read): scope+=(' ; ' if scope else '')+'service V5 de recette (perimetre partiel)'
        rows.append({'form_code':f['form_code'],'label':f['label'],'family':f['family'],
                     'modules':', '.join(m['code'] for m in modules if f['family'] in m.get('families',[])),
                     'target_table':table,'fields':f['fields'],'seed_sql':f['sql_catalog_seed'],
                     'missing_field_seeds':missing[table],'explicit_services':'; '.join(services),
                     'explicit_scope':scope or 'A qualifier : moteur specialise ou lecture seule',
                     'api_projection_candidate':'/api/collab/workspaces/{wid}/normalized?table='+table if read else '',
                     'normalized_http_write_verified':'non','physical_recipe_verified':'non',
                     'read_evidence':'','write_or_readonly_evidence':'','permission_evidence':'','business_signoff':'',
                     'next_action':'Diagnostiquer et tester le catalogue; definir le contrat lecture/ecriture et droits; joindre les preuves.'})
    assert len(rows)==len({r['form_code'] for r in rows})==115
    assert sum(r['fields'] for r in rows)==1645 and sum(r['missing_field_seeds'] for r in rows)==52
    return rows


def generate(output=DIR, *, candidate=False):
    state=baseline()
    if candidate:
        from tools.candidate_integrity import verify
        if output.resolve()==DIR.resolve():
            raise ValueError('Candidate evidence requires a separate directory')
        state=verify(private=True)
    elif not state['preserved']: raise ValueError('Baseline missing or changed outside the RC01 allowlist')
    rows=form_matrix(); con=contract(); inv=inventory()
    output.mkdir(parents=True,exist_ok=True)
    with (output/'MATRICE_RACCORDEMENT_115.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),delimiter=';');writer.writeheader();writer.writerows(rows)
    report={'release':'5.1' if candidate else '5.0-rc01','baseline':state,'catalogue':con['summary'],'sql_baseline_rc22':inv['reference'],
            'explicit_projection_http_forms':sum(bool(x['api_projection_candidate']) for x in rows),
            'explicit_service_candidates':sum(bool(x['explicit_services']) for x in rows),
            'forms_runtime_validated':0,'physical_postgresql_verified':False,'production_authorized':False,
            'registry_sha256':digest(DIR/'Registre_Existant_2026-12-08.xlsx'),
            'limitations':['Matrice conservatrice: seules les listes explicites de quatre services sont rapprochees.',
                           'Le SQL de base ne contient pas les extensions Alpha; le registre detaille conserve leur inventaire.',
                           'Les metadonnees manquantes ont un correctif historique, a recetter sur PostgreSQL.']}
    (output/('AUDIT_V51.json' if candidate else 'AUDIT_RC01.json')).write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=DIR);args=p.parse_args()
    print(json.dumps(generate(args.output),indent=2,ensure_ascii=False))

if __name__=='__main__':main()
