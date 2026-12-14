"""Compatibility import; canonical implementation: backend.modules.procurement.infrastructure.sqlite_workflow."""
import sys
from backend.modules.procurement.infrastructure import sqlite_workflow as _implementation
sys.modules[__name__] = _implementation
