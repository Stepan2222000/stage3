"""
Парсинг входных данных eBay.

Validates: US-1
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
import base64
import logging

logger = logging.getLogger(__name__)


# @scenario:orchestration:ebay-input-format#ebay-item-dataclass
@dataclass
class EbayItem:
    """
    Модель eBay объявления.

    Обязательные поля: id, number, title, price, seller, photos
    Опциональные: все остальные
    """

    # Обязательные
    id: int                              # ID записи в PostgreSQL
    number: str                          # eBay Item ID
    title: str
    price: float                         # Полная цена (товар + доставка до США)
    seller: str                          # Username продавца
    photos: List[bytes]                  # BYTEA

    # Опциональные
    description: Optional[str] = None
    condition: Optional[str] = None      # 'New', 'Used', 'Refurbished'
    location: Optional[str] = None
    seller_id: Optional[int] = None
    price_without_delivery: Optional[float] = None
    delivery_price: Optional[float] = None
    item_specifics: Dict[str, Any] = field(default_factory=dict)
    brand_values: List[str] = field(default_factory=list)
    article_values: List[str] = field(default_factory=list)
    country_region: Optional[str] = None
    query: Optional[str] = None
    articles: List[str] = field(default_factory=list)
    matched_articles_from_db: List[str] = field(default_factory=list)

    # Вычисляемые (заполняются Orchestrator)
    smart_article: Optional[str] = None

    # @scenario:orchestration:ebay-input-format#get-articles-for-lookup
    def get_articles_for_lookup(self) -> List[str]:
        """
        Получить все артикулы для поиска smart_article.

        Объединяет article_values и articles.

        Returns:
            Список уникальных артикулов
        """
        all_articles = set(self.article_values) | set(self.articles)
        # Фильтруем пустые строки
        return [a for a in all_articles if a]

    # @scenario:orchestration:ebay-input-format#photos-to-base64
    def photos_to_base64(self) -> List[Optional[str]]:
        """
        Конвертация фото в Base64 для передачи в модели.
        Пустые фото становятся None для сохранения порядка индексов.

        Returns:
            Список Base64 строк или None для пустых фото
        """
        
        result = []
        for i, photo in enumerate(self.photos):
            if photo:
                try:
                    result.append(base64.b64encode(photo).decode('utf-8'))
                except Exception as e:
                    logger.warning(f"Failed to encode photo {i}: {e}")
                    result.append(None)
            else:
                result.append(None)
        return result

    def __repr__(self) -> str:
        return (
            f"EbayItem(number={self.number!r}, price={self.price}, "
            f"smart_article={self.smart_article!r})"
        )


# @scenario:orchestration:ebay-input-format#parser-class
class EbayItemParser:
    """
    Парсер входных данных eBay.
    """

    # Обязательные поля
    REQUIRED_FIELDS = {'id', 'number', 'price', 'title', 'seller'}

    # Поля с артикулами в item_specifics
    ARTICLE_FIELDS = {
        'Manufacturer Part Number',
        'MPN',
        'OE/OEM Part Number',
        'OEM Part Number',
        'Part Number',
    }

    # @scenario:orchestration:ebay-input-format#parse-valid-item
    # @scenario:orchestration:ebay-input-format#skip-missing-required
    # @scenario:orchestration:ebay-input-format#skip-no-articles
    @classmethod
    def parse(cls, data: Dict[str, Any]) -> Optional[EbayItem]:
        """
        Парсинг dict в EbayItem с валидацией.

        Args:
            data: Dict с данными eBay объявления

        Returns:
            EbayItem или None если валидация не пройдена
        """
        # Проверка обязательных полей
        if not cls.validate_required_fields(data):
            return None

        # Извлечение артикулов из item_specifics
        article_values = cls.extract_article_values(data.get('item_specifics', {}))
        articles = data.get('articles', []) or []

        # Проверка артикулов
        if not article_values and not articles:
            logger.warning(
                f"eBay item {data.get('number')}: нет артикулов, пропускаем"
            )
            return None

        # Создание EbayItem
        try:
            item = EbayItem(
                # Обязательные
                id=int(data['id']),
                number=str(data['number']),
                title=str(data['title']),
                price=float(data['price']),
                seller=str(data['seller']),
                photos=data.get('photos') or [],

                # Опциональные
                description=data.get('description'),
                condition=data.get('condition'),
                location=data.get('location'),
                seller_id=data.get('seller_id'),
                price_without_delivery=cls._safe_float(data.get('price_without_delivery')),
                delivery_price=cls._safe_float(data.get('delivery_price')),
                item_specifics=data.get('item_specifics') or {},
                brand_values=data.get('brand_values') or [],
                article_values=article_values,
                country_region=data.get('country_region'),
                query=data.get('query'),
                articles=articles,
                matched_articles_from_db=data.get('matched_articles_from_db') or [],
            )
            return item

        except (KeyError, TypeError, ValueError) as e:
            logger.error(f"Ошибка парсинга eBay item {data.get('number')}: {e}")
            return None

    # @scenario:orchestration:ebay-input-format#validate-required-fields
    @classmethod
    def validate_required_fields(cls, data: Dict[str, Any]) -> bool:
        """
        Проверка обязательных полей.

        Args:
            data: Dict с данными

        Returns:
            True если все обязательные поля присутствуют и валидны
        """
        # Проверка наличия полей
        missing = cls.REQUIRED_FIELDS - set(data.keys())
        if missing:
            logger.warning(f"Отсутствуют обязательные поля: {missing}")
            return False

        # Проверка что id существует
        if data.get('id') is None:
            logger.warning("eBay item: id is None")
            return False

        # Проверка что number не пустой
        if not data.get('number'):
            logger.warning("eBay item: number пустой")
            return False

        # Проверка что price не None и > 0
        try:
            price = float(data.get('price', 0))
            if price <= 0:
                logger.warning(f"eBay item {data.get('number')}: price <= 0")
                return False
        except (TypeError, ValueError):
            logger.warning(f"eBay item {data.get('number')}: невалидный price")
            return False

        return True

    # @scenario:orchestration:ebay-input-format#extract-article-values
    @classmethod
    def extract_article_values(cls, item_specifics: Dict[str, Any]) -> List[str]:
        """
        Извлечение артикулов из item_specifics.

        Ищет в полях: MPN, Manufacturer Part Number, OE/OEM Part Number и др.

        Args:
            item_specifics: Dict с характеристиками товара

        Returns:
            Список уникальных артикулов
        """
        if not item_specifics:
            return []

        articles = []

        for field_name in cls.ARTICLE_FIELDS:
            value = item_specifics.get(field_name)
            if value:
                # Может быть строка или список
                if isinstance(value, str):
                    # Разбиваем по запятым и пробелам
                    parts = [p.strip() for p in value.replace(',', ' ').split()]
                    articles.extend(parts)
                elif isinstance(value, list):
                    for v in value:
                        if isinstance(v, str):
                            articles.append(v.strip())

        # Удаляем дубликаты, сохраняя порядок
        seen = set()
        unique = []
        for a in articles:
            a_clean = a.strip()
            if a_clean and a_clean not in seen:
                seen.add(a_clean)
                unique.append(a_clean)

        return unique

    # @scenario:orchestration:ebay-input-format#parse-batch
    @classmethod
    def parse_batch(cls, items: List[Dict[str, Any]]) -> List[EbayItem]:
        """
        Парсинг batch объявлений.

        Args:
            items: Список dict с данными

        Returns:
            Список валидных EbayItem (невалидные пропускаются с логированием)
        """
        # Защита от невалидного типа items
        if not isinstance(items, list):
            logger.error(f"parse_batch: items must be list, got {type(items).__name__}")
            return []

        result = []
        for i, data in enumerate(items):
            if not isinstance(data, dict):
                logger.warning(f"parse_batch: item {i} is not dict, skipping")
                continue
            item = cls.parse(data)
            if item:
                result.append(item)

        logger.info(f"Parsed {len(result)}/{len(items)} eBay items")
        return result

    @staticmethod
    def _safe_float(value: Any) -> Optional[float]:
        """Безопасное преобразование в float."""
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
