"""Compatibility entry point; implementation: backend.modules.accounting.infrastructure.postgres_numbering."""
import sys
from backend.modules.accounting.infrastructure import postgres_numbering as _implementation
if __name__ == "__main__":
    raise SystemExit(_implementation.main())
sys.modules[__name__] = _implementation
