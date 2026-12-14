"""Verify feature sources, compatibility mirrors and deterministic neutral build."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.frontend_sources import FEATURE_SOURCES, read_sources


def rejected(fn, text):
    try:
        fn()
    except ValueError as exc:
        assert text in str(exc), exc
    else:
        raise AssertionError('Invalid frontend layout accepted')


def main():
    frontend = ROOT / 'frontend'
    sources = read_sources(frontend)
    assert len(sources) == 27 and len(set(FEATURE_SOURCES.values())) == 27
    assert set(sources) == set(FEATURE_SOURCES)
    catalog = json.loads((frontend / 'catalog.json').read_text(encoding='utf-8'))
    assert len(catalog['forms']) == 115
    assert sum(len(f['fields']) for f in catalog['forms']) == 1645
    with tempfile.TemporaryDirectory(prefix='diavifin-feature-') as td:
        tmp = Path(td)
        shutil.copytree(frontend, tmp / 'frontend')
        (tmp / 'tools').mkdir()
        shutil.copyfile(ROOT / 'tools/frontend_sources.py', tmp / 'tools/frontend_sources.py')
        shutil.copyfile(ROOT / 'build.py', tmp / 'build.py')
        # The isolated directory has no private source or local environment.
        subprocess.run([sys.executable, 'build.py'], cwd=tmp, check=True, capture_output=True)
        html = (tmp / 'DIAVIFIN.html').read_bytes()
        assert html == (ROOT / 'DIAVIFIN.html').read_bytes(), 'Neutral build differs from packaged application'
        assert b'const RC23_MPI_SEED=null;' in html
        folder = tmp / 'frontend'
        legacy = folder / 'bank_engine.js'
        old = legacy.read_bytes()
        legacy.write_bytes(old + b'\n// drift')
        rejected(lambda: read_sources(folder), 'mirror differs')
        result = subprocess.run([sys.executable, 'build.py'], cwd=tmp, capture_output=True)
        assert result.returncode != 0 and b'mirror differs' in result.stderr
        assert (tmp / 'DIAVIFIN.html').read_bytes() == html, 'Failed build overwrote existing application'
        legacy.write_bytes(old)
        source = folder / FEATURE_SOURCES['bank_engine.js']
        source.unlink()
        rejected(lambda: read_sources(folder), 'Missing or linked')
        if hasattr(source, 'symlink_to'):
            try:
                source.symlink_to(legacy)
            except OSError:
                pass  # Windows may disallow symlinks for this account.
            else:
                rejected(lambda: read_sources(folder), 'Missing or linked')
    print('PASS 27 feature sources, 115 forms, 1645 fields, neutral build, mirror drift and missing/linked rejection')


if __name__ == '__main__':
    main()
