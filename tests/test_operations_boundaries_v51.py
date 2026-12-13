"""Pure commercial/property/cost/reporting behavior and compatibility."""
import ast
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.modules.commercial.domain import cycle, exact_values
from backend.modules.real_estate.domain import register
from backend.modules.controlling.domain import cost_allocation
from backend.modules.reporting.domain import excel_precision
from backend import business_cycle as bc, real_estate as re, normalized_commercial_proposals as prop, normalized_cost_price as cost, management_reporting as mr
from fastapi import HTTPException


def main():
    for module in (cycle, exact_values, register, cost_allocation, excel_precision):
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(n.name.split('.')[0] in sys.stdlib_module_names for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module and node.module.split('.')[0] in sys.stdlib_module_names
    assert bc.analyze is cycle.analyze and bc.invoice_amounts is cycle.invoice_amounts
    assert prop.money is exact_values.money and mr.numeric is excel_precision.numeric
    assert bc.invoice_amounts(Decimal('3'),Decimal('100'),Decimal('.1'),Decimal('.2')) == (Decimal('270'),Decimal('54'),Decimal('324'))
    assert bc.d(None) is None and bc.d('0') == 0
    assert re.analyze({},date(2026,1,1)) == register.analyze({},date(2026,1,1),bc=cycle)
    assert re.amount('-1') is None and re.amount('0') == 0
    for amount in (Decimal('.01'), Decimal('-.01'), Decimal('100.01'), Decimal('-100.01')):
        result=cost._split(amount,{'b':'1','a':'1','c':'1'})
        assert sum(result.values()) == amount
        assert result == cost_allocation.split(amount,{'c':'1','b':'1','a':'1'},exact_values.dec)
    assert cost._split(Decimal('.01'),{'b':'1','a':'1'}) == {'a':Decimal('.01'),'b':Decimal('0')}
    assert mr.numeric('1234567890123456') is None and mr.numeric('0') == '0'
    try:
        bc.allocation_open({}, {'values':{}})
    except HTTPException as exc:
        assert exc.status_code == 422
    else:
        raise AssertionError('missing year accepted')
    print('PASS operations domain boundaries, exact monetary conservation and HTTP compatibility')

if __name__ == '__main__':
    main()
