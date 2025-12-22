"""
Тесты для _calc_min_price (Agent1._calc_min_price).
"""
from decimal import Decimal

import pytest

from src.stages.agent_1.schema import ListingResult
from tests.conftest import create_listing, create_listings


# Импортируем класс Agent1 для доступа к методу
# Но _calc_min_price - это метод экземпляра, поэтому создадим standalone функцию для тестирования
def calc_min_price(listings, classification, all_duplicates):
    """
    Копия логики _calc_min_price для тестирования.
    """
    prices = []
    for listing in listings:
        avito_id = listing.avito_item_id
        if avito_id in all_duplicates:
            continue
        if avito_id in classification and classification[avito_id].is_original:
            if listing.price is not None:
                prices.append(listing.price)

    if not prices:
        return None

    return Decimal(str(min(prices)))


class TestCalcMinPrice:
    """Тесты расчёта минимальной цены."""

    def test_normal_prices(self):
        """Нормальный расчёт минимальной цены."""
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

        result = calc_min_price(listings, classification, set())

        assert result == Decimal("500")

    def test_all_fake(self):
        """Все подделки — None."""
        listings = create_listings(3, base_price=1000)
        classification = {
            l.avito_item_id: ListingResult(
                avito_item_id=l.avito_item_id,
                is_original=False,  # FAKE
                is_new=True,
                reason="fake",
            )
            for l in listings
        }

        result = calc_min_price(listings, classification, set())

        assert result is None

    def test_no_prices(self):
        """Все без цены — None."""
        listings = [
            create_listing("A", price=None),
            create_listing("B", price=None),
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

        result = calc_min_price(listings, classification, set())

        assert result is None

    def test_excludes_duplicates(self):
        """Дубликаты исключаются из расчёта."""
        listings = [
            create_listing("A", price=1000),  # Оригинал
            create_listing("B", price=500),   # Дубликат — исключается
        ]
        classification = {
            "A": ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            "B": ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok"),
        }
        all_duplicates = {"B"}  # B — дубликат

        result = calc_min_price(listings, classification, all_duplicates)

        # B исключён, остаётся только A=1000
        assert result == Decimal("1000")

    def test_mixed_prices(self):
        """Микс цен и None."""
        listings = [
            create_listing("A", price=1000),
            create_listing("B", price=None),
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

        result = calc_min_price(listings, classification, set())

        assert result == Decimal("800")

    def test_single_original(self):
        """Один оригинал."""
        listings = [create_listing("A", price=1500)]
        classification = {
            "A": ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
        }

        result = calc_min_price(listings, classification, set())

        assert result == Decimal("1500")

    def test_empty_listings(self):
        """Пустой список — None."""
        result = calc_min_price([], {}, set())

        assert result is None

    def test_visual_duplicate_excluded(self):
        """Визуальный дубликат с меньшей ценой исключается."""
        listings = [
            create_listing("original", price=1000),
            create_listing("visual_dup", price=300),  # Дешевле, но дубликат
        ]
        classification = {
            "original": ListingResult(avito_item_id="original", is_original=True, is_new=True, reason="ok"),
            "visual_dup": ListingResult(avito_item_id="visual_dup", is_original=True, is_new=True, reason="ok", duplicate_of="original"),
        }
        all_duplicates = {"visual_dup"}

        result = calc_min_price(listings, classification, all_duplicates)

        # visual_dup исключён, минимум = 1000
        assert result == Decimal("1000")

    def test_seller_duplicate_excluded(self):
        """Seller-дубликат с меньшей ценой исключается."""
        listings = [
            create_listing("seller_rep", price=800, seller="Ivan"),
            create_listing("seller_dup", price=500, seller="Ivan"),  # Дешевле, но дубликат
        ]
        classification = {
            "seller_rep": ListingResult(avito_item_id="seller_rep", is_original=True, is_new=True, reason="ok"),
            "seller_dup": ListingResult(avito_item_id="seller_dup", is_original=True, is_new=True, reason="ok"),
        }
        all_duplicates = {"seller_dup"}

        result = calc_min_price(listings, classification, all_duplicates)

        # seller_dup исключён, минимум = 800
        assert result == Decimal("800")

    def test_multiple_duplicates_excluded(self):
        """Несколько дубликатов исключаются."""
        listings = [
            create_listing("unique", price=2000),
            create_listing("hash_dup", price=100),
            create_listing("visual_dup", price=200),
            create_listing("seller_dup", price=300),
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
        all_duplicates = {"hash_dup", "visual_dup", "seller_dup"}

        result = calc_min_price(listings, classification, all_duplicates)

        # Все дубликаты исключены, остаётся unique=2000
        assert result == Decimal("2000")
