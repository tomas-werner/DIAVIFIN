"""Synthetic Git repository: exact SHA, mirror drift and conservative references."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.frontend_consumer_inventory import inventory


def run(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.PIPE).decode().strip()


def put(root, path, text):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')


def commit(root):
    run(root, 'add', '--all')
    run(root, '-c', 'user.name=Recipe', '-c', 'user.email=recipe@example.invalid', 'commit', '-qm', 'neutral')
    return run(root, 'rev-parse', 'HEAD')


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        run(root, 'init', '-q')
        put(root, 'tools/frontend_sources.py', "FEATURE_SOURCES = {'app.js': 'presentation/shell/app.js', 'bank.js': 'features/bank/domain/engine.js'}\n")
        for path in ('frontend/app.js', 'frontend/presentation/shell/app.js', 'frontend/bank.js', 'frontend/features/bank/domain/engine.js'):
            put(root, path, 'module.exports = 1;\n')
        put(root, 'backend/a runner.cjs', 'require("../frontend/app.js");\nconst dynamic = "bank" + ".js";\n')
        put(root, 'tests/check.js', 'require("../frontend/bank.js");\n')
        put(root, 'frontend/index.html', '<script src="app.js"></script>\n')
        put(root, 'docs/notes.md', 'Old path frontend/app.js\n')
        put(root, 'DIAVIFIN.html', 'var old = "app.js";\n')
        put(root, 'private/fixture.js', 'require("../frontend/app.js");\n')
        put(root, 'DIAVIFIN_MPI.html', 'app.js\n')
        put(root, 'tests/similar.js', 'const x = "notapp.js app.jsx";\n')
        sha = commit(root)
        put(root, 'frontend/app.js', 'dirty working tree\n')
        put(root, 'backend/untracked.js', 'app.js\n')
        report = inventory(root, sha)
        assert report['commit'] == sha and report['all_mirrors_identical']
        assert not report['safe_to_remove_mirrors']
        app, bank = report['mirrors']
        refs = {r['path']: r for r in app['references']}
        assert refs['backend/a runner.cjs']['kind'] == 'explicit_legacy_path'
        assert refs['backend/a runner.cjs']['line'] == 1
        assert refs['frontend/index.html']['kind'] == 'name_candidate'
        assert refs['docs/notes.md']['origin'] == 'documentation'
        assert refs['DIAVIFIN.html']['origin'] == 'generated'
        assert refs['tools/frontend_sources.py']['origin'] == 'registry'
        assert not {'private/fixture.js', 'DIAVIFIN_MPI.html', 'tests/similar.js', 'backend/untracked.js'} & refs.keys()
        assert any(r['path'] == 'tests/check.js' for r in bank['references'])
        assert not any(r['path'] == 'backend/a runner.cjs' for r in bank['references'])
        drift = commit(root)
        assert not inventory(root, drift)['all_mirrors_identical']
        (root / 'frontend/features/bank/domain/engine.js').unlink()
        missing = commit(root)
        assert not inventory(root, missing)['all_mirrors_identical']
        try:
            inventory(root, 'HEAD')
        except ValueError:
            pass
        else:
            raise AssertionError('Mutable ref accepted')
        put(root, 'tools/frontend_sources.py', "FEATURE_SOURCES = {'app.js': '../outside.js'}\n")
        unsafe = commit(root)
        try:
            inventory(root, unsafe)
        except ValueError:
            pass
        else:
            raise AssertionError('Unsafe registry accepted')
    print('PASS exact Git SHA, consumer references, excluded data, dirty tree isolation, drift, missing source and unsafe registry rejection')


if __name__ == '__main__':
    main()
