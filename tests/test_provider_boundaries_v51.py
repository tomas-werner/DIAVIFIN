"""V5.1 provider boundaries and backwards compatibility; no live credentials."""
import ast
import importlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    for old, new in (('cloudinary_storage', 'infrastructure.providers.cloudinary'),
                     ('b2_backup', 'infrastructure.providers.backblaze'),
                     ('market_pg_adapter_rc073', 'modules.procurement.infrastructure.postgres_preview'),
                     ('market_pg_service_rc073', 'modules.procurement.infrastructure.postgres_transactions'),
                     ('market_workflow_rc073', 'modules.procurement.infrastructure.sqlite_workflow'),
                     ('market_api_rc073', 'modules.procurement.presentation.router'),
                     ('normalized_budget_api_recipe', 'modules.budgeting.presentation.recipe_router'),
                     ('normalized_budget_export_recipe', 'modules.budgeting.infrastructure.report_export')):
        legacy = importlib.import_module('backend.' + old)
        canonical = importlib.import_module('backend.' + new)
        assert legacy is canonical, old
    for path in (ROOT / 'backend/modules').glob('*/domain/*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names), path
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names, path
    from backend.modules.procurement.application import workpapers
    from backend.modules.procurement.infrastructure import postgres_preview
    from backend.modules.budgeting.application import recipe_contract
    from backend.modules.budgeting.presentation import recipe_router
    from backend.modules.budgeting.infrastructure import postgres_recipe
    assert postgres_preview.build is workpapers.build
    assert recipe_router.check_result is recipe_contract.check_result
    assert recipe_router.execute is postgres_recipe.execute
    print('PASS modular aliases and domain boundaries (no live I/O)')


if __name__ == '__main__':
    main()
