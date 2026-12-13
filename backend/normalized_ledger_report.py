"""Compatibility entry point; implementation: backend.modules.accounting.infrastructure.postgres_ledger."""
import sys
from backend.modules.accounting.infrastructure import postgres_ledger as _implementation
if __name__ == "__main__":
    raise SystemExit(_implementation.main())
sys.modules[__name__] = _implementation
