"""Verify historical integrity and regenerate form contract without DB access."""
import csv, json, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import patrimoine_v5 as p


def main():
    baseline=p.baseline();assert baseline['preserved'] and baseline['baseline_files']==1306
    assert not baseline['missing'] and not baseline['unexpected_changes']
    rows=p.form_matrix();assert len(rows)==115 and sum(r['fields'] for r in rows)==1645
    assert sum(r['seed_sql']=='missing' for r in rows)==8 and sum(r['missing_field_seeds'] for r in rows)==52
    assert all(r['physical_recipe_verified']=='non' and r['normalized_http_write_verified']=='non' for r in rows)
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);a=p.generate(d)
        assert a['forms_runtime_validated']==0 and a['production_authorized'] is False
        assert json.loads((d/'AUDIT_RC01.json').read_text())==a
        assert len(list(csv.DictReader((d/'MATRICE_RACCORDEMENT_115.csv').open(encoding='utf-8-sig'),delimiter=';')))==115
    # Prove a missing historical file is actually detected without touching source.
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);(d/'docs/patrimoine').mkdir(parents=True)
        (d/'docs/patrimoine/BASELINE_ALPHA.sha256').write_text('0'*64+'  historic.py\n')
        assert p.baseline(d)['missing']==['historic.py'] and not p.baseline(d)['preserved']
    print('PASS 1306 historical files, 115 form mappings, 1645 field keys, 8/52 seed delta, missing file rejection; no live data')

if __name__=='__main__':main()
