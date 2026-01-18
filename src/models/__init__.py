"""
Модели данных для локального pipeline валидации.

Базовые модели (base):
    - ValidationStatus, Image, Listing, ArticleResult

Модели Agent 1 (agent1):
    - ProcessedImage, PreparedListing, DeduplicationMap, PreparedData

ПРИМЕЧАНИЕ: Контейнер avito_data_scrape имеет СВОИ модели и НЕ импортирует отсюда.
"""

from src.models.base import (
    ValidationStatus,
    Image,
    Listing,
    ArticleResult,
)

from src.models.agent1 import (
    ProcessedImage,
    PreparedListing,
    DeduplicationMap,
    PreparedData,
)

from src.models.agent2 import (
    Agent2Dossier,
    Agent2Response,
    Agent2Result,
    WeightInfo,
)

__all__ = [
    # Base
    "ValidationStatus",
    "Image",
    "Listing",
    "ArticleResult",
    # Agent 1
    "ProcessedImage",
    "PreparedListing",
    "DeduplicationMap",
    "PreparedData",
    # Agent 2
    "Agent2Dossier",
    "Agent2Response",
    "Agent2Result",
    "WeightInfo",
]
