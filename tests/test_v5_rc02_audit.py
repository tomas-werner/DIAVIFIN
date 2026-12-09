"""Static generator tests only; not a PostgreSQL acceptance test."""
from pathlib import Path
import json, re, sys, tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.v5_rc02_audit import inventory,generate
from tools import v5_preflight as base

def main():
    inv=inventory(); old=base.inventory();ref=inv['reference']
    assert (ref['tables'],ref['columns'],ref['foreign_keys'],ref['unique_key_shapes'])==(162,2507,778,365)
    assert len(inv['alpha_tables'])==12 and len(inv['alpha_install_steps'])==17
    for k in ('tables','columns','foreign_keys'):
        assert sum(x['added'][k] for x in inv['alpha_install_steps'])==ref[k]-old['reference'][k]
    for k in ('tables','columns','foreign_keys','keys','views','schemas'):
        assert set(old[k])<=set(inv[k])
    assert inv['forms']==old['forms'] and not inv['static_errors']
    assert len(inv['static_fk_details'])==778 and not inv['physical_postgresql_verified'] and not inv['production_authorized']
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);generate(p);a={f.name:f.read_bytes() for f in p.iterdir()};generate(p);assert a=={f.name:f.read_bytes() for f in p.iterdir()}
        assert json.loads(a['02_REFERENCE_CUMULATIVE.json'])['reference']==ref
        for f in p.glob('*.sql'):
            text=f.read_text();assert 'READ ONLY;' in text and text.rstrip().endswith('ROLLBACK;')
            assert not re.search(r'(?im)^\s*(INSERT|UPDATE|DELETE|TRUNCATE|ALTER|DROP|CREATE|GRANT|REVOKE|COMMIT|DO|CALL)\b',text)
            assert all(t in text for t in inv['alpha_tables'])
    print('PASS cumulative static inventory: 162 tables, 2507 columns, 778 ordered FKs, 365 keys; deterministic read-only SQL; no physical PostgreSQL')
if __name__=='__main__':main()
