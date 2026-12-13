"""Compatibility import; canonical implementation: backend.infrastructure.providers.backblaze."""
import sys
from backend.infrastructure.providers import backblaze as _implementation
if __name__ == '__main__':
    raise SystemExit(_implementation.main())
sys.modules[__name__] = _implementation
