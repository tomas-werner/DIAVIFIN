"""V0.9 pilot: immutable captured reports, checked source references and version keys.
No financial recomputation on the server; a capture is not a certified result.
"""
import json, re, math
from collections import Counter
from fastapi import HTTPException

from functools import wraps
from .modules.reporting.domain import capture_rules as _domain
from .modules.reporting.domain.capture_rules import TEMPLATE, REPORT, SCHEMA, SOURCE_FIELDS, obj, positive_int, capture


def fail(message):
    raise HTTPException(422,message)


def _http(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _domain.CaptureError as exc:
            raise HTTPException(exc.status,str(exc)) from exc
    return wrapped


config=_http(_domain.config)
ref=_http(_domain.ref)
validate_capture=_http(_domain.validate_capture)
validate_reporting=_http(_domain.validate_reporting)
