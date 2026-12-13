"""Treasury/taxation domain isolation and compatibility (synthetic only)."""
import ast
from datetime import date
from decimal import Decimal
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi import HTTPException
from backend import bank_controls, fiscal_reference
from backend.modules.treasury.domain import bank_rules
from backend.modules.taxation.domain import fiscal_rules


def main():
    for module in (bank_rules, fiscal_rules):
        tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names
    assert bank_rules.amt('00012.3400') == Decimal('12.3400')
    assert bank_rules.amt(None, Decimal(0)) == Decimal(0)
    assert bank_controls.day('2024-02-29') == date(2024, 2, 29)
    for fn, invalid in ((bank_rules.amt, True), (bank_rules.amt, '0.00001'), (bank_rules.day, '2026-02-30')):
        try:
            fn(invalid)
        except bank_rules.BankValidationError:
            pass
        else:
            raise AssertionError(invalid)
    for fn, invalid in ((bank_controls.amt, True), (bank_controls.amt, '0.00001'), (bank_controls.day, '2026-02-30')):
        try:
            fn(invalid)
        except HTTPException as exc:
            assert exc.status_code == 422
        else:
            raise AssertionError(invalid)
    profile = {'rules': [{'code':'FICTIF','direction':'both','valid_from':'2026-01-01','valid_until':'2026-12-31','rate':'0'}], 'fiscal_rules': []}
    assert fiscal_rules.select_rule(profile, '2026-01-01', 'TVA', 'FICTIF', 'sale')['rate'] == '0'
    for tax_type, code, day, direction, status in (
        ('TVA','FICTIF','2026-01-01',None,422),
        ('TVA','FICTIF','2027-01-01','sale',409),
        ('TVA','ABSENT','2026-01-01','sale',409),
        ('IS','FICTIF','2026-01-01','sale',422),
        ('IS','FICTIF','2026-01-01',None,409),
    ):
        try:
            fiscal_rules.select_rule(profile, day, tax_type, code, direction)
        except fiscal_rules.FiscalRuleError as exc:
            assert exc.status == status
        else:
            raise AssertionError((tax_type, code, day, direction))
    print('PASS treasury/taxation domain boundaries, exact amounts and no fiscal fallback')


if __name__ == '__main__':
    main()
