"""Canonical feature sources and temporary, byte-identical compatibility mirrors.
Only the explicit registry is accepted; no dynamic input or network access.
"""
from pathlib import Path

FEATURE_SOURCES = {'financial_engine.js': 'features/financial_analysis/domain/engine.js', 'financial_studio.js': 'features/financial_analysis/presentation/studio.js', 'bank_engine.js': 'features/treasury/domain/engine.js', 'bank_studio.js': 'features/treasury/presentation/studio.js', 'planning_engine.js': 'features/fpa/domain/engine.js', 'planning_studio.js': 'features/fpa/presentation/studio.js', 'reporting_engine.js': 'features/reporting/domain/engine.js', 'reporting_studio.js': 'features/reporting/presentation/studio.js', 'review_engine.js': 'features/risk/domain/engine.js', 'review_studio.js': 'features/risk/presentation/studio.js', 'formula_engine.js': 'shared/domain/formula_engine.js', 'app.js': 'presentation/shell/app.js', 'runtime-config.js': 'config/runtime-config.js', 'shared.js': 'shared/services/workspace.js', 'customization.js': 'features/preferences/presentation/customization.js', 'missions.js': 'features/missions/presentation/board.js', 'studio.js': 'features/data_entry/presentation/studio.js', 'rc23_accounting.js': 'features/accounting/presentation/workspace.js', 'rc271_proposals.js': 'features/accounting/presentation/proposals.js', 'rc272_reference.js': 'features/accounting/presentation/reference.js', 'rc273_assets.js': 'features/accounting/presentation/assets.js', 'rc274_closing.js': 'features/accounting/presentation/closing_review.js', 'rc275_closing_ops.js': 'features/accounting/presentation/closing_operations.js', 'rc281_exchange.js': 'features/integrations/presentation/sage_exchange.js', 'rc282_cycle.js': 'features/business_cycle/presentation/review.js', 'rc283_adapter.js': 'features/integrations/presentation/external_adapter.js', 'rc291_analysis.js': 'features/financial_analysis/presentation/advanced.js'}


def read_sources(frontend):
    root = Path(frontend).resolve()
    sources = {}
    for legacy, canonical in FEATURE_SOURCES.items():
        paths = (root / legacy, root / canonical)
        for path in paths:
            if not path.is_file() or any(p.is_symlink() for p in (path, *path.parents) if root in p.parents):
                raise ValueError('Missing or linked frontend source: ' + str(path.relative_to(root)))
        payload = paths[1].read_bytes()
        if payload != paths[0].read_bytes():
            raise ValueError('Frontend compatibility mirror differs: ' + legacy + ' -> ' + canonical)
        sources[legacy] = paths[1].read_text(encoding='utf-8')
    return sources


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1] / 'frontend'
    print('Verified canonical feature sources:', len(read_sources(root)))
