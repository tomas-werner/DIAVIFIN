"""Public recipe scope and exact fixture recovery, without private data."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.prepare_public_recipe import EXPECTED, prepare, verify
from tools.package_release import ROOT, REGISTRY_PATH, REQUIRED, safe_files
from tools.recipe_postgres_rc301 import PROFILES


def main():
    assert verify() == EXPECTED
    public = {p.as_posix() for p in safe_files(public_recipe=True)}
    assert set(EXPECTED) <= public and REGISTRY_PATH not in public
    # All executable profile inputs must survive extraction of the neutral ZIP.
    profile_inputs = {cmd[1] for _, steps in PROFILES.values() for cmd in steps
                      if cmd[0] in ('bash', 'python', 'psql')}
    assert profile_inputs <= public, 'Missing recipe inputs: ' + ', '.join(sorted(profile_inputs - public))
    allocation_assets = {'database/recipe_v5_actual_allocation.sh',
                         'database/migrations/027_allocation_evidence_projection_TEST.sql',
                         'database/migrations/028_normalized_allocation_candidates_TEST.sql',
                         'tests/test_budget_actual_after_approval_v5.py'}
    assert allocation_assets <= REQUIRED and allocation_assets <= public
    deployment_assets = set(["compose.neon-private.yaml","Dockerfile.cloud6","backend/private_neon_host.py","deployment/neon-host.env.example","deployment/diavifin-neon-private.service.example","README.md"])
    assert deployment_assets <= REQUIRED and deployment_assets <= public, 'Incomplete portable deployment kit'
    # Check the guide in the checkout and again from the unpacked ZIP.
    assert {name for name in public if name.lower().endswith(('.md', '.markdown', '.mdx'))} == {'README.md'}
    guide = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert '## HTTPS privé' in guide.splitlines()
    for number in range(1, 19):
        assert guide.count(f'| B{number:02d} |') == 1, number
    if (ROOT / '.git').exists():
        import subprocess
        tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
        assert [p for p in tracked if p.lower().endswith(('.md', '.markdown', '.mdx'))
                or Path(p).stem.lower() == 'readme'] == ['README.md']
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
        chart = root / 'integrations/neutral/v5_chart_batch'
        chart.rmdir()  # A fresh Git checkout has no empty directories.
        if sys.platform.startswith('linux'):
            outside = root / 'other'
            outside.mkdir()
            chart.symlink_to(outside, target_is_directory=True)
            try:
                prepare(root)
            except ValueError:
                assert not list(outside.iterdir())
                assert not any((root / name).exists() for name in EXPECTED)
            else:
                raise AssertionError('Linked chart directory accepted')
            chart.unlink()
        assert prepare(root) == EXPECTED
        assert chart.is_dir() and not chart.is_symlink()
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
