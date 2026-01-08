"""
Базовые модели данных для локального pipeline.

ПРИМЕЧАНИЕ: Контейнер avito_data_scrape имеет СВОЮ копию этих моделей
(с дополнительными полями id, listing_id и методами from_row для БД).
Это архитектурное решение — контейнер изолирован.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


class ValidationStatus(str, Enum):
    """Статус валидации из zamer_sys (final_passed)."""
    PASSED = "passed"
    REJECTED = "rejected"


@dataclass
class Image:
    """Изображение объявления (упрощённая версия для локальных модулей)."""
    image_order: int           # Порядок фото (1-based)
    image_data: bytes          # Бинарные данные
    image_hash: str            # SHA256 хеш для дедупликации


@dataclass
class Listing:
    """Объявление Avito (упрощённая версия для локальных модулей)."""
    avito_item_id: str                        # Уникальный ID для ответа модели
    articulum: str                            # Вариант написания артикула
    title: str                                # Заголовок для анализа
    description: str                          # Описание для текстовой дедупликации
    price: int                                # Цена RUB
    seller_name: str                          # Для дедупликации по продавцу
    characteristics: Dict[str, str] = field(default_factory=dict)
    images: List[Image] = field(default_factory=list)


@dataclass
class ArticleResult:
    """Результат обработки артикула от Avito Parser."""
    articulum: str                            # smart_article (ключ группировки)
    listings: List[Listing] = field(default_factory=list)
    from_cache: int = 0                       # Количество из кэша
    newly_parsed: int = 0                     # Новых спарсенных
    failed: int = 0                           # Ошибки парсинга
    removed: int = 0                          # Удалённые на Avito
