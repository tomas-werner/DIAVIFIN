"""Public recipe scope and exact fixture recovery, without private data."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.prepare_public_recipe import EXPECTED, prepare, verify
from tools.package_release import ROOT, REGISTRY_PATH, safe_files


def main():
    assert verify() == EXPECTED
    public = {p.as_posix() for p in safe_files(public_recipe=True)}
    assert set(EXPECTED) <= public and REGISTRY_PATH not in public
    # Full-release gate must still require the historical workbook.
    if not (ROOT / REGISTRY_PATH).exists():
        try:
            safe_files()
        except RuntimeError as exc:
            assert REGISTRY_PATH in str(exc)
        else:
            raise AssertionError('Full release accepted missing historical register')
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name in EXPECTED:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
        assert prepare(root) == EXPECTED
        assert prepare(root) == EXPECTED
        bad = root / next(iter(EXPECTED))
        bad.write_bytes(b'changed')
        try:
            prepare(root)
        except ValueError:
            assert bad.read_bytes() == b'changed'
        else:
            raise AssertionError('Changed fixture overwritten')
    print('PASS public recipe: exact neutral assets, explicit workbook exclusion and no overwrite. Historical register not certified.')


if __name__ == '__main__':
    main()
