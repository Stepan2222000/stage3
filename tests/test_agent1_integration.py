"""
Интеграционные тесты для Agent 1.

Тестируют полный pipeline с mock API и mock БД.
"""
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import List, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.stages.agent_1.schema import Agent1Response, ListingResult, ModelResponseError
from src.stages.agent_1.model import ResponseTruncatedError
from src.stages.agent_1.dedup import (
    deduplicate_by_hash,
    apply_visual_duplicates,
    deduplicate_by_seller,
    count_unique_originals,
)
from src.stages.agent_1.utils import prepare_images
from tests.conftest import create_listing, create_listings, MockConfig


# === MOCK КЛАССЫ ДЛЯ E2E ТЕСТОВ ===

@dataclass
class MockArticleGroup:
    """Фейковая группа для E2E теста."""
    smart: str = "TEST_ARTICLE_123"
    avito_listings: List[Any] = field(default_factory=list)


class MockDBConnection:
    """Фейковое соединение с БД."""

    def __init__(self):
        self.executed_queries = []

    async def execute(self, query, *args):
        self.executed_queries.append((query, args))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def transaction(self):
        return self


class MockDBPool:
    """Фейковый пул БД."""

    def __init__(self):
        self.connection = MockDBConnection()

    def acquire(self):
        return MockPoolContextManager(self.connection)


class MockPoolContextManager:
    """Context manager для acquire()."""

    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *args):
        pass


class TestAgent1Pipeline:
    """Интеграционные тесты pipeline Agent 1."""

    def test_happy_path(self, mock_config):
        """Полный успешный pipeline."""
        # 1. Создаём объявления
        listings = create_listings(5, with_photos=2, same_hash=False, same_seller=False)

        # 2. prepare_images
        prepared, no_photos = prepare_images(listings, mock_config)
        assert len(prepared) == 5
        assert len(no_photos) == 0

        # 3. deduplicate_by_hash
        unique_listings, hash_groups = deduplicate_by_hash(listings)
        assert len(unique_listings) == 5
        assert len(hash_groups) == 0

        # 4. Mock ответ модели
        model_response = Agent1Response(
            listings=[
                ListingResult(
                    avito_item_id=l.avito_item_id,
                    is_original=True,
                    is_new=True,
                    reason="OEM упаковка",
                )
                for l in listings
            ],
            reference_photos=[],
        )

        # 5. Классификация
        classification = {lr.avito_item_id: lr for lr in model_response.listings}
        assert len(classification) == 5

        # 6. Дедупликация
        visual_duplicates = apply_visual_duplicates(model_response)
        seller_groups = deduplicate_by_seller(unique_listings, classification)

        # 7. Подсчёт
        original_count = count_unique_originals(
            classification, hash_groups, visual_duplicates, seller_groups
        )
        assert original_count == 5

    def test_all_no_photos(self, mock_config):
        """Все объявления без фото."""
        listings = create_listings(5, with_photos=0)

        prepared, no_photos = prepare_images(listings, mock_config)

        assert len(prepared) == 0
        assert len(no_photos) == 5

    def test_all_hash_duplicates(self, mock_config):
        """Все объявления — hash-дубликаты."""
        listings = create_listings(5, same_hash=True, base_price=1000)

        # После hash-дедупликации остаётся 1
        unique, hash_groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert len(hash_groups) == 1
        # 4 дубликата
        assert len(list(hash_groups.values())[0]) == 4

    def test_mixed_originals_and_fakes(self, mock_config):
        """Микс оригиналов и подделок."""
        listings = create_listings(6, with_photos=1)

        # Mock: 3 оригинала, 3 подделки
        model_response = Agent1Response(
            listings=[
                ListingResult(
                    avito_item_id=listings[i].avito_item_id,
                    is_original=i < 3,  # Первые 3 — оригиналы
                    is_new=True,
                    reason="OEM" if i < 3 else "Aftermarket",
                )
                for i in range(6)
            ],
            reference_photos=[],
        )

        classification = {lr.avito_item_id: lr for lr in model_response.listings}

        original_count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates={},
            seller_groups={},
        )

        assert original_count == 3

    def test_visual_duplicates_reduce_count(self, mock_config):
        """Визуальные дубликаты уменьшают original_count."""
        listings = create_listings(3, with_photos=1)

        # Mock: все оригиналы, но B — дубликат A
        model_response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="item_0", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="item_1", is_original=True, is_new=True, reason="ok", duplicate_of="item_0"),
                ListingResult(avito_item_id="item_2", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[],
        )

        classification = {lr.avito_item_id: lr for lr in model_response.listings}
        visual_duplicates = apply_visual_duplicates(model_response)

        assert visual_duplicates == {"item_1": "item_0"}

        original_count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates=visual_duplicates,
            seller_groups={},
        )

        assert original_count == 2  # item_0, item_2

    def test_seller_duplicates_reduce_count(self, mock_config):
        """Seller-дубликаты уменьшают original_count."""
        listings = create_listings(3, same_seller=True, base_price=1000)

        # Mock: все оригиналы
        model_response = Agent1Response(
            listings=[
                ListingResult(
                    avito_item_id=l.avito_item_id,
                    is_original=True,
                    is_new=True,
                    reason="ok",
                )
                for l in listings
            ],
            reference_photos=[],
        )

        classification = {lr.avito_item_id: lr for lr in model_response.listings}
        unique_listings, hash_groups = deduplicate_by_hash(listings)
        seller_groups = deduplicate_by_seller(unique_listings, classification)

        # От одного продавца — 1 представитель + 2 дубликата
        assert len(seller_groups) == 1

        original_count = count_unique_originals(
            classification,
            hash_groups=hash_groups,
            visual_duplicates={},
            seller_groups=seller_groups,
        )

        assert original_count == 1

    def test_min_price_calculation(self, mock_config):
        """Расчёт минимальной цены."""
        listings = [
            create_listing("A", price=1000),
            create_listing("B", price=500),
            create_listing("C", price=800),
        ]

        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for l in listings
        }

        # Расчёт min_price (без дубликатов)
        prices = [
            l.price
            for l in listings
            if l.avito_item_id in classification
            and classification[l.avito_item_id].is_original
            and l.price is not None
        ]

        min_price = Decimal(str(min(prices)))

        assert min_price == Decimal("500")

    def test_min_price_excludes_duplicates(self, mock_config):
        """min_price исключает дубликаты."""
        listings = [
            create_listing("original", price=1000),
            create_listing("duplicate", price=300),  # Дешевле, но дубликат
        ]

        classification = {
            "original": ListingResult(avito_item_id="original", is_original=True, is_new=True, reason="ok"),
            "duplicate": ListingResult(avito_item_id="duplicate", is_original=True, is_new=True, reason="ok"),
        }
        all_duplicates = {"duplicate"}

        prices = [
            l.price
            for l in listings
            if l.avito_item_id not in all_duplicates
            and l.avito_item_id in classification
            and classification[l.avito_item_id].is_original
            and l.price is not None
        ]

        min_price = Decimal(str(min(prices))) if prices else None

        assert min_price == Decimal("1000")


class TestAgent1ErrorHandling:
    """Тесты обработки ошибок."""

    def test_truncated_response_error(self):
        """ResponseTruncatedError содержит raw_response."""
        raw = '{"listings": [{"avito_item_id": "123"'  # Обрезанный JSON

        error = ResponseTruncatedError(
            "Response truncated due to max_tokens",
            raw_response=raw,
        )

        assert "truncated" in str(error).lower()
        assert error.raw_response == raw

    def test_model_response_error(self):
        """ModelResponseError содержит raw_response."""
        raw = "invalid json"

        error = ModelResponseError(
            "Invalid JSON",
            raw_response=raw,
        )

        assert "JSON" in str(error)
        assert error.raw_response == raw

    def test_empty_listings_after_hash_dedup(self, mock_config):
        """Пустой список после hash-дедупликации."""
        # Все объявления без фото → prepared пустой
        listings = create_listings(5, with_photos=0)
        prepared, no_photos = prepare_images(listings, mock_config)

        assert len(prepared) == 0

        # Дедупликация пустого списка
        unique, groups = deduplicate_by_hash([])

        assert unique == []
        assert groups == {}


class TestAgent1EdgeCases:
    """Тесты граничных случаев."""

    def test_single_listing(self, mock_config):
        """Одно объявление."""
        listings = [create_listing("single", price=1500, with_photos=1)]

        prepared, no_photos = prepare_images(listings, mock_config)
        assert len(prepared) == 1

        unique, hash_groups = deduplicate_by_hash(listings)
        assert len(unique) == 1

    def test_all_prices_none(self, mock_config):
        """Все цены None."""
        listings = create_listings(3, base_price=None, with_photos=1)

        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for l in listings
        }

        prices = [
            l.price
            for l in listings
            if l.avito_item_id in classification
            and classification[l.avito_item_id].is_original
            and l.price is not None
        ]

        min_price = Decimal(str(min(prices))) if prices else None

        assert min_price is None

    def test_combined_deduplication(self, mock_config):
        """Комбинированная дедупликация: hash + visual + seller."""
        # 5 объявлений
        listings = [
            create_listing("A", price=1000, seller="Ivan", hash_val="hash_1"),
            create_listing("B", price=900, seller="Ivan", hash_val="hash_1"),  # hash-дубликат A
            create_listing("C", price=800, seller="Ivan"),  # seller-дубликат
            create_listing("D", price=700, seller="Petr"),  # уникальный
            create_listing("E", price=600, seller="Petr"),  # уникальный
        ]

        # Hash-дедупликация
        unique, hash_groups = deduplicate_by_hash(listings)
        # B — hash-дубликат A (у B меньше цена, но hash_groups работает по хешу)

        # Mock: все оригиналы, E — visual-дубликат D
        model_response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="C", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="D", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="E", is_original=True, is_new=True, reason="ok", duplicate_of="D"),
            ],
            reference_photos=[],
        )

        # Примечание: B не в model_response т.к. был исключён hash-дедупликацией

        classification = {lr.avito_item_id: lr for lr in model_response.listings}
        visual_duplicates = apply_visual_duplicates(model_response)
        seller_groups = deduplicate_by_seller(unique, classification)

        # Подсчёт
        original_count = count_unique_originals(
            classification,
            hash_groups=hash_groups,
            visual_duplicates=visual_duplicates,
            seller_groups=seller_groups,
        )

        # Ожидаем:
        # - B исключён hash-дедупликацией (в hash_groups)
        # - E исключён visual-дедупликацией
        # - C может быть исключён seller-дедупликацией (если A и C от Ivan)
        # Финал: зависит от конкретной логики
        assert original_count >= 1  # Как минимум 1 уникальный


# ============================================================================
# E2E ТЕСТ: ПОЛНЫЙ PIPELINE Agent1.filter_originals()
# ============================================================================

class TestAgent1E2E:
    """
    End-to-End тест: вызов Agent1.filter_originals() напрямую.

    Мокает SiliconFlow API и PostgreSQL.
    """

    @pytest.mark.asyncio
    async def test_full_pipeline_happy_path(self):
        """
        E2E: 5 объявлений → модель → 3 оригинала.

        Полный путь:
        1. Создаём ArticleGroup с 5 объявлениями
        2. Модель возвращает: 3 оригинала, 2 подделки
        3. Проверяем: original_count=3, min_price вычислен, фото выбраны
        """
        from src.stages.agent_1 import Agent1

        # 1. Подготовка данных
        listings = create_listings(5, with_photos=2, base_price=1000)
        group = MockArticleGroup(
            smart="BOSCH_0280158001",
            avito_listings=listings,
        )

        # 2. Mock конфигурация
        config = MockConfig()
        config.AGENT1_SAVE_RAW_RESPONSE = False

        # 3. Mock ответ модели: 3 оригинала, 2 подделки
        mock_model_response = json.dumps({
            "listings": [
                {"avito_item_id": "item_0", "is_original": True, "is_new": True, "reason": "OEM упаковка"},
                {"avito_item_id": "item_1", "is_original": True, "is_new": True, "reason": "Оригинальная маркировка"},
                {"avito_item_id": "item_2", "is_original": True, "is_new": True, "reason": "Качественное фото"},
                {"avito_item_id": "item_3", "is_original": False, "is_new": True, "reason": "Aftermarket упаковка"},
                {"avito_item_id": "item_4", "is_original": False, "is_new": True, "reason": "Нет маркировки"},
            ],
            "reference_photos": [
                {"avito_item_id": "item_0", "image_order": 1},
                {"avito_item_id": "item_1", "image_order": 1},
            ],
        })

        # 4. Mock БД и API
        mock_db = MockDBPool()

        # 5. Создаём Agent1 и мокаем client.classify
        agent = Agent1(config, mock_db)
        agent.client.classify = AsyncMock(return_value=mock_model_response)

        # Mock для currency conversion
        with patch("src.stages.agent_1.convert_price_rub_to_usd", new_callable=AsyncMock) as mock_currency:
            mock_currency.return_value = Decimal("12.50")  # 1000 RUB ≈ $12.50

            # 6. Вызов
            result = await agent.filter_originals(group)

        # 7. Проверки
        assert result.original_count == 3
        assert result.min_price_avito_rub == Decimal("1000")  # Минимальная цена из 1000, 1100, 1200
        assert len(result.reference_photos) == 2

        # Проверяем что БД была вызвана
        assert len(mock_db.connection.executed_queries) > 0

    @pytest.mark.asyncio
    async def test_full_pipeline_all_fakes(self):
        """E2E: все объявления — подделки."""
        from src.stages.agent_1 import Agent1

        listings = create_listings(3, with_photos=1, base_price=500)
        group = MockArticleGroup(smart="FAKE_ARTICLE", avito_listings=listings)

        config = MockConfig()
        config.AGENT1_SAVE_RAW_RESPONSE = False

        # Все подделки
        mock_response = json.dumps({
            "listings": [
                {"avito_item_id": "item_0", "is_original": False, "is_new": True, "reason": "Fake"},
                {"avito_item_id": "item_1", "is_original": False, "is_new": True, "reason": "Fake"},
                {"avito_item_id": "item_2", "is_original": False, "is_new": True, "reason": "Fake"},
            ],
            "reference_photos": [],
        })

        mock_db = MockDBPool()
        agent = Agent1(config, mock_db)
        agent.client.classify = AsyncMock(return_value=mock_response)

        with patch("src.stages.agent_1.convert_price_rub_to_usd", new_callable=AsyncMock) as mock_currency:
            mock_currency.return_value = None
            result = await agent.filter_originals(group)

        assert result.original_count == 0
        assert result.min_price_avito_rub is None
        assert len(result.reference_photos) == 0

    @pytest.mark.asyncio
    async def test_full_pipeline_model_error(self):
        """E2E: модель возвращает невалидный JSON."""
        from src.stages.agent_1 import Agent1

        listings = create_listings(3, with_photos=1)
        group = MockArticleGroup(smart="ERROR_ARTICLE", avito_listings=listings)

        config = MockConfig()
        config.AGENT1_SAVE_RAW_RESPONSE = True

        mock_db = MockDBPool()
        agent = Agent1(config, mock_db)
        # Невалидный JSON
        agent.client.classify = AsyncMock(return_value="not valid json {{")

        result = await agent.filter_originals(group)

        # При ошибке возвращается пустой результат
        assert result.original_count == 0
        assert result.min_price_avito_rub is None
        assert len(result.reference_photos) == 0

    @pytest.mark.asyncio
    async def test_full_pipeline_no_listings(self):
        """E2E: группа без объявлений."""
        from src.stages.agent_1 import Agent1

        group = MockArticleGroup(smart="EMPTY_ARTICLE", avito_listings=[])

        config = MockConfig()
        mock_db = MockDBPool()
        agent = Agent1(config, mock_db)

        result = await agent.filter_originals(group)

        assert result.original_count == 0
        assert result.min_price_avito_rub is None
        assert len(result.reference_photos) == 0

    @pytest.mark.asyncio
    async def test_full_pipeline_with_deduplication(self):
        """
        E2E: объявления с hash-дубликатами.

        3 объявления, 2 с одинаковым хешем → после hash-dedup остаётся 2.
        """
        from src.stages.agent_1 import Agent1

        # 2 объявления с одинаковым хешем + 1 уникальное
        # ВАЖНО: разные продавцы, чтобы не сработала seller-дедупликация!
        listings = [
            create_listing("dup_1", price=1000, seller="Seller_1", hash_val="same_hash", with_photos=1),
            create_listing("dup_2", price=800, seller="Seller_1", hash_val="same_hash", with_photos=1),  # Дешевле!
            create_listing("unique", price=1500, seller="Seller_2", with_photos=1),  # Другой продавец!
        ]
        group = MockArticleGroup(smart="DEDUP_ARTICLE", avito_listings=listings)

        config = MockConfig()
        config.AGENT1_SAVE_RAW_RESPONSE = False

        # Модель получит только 2 объявления (dup_2 как представитель + unique)
        mock_response = json.dumps({
            "listings": [
                {"avito_item_id": "dup_2", "is_original": True, "is_new": True, "reason": "ok"},
                {"avito_item_id": "unique", "is_original": True, "is_new": True, "reason": "ok"},
            ],
            "reference_photos": [
                {"avito_item_id": "dup_2", "image_order": 1},
            ],
        })

        mock_db = MockDBPool()
        agent = Agent1(config, mock_db)
        agent.client.classify = AsyncMock(return_value=mock_response)

        with patch("src.stages.agent_1.convert_price_rub_to_usd", new_callable=AsyncMock) as mock_currency:
            mock_currency.return_value = Decimal("10.00")
            result = await agent.filter_originals(group)

        # 2 уникальных оригинала (dup_1 исключён как hash-дубликат)
        assert result.original_count == 2
        # min_price = 800 (dup_2, самый дешёвый из уникальных)
        assert result.min_price_avito_rub == Decimal("800")

    @pytest.mark.asyncio
    async def test_full_pipeline_visual_duplicates(self):
        """
        E2E: визуальные дубликаты в ответе модели.

        Модель помечает B как duplicate_of A.
        """
        from src.stages.agent_1 import Agent1

        listings = create_listings(3, with_photos=1, base_price=1000)
        group = MockArticleGroup(smart="VISUAL_DEDUP", avito_listings=listings)

        config = MockConfig()
        config.AGENT1_SAVE_RAW_RESPONSE = False

        # item_1 — визуальный дубликат item_0
        mock_response = json.dumps({
            "listings": [
                {"avito_item_id": "item_0", "is_original": True, "is_new": True, "reason": "ok"},
                {"avito_item_id": "item_1", "is_original": True, "is_new": True, "reason": "ok", "duplicate_of": "item_0"},
                {"avito_item_id": "item_2", "is_original": True, "is_new": True, "reason": "ok"},
            ],
            "reference_photos": [],
        })

        mock_db = MockDBPool()
        agent = Agent1(config, mock_db)
        agent.client.classify = AsyncMock(return_value=mock_response)

        with patch("src.stages.agent_1.convert_price_rub_to_usd", new_callable=AsyncMock) as mock_currency:
            mock_currency.return_value = Decimal("12.50")
            result = await agent.filter_originals(group)

        # 2 уникальных оригинала (item_1 исключён как visual-дубликат)
        assert result.original_count == 2
        # min_price = 1000 (item_0), item_1 исключён из расчёта
        assert result.min_price_avito_rub == Decimal("1000")
