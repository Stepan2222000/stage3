"""
Конфигурация системы валидации.
"""
import os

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
# БД для сессий и истории обработки (placeholder — данные позже)
# =============================================================================
# SESSION_DB_HOST = os.getenv("SESSION_DB_HOST", "")
# SESSION_DB_PORT = int(os.getenv("SESSION_DB_PORT", "5432"))
# SESSION_DB_USER = os.getenv("SESSION_DB_USER", "")
# SESSION_DB_PASSWORD = os.getenv("SESSION_DB_PASSWORD", "")
# SESSION_DB_NAME = os.getenv("SESSION_DB_NAME", "")

# =============================================================================
# Логирование
# =============================================================================
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
