"""Offline finance domain boundaries and compatibility, using synthetic values."""
import ast
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.modules.financial_analysis.domain import metrics, scoring, valuation
from backend.modules.fpa.domain import projection, investment
from backend import financial_analysis as fa, financial_diagnostic as fd, financial_scoring as fs, fpa_review as fr, normalized_fpa as nf, valuation_review as vr
from fastapi import HTTPException


def main():
    for module in (metrics, scoring, valuation, projection, investment):
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names
    assert fa.calculation is metrics.calculation and fd.comparison is metrics.compare_annual
    assert fs.CATALOG is scoring.CATALOG and fr.quant is projection.quant and nf.investment is investment.investment
    assert metrics.round_exact(Fraction(-1, 20000)) == '-0.0001'
    assert metrics.calculation(Decimal('0'), Decimal('2'))['value'] == '0.0000'
    assert metrics.calculation(Decimal('1'), Decimal('0'))['value'] is None
    assert [scoring.risk_points(v, 'higher_better', 2, 1) for v in (None, 2, Fraction(3, 2), 1)] == [None, 0, 50, 100]
    try:
        fa.coverage([], [])
    except HTTPException as error:
        assert error.status_code == 409
    else:
        raise AssertionError('missing source accepted')
    opening = dict(OPEN_FIXED=Decimal('1'), OPEN_BFR=Decimal('0'), OPEN_CASH=Decimal('0'), OPEN_DEBT=Decimal('0'), OPEN_EQUITY=Decimal('0'))
    try:
        fr.run(opening, [], ('base', Decimal('0'), Decimal('0')))
    except HTTPException as error:
        assert error.status_code == 422
    else:
        raise AssertionError('unbalanced opening accepted')
    args = (date(2026, 1, 1), [{'date': date(2027, 1, 1), 'amount': Decimal('110')}], 'none', Decimal('.1'), Decimal('0'), None, Decimal('0'), Decimal('0'))
    result, error = vr.calc(*args)
    assert error is None and result['enterprise_value'] == '100.0000'
    assert result == valuation.calc(*args, metrics.fmt)[0]
    assert investment.investment([Decimal('110')], Decimal('100'), Decimal('.1'))['npv'] == '0.00'
    print('PASS finance domain boundaries, exact arithmetic and HTTP compatibility')


if __name__ == '__main__':
    main()
