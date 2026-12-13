"""Identity domain boundaries, policy ceilings and TOTP replay (synthetic only)."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.modules.identity.domain import access_policies as p, totp
from backend import read_access as r, write_access as w, access_matrix as a, mfa


def main():
    for module in (p, totp):
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names
    assert r.canonical('filtered', {}, True) == p.read_policy('filtered', {}, True, catalog=r.catalog)
    assert w.canonical({}, []) == p.write_policy({}, [], catalog=w.catalog)
    assert r.scalar is p.scalar and a.ROW_ACTIONS is p.ROW_ACTIONS
    assert mfa.code_at is totp.code_at and mfa.matching_counter is totp.matching_counter
    for role in p.ROW_ACTIONS:
        assert p.effective_ceiling(role, False, {'mode':'full'}, None, catalog=w.catalog) == ({}, [])
        assert p.effective_ceiling(role, True, {'mode':'filtered'}, None, catalog=w.catalog) == ({}, [])
        families, special = p.effective_ceiling(role, True, {'mode':'full'}, {'families':{},'special':[]}, catalog=w.catalog)
        assert not any(families.values()) and not special
    families, special = p.effective_ceiling('viewer', True, {'mode':'full'}, None, catalog=w.catalog)
    assert not any(families.values()) and not special
    for policy in (lambda: r.canonical('full', {'unknown':['value']}, True),
                   lambda: r.canonical('filtered', {}, True, years=['x','x']),
                   lambda: w.canonical({}, ['unknown'])):
        try:
            policy()
        except ValueError:
            pass
        else:
            raise AssertionError('invalid policy accepted')
    assert p.scalar({'secret':'not exported'}) is None and p.scalar('x'*513) is None
    assert p.scalar(float('inf')) is None and p.scalar(0) == 0
    secret = b'12345678901234567890'
    assert totp.code_at(secret, 1) == '287082'
    assert totp.matching_counter(secret, '287082', 59, -1) == 1
    assert totp.matching_counter(secret, '287082', 59, 1) is None
    assert totp.matching_counter(secret, 'bad', 59) is None
    print('PASS identity boundaries, fail-closed policy ceilings and TOTP replay')


if __name__ == '__main__':
    main()
