"""
Тесты для дедупликации (dedup.py).
"""
import pytest

from src.stages.agent_1.dedup import (
    deduplicate_by_hash,
    apply_visual_duplicates,
    deduplicate_by_seller,
    count_unique_originals,
)
from src.stages.agent_1.schema import Agent1Response, ListingResult, ReferencePhotoResponse
from tests.conftest import create_listing, create_listings


class TestDeduplicateByHash:
    """Тесты дедупликации по хешу."""

    def test_no_duplicates(self):
        """Все уникальные хеши."""
        listings = create_listings(5, same_hash=False)
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 5
        assert len(groups) == 0

    def test_two_duplicates(self):
        """Два объявления с одинаковым хешем."""
        listings = [
            create_listing("A", price=1000, hash_val="same_hash"),
            create_listing("B", price=500, hash_val="same_hash"),
        ]
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert len(groups) == 1
        # Представитель — с минимальной ценой (B)
        assert unique[0].avito_item_id == "B"
        assert "A" in groups["B"]

    def test_all_duplicates(self):
        """Все 5 объявлений с одинаковым хешем."""
        listings = create_listings(5, same_hash=True, base_price=1000)
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert len(groups) == 1
        # 4 дубликата в группе
        assert len(list(groups.values())[0]) == 4

    def test_no_hash(self):
        """Объявление без хеша считается уникальным."""
        listing = create_listing("no_hash", with_photos=0)
        # Без фото = без хеша
        listings = [listing]
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert len(groups) == 0

    def test_whitespace_hash(self):
        """Хеш из пробелов считается отсутствующим."""
        listing = create_listing("whitespace", with_photos=1, hash_val="   ")
        listings = [listing]
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert len(groups) == 0

    def test_min_price_representative(self):
        """Представитель выбирается по минимальной цене."""
        listings = [
            create_listing("expensive", price=2000, hash_val="same"),
            create_listing("cheap", price=500, hash_val="same"),
            create_listing("medium", price=1000, hash_val="same"),
        ]
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert unique[0].avito_item_id == "cheap"
        assert unique[0].price == 500

    def test_none_price_last(self):
        """Объявления без цены идут в конец сортировки."""
        listings = [
            create_listing("no_price", price=None, hash_val="same"),
            create_listing("has_price", price=500, hash_val="same"),
        ]
        unique, groups = deduplicate_by_hash(listings)

        assert len(unique) == 1
        assert unique[0].avito_item_id == "has_price"


class TestApplyVisualDuplicates:
    """Тесты визуальной дедупликации."""

    def test_no_visual_duplicates(self):
        """Нет визуальных дубликатов."""
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[],
        )
        duplicates = apply_visual_duplicates(response)

        assert duplicates == {}

    def test_one_visual_duplicate(self):
        """Один визуальный дубликат."""
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok", duplicate_of="A"),
            ],
            reference_photos=[],
        )
        duplicates = apply_visual_duplicates(response)

        assert duplicates == {"B": "A"}

    def test_invalid_duplicate_of(self, caplog):
        """Невалидный duplicate_of (ссылка на несуществующий ID)."""
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok", duplicate_of="XXX"),
            ],
            reference_photos=[],
        )
        duplicates = apply_visual_duplicates(response)

        # Невалидная ссылка игнорируется
        assert duplicates == {}

    def test_chain_duplicates(self):
        """Цепочка дубликатов: B→A, C→B."""
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok", duplicate_of="A"),
                ListingResult(avito_item_id="C", is_original=True, is_new=True, reason="ok", duplicate_of="B"),
            ],
            reference_photos=[],
        )
        duplicates = apply_visual_duplicates(response)

        assert duplicates == {"B": "A", "C": "B"}


class TestDeduplicateBySeller:
    """Тесты дедупликации по продавцу."""

    def test_different_sellers(self):
        """Разные продавцы — нет дубликатов."""
        listings = create_listings(5, same_seller=False)
        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for l in listings
        }
        groups = deduplicate_by_seller(listings, classification)

        assert groups == {}

    def test_same_seller(self):
        """3 оригинала от одного продавца."""
        listings = create_listings(3, same_seller=True, base_price=1000)
        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for l in listings
        }
        groups = deduplicate_by_seller(listings, classification)

        assert len(groups) == 1
        # Представитель с минимальной ценой, остальные 2 — дубликаты
        assert len(list(groups.values())[0]) == 2

    def test_none_seller(self):
        """seller_name = None пропускается."""
        listings = [create_listing("test", seller=None)]
        # Хак: установить seller_name в None после создания
        listings[0].seller_name = None

        classification = {
            "test": ListingResult(
                avito_item_id="test",
                is_original=True,
                is_new=True,
                reason="ok",
            )
        }
        groups = deduplicate_by_seller(listings, classification)

        assert groups == {}

    def test_empty_seller(self):
        """seller_name = "  " пропускается."""
        listings = [create_listing("test", seller="  ")]
        # Установить пустое имя
        listings[0].seller_name = "   "

        classification = {
            "test": ListingResult(
                avito_item_id="test",
                is_original=True,
                is_new=True,
                reason="ok",
            )
        }
        groups = deduplicate_by_seller(listings, classification)

        assert groups == {}

    def test_only_fakes(self):
        """Только подделки — нет группировки."""
        listings = create_listings(3, same_seller=True)
        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=False,  # FAKE
                is_new=True,
                reason="fake",
            )
            for l in listings
        }
        groups = deduplicate_by_seller(listings, classification)

        assert groups == {}


class TestCountUniqueOriginals:
    """Тесты подсчёта уникальных оригиналов."""

    def test_all_unique(self):
        """Все 5 оригиналов уникальны."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for i in range(5)
        }
        count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates={},
            seller_groups={},
        )

        assert count == 5

    def test_hash_duplicates(self):
        """3 оригинала, 2 — hash-дубликаты."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for i in range(5)
        }
        # item_3 и item_4 — дубликаты item_0
        hash_groups = {"item_0": ["item_3", "item_4"]}

        count = count_unique_originals(
            classification,
            hash_groups=hash_groups,
            visual_duplicates={},
            seller_groups={},
        )

        assert count == 3  # item_0, item_1, item_2

    def test_visual_duplicates(self):
        """3 оригинала, 1 — visual-дубликат."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for i in range(3)
        }
        visual_duplicates = {"item_2": "item_0"}

        count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates=visual_duplicates,
            seller_groups={},
        )

        assert count == 2  # item_0, item_1

    def test_seller_duplicates(self):
        """3 оригинала, 1 — seller-дубликат."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for i in range(3)
        }
        seller_groups = {"item_0": ["item_2"]}

        count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates={},
            seller_groups=seller_groups,
        )

        assert count == 2  # item_0, item_1

    def test_combined_duplicates(self):
        """5 оригиналов, по 1 от каждого типа дубликатов."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=True,
                is_new=True,
                reason="ok",
            )
            for i in range(5)
        }
        hash_groups = {"item_0": ["item_1"]}  # item_1 — hash-дубликат
        visual_duplicates = {"item_2": "item_0"}  # item_2 — visual-дубликат
        seller_groups = {"item_0": ["item_3"]}  # item_3 — seller-дубликат

        count = count_unique_originals(
            classification,
            hash_groups=hash_groups,
            visual_duplicates=visual_duplicates,
            seller_groups=seller_groups,
        )

        # Остались: item_0, item_4
        assert count == 2

    def test_all_fake(self):
        """Все подделки — 0 оригиналов."""
        classification = {
            f"item_{i}": ListingResult(
                avito_item_id=f"item_{i}",
                is_original=False,
                is_new=True,
                reason="fake",
            )
            for i in range(5)
        }
        count = count_unique_originals(
            classification,
            hash_groups={},
            visual_duplicates={},
            seller_groups={},
        )

        assert count == 0
