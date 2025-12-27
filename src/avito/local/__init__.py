"""
Модуль Avito Parser — локальная версия.
"""

from .controller import parse_articles_batch
from .models import ArticleInput, AvitoParseResult, GroupedAvitoResult

__all__ = [
    "parse_articles_batch",
    "ArticleInput",
    "AvitoParseResult",
    "GroupedAvitoResult",
]
