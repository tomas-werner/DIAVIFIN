"""Exact reporting values and safe numeric representation for spreadsheet export."""
from decimal import Decimal

def numeric(value):
    """Keep the exact string separately; Excel has a 15-significant-digit limit."""
    if value is None:
        return None
    d = Decimal(value)
    if len(d.normalize().as_tuple().digits) > 15:
        return None
    return format(d, 'f')

