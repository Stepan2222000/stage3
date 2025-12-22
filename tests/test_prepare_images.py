"""
Тесты для prepare_images (utils.py).
"""
from datetime import datetime, timedelta

import pytest

from src.stages.agent_1.utils import prepare_images
from tests.conftest import create_listing, create_listings, MockConfig


class TestPrepareImages:
    """Тесты подготовки изображений."""

    def test_all_with_photos(self, mock_config):
        """Все объявления с фото."""
        listings = create_listings(5, with_photos=2)
        prepared, no_photos = prepare_images(listings, mock_config)

        assert len(prepared) == 5
        assert len(no_photos) == 0

    def test_all_without_photos(self, mock_config):
        """Все объявления без фото."""
        listings = create_listings(5, with_photos=0)
        prepared, no_photos = prepare_images(listings, mock_config)

        assert len(prepared) == 0
        assert len(no_photos) == 5

    def test_mixed_photos(self, mock_config, listings_mixed):
        """3 с фото + 2 без."""
        prepared, no_photos = prepare_images(listings_mixed, mock_config)

        assert len(prepared) == 3
        assert len(no_photos) == 2

    def test_sorting_by_date(self, mock_config):
        """Новые объявления первые."""
        now = datetime.now()
        listings = [
            create_listing("old", created_at=now - timedelta(days=10)),
            create_listing("new", created_at=now),
            create_listing("mid", created_at=now - timedelta(days=5)),
        ]

        prepared, _ = prepare_images(listings, mock_config)

        # Первым должно быть "new" (самое новое)
        assert prepared[0]["avito_item_id"] == "new"
        assert prepared[1]["avito_item_id"] == "mid"
        assert prepared[2]["avito_item_id"] == "old"

    def test_listings_limit(self):
        """Лимит на количество объявлений."""
        config = MockConfig()
        config.AGENT1_MAX_LISTINGS_PER_CALL = 10

        listings = create_listings(20, with_photos=1)
        prepared, _ = prepare_images(listings, config)

        assert len(prepared) <= 10

    def test_images_limit(self):
        """Лимит на количество изображений."""
        config = MockConfig()
        config.AGENT1_MAX_IMAGES_PER_CALL = 5
        config.AGENT1_MAX_IMAGES_PER_LISTING = 3

        # 10 объявлений по 3 фото = 30 фото, но лимит 5
        listings = create_listings(10, with_photos=3)
        prepared, _ = prepare_images(listings, config)

        total_images = sum(len(item["images"]) for item in prepared)
        assert total_images <= 5

    def test_cached_sorted_images(self, mock_config):
        """Кэширование отсортированных изображений."""
        listings = [create_listing("test", with_photos=5)]
        prepared, _ = prepare_images(listings, mock_config)

        assert len(prepared) == 1
        assert "_sorted_images" in prepared[0]
        assert len(prepared[0]["_sorted_images"]) == 5

    def test_empty_listings(self, mock_config):
        """Пустой список объявлений."""
        prepared, no_photos = prepare_images([], mock_config)

        assert prepared == []
        assert no_photos == []

    def test_round_robin_photos(self):
        """Равномерная выборка фото."""
        config = MockConfig()
        config.AGENT1_MAX_IMAGES_PER_CALL = 9
        config.AGENT1_MAX_IMAGES_PER_LISTING = 5

        # 3 объявления по 5 фото, лимит 9
        # Раунд 1: по 1 фото от каждого = 3
        # Раунд 2: по 1 фото от каждого = 6
        # Раунд 3: по 1 фото от каждого = 9
        listings = create_listings(3, with_photos=5)
        prepared, _ = prepare_images(listings, config)

        # Каждое объявление должно иметь примерно одинаковое количество фото
        for item in prepared:
            assert len(item["images"]) == 3  # 9 / 3 = 3 фото каждому

    def test_prepared_contains_required_fields(self, mock_config):
        """Prepared содержит все необходимые поля."""
        listings = [create_listing("test", price=1500, seller="Ivan")]
        prepared, _ = prepare_images(listings, mock_config)

        assert len(prepared) == 1
        item = prepared[0]

        assert "avito_item_id" in item
        assert "title" in item
        assert "price" in item
        assert "seller_name" in item
        assert "images" in item
        assert "_listing" in item

        assert item["avito_item_id"] == "test"
        assert item["price"] == 1500
        assert item["seller_name"] == "Ivan"

    def test_image_base64_encoding(self, mock_config):
        """Изображения закодированы в base64."""
        listings = [create_listing("test", with_photos=1)]
        prepared, _ = prepare_images(listings, mock_config)

        assert len(prepared[0]["images"]) == 1
        img = prepared[0]["images"][0]

        assert "base64" in img
        assert "image_order" in img
        assert isinstance(img["base64"], str)
        assert len(img["base64"]) > 0
