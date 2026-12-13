"""Accounting domain, application and infrastructure separation (offline)."""
import ast
import importlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from backend import cloud_journal, normalized_numbered_journal, normalized_ledger_report
    from backend.modules.accounting.domain import journal_rules
    from backend.modules.accounting.application import numbering_contract, ledger_contract
    from backend.modules.accounting.infrastructure import postgres_numbering, postgres_ledger
    for path in (ROOT / 'backend/modules/accounting').glob('domain/*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names, path
    for path in (ROOT / 'backend/modules/accounting').glob('application/*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert (node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names) or (node.level == 2 and node.module == 'domain'), path
    assert cloud_journal.JournalRecipeError is journal_rules.JournalRecipeError
    assert cloud_journal.parse_lines is journal_rules.parse_lines
    assert cloud_journal.validate_submission is journal_rules.validate_submission
    assert normalized_numbered_journal is postgres_numbering
    assert normalized_ledger_report is postgres_ledger
    assert normalized_numbered_journal.parse is numbering_contract.parse
    assert normalized_ledger_report.check_result is ledger_contract.check_result
    assert ledger_contract.cents('9999999999999999.99') == 999999999999999999
    for path in ('hello.ts', 'neon.ts', '.neon', 'package.json', 'package-lock.json'):
        assert not (ROOT / path).exists(), path
    print('PASS accounting boundaries, exact cents and obsolete setup removal')


if __name__ == '__main__':
    main()
