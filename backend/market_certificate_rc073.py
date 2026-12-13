"""Compatibility facade; pure calculation is in the procurement domain."""
from .modules.procurement.domain.certificate import (
    ZERO, CENT, PRICE, SETTLEMENT, require, rows, shape, integer, text, day,
    number, money, fmt, validated, calculate, _calculate,
)
