"""Regression and dependency direction for the first migrated domain modules."""
import ast
import sys
from pathlib import Path
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.modules.accounting.domain import account_codes, frameworks
from backend.modules.budgeting.domain import planning_rules
from backend.modules.procurement.domain import certificate
from backend import account_code_policy, accounting_frameworks, market_certificate_rc073, planning_controls
from fastapi import HTTPException


def main():
    domains = sorted((ROOT / "backend" / "modules").glob("*/domain/*.py"))
    assert len(domains) >= 4
    for path in domains:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert all(alias.name.split(".")[0] in sys.stdlib_module_names for alias in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split(".")[0] in sys.stdlib_module_names, path
    assert account_code_policy.digits is account_codes.digits
    assert account_code_policy.exact is account_codes.exact
    assert accounting_frameworks.catalogue is frameworks.catalogue
    assert market_certificate_rc073.calculate is certificate.calculate
    assert account_codes.exact("0012345678", 10)
    assert not account_codes.exact(1234567890, 10)
    assert not account_codes.digits("１２３")
    assert frameworks.compatible("CGNC") and not frameworks.compatible("OTHER")
    assert planning_rules.amount("0") == Decimal("0")
    assert planning_controls.amount("-1") == Decimal("-1")
    for value in (True, "NaN", "0.00001", "Infinity"):
        try:
            planning_rules.amount(value)
        except planning_rules.PlanningValidationError:
            pass
        else:
            raise AssertionError(value)
        try:
            planning_controls.amount(value)
        except HTTPException as error:
            assert error.status_code == 422
        else:
            raise AssertionError(value)
    print("PASS V5.1 domain boundaries and compatibility")


if __name__ == "__main__":
    main()
