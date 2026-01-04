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
