"""
Pydantic схемы для валидации JSON ответа модели Agent 1.

@alg: agent-1/parse-response
"""
from typing import List, Optional, Set
from pydantic import BaseModel, field_validator, model_validator
import structlog

log = structlog.get_logger(__name__)


class ListingResult(BaseModel):
    """Результат классификации одного объявления."""

    avito_item_id: str
    is_original: bool
    is_new: bool
    reason: str
    duplicate_of: Optional[str] = None

    @field_validator("avito_item_id", "reason")
    @classmethod
    def non_empty_string(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Field cannot be empty")
        return v.strip()


class ReferencePhotoResponse(BaseModel):
    """Эталонное фото, выбранное моделью."""

    avito_item_id: str  # Модель возвращает avito_item_id, НЕ database ID
    image_order: int

    @field_validator("image_order")
    @classmethod
    def valid_image_order(cls, v: int) -> int:
        if v < 1 or v > 10:
            raise ValueError("image_order must be between 1 and 10")
        return v


class Agent1Response(BaseModel):
    """
    Полный ответ модели Agent 1.

    Примечание: min_price_rub вычисляется ПРОГРАММНО в Agent 1,
    а НЕ возвращается моделью.
    """

    listings: List[ListingResult]
    reference_photos: List[ReferencePhotoResponse]

    @model_validator(mode="after")
    def validate_reference_photos_from_originals(self) -> "Agent1Response":
        """Проверяем что reference_photos ссылаются на оригиналы."""
        original_ids: Set[str] = {
            lr.avito_item_id
            for lr in self.listings
            if lr.is_original
        }

        for ref in self.reference_photos:
            if ref.avito_item_id not in original_ids:
                log.warning(
                    "reference_photo_not_from_original",
                    avito_item_id=ref.avito_item_id,
                    image_order=ref.image_order,
                )

        return self


class Agent1ValidationError(Exception):
    """Ошибка валидации ответа Agent 1."""

    def __init__(self, message: str, raw_response: Optional[str] = None):
        super().__init__(message)
        self.raw_response = raw_response


class ModelResponseError(Exception):
    """Ошибка при получении ответа от модели."""

    def __init__(self, message: str, raw_response: Optional[str] = None):
        super().__init__(message)
        self.raw_response = raw_response
