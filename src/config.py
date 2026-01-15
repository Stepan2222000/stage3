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
SERPER_NUM_RESULTS: int = 10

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

# Режимы фильтрации
DOMAIN_FILTER_USE_BLOCKLIST: bool = True
DOMAIN_FILTER_USE_ALLOWLIST: bool = False

# Blocklist — китайские маркетплейсы и ненадёжные источники
DOMAIN_BLOCKLIST: list[str] = [
    "alibaba",
    "aliexpress",
    "made-in-china",
    "dhgate",
    "wish",
    "banggood",
]

# Allowlist — надёжные источники OEM (пустой = пропускать всё)
DOMAIN_ALLOWLIST: list[str] = []

# Приоритетные домены (влияют на порядок скрейпинга)
PRIORITY_DOMAINS: list[str] = [
    "rockauto",
    "amazon",
    "partzilla",
    "boats",
]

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


# OEM бренды (производители оригинальных запчастей)
# Используется для валидации и классификации
OEM_BRANDS: set[str] = {
    # Автоконцерны VAG
    'AUDI', 'VOLKSWAGEN', 'VW', 'VAG', 'SKODA', 'SEAT', 'PORSCHE', 'LAMBORGHINI',
    'BENTLEY', 'BUGATTI',
    # Mercedes/Daimler
    'MERCEDES', 'MERCEDES BENZ', 'BENZ', 'MAYBACH', 'AMG',
    # BMW Group
    'BMW', 'MINI', 'ROLLS ROYCE',
    # Toyota Group
    'TOYOTA', 'LEXUS',
    # Nissan/Renault
    'NISSAN', 'INFINITI',
    # Honda
    'HONDA', 'ACURA',
    # Японские
    'MAZDA', 'SUZUKI', 'MITSUBISHI', 'SUBARU', 'ISUZU', 'DAIHATSU',
    # Корейские
    'HYUNDAI', 'KIA', 'DAEWOO', 'SSANGYONG',
    # GM
    'CHEVROLET', 'CADILLAC', 'GMC', 'BUICK',
    # Chrysler/Stellantis
    'CHRYSLER', 'DODGE', 'JEEP', 'RAM',
    # Ford
    'FORD', 'LINCOLN',
    # Stellantis Europe
    'OPEL', 'VAUXHALL', 'PEUGEOT', 'CITROEN', 'DS', 'ALFA ROMEO', 'FIAT', 'LANCIA', 'MASERATI',
    # Renault
    'RENAULT', 'DACIA',
    # Итальянские премиум
    'FERRARI', 'ASTON MARTIN',
    # Британские
    'JAGUAR', 'LAND ROVER', 'RANGE ROVER',
    # Скандинавские
    'VOLVO', 'SAAB',
    # Китайские
    'GEELY', 'CHERY', 'HAVAL', 'GREAT WALL', 'BYD', 'MG', 'LIFAN', 'FAW', 'BAIC', 'JAC', 'ZOTYE', 'GONOW',
    # Азиатские
    'PROTON', 'PERODUA', 'TATA', 'MAHINDRA',
    # Грузовые
    'HINO', 'SCANIA', 'MAN', 'IVECO', 'DAF',
    # OEM производители запчастей — тормоза
    'BOSCH', 'BREMBO', 'FERODO', 'TEXTAR', 'JURID', 'BENDIX', 'NISSIN', 'ATE', 'TRW', 'AKEBONO', 'ADVICS',
    # OEM — подвеска/рулевое
    'ZF', 'LEMFOERDER', 'LEMFORDER', 'FEBEST', 'CTR', 'KYB', 'MONROE', 'BILSTEIN', 'KAYABA',
    # OEM — сцепление/трансмиссия
    'LUK', 'SACHS', 'AISIN', 'SCHAEFFLER',
    # OEM — электрика/зажигание
    'HELLA', 'VDO', 'DELPHI', 'DENSO', 'NGK', 'BERU', 'VALEO', 'HITACHI', 'OSRAM', 'PHILIPS',
    'PIERBURG', 'WAHLER', 'SIEMENS', 'SIMENS',
    # OEM — фильтры
    'MAHLE', 'KNECHT', 'MANN', 'HENGST', 'FILTRON', 'WIX', 'K&N',
    # OEM — охлаждение
    'NISSENS',
    # OEM — приводные ремни
    'DAYCO', 'GATES', 'CONTINENTAL', 'INA',
    # OEM — aftermarket quality
    'FEBI', 'MEYLE', 'SWAG', 'MAPCO', 'TOPRAN', 'HERTH+BUSS', 'HANS PRIES', 'VAICO',
    # OEM — турбины
    'BORGWARNER', 'GARRETT', 'HOLSET',
    # OEM — подшипники
    'NTN', 'NSK', 'SKF', 'TIMKEN',
    # OEM — выхлоп
    'BOSAL', 'WALKER',
    # OEM — уплотнения
    'NOK', 'SUMITOMO',
    # Масла и жидкости
    'MOBIL', 'CASTROL', 'SHELL', 'TOTAL', 'LIQUI MOLY', 'MOTUL', 'RAVENOL', 'PETRONAS', 'FUCHS',
    'ENEOS', 'IDEMITSU', 'ZIC',
    # Прочие OEM
    'ERSA', 'HENGSTLER',
    # Powersports / BRP
    'BRP', 'CAN AM', 'CAN-AM', 'CANAM', 'SEA DOO', 'SEA-DOO', 'SEADOO',
    'SKI DOO', 'SKI-DOO', 'SKIDOO', 'LYNX', 'OUTLANDER', 'MAVERICK', 'SPARK',
    'COMMANDER', 'DEFENDER', 'RENEGADE', 'SUMMIT', 'XPS', 'LINQ', 'G3',
    'CAN AM SPYDER', 'SPYDER', 'RYKER', 'ROTAX', 'EVINRUDE', 'SEA', 'DOO',
    # Marine / Mercury
    'MERCURY', 'MERCURY MARINE', 'QUICKSILVER', 'VESSELVIEW', 'SMARTCRAFT',
    'ACTIVE TRIM', 'DTS', 'NMEA',
}
