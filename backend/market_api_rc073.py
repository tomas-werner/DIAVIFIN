"""Compatibility import; canonical implementation: backend.modules.procurement.presentation.router."""
import sys
from backend.modules.procurement.presentation import router as _implementation
sys.modules[__name__] = _implementation
