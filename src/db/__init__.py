"""
Модуль работы с базами данных.
"""
from src.db.connection import (
    get_smart_db_pool,
    close_smart_db_pool,
    find_smart_by_article,
)

__all__ = [
    "get_smart_db_pool",
    "close_smart_db_pool",
    "find_smart_by_article",
]
