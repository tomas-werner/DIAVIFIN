"""Compatibility import; canonical implementation: backend.infrastructure.providers.cloudinary."""
import sys
from backend.infrastructure.providers import cloudinary as _implementation
sys.modules[__name__] = _implementation
