"""
Pytest fixtures и mock-данные для тестирования Agent 1.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import List, Optional

import pytest


@dataclass
class MockImage:
    """Фейковое изображение."""
    image_order: int
    image_data: bytes
    image_hash: str = ""

    def __post_init__(self):
        if not self.image_hash:
            self.image_hash = hashlib.sha256(self.image_data).hexdigest()


@dataclass
class MockListing:
    """Фейковое объявление Avito."""
    avito_item_id: str
    title: str = "Test Listing"
    price: Optional[int] = 1000
    seller_name: Optional[str] = "Test Seller"
    images: List[MockImage] = field(default_factory=list)
    created_at: Optional[datetime] = None

    @property
    def image_hashes(self) -> List[str]:
        """Возвращает список хешей изображений."""
        return [img.image_hash for img in self.images]


@dataclass
class MockConfig:
    """Конфигурация для тестов."""
    # Agent1 лимиты
    AGENT1_MAX_IMAGES_PER_CALL: int = 100
    AGENT1_MAX_LISTINGS_PER_CALL: int = 200
    AGENT1_MAX_IMAGES_PER_LISTING: int = 5
    AGENT1_MIN_REFERENCE_PHOTOS: int = 1
    AGENT1_MAX_REFERENCE_PHOTOS: int = 10
    MIN_ORIGINAL_COUNT: int = 5

    # SiliconFlow API (для E2E тестов с mock)
    SILICONFLOW_API_KEY: str = "test_api_key"
    SILICONFLOW_BASE_URL: str = "https://api.siliconflow.test/v1"
    AGENT1_MODEL: str = "Qwen/Qwen2.5-VL-7B-Instruct"

    # Retry и timeout
    AGENT1_RETRY_COUNT: int = 3
    AGENT1_RETRY_BASE_DELAY: float = 1.0
    AGENT1_MODEL_TIMEOUT: int = 60

    # Model parameters
    AGENT1_TEMPERATURE: float = 0.1
    AGENT1_MAX_TOKENS: int = 30000
    AGENT1_TOP_P: float = 0.9

    # Save options
    AGENT1_SAVE_RAW_RESPONSE: bool = False


# === ФАБРИКИ ДАННЫХ ===

def create_image(order: int = 1, data: bytes = None, hash_val: str = None) -> MockImage:
    """Создаёт MockImage."""
    if data is None:
        data = f"image_data_{order}_{datetime.now().timestamp()}".encode()
    img = MockImage(image_order=order, image_data=data)
    if hash_val is not None:
        img.image_hash = hash_val
    return img


def create_listing(
    id: str,
    price: Optional[int] = 1000,
    seller: str = "Seller",
    with_photos: int = 1,
    hash_val: str = None,
    created_at: datetime = None,
) -> MockListing:
    """
    Создаёт MockListing.

    Args:
        id: avito_item_id
        price: цена (None = без цены)
        seller: имя продавца
        with_photos: количество фото (0 = без фото)
        hash_val: общий хеш для всех фото (для создания дубликатов)
        created_at: дата создания
    """
    images = []
    for i in range(1, with_photos + 1):
        if hash_val:
            # Все фото с одинаковым хешем
            img = create_image(order=i, hash_val=hash_val)
        else:
            img = create_image(order=i)
        images.append(img)

    return MockListing(
        avito_item_id=id,
        title=f"Listing {id}",
        price=price,
        seller_name=seller,
        images=images,
        created_at=created_at or datetime.now(),
    )


def create_listings(
    n: int,
    same_hash: bool = False,
    same_seller: bool = False,
    with_photos: int = 1,
    base_price: int = 1000,
) -> List[MockListing]:
    """
    Создаёт список MockListing.

    Args:
        n: количество объявлений
        same_hash: все с одинаковым хешем (дубликаты)
        same_seller: все от одного продавца
        with_photos: фото на объявление
        base_price: базовая цена (каждое +100)
    """
    common_hash = "common_hash_12345" if same_hash else None
    listings = []

    for i in range(n):
        listings.append(create_listing(
            id=f"item_{i}",
            price=base_price + i * 100 if base_price else None,
            seller=f"Seller" if same_seller else f"Seller_{i}",
            with_photos=with_photos,
            hash_val=common_hash,
            created_at=datetime.now() - timedelta(days=i),  # Старше с каждым
        ))

    return listings


# === PYTEST FIXTURES ===

@pytest.fixture
def mock_config() -> MockConfig:
    """Конфигурация для тестов."""
    return MockConfig()


@pytest.fixture
def listing_with_photos() -> MockListing:
    """Объявление с 3 фото."""
    return create_listing("test_1", with_photos=3)


@pytest.fixture
def listing_without_photos() -> MockListing:
    """Объявление без фото."""
    return create_listing("test_2", with_photos=0)


@pytest.fixture
def listings_mixed() -> List[MockListing]:
    """3 с фото + 2 без."""
    return [
        create_listing("with_1", with_photos=2),
        create_listing("with_2", with_photos=2),
        create_listing("with_3", with_photos=2),
        create_listing("without_1", with_photos=0),
        create_listing("without_2", with_photos=0),
    ]


@pytest.fixture
def listings_same_hash() -> List[MockListing]:
    """3 объявления с одинаковым хешем (дубликаты)."""
    return create_listings(3, same_hash=True, base_price=1000)


@pytest.fixture
def listings_same_seller() -> List[MockListing]:
    """3 объявления от одного продавца."""
    return create_listings(3, same_seller=True, base_price=1000)


@pytest.fixture
def listings_unique() -> List[MockListing]:
    """5 уникальных объявлений."""
    return create_listings(5, same_hash=False, same_seller=False)
