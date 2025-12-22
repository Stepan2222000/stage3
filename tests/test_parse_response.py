"""
Тесты для парсинга ответа модели (_parse_response).
"""
import json

import pytest

from src.stages.agent_1.schema import (
    Agent1Response,
    ListingResult,
    ReferencePhotoResponse,
    ModelResponseError,
)


def parse_response(raw_response: str, expected_count: int = 0) -> Agent1Response:
    """
    Упрощённая версия _parse_response для тестирования.
    """
    from pydantic import ValidationError

    try:
        data = json.loads(raw_response)
        response = Agent1Response.model_validate(data)
        return response
    except json.JSONDecodeError as e:
        raise ModelResponseError(f"Invalid JSON: {e}", raw_response=raw_response)
    except ValidationError as e:
        raise ModelResponseError(f"Pydantic validation error: {e}", raw_response=raw_response)


class TestParseResponse:
    """Тесты парсинга JSON ответа."""

    def test_valid_json(self):
        """Корректный JSON парсится успешно."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    "is_original": True,
                    "is_new": True,
                    "reason": "OEM упаковка",
                    "duplicate_of": None,
                }
            ],
            "reference_photos": [
                {"avito_item_id": "123", "image_order": 1}
            ],
        })

        response = parse_response(raw)

        assert len(response.listings) == 1
        assert response.listings[0].avito_item_id == "123"
        assert response.listings[0].is_original is True
        assert len(response.reference_photos) == 1

    def test_invalid_json(self):
        """Невалидный JSON вызывает ModelResponseError."""
        raw = "not a valid json {{"

        with pytest.raises(ModelResponseError) as exc_info:
            parse_response(raw)

        assert "Invalid JSON" in str(exc_info.value)
        assert exc_info.value.raw_response == raw

    def test_missing_field(self):
        """Отсутствие обязательного поля вызывает ошибку."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    # is_original отсутствует!
                    "is_new": True,
                    "reason": "ok",
                }
            ],
            "reference_photos": [],
        })

        with pytest.raises(ModelResponseError) as exc_info:
            parse_response(raw)

        assert "validation error" in str(exc_info.value).lower()

    def test_empty_lists(self):
        """Пустые списки валидны."""
        raw = json.dumps({
            "listings": [],
            "reference_photos": [],
        })

        response = parse_response(raw)

        assert response.listings == []
        assert response.reference_photos == []

    def test_extra_fields_ignored(self):
        """Лишние поля игнорируются."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    "is_original": True,
                    "is_new": True,
                    "reason": "ok",
                    "extra_field": "ignored",
                }
            ],
            "reference_photos": [],
            "another_extra": 123,
        })

        response = parse_response(raw)

        assert len(response.listings) == 1
        assert response.listings[0].avito_item_id == "123"

    def test_invalid_is_original_type(self):
        """Неправильный тип is_original вызывает ошибку."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    "is_original": "not_a_bool",  # Не конвертируется в bool
                    "is_new": True,
                    "reason": "ok",
                }
            ],
            "reference_photos": [],
        })

        with pytest.raises(ModelResponseError):
            parse_response(raw)

    def test_empty_avito_item_id(self):
        """Пустой avito_item_id вызывает ошибку."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "",  # Пустой!
                    "is_original": True,
                    "is_new": True,
                    "reason": "ok",
                }
            ],
            "reference_photos": [],
        })

        with pytest.raises(ModelResponseError):
            parse_response(raw)

    def test_empty_reason(self):
        """Пустой reason вызывает ошибку."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    "is_original": True,
                    "is_new": True,
                    "reason": "   ",  # Только пробелы!
                }
            ],
            "reference_photos": [],
        })

        with pytest.raises(ModelResponseError):
            parse_response(raw)

    def test_invalid_image_order(self):
        """image_order вне диапазона 1-10 вызывает ошибку."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "123",
                    "is_original": True,
                    "is_new": True,
                    "reason": "ok",
                }
            ],
            "reference_photos": [
                {"avito_item_id": "123", "image_order": 15}  # > 10!
            ],
        })

        with pytest.raises(ModelResponseError):
            parse_response(raw)

    def test_duplicate_of_valid(self):
        """duplicate_of с валидным ID."""
        raw = json.dumps({
            "listings": [
                {
                    "avito_item_id": "A",
                    "is_original": True,
                    "is_new": True,
                    "reason": "ok",
                },
                {
                    "avito_item_id": "B",
                    "is_original": True,
                    "is_new": True,
                    "reason": "duplicate",
                    "duplicate_of": "A",
                },
            ],
            "reference_photos": [],
        })

        response = parse_response(raw)

        assert response.listings[1].duplicate_of == "A"

    def test_multiple_listings(self):
        """Несколько объявлений."""
        raw = json.dumps({
            "listings": [
                {"avito_item_id": f"item_{i}", "is_original": i % 2 == 0, "is_new": True, "reason": "ok"}
                for i in range(10)
            ],
            "reference_photos": [
                {"avito_item_id": "item_0", "image_order": 1},
                {"avito_item_id": "item_2", "image_order": 2},
            ],
        })

        response = parse_response(raw)

        assert len(response.listings) == 10
        assert len(response.reference_photos) == 2
        # Половина — оригиналы (0, 2, 4, 6, 8)
        originals = [l for l in response.listings if l.is_original]
        assert len(originals) == 5
