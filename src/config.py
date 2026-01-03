"""
Конфигурация системы валидации.
"""
import os
from decimal import Decimal

# =============================================================================
# БД parts_info (таблица smart для поиска smart_article)
# =============================================================================
SMART_DB_HOST = os.getenv("SMART_DB_HOST", "81.30.105.134")
SMART_DB_PORT = int(os.getenv("SMART_DB_PORT", "5404"))
SMART_DB_USER = os.getenv("SMART_DB_USER", "admin")
SMART_DB_PASSWORD = os.getenv("SMART_DB_PASSWORD", "Password123")
SMART_DB_NAME = os.getenv("SMART_DB_NAME", "parts_info")

# DSN для asyncpg
SMART_DB_DSN = f"postgresql://{SMART_DB_USER}:{SMART_DB_PASSWORD}@{SMART_DB_HOST}:{SMART_DB_PORT}/{SMART_DB_NAME}"

# =============================================================================
# БД ebay_validation_info (основная рабочая БД)
# =============================================================================
VALIDATION_DB_HOST = os.getenv("VALIDATION_DB_HOST", "81.30.105.134")
VALIDATION_DB_PORT = int(os.getenv("VALIDATION_DB_PORT", "5401"))
VALIDATION_DB_USER = os.getenv("VALIDATION_DB_USER", "admin")
VALIDATION_DB_PASSWORD = os.getenv("VALIDATION_DB_PASSWORD", "Password123")
VALIDATION_DB_NAME = os.getenv("VALIDATION_DB_NAME", "ebay_validation_info")
VALIDATION_DB_SCHEMA = os.getenv("VALIDATION_DB_SCHEMA", "kb")

# DSN для asyncpg
VALIDATION_DB_DSN = f"postgresql://{VALIDATION_DB_USER}:{VALIDATION_DB_PASSWORD}@{VALIDATION_DB_HOST}:{VALIDATION_DB_PORT}/{VALIDATION_DB_NAME}"

# =============================================================================
# KB Check: Формула маржи
# =============================================================================
# max_buy_price = avito_price - delivery - margin
# delivery = weight_kg × $18
# margin = MAX(avito_price × 50%, $20)

DELIVERY_RATE_USD_PER_KG = Decimal(os.getenv("DELIVERY_RATE", "18"))
MARGIN_PERCENT = Decimal(os.getenv("MARGIN_PERCENT", "0.50"))
MARGIN_MIN_USD = Decimal(os.getenv("MARGIN_MIN", "20"))

# =============================================================================
# KB Check: Режим выбора цены Avito
# =============================================================================
# "min" — минимальная цена среди оригинальных объявлений
# "avg" — средняя цена среди оригинальных объявлений
AVITO_PRICE_MODE = os.getenv("AVITO_PRICE_MODE", "min")  # "min" | "avg"

# =============================================================================
# Pre-filter: Режим выбора цены eBay
# =============================================================================
# "min" — минимальная цена eBay среди товаров группы (консервативно)
# "avg" — средняя цена eBay среди товаров группы (агрессивно)
EBAY_PRICE_MODE = os.getenv("EBAY_PRICE_MODE", "avg")  # "min" | "avg"

# =============================================================================
# KB Check: TTL (Time To Live) для данных
# =============================================================================
MIN_PRICE_TTL_DAYS = int(os.getenv("MIN_PRICE_TTL_DAYS", "30"))
AGENT2_LIMIT_TTL_DAYS = int(os.getenv("AGENT2_LIMIT_TTL_DAYS", "60"))

# =============================================================================
# KB Check: Пороги
# =============================================================================
MIN_ORIGINAL_COUNT = int(os.getenv("MIN_ORIGINAL_COUNT", "5"))

# =============================================================================
# Exchange API: Курс валют
# =============================================================================
EXCHANGE_CACHE_TTL_SECONDS = int(os.getenv("EXCHANGE_CACHE_TTL", "3600"))
EXCHANGE_PRIMARY_URL = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"
EXCHANGE_FALLBACK_URL = "https://latest.currency-api.pages.dev/v1/currencies/usd.json"

# =============================================================================
# БД zamer_sys (внешняя БД с объявлениями Avito, ТОЛЬКО ЧТЕНИЕ)
# =============================================================================
ZAMER_DB_HOST = os.getenv("ZAMER_DB_HOST", "81.30.105.134")
ZAMER_DB_PORT = int(os.getenv("ZAMER_DB_PORT", "5419"))
ZAMER_DB_USER = os.getenv("ZAMER_DB_USER", "admin")
ZAMER_DB_PASSWORD = os.getenv("ZAMER_DB_PASSWORD", "Password123")
ZAMER_DB_NAME = os.getenv("ZAMER_DB_NAME", "zamer_sys")

# DSN для asyncpg
ZAMER_DB_DSN = f"postgresql://{ZAMER_DB_USER}:{ZAMER_DB_PASSWORD}@{ZAMER_DB_HOST}:{ZAMER_DB_PORT}/{ZAMER_DB_NAME}"

# =============================================================================
# БД eBay (объявления eBay, ebay_the_newestt)
# =============================================================================
EBAY_DB_HOST = os.getenv("EBAY_DB_HOST", "81.30.105.134")
EBAY_DB_PORT = int(os.getenv("EBAY_DB_PORT", "5431"))
EBAY_DB_USER = os.getenv("EBAY_DB_USER", "admin")
EBAY_DB_PASSWORD = os.getenv("EBAY_DB_PASSWORD", "Password123")
EBAY_DB_NAME = os.getenv("EBAY_DB_NAME", "ebay_the_newestt")

# DSN для asyncpg
EBAY_DB_DSN = f"postgresql://{EBAY_DB_USER}:{EBAY_DB_PASSWORD}@{EBAY_DB_HOST}:{EBAY_DB_PORT}/{EBAY_DB_NAME}"

# =============================================================================
# Логирование
# =============================================================================
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
