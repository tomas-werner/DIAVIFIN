"""Generate a new cumulative SQL recipe from a reviewed exact Git commit.

Read-only Git inputs; no database or network access. The historical kit stays
unchanged. Output is an explicitly opted-in, empty isolated recipe only.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.sql_kit_inventory_v51 import audit, git, KIT, CUMULATIVE, KNOWN_DRIFT

TEMPLATE_BLOB = 'a4c7ae786e19c9ab4f535ce14c11e079c2af2515'
SECTION = re.compile(r'^-- =+ (\d+)/(\d+) (\S+) =+\n', re.M)
BOUNDARY = re.compile(r'^(BEGIN|COMMIT);[ \t]*$', re.M)
PREFIX = 'SET LOCAL search_path=pg_catalog,public;\nSET LOCAL lock_timeout TO DEFAULT;\n'
FOOTER = ('-- End of installation transaction. Full structural diagnostic must still be run.\n'
          'COMMIT;\nSELECT current_database() AS installed_recipe_database, false AS production_authorized;\n')
OLD_TITLE = '-- DIAVIFIN V5.0 RC06.4 - INSTALLATION CUMULATIVE DE RECETTE, PAS PRODUCTION.\n'
OPT_IN = """DO $v51_isolated_guard$ BEGIN
 IF current_setting('diavifin.v51_isolated_recipe', true) IS DISTINCT FROM '1' THEN
   RAISE EXCEPTION 'V5.1 isolated recipe requires explicit session opt-in';
 END IF;
END $v51_isolated_guard$;

"""


def render_section(data):
    text = data.decode('utf-8')
    if '\r' in text or BOUNDARY.findall(text) != ['BEGIN', 'COMMIT']:
        raise ValueError('Unexpected source transaction boundaries or line endings')
    return PREFIX + BOUNDARY.sub(lambda m: '-- original transaction boundary: ' + m[1], text).rstrip() + '\n\n\n'


def generate(root, sha, *, expected_count=33, known_drift=KNOWN_DRIFT, template_blob=TEMPLATE_BLOB):
    inventory = audit(root, sha, expected_count=expected_count, known_drift=known_drift)
    actual = git(root, 'rev-parse', sha + ':' + KIT + CUMULATIVE).decode().strip()
    if actual != template_blob:
        raise ValueError('Historical cumulative template changed: explicit review required')
    template = git(root, 'cat-file', 'blob', actual).decode('utf-8')
    sections = list(SECTION.finditer(template))
    if (len(sections) != expected_count or not template.startswith(OLD_TITLE)
            or not template.endswith(FOOTER)):
        raise ValueError('Unexpected historical template envelope')
    header = template[:sections[0].start()]
    if header.count('\nBEGIN;\n') != 1 or not header.endswith('\n\n'):
        raise ValueError('Unexpected historical transaction header')
    # Keep every historical guard and replace only the explanatory title.
    # The additional opt-in is checked within the transaction, before DDL.
    header = header.replace(OLD_TITLE,
        '-- DIAVIFIN V5.1 - CUMULATIVE SYNTHETIC RECIPE ONLY, NEVER PRODUCTION.\n'
        '-- Exact Git commit: ' + sha + '\n'
        '-- Current reviewed source blobs; historical envelope retained.\n'
        '-- Requires session setting diavifin.v51_isolated_recipe=1.\n', 1)
    pieces = [header, OPT_IN]
    sources = []
    for i, (row, marker) in enumerate(zip(inventory['sources'], sections)):
        if marker[3] != row['source'] or int(marker[1]) != i+1 or int(marker[2]) != expected_count:
            raise ValueError('Unexpected cumulative section order')
        end = sections[i+1].start() if i+1 < len(sections) else len(template)-len(FOOTER)
        historical = git(root, 'cat-file', 'blob', row['archive_blob'])
        current = git(root, 'cat-file', 'blob', row['current_blob'])
        if template[marker.end():end] != render_section(historical):
            raise ValueError('Historical section not reproducible: ' + row['source'])
        pieces.extend([marker[0], render_section(current)])
        sources.append({'order': i+1, 'source': row['source'], 'git_blob': row['current_blob'],
                        'sha256': hashlib.sha256(current).hexdigest(),
                        'differs_from_historical': not row['identical']})
    pieces.append(FOOTER)
    payload = ''.join(pieces).encode('utf-8')
    proof = {'commit': sha, 'scope': 'isolated_synthetic_recipe_only',
             'historical_template_blob': actual, 'source_count': len(sources), 'sources': sources,
             'sql_sha256': hashlib.sha256(payload).hexdigest(), 'sql_bytes': len(payload),
             'historical_sections_reproduced': len(sources),
             'required_database': 'diavifin_test_normalized_cloud4',
             'required_session_opt_in': 'diavifin.v51_isolated_recipe=1',
             'sql_executed': False, 'physical_postgresql_verified': False,
             'production_authorized': False}
    if template_blob == TEMPLATE_BLOB:
        from tools.migration_versions import LOCK, verify
        lock = json.loads(git(root, 'cat-file', 'blob', sha+':'+LOCK))
        proof['revision_head'] = verify(lock, sources)
    return payload, proof


def write_outputs(directory, payload, proof):
    # New directory only: neither historical artifacts nor prior reports can be overwritten.
    directory.mkdir(exist_ok=False)
    with (directory/'installation-v51-synthetic.sql').open('xb') as f:
        f.write(payload)
    with (directory/'manifest.json').open('x', encoding='utf-8') as f:
        f.write(json.dumps(proof, indent=2, ensure_ascii=True) + '\n')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=ROOT)
    p.add_argument('--sha', required=True)
    p.add_argument('--output-dir', type=Path, required=True)
    args = p.parse_args()
    payload, proof = generate(args.root, args.sha)
    write_outputs(args.output_dir, payload, proof)
    print('Generated', proof['source_count'], 'reviewed SQL sections; SHA-256', proof['sql_sha256'])
    print('Static generation only; no database execution; production_authorized=false')


if __name__ == '__main__':
    main()
