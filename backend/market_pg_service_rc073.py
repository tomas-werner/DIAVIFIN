"""Compatibility import; canonical implementation: backend.modules.procurement.infrastructure.postgres_transactions."""
import sys
from backend.modules.procurement.infrastructure import postgres_transactions as _implementation
sys.modules[__name__] = _implementation
