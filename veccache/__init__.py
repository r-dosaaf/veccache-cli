"""Local SQLite cache for text-to-vector responses."""

from .store import CacheEntry, VectorCache, content_hash, normalize_text

__version__ = "0.1.0"

__all__ = ["CacheEntry", "VectorCache", "content_hash", "normalize_text", "__version__"]
