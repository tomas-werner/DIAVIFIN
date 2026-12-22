"""Rebuild only the three neutral CSV fixtures from the RC06.5 source contract.
Never writes the historical workbook or live data; verify the original digests.
"""
import csv
import hashlib
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    'docs/patrimoine/MATRICE_RACCORDEMENT_115.csv': 'deee8f714af93ec33dc60db04e634d9f1769bc0decad894ac76423a843688ffc',
    'integrations/neutral/v5_preflight/03_RECETTE_115_FORMULAIRES.csv': '0526525b5f5faca3e214fe4bbebdac65afa4508fbd75e08159b09ac7f8fb439e',
    'integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv': '25447b33e1e6bed8507e57473449f8aa3dbfcc5feafc1f27087ef2c706ee7767',
}


def csv_bytes(rows):
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), delimiter=';')
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode('utf-8-sig')


def payloads():
    from tools import patrimoine_v5, v5_preflight
    return {
        'docs/patrimoine/MATRICE_RACCORDEMENT_115.csv': csv_bytes(patrimoine_v5.form_matrix()),
        'integrations/neutral/v5_preflight/03_RECETTE_115_FORMULAIRES.csv': csv_bytes(v5_preflight.inventory()['forms']),
        'integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv': b'code;name;nature;expected_side;parent_code\n0900;Compte enfant fictif A;other;mixed;09\n09;Collectif fictif;other;mixed;\n0901;Compte enfant fictif B;other;mixed;09\n',
    }


def verify(root=ROOT):
    root = Path(root).resolve()
    for name, expected in EXPECTED.items():
        path = root / name
        if not path.is_file() or any(p.is_symlink() for p in (path, *path.parents) if root in p.parents):
            raise ValueError('Missing or linked fixture: ' + name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Unexpected fixture digest: ' + name)
    return EXPECTED.copy()


def prepare(root=ROOT):
    root = Path(root).resolve()
    data = payloads()
    # Git omits the chart batch directory when it contains no tracked files.
    # Only this generated leaf can be absent, never its parent or source directories.
    chart_dir = root / 'integrations/neutral/v5_chart_batch'
    for name, payload in data.items():
        path = root / name
        if hashlib.sha256(payload).hexdigest() != EXPECTED[name]:
            raise ValueError('Neutral fixture changed; explicit review required: ' + name)
        new_chart = path.parent == chart_dir and not chart_dir.exists() and chart_dir.parent.is_dir()
        if (not path.parent.is_dir() and not new_chart) or any(
                p.is_symlink() for p in (path, *path.parents) if root in p.parents):
            raise ValueError('Missing or linked fixture path: ' + name)
        if path.exists() and (not path.is_file() or path.read_bytes() != payload):
            raise ValueError('Existing fixture differs; refusing overwrite: ' + name)
    # Keep validation ahead of any writes, including directory creation.
    if not chart_dir.exists():
        chart_dir.mkdir()
    for name, payload in data.items():
        path = root / name
        if not path.exists():
            with path.open('xb') as f:
                f.write(payload)
    return verify(root)


if __name__ == '__main__':
    for name, digest in prepare().items():
        print(digest, name)
