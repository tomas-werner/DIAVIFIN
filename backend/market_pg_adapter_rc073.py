"""Compatibility import; canonical implementation: backend.modules.procurement.infrastructure.postgres_preview."""
import sys
from backend.modules.procurement.infrastructure import postgres_preview as _implementation
sys.modules[__name__] = _implementation
