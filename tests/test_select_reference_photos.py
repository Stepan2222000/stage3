"""
Тесты для выбора эталонных фото (_select_reference_photos).
"""
import pytest

from src.stages.agent_1.schema import Agent1Response, ListingResult, ReferencePhotoResponse
from src.stages.agent_1.utils import get_image_by_order
from src.models import ReferencePhoto
from tests.conftest import create_listing, MockConfig


def select_reference_photos(response, listings, config):
    """
    Упрощённая версия _select_reference_photos для тестирования.
    """
    listing_map = {l.avito_item_id: l for l in listings}

    reference_photos = []
    for ref in response.reference_photos:
        listing = listing_map.get(ref.avito_item_id)
        if not listing:
            continue

        image_data = get_image_by_order(listing, ref.image_order)
        if not image_data:
            continue

        reference_photos.append(ReferencePhoto(
            photo_index=len(reference_photos),
            photo_data=image_data,
        ))

        if len(reference_photos) >= config.AGENT1_MAX_REFERENCE_PHOTOS:
            break

    return reference_photos


class TestSelectReferencePhotos:
    """Тесты выбора эталонных фото."""

    def test_select_photos(self, mock_config):
        """Выбор 3 эталонных фото."""
        listings = [
            create_listing("A", with_photos=3),
            create_listing("B", with_photos=3),
        ]
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
                ListingResult(avito_item_id="B", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[
                ReferencePhotoResponse(avito_item_id="A", image_order=1),
                ReferencePhotoResponse(avito_item_id="A", image_order=2),
                ReferencePhotoResponse(avito_item_id="B", image_order=1),
            ],
        )

        photos = select_reference_photos(response, listings, mock_config)

        assert len(photos) == 3
        assert all(isinstance(p, ReferencePhoto) for p in photos)
        assert photos[0].photo_index == 0
        assert photos[1].photo_index == 1
        assert photos[2].photo_index == 2

    def test_listing_not_found(self, mock_config):
        """Объявление не найдено — пропуск."""
        listings = [create_listing("A", with_photos=3)]
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[
                ReferencePhotoResponse(avito_item_id="A", image_order=1),
                ReferencePhotoResponse(avito_item_id="XXX", image_order=1),  # Не существует!
            ],
        )

        photos = select_reference_photos(response, listings, mock_config)

        assert len(photos) == 1  # Только от A

    def test_image_not_found(self, mock_config):
        """Изображение не найдено — пропуск."""
        listings = [create_listing("A", with_photos=2)]  # Только 2 фото
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[
                ReferencePhotoResponse(avito_item_id="A", image_order=1),
                ReferencePhotoResponse(avito_item_id="A", image_order=5),  # Нет такого!
            ],
        )

        photos = select_reference_photos(response, listings, mock_config)

        assert len(photos) == 1  # Только image_order=1

    def test_max_limit(self):
        """Лимит на максимальное количество эталонов."""
        config = MockConfig()
        config.AGENT1_MAX_REFERENCE_PHOTOS = 3

        listings = [create_listing("A", with_photos=10)]
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[
                ReferencePhotoResponse(avito_item_id="A", image_order=i)
                for i in range(1, 11)  # 10 фото
            ],
        )

        photos = select_reference_photos(response, listings, config)

        assert len(photos) == 3  # Лимит

    def test_empty_response(self, mock_config):
        """Нет reference_photos — пустой список."""
        listings = [create_listing("A", with_photos=3)]
        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[],
        )

        photos = select_reference_photos(response, listings, mock_config)

        assert photos == []

    def test_photo_data_correct(self, mock_config):
        """Бинарные данные фото корректны."""
        listings = [create_listing("A", with_photos=1)]
        expected_data = listings[0].images[0].image_data

        response = Agent1Response(
            listings=[
                ListingResult(avito_item_id="A", is_original=True, is_new=True, reason="ok"),
            ],
            reference_photos=[
                ReferencePhotoResponse(avito_item_id="A", image_order=1),
            ],
        )

        photos = select_reference_photos(response, listings, mock_config)

        assert len(photos) == 1
        assert photos[0].photo_data == expected_data


class TestGetImageByOrder:
    """Тесты для get_image_by_order."""

    def test_existing_image(self):
        """Существующее изображение."""
        listing = create_listing("test", with_photos=3)

        data = get_image_by_order(listing, 1)

        assert data is not None
        assert data == listing.images[0].image_data

    def test_non_existing_order(self):
        """Несуществующий image_order."""
        listing = create_listing("test", with_photos=2)

        data = get_image_by_order(listing, 5)

        assert data is None

    def test_no_images(self):
        """Объявление без фото."""
        listing = create_listing("test", with_photos=0)

        data = get_image_by_order(listing, 1)

        assert data is None

    def test_order_zero(self):
        """image_order = 0 (невалидный)."""
        listing = create_listing("test", with_photos=3)

        data = get_image_by_order(listing, 0)

        assert data is None
