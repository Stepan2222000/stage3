"""
Централизованная конфигурация всех баз данных.

Все credentials в ОДНОМ МЕСТЕ для простоты управления.

Базы данных:
- validation_info (5401) - основная БД системы валидации
- zamer_sys (5419) - внешняя БД с объявлениями Avito
- parts_info (5404) - справочник артикулов
- ebay_the_newestt (5431) - БД с eBay товарами
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path


# ============================================================================
# Общие настройки (одинаковы для всех БД)
# ============================================================================

DB_HOST = "81.30.105.134"
DB_USER = "admin"
DB_PASSWORD = "Password123"


# ============================================================================
# Database Configurations
# ============================================================================

@dataclass(frozen=True)
class DatabaseConfig:
    """Конфигурация подключения к БД."""
    host: str
    port: int
    database: str
    user: str
    password: str
    min_size: int = 2
    max_size: int = 5
    command_timeout: int = 60

    def to_dict(self) -> dict:
        """Конвертация в dict для asyncpg."""
        return {
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "user": self.user,
            "password": self.password,
            "min_size": self.min_size,
            "max_size": self.max_size,
            "command_timeout": self.command_timeout,
        }

    @property
    def dsn(self) -> str:
        """PostgreSQL DSN строка (без пароля для логирования)."""
        return f"postgresql://{self.user}@{self.host}:{self.port}/{self.database}"


# ============================================================================
# Конфигурации баз данных
# ============================================================================

# Основная БД системы валидации (image_scraper.*)
VALIDATION_INFO = DatabaseConfig(
    host=DB_HOST,
    port=5401,
    database="ebay_validation_info",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=2,
    max_size=5,
    command_timeout=60,
)

# БД с объявлениями (validation_results, catalog_listings, articulums)
ZAMER_SYS = DatabaseConfig(
    host=DB_HOST,
    port=5419,
    database="zamer_sys",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=1,
    max_size=5,
    command_timeout=60,
)

# Справочник артикулов
PARTS_INFO = DatabaseConfig(
    host=DB_HOST,
    port=5404,
    database="parts_info",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=1,
    max_size=3,
    command_timeout=60,
)

# БД с eBay товарами (items, articles, sellers)
EBAY_THE_NEWESTT = DatabaseConfig(
    host=DB_HOST,
    port=5431,
    database="ebay_the_newestt",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=2,
    max_size=5,
    command_timeout=60,
)


# ============================================================================
# Worker settings
# ============================================================================

WORKERS_COUNT = 10
HEARTBEAT_TIMEOUT_MINUTES = 5
MAX_TASK_ATTEMPTS = 5


# ============================================================================
# Pre-filtering (арбитраж eBay → Avito)
# ============================================================================

# Процент маржи от цены Avito (0.10 = 10%)
MARGIN_PERCENT = 0.10

# Минимальная маржа в USD (если 10% меньше этой суммы — используется она)
MARGIN_MIN_USD = 20.0

# Формула: max_buy_price = avito_price_usd - MAX(avito_price × MARGIN_PERCENT, MARGIN_MIN_USD)
# Если ebay_price <= max_buy_price — объявление выгодно для арбитража


# ============================================================================
# eBay Price Strategy (pre-filtering)
# ============================================================================


class EbayPriceStrategy(str, Enum):
    """
    Стратегия расчёта цены eBay для pre-filtering.

    MIN — минимальная цена (консервативно, больше объявлений пройдёт)
    AVG — средняя цена (средний подход)
    DYNAMIC — средняя + процент сверху (агрессивно, строже фильтрация)
    """
    MIN = "min"
    AVG = "avg"
    DYNAMIC = "dynamic"


# Стратегия расчёта цены eBay по умолчанию
EBAY_PRICE_STRATEGY: EbayPriceStrategy = EbayPriceStrategy.MIN

# Абсолютный минимум цены (убираем мусор < этого значения)
EBAY_MIN_VALID_PRICE: float = 1.0

# Процент для стратегии dynamic: AVG × (1 + X/100)
# Например: 20.0 означает AVG × 1.20
EBAY_DYNAMIC_THRESHOLD_PERCENT: float = 20.0


# ============================================================================
# Батчевая загрузка из БД
# ============================================================================

# Количество артикулов в одном батче
# Оптимально 20-30 для PostgreSQL (не слишком мелко, не слишком крупно)
DB_BATCH_SIZE: int = 25

# Максимум параллельных батчей (ограничивает нагрузку на БД)
# При 5 батчах × 3 БД = 15 параллельных соединений максимум
DB_MAX_CONCURRENT_BATCHES: int = 5

# Лимит объявлений на артикул (0 = без лимита)
# Ограничивает количество парсимых объявлений для экономии ресурсов
MAX_LISTINGS_PER_ARTICULUM: int = 15


# ============================================================================
# Agent 1 Configuration (классификация Qwen)
# ============================================================================

# Семафор: сколько артикулов обрабатываем параллельно
AGENT1_SEMAPHORE: int = 3

# Лимиты на вызов модели
# Лимит модели 32768 токенов. 1 фото ≈ 400 токенов после сжатия.
# SiliconFlow имеет серверный таймаут ~60 сек, поэтому ограничиваем размер
AGENT1_MAX_IMAGES_PER_CALL: int = 30     # Максимум фото за один вызов
AGENT1_MAX_LISTINGS_PER_CALL: int = 30   # Максимум объявлений за вызов
AGENT1_MAX_IMAGES_PER_LISTING: int = 3   # Максимум фото от одного объявления

# Эталонные фото (для 2.14)
AGENT1_MIN_REFERENCE_PHOTOS: int = 1
AGENT1_MAX_REFERENCE_PHOTOS: int = 10

# Пороги
AGENT1_MIN_ORIGINAL_COUNT: int = 5  # Минимум оригиналов для успешной проверки

# VLM API (OpenAI-совместимый провайдер)
# Текущий: OpenRouter с Qwen2.5-VL-72B
# Альтернатива: SiliconFlow (60 сек таймаут на сервере)
VLM_API_KEY: str = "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"
VLM_BASE_URL: str = "https://openrouter.ai/api/v1"
AGENT1_MODEL: str = "qwen/qwen-2.5-vl-72b-instruct"

# Параметры модели
AGENT1_TEMPERATURE: float = 0.2
AGENT1_MAX_TOKENS: int = 10000  # Лимит модели 32768, оставляем место для промпта
AGENT1_TOP_P: float = 0.9
AGENT1_TIMEOUT: int = 300  # секунды

# Сжатие изображений перед отправкой в API
AGENT1_IMAGE_MAX_SIZE: int = 600  # Максимальный размер стороны (пиксели)
AGENT1_IMAGE_QUALITY: int = 85    # Качество JPEG (1-100)

# Retry политика
AGENT1_RETRY_COUNT: int = 0
AGENT1_RETRY_BASE_DELAY: float = 5.0  # секунды
AGENT1_DB_RETRY_COUNT: int = 3
AGENT1_DB_RETRY_BASE_DELAY: float = 1.0  # секунды

# TTL кэша Agent1 в днях
# Если результат agent1_results старше этого значения —
# при появлении новых объявлений все старые помечаются устаревшими
AGENT1_CACHE_TTL_DAYS: int = 30

# Логирование
AGENT1_SAVE_RAW_RESPONSE: bool = True  # Сохранять сырой ответ модели в БД

# ============================================================================
# Agent 1 Keyword Filter (предварительная фильтрация по тексту)
# ============================================================================

# Включить/выключить keyword-фильтр
AGENT1_KEYWORD_FILTER_ENABLED: bool = True

# Русские ключевые слова (100% уверенные + спорные)
AGENT1_KEYWORDS_RU: list[str] = [
    # Прямое указание на неоригинал
    "не оригинал",
    "неоригинал",
    "подделка",
    "копия",
    "реплика",
    # Состояние (б/у, дефекты)
    "б/у",
    "бу",
    "б.у.",
    "б у",
    "сломан",
    "битый",
    "дефект",
    "неисправ",
    # Спорные (включены по запросу)
    "аналог",
    "китай",
]

# Английские ключевые слова
AGENT1_KEYWORDS_EN: list[str] = [
    "used",
    "broken",
    "fake",
    "replica",
    "aftermarket",
    "refurbished",
    "defect",
    "china",
]


# ============================================================================
# Web Search Configuration (Serper API)
# ============================================================================

# API ключ Serper
SERPER_API_KEY: str = "8793c058bbb23f3d7083d4bb5a7b517daa7af812"

# Параллельные запросы к Serper API
SERPER_SEMAPHORE: int = 5

# Количество результатов на запрос
SERPER_NUM_RESULTS: int = 20

# Геолокация и язык
SERPER_GL: str = "us"  # США
SERPER_HL: str = "en"  # Английский

# Таймауты
WEB_SEARCH_ARTICLE_TIMEOUT: int = 300  # секунд на артикул
WEB_SEARCH_LOCK_TIMEOUT: int = 310     # таймаут для lock (чуть больше)

# Retry политика для Serper
SERPER_RETRY_COUNT: int = 3
SERPER_RETRY_BASE_DELAY: float = 2.0  # секунды

# ============================================================================
# Domain Filtering Configuration
# ============================================================================

# Функции загрузки данных из файлов
def _load_domains_blocklist() -> list[str]:
    """Загрузить домены из файла domains_blocklist.txt."""
    data_dir = Path(__file__).parent / "data"
    file_path = data_dir / "domains_blocklist.txt"
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    with open(file_path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]


def _load_domains_allowlist() -> list[str]:
    """Загрузить домены из файла domains_allowlist.txt."""
    data_dir = Path(__file__).parent / "data"
    file_path = data_dir / "domains_allowlist.txt"
    if not file_path.exists():
        return []  # Пустой список если файл не найден
    with open(file_path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]


def _load_domains_priority() -> list[str]:
    """Загрузить приоритетные домены из файла domains_priority.txt."""
    data_dir = Path(__file__).parent / "data"
    file_path = data_dir / "domains_priority.txt"
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    with open(file_path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]


def _load_oem_brands() -> set[str]:
    """Загрузить OEM бренды из файла oem_brands.txt."""
    data_dir = Path(__file__).parent / "data"
    file_path = data_dir / "oem_brands.txt"
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    with open(file_path, "r", encoding="utf-8") as f:
        brands = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
        return set(brands)


# Режимы фильтрации
DOMAIN_FILTER_USE_BLOCKLIST: bool = True
DOMAIN_FILTER_USE_ALLOWLIST: bool = False

# Blocklist — китайские маркетплейсы и ненадёжные источники
# Загружается из файла src/data/domains_blocklist.txt
DOMAIN_BLOCKLIST: list[str] = _load_domains_blocklist()

# Allowlist — надёжные источники OEM (пустой = пропускать всё)
# Загружается из файла src/data/domains_allowlist.txt
DOMAIN_ALLOWLIST: list[str] = _load_domains_allowlist()

# Приоритетные домены (влияют на порядок скрейпинга)
# Загружается из файла src/data/domains_priority.txt
PRIORITY_DOMAINS: list[str] = _load_domains_priority()

# ============================================================================
# Aftermarket Patterns (regex для фильтрации)
# ============================================================================

AFTERMARKET_PATTERNS: list[str] = [
    # Прямое указание
    r"\baftermarket\b",
    r"\bnon[-\s]?oem\b",
    # Замена OEM
    r"\bcompatible\s+with\b",
    r"\breplaces\s+oem\b",
    r"\boem\s+replacement\b",
    # Китай/Опт
    r"\bchina\s+factory\b",
    r"\bfactory\s+direct\b",
    r"\bfob\s+price\b",
    r"\bmoq\b",
    # Б/У
    r"\bused\s+(part|oem|genuine)\b",
    r"\brefurbished\b",
    r"\breconditioned\b",
    # Бренды aftermarket
    r"\bfebi\s*bilstein\b",
    r"\bmeyle\b",
    r"\bswag\b",
    r"\btopran\b",
    r"\bvaico\b",
]


# ============================================================================
# Scrapfly Configuration (AI Extraction)
# ============================================================================

# API ключ Scrapfly
SCRAPFLY_API_KEY: str = "scp-live-85c9a80817ea44dab6f853aa2d9cdf86"

# Параллельные запросы к Scrapfly API
SCRAPFLY_SEMAPHORE: int = 5

# Модель для AI extraction
SCRAPFLY_EXTRACTION_MODEL: str = "LLM/GPT4o"

# Таймаут запроса
SCRAPFLY_TIMEOUT: int = 60  # секунды

# Retry политика
SCRAPFLY_RETRY_COUNT: int = 3
SCRAPFLY_RETRY_BASE_DELAY: float = 2.0  # секунды

# JS Render настройки
# Режимы: "all" (всегда), "none" (никогда), "allowlist", "blocklist"
JS_RENDER_MODE: str = "none"
JS_RENDER_DOMAINS: list[str] = [
    # Домены НЕ требующие JS (статические страницы)
    "partzilla.com",
    "boats.net",
]

# ============================================================================
# Exchange API Configuration (Currency Conversion)
# ============================================================================

# Поддерживаемые валюты
SUPPORTED_CURRENCIES: set[str] = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "RUB"}

# TTL кэша курсов (секунды)
EXCHANGE_CACHE_TTL: float = 3600.0  # 1 час

# Таймаут запроса курсов
EXCHANGE_API_TIMEOUT: int = 10  # секунды

# API key для Pair Conversion API (можно оставить пустым)
EXCHANGE_API_KEY: str = ""

# ============================================================================
# Price Validation Configuration (Web Search)
# ============================================================================

# Границы валидной цены (USD)
PRICE_MIN_VALID: float = 1.0
PRICE_MAX_VALID: float = 50000.0

# ============================================================================
# Weight Conversion Factors
# ============================================================================

# Конвертация в килограммы
WEIGHT_CONVERSION: dict[str, float] = {
    "kg": 1.0,
    "g": 0.001,
    "lb": 0.453592,
    "lbs": 0.453592,
    "oz": 0.0283495,
}


# OEM бренды (производители оригинальных запчастей)
# Используется для валидации и классификации
# Загружается из файла src/data/oem_brands.txt
OEM_BRANDS: set[str] = _load_oem_brands()


# ============================================================================
# Agent 2 Configuration (final arbiter)
# ============================================================================

# История решений
AGENT2_HISTORY_LIMIT: int = 10
AGENT2_REFERENCE_PHOTOS_LIMIT: int | None = None

# Dynamic max tolerance
AGENT2_TOLERANCE_MIN: float = 0.03
AGENT2_TOLERANCE_MAX: float = 0.25

# Экономика
AGENT2_MARGIN_PERCENT: float = MARGIN_PERCENT
AGENT2_MARGIN_MIN_USD: float = MARGIN_MIN_USD
AGENT2_DELIVERY_PER_KG: float = 18.0
AGENT2_REQUIRE_MIN_PRICE_AVITO: bool = True

# История для медианы/промпта
AGENT2_INCLUDE_CLARIFY_IN_MEDIAN: bool = False
AGENT2_INCLUDE_REJECT_IN_HISTORY: bool = False
AGENT2_INCLUDE_CLARIFY_IN_HISTORY: bool = True
AGENT2_IGNORE_HISTORY: bool = False

# Лимиты фото
AGENT2_MAX_PHOTOS_PER_REQUEST: int = 30

# Reputation API
AGENT2_REPUTATION_API_URL: str = "http://81.30.105.134:8081"
AGENT2_REPUTATION_API_TIMEOUT: float = 10.0
AGENT2_REPUTATION_API_RETRY_ATTEMPTS: int = 2
AGENT2_REPUTATION_API_RETRY_BASE_DELAY: float = 1.0

# VLM Provider (OpenAI-compatible)
AGENT2_VLM_PROVIDER: str = "fireworks"
AGENT2_VLM_MODEL: str = "accounts/fireworks/models/qwen3-vl-235b-a22b-thinking"
AGENT2_VLM_BASE_URL: str = ""
AGENT2_VLM_API_KEY: str = ""
AGENT2_VLM_DEPLOYMENT_ID: str = ""
AGENT2_VLM_THINKING_BUDGET: int | None = None
AGENT2_VLM_TIMEOUT: float = 300.0
AGENT2_VLM_MAX_CONCURRENT: int = 3
AGENT2_VLM_RETRY_ATTEMPTS: int = 2
AGENT2_VLM_RETRY_BASE_DELAY: float = 2.0
AGENT2_VLM_MAX_TOKENS: int | None = None
AGENT2_VLM_TEMPERATURE: float | None = 0.2

# Логирование
AGENT2_SAVE_RAW_RESPONSE: bool = True

# Таблицы БД
AGENT2_RESULTS_TABLE: str = "image_scraper.agent2_results"
AGENT2_WEIGHT_LOG_TABLE: str = "image_scraper.agent2_weight_log"

# Smart таблица (parts_info)
AGENT2_SMART_TABLE: str = "smart"
AGENT2_SMART_TABLE_KEY_COLUMN: str = "smart_article"
AGENT2_SMART_TABLE_WEIGHT_COLUMN: str = "weight"
AGENT2_SMART_TABLE_VOLUME_COLUMN: str = "volume"

# Автосоздание таблиц Agent 2
AGENT2_AUTO_MIGRATE: bool = True
