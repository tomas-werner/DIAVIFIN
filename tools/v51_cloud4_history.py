"""Plan and verify a populated Cloud4 recovery using the isolated recipe only."""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys

from tools.v51_cumulative_recovery import CLOUD4, DATABASE, require

SHELL = 'database/recipe_normalized.sh'
OUTSIDE = ('python', 'tests/test_market_source_postgres_rc073.py')
HEX = re.compile(r'[0-9a-f]{64}')


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def plan(root, commit, sources, steps, read_exact):
    require(re.fullmatch(r'[0-9a-f]{40}', commit), 'Exact commit required')
    require(len(sources) == 33 and [s['order'] for s in sources] == list(range(1, 34)), 'Unexpected source manifest')
    paths = [s['source'] for s in sources]
    require(len(set(paths)) == 33, 'Duplicate source manifest')
    require(len(steps) == 48 and steps[0] == ('bash', SHELL) and steps[-1] == OUTSIDE
            and OUTSIDE not in steps[:-1], 'Unexpected profile boundary')
    # The separate market recipe creates objects outside the 162-table contract.
    steps = tuple(steps[:-1])
    files = {}

    def read(path):
        p = PurePosixPath(path)
        require(not p.is_absolute() and '..' not in p.parts and p.as_posix() == path
                and re.fullmatch(r'(database|integrations/neutral|tests)/[A-Za-z0-9_./-]+', path), 'Unexpected profile path')
        data = read_exact(path)
        candidate = root / path
        require(candidate.resolve().is_relative_to(root.resolve()) and not candidate.is_symlink()
                and candidate.read_bytes() == data, 'Working file differs: ' + path)
        files[path] = sha256(data).hexdigest()
        return data

    shell = read(SHELL).decode('utf-8')
    shell_sql = ['database/' + name for name in re.findall(r'^psql -X -v ON_ERROR_STOP=1 -f (\S+)$', shell, re.M)]
    require(shell_sql and len(shell_sql) == sum(line.startswith('psql ') for line in shell.splitlines()), 'Unexpected shell SQL invocation')
    for path in shell_sql:
        read(path)
    sql_paths = list(shell_sql)
    for step in steps[1:]:
        require((len(step) == 2 and step[0] == 'psql' and step[1].endswith('.sql'))
                or (len(step) in (2, 3) and step[0] == 'python' and step[1].startswith('tests/')
                    and step[1].endswith('.py') and (len(step) == 2 or step[2] == '--postgres')), 'Unexpected profile command')
        read(step[1])
        if step[0] == 'psql':
            sql_paths.append(step[1])
    require([p for p in sql_paths if p in paths] == paths, 'Cumulative source ordering differs')
    require(all(files[p] == row['sha256'] for p, row in zip(paths, sources)), 'Source digest differs')
    return {'commit': commit, 'ordered_sources_sha256': digest(sources),
            'ordered_profile_sha256': digest({'steps': steps, 'files': files}),
            'steps': steps, 'files': files}


def prepare(root, commit, sql_sha256):
    from tools.recipe_postgres_rc301 import PROFILES
    from tools.sql_kit_inventory_v51 import git
    from tools.sql_cumulative_v51 import generate
    require(git(root, 'rev-parse', 'HEAD').decode().strip() == commit, 'Checkout mismatch')
    require(not git(root, 'status', '--porcelain', '--untracked-files=no').strip(), 'Modified checkout')
    payload, manifest = generate(root, commit)
    require(sha256(payload).hexdigest() == sql_sha256, 'Cumulative generation differs')
    return plan(root, commit, manifest['sources'], PROFILES['cloud-journal'][1],
                lambda path: git(root, 'show', commit + ':' + path))


def populate(prepared, port, password, directory, client):
    """Only called within a newly created loopback source cluster; no standalone CLI."""
    from tools import recipe_postgres_rc301 as runner
    directory.mkdir(mode=0o700)
    # Child fixtures inherit no application credentials or cloud configuration.
    base = {'PATH': os.pathsep.join((str(client), str(Path(sys.executable).parent), os.defpath, '/usr/local/bin')),
            'HOME': str(directory), 'TMPDIR': str(directory), 'LANG': 'C.UTF-8', 'PYTHONNOUSERSITE': '1'}
    env = runner.env_for(base, 'cloud-journal', port, password, directory)
    require(env['PGHOST'] == '127.0.0.1' and env['PGDATABASE'] == DATABASE, 'Invalid disposable profile target')
    env['PGSSLMODE'] = 'disable'
    from contextlib import redirect_stdout
    report = {'steps': []}
    with redirect_stdout(sys.stderr):
        for step in prepared['steps']:
            actual = ([str(client / 'psql'), '-X', '-v', 'ON_ERROR_STOP=1', '-f', step[1]]
                      if step[0] == 'psql' else [sys.executable if step[0] == 'python' else step[0], *step[1:]])
            require(runner.task(report, 'cloud-journal:' + step[1], actual, env, 600), 'Historical fixture step failed: ' + step[1])
    return len(report['steps'])


def snapshot(tables):
    require({k for k in tables if k.startswith('cloud4.')} == CLOUD4, 'Incomplete Cloud4 table inventory')
    result = {}
    for name in sorted(CLOUD4):
        count, checksum = tables[name]
        require(type(count) is int and count > 0, 'Empty historical fixture: ' + name)
        require(isinstance(checksum, str) and HEX.fullmatch(checksum)
                and checksum != sha256(b'[]').hexdigest(), 'Invalid history digest: ' + name)
        result[name] = {'rows': count, 'sha256': checksum}
    return result


def compare(before, after):
    left, right = snapshot(before), snapshot(after)
    require(left == right, 'Restored Cloud4 history differs')
    return {'before': left, 'after': right, 'tables_populated_and_compared': len(left),
            'rows_compared': sum(x['rows'] for x in left.values())}
