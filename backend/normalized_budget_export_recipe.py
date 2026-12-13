"""Compatibility import; canonical implementation: backend.modules.budgeting.infrastructure.report_export."""
import sys
from backend.modules.budgeting.infrastructure import report_export as _implementation
sys.modules[__name__] = _implementation
