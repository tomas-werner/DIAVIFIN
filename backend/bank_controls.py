"""Legacy HTTP adapter for treasury domain validation."""
from functools import wraps
from fastapi import HTTPException
from .modules.treasury.domain import bank_rules as _rules

BANK_CODES = _rules.BANK_CODES


def fail(msg):
    raise HTTPException(422,msg)


def _http(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _rules.BankValidationError as exc:
            raise HTTPException(422, str(exc)) from exc
    return wrapped


key = _http(_rules.key)
amt = _http(_rules.amt)
day = _http(_rules.day)
ref = _http(_rules.ref)
movement = _http(_rules.movement)
year_open = _http(_rules.year_open)
validate_bank_controls = _http(_rules.validate_bank_controls)
