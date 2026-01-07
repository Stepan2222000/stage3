"""
Data Models для Avito Image Scraper.

Модели соответствуют таблицам в схеме image_scraper:
- Task: задача на скрапинг объявления
- Listing: спарсенные данные объявления
- Image: изображение с SHA256 дедупликацией
- Proxy: прокси из пула

Validates: REQ-DB-001, REQ-PAR-002
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List


class TaskStatus(str, Enum):
    """Статусы задач для скрапинга."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    REMOVED = "removed"


class ValidationStatus(str, Enum):
    """Статус валидации из zamer_sys (final_passed)."""
    PASSED = "passed"      # final_passed = true
    REJECTED = "rejected"  # final_passed = false


@dataclass
class Task:
    """
    Модель задачи для скрапинга.

    Соответствует таблице: image_scraper.tasks

    Attributes:
        id: Уникальный идентификатор задачи
        articulum: Артикул товара (OEM номер)
        avito_item_id: Идентификатор объявления на Avito
        status: Статус задачи (pending, processing, completed, failed, removed)
        validation_status: Статус валидации из zamer_sys (passed/rejected)
        attempts: Количество попыток обработки
        last_error: Текст последней ошибки
        worker_id: ID воркера, обрабатывающего задачу
        heartbeat_at: Время последнего heartbeat
        created_at: Время создания задачи
        updated_at: Время последнего обновления
    """
    id: int
    articulum: str
    avito_item_id: str
    status: TaskStatus = TaskStatus.PENDING
    validation_status: ValidationStatus = ValidationStatus.PASSED
    attempts: int = 0
    last_error: Optional[str] = None
    worker_id: Optional[str] = None
    heartbeat_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "Task":
        """Создание Task из строки БД (asyncpg Record)."""
        validation_status_str = row.get("validation_status", "passed")
        return cls(
            id=row["id"],
            articulum=row["articulum"],
            avito_item_id=row["avito_item_id"],
            status=TaskStatus(row["status"]),
            validation_status=ValidationStatus(validation_status_str),
            attempts=row["attempts"],
            last_error=row.get("last_error"),
            worker_id=row.get("worker_id"),
            heartbeat_at=row.get("heartbeat_at"),
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Сериализация в dict."""
        return {
            "id": self.id,
            "articulum": self.articulum,
            "avito_item_id": self.avito_item_id,
            "status": self.status.value,
            "validation_status": self.validation_status.value,
            "attempts": self.attempts,
            "last_error": self.last_error,
            "worker_id": self.worker_id,
            "heartbeat_at": self.heartbeat_at.isoformat() if self.heartbeat_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


@dataclass
class Listing:
    """
    Модель спарсенного объявления.

    Соответствует таблице: image_scraper.listings

    Attributes:
        id: Уникальный идентификатор листинга
        task_id: FK на задачу
        avito_item_id: Идентификатор объявления на Avito
        articulum: Артикул товара
        title: Заголовок объявления
        price: Цена (целое число)
        description: Описание объявления
        seller_name: Имя продавца
        characteristics: Характеристики товара (JSONB)
        validation_status: Статус валидации из zamer_sys (passed/rejected)
        created_at: Время создания записи
        image_hashes: Список хешей изображений (для кэширования)
        images: Полные данные изображений (bytes)
    """
    id: int
    task_id: int
    avito_item_id: str
    articulum: str
    title: Optional[str] = None
    price: Optional[int] = None
    description: Optional[str] = None
    seller_name: Optional[str] = None
    characteristics: Dict[str, str] = field(default_factory=dict)
    validation_status: ValidationStatus = ValidationStatus.PASSED
    created_at: Optional[datetime] = None
    image_hashes: List[str] = field(default_factory=list)
    images: List["Image"] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "Listing":
        """Создание Listing из строки БД."""
        validation_status_str = row.get("validation_status", "passed")
        image_hashes = row.get("image_hashes") or []

        # Парсинг characteristics (может быть строкой JSON или dict)
        raw_chars = row.get("characteristics")
        if isinstance(raw_chars, str):
            try:
                characteristics = json.loads(raw_chars)
            except (json.JSONDecodeError, TypeError):
                characteristics = {}
        else:
            characteristics = raw_chars or {}

        return cls(
            id=row["id"],
            task_id=row["task_id"],
            avito_item_id=row["avito_item_id"],
            articulum=row["articulum"],
            title=row.get("title"),
            price=row.get("price"),
            description=row.get("description"),
            seller_name=row.get("seller_name"),
            characteristics=characteristics,
            validation_status=ValidationStatus(validation_status_str),
            created_at=row.get("created_at"),
            image_hashes=list(image_hashes) if image_hashes else [],
        )

    def to_dict(self, include_images: bool = True) -> Dict[str, Any]:
        """
        Сериализация в dict.

        Args:
            include_images: Включать ли полные данные изображений (по умолчанию True)
        """
        result = {
            "id": self.id,
            "task_id": self.task_id,
            "avito_item_id": self.avito_item_id,
            "articulum": self.articulum,
            "title": self.title,
            "price": self.price,
            "description": self.description,
            "seller_name": self.seller_name,
            "characteristics": self.characteristics,
            "validation_status": self.validation_status.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "image_hashes": self.image_hashes,
        }
        if include_images and self.images:
            result["images"] = [img.to_dict(include_data=True) for img in self.images]
        return result


@dataclass
class Image:
    """
    Модель изображения объявления.

    Соответствует таблице: image_scraper.images

    Attributes:
        id: Уникальный идентификатор изображения
        listing_id: FK на листинг
        image_order: Порядковый номер изображения (1, 2, 3, ...)
        image_data: Бинарные данные изображения (BYTEA)
        image_hash: SHA256 хеш для дедупликации
        file_size: Размер файла в байтах
        created_at: Время создания записи
    """
    id: int
    listing_id: int
    image_order: int
    image_data: bytes
    image_hash: str
    file_size: int
    created_at: Optional[datetime] = None

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "Image":
        """Создание Image из строки БД."""
        return cls(
            id=row["id"],
            listing_id=row["listing_id"],
            image_order=row["image_order"],
            image_data=row["image_data"],
            image_hash=row["image_hash"],
            file_size=row["file_size"],
            created_at=row.get("created_at"),
        )

    def to_dict(self, include_data: bool = False) -> Dict[str, Any]:
        """
        Сериализация в dict.

        Args:
            include_data: Включать ли бинарные данные (по умолчанию False)
        """
        result = {
            "id": self.id,
            "listing_id": self.listing_id,
            "image_order": self.image_order,
            "image_hash": self.image_hash,
            "file_size": self.file_size,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_data:
            result["image_data"] = self.image_data.hex()
        return result


@dataclass
class Proxy:
    """
    Модель прокси из пула.

    Соответствует таблице: image_scraper.proxies

    Attributes:
        id: Уникальный идентификатор прокси
        proxy_address: Адрес прокси в формате ip:port:user:password
        is_blocked: Заблокирован ли прокси навсегда (403/407)
        is_in_use: Используется ли прокси воркером
        worker_id: ID воркера, использующего прокси
        updated_at: Время последнего обновления
    """
    id: int
    proxy_address: str
    is_blocked: bool = False
    is_in_use: bool = False
    worker_id: Optional[str] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "Proxy":
        """Создание Proxy из строки БД."""
        return cls(
            id=row["id"],
            proxy_address=row["proxy_address"],
            is_blocked=row["is_blocked"],
            is_in_use=row["is_in_use"],
            worker_id=row.get("worker_id"),
            updated_at=row.get("updated_at"),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Сериализация в dict."""
        return {
            "id": self.id,
            "proxy_address": self.proxy_address,
            "is_blocked": self.is_blocked,
            "is_in_use": self.is_in_use,
            "worker_id": self.worker_id,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def parse_address(self) -> Dict[str, Optional[str]]:
        """
        Парсинг proxy_address в компоненты.

        Returns:
            Dict с ключами: host, port, username, password
        """
        parts = self.proxy_address.split(":")
        if len(parts) == 4:
            return {
                "host": parts[0],
                "port": parts[1],
                "username": parts[2],
                "password": parts[3],
            }
        elif len(parts) == 2:
            return {
                "host": parts[0],
                "port": parts[1],
                "username": None,
                "password": None,
            }
        else:
            raise ValueError(f"Invalid proxy address format: {self.proxy_address}")


@dataclass
class TaskData:
    """
    Вспомогательный класс для передачи данных задачи.

    Используется при загрузке из zamer_sys перед созданием Task.
    """
    articulum: str
    avito_item_id: str
    validation_status: ValidationStatus = ValidationStatus.PASSED

    def to_dict(self) -> Dict[str, str]:
        """Сериализация в dict."""
        return {
            "articulum": self.articulum,
            "avito_item_id": self.avito_item_id,
            "validation_status": self.validation_status.value,
        }


@dataclass
class ArticleResult:
    """
    Результат обработки артикула с кэшированием.

    Attributes:
        articulum: Артикул товара
        listings: Все объявления (кэш + новые)
        from_cache: Количество из кэша
        newly_parsed: Количество новых спарсенных
        failed: Количество реальных ошибок парсинга
        removed: Количество удалённых объявлений на Avito
        pending: Количество необработанных задач (при таймауте)
        pending_ids: ID объявлений, ожидающих парсинга (внутреннее)
        cached_listings: Кэшированные объявления (внутреннее)
    """
    articulum: str
    listings: List["Listing"] = field(default_factory=list)
    from_cache: int = 0
    newly_parsed: int = 0
    failed: int = 0
    removed: int = 0
    pending: int = 0
    pending_ids: List[str] = field(default_factory=list)
    cached_listings: List["Listing"] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Сериализация в dict."""
        return {
            "articulum": self.articulum,
            "total": len(self.listings),
            "from_cache": self.from_cache,
            "newly_parsed": self.newly_parsed,
            "failed": self.failed,
            "removed": self.removed,
            "pending": self.pending,
            "listings": [l.to_dict() for l in self.listings],
        }


@dataclass
class ZamerSysItems:
    """
    Данные из zamer_sys для артикула.

    Attributes:
        passed: Список avito_item_id с final_passed=true
        rejected: Список avito_item_id с final_passed=false (DEPRECATED)

    Note:
        После перехода на passed-only (2024-12) основной flow использует
        только поле `passed`. Поля `rejected`, `all_ids`, `get_validation_status`
        оставлены для обратной совместимости и возможной аналитики.
    """
    passed: List[str] = field(default_factory=list)
    # DEPRECATED: не используется в основном flow после перехода на passed-only
    rejected: List[str] = field(default_factory=list)

    @property
    def all_ids(self) -> List[str]:
        """DEPRECATED: Все avito_item_id (passed + rejected)."""
        return self.passed + self.rejected

    def get_validation_status(self, avito_item_id: str) -> ValidationStatus:
        """DEPRECATED: Получить статус валидации для avito_item_id."""
        if avito_item_id in self.passed:
            return ValidationStatus.PASSED
        return ValidationStatus.REJECTED


@dataclass
class ArticleFilterStats:
    """
    Статистика pre-filter для одного артикула.

    Attributes:
        articulum: Артикул товара
        before: Количество до фильтрации
        after: Количество после фильтрации
        filtered_by_price: Отфильтровано по цене (невыгодно)
        filtered_null_price: Отфильтровано из-за отсутствия цены Avito
        filtered_conv_error: Ошибки конвертации валюты
        ebay_price: Цена eBay для артикула (USD)
    """
    articulum: str
    before: int = 0
    after: int = 0
    filtered_by_price: int = 0
    filtered_null_price: int = 0
    filtered_conv_error: int = 0
    ebay_price: Optional[float] = None

    @property
    def filtered_total(self) -> int:
        """Всего отфильтровано."""
        return self.filtered_by_price + self.filtered_null_price + self.filtered_conv_error

    @property
    def filter_rate(self) -> float:
        """Процент отфильтрованных (0-100)."""
        if self.before == 0:
            return 0.0
        return (self.filtered_total / self.before) * 100


@dataclass
class PreFilterStats:
    """
    Общая статистика pre-filter для всех артикулов.

    Attributes:
        total_before: Всего объявлений до фильтрации
        total_after: Всего прошли фильтрацию
        filtered_by_price: Отфильтровано по цене
        filtered_no_ebay: Отфильтровано из-за отсутствия данных eBay
        filtered_null_price: Отфильтровано из-за отсутствия цены Avito
        filtered_conv_error: Ошибки конвертации валюты
        by_articulum: Детальная статистика по каждому артикулу
    """
    total_before: int = 0
    total_after: int = 0
    filtered_by_price: int = 0
    filtered_no_ebay: int = 0
    filtered_null_price: int = 0
    filtered_conv_error: int = 0
    by_articulum: Dict[str, ArticleFilterStats] = field(default_factory=dict)

    @property
    def pass_rate(self) -> float:
        """Процент прошедших фильтрацию (0-100)."""
        if self.total_before == 0:
            return 0.0
        return (self.total_after / self.total_before) * 100

    def get_top_filtered(self, n: int = 5) -> List[ArticleFilterStats]:
        """
        Получить топ-N артикулов с наибольшим процентом отфильтрованных.

        Args:
            n: Количество артикулов (по умолчанию 5)

        Returns:
            Список ArticleFilterStats отсортированный по filter_rate
        """
        stats_list = [s for s in self.by_articulum.values() if s.before > 0]
        return sorted(stats_list, key=lambda x: x.filter_rate, reverse=True)[:n]
