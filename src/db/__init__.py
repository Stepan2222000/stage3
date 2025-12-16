"""
Database module.

Provides connection pools and schema for Knowledge Base.
"""

from .connection import (
    ConnectionPool,
    get_kb_pool,
    get_smart_pool,
)

__all__ = [
    "ConnectionPool",
    "get_kb_pool",
    "get_smart_pool",
]
