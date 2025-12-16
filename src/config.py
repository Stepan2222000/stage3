"""
Единая конфигурация проекта Import Validation Pipeline.

Validates: US-1
"""

from dataclasses import dataclass
from typing import Optional
import os


@dataclass
class DBConfig:
    """Конфигурация PostgreSQL."""
    host: str
    port: int
    database: str
    user: str
    password: str
    schema: Optional[str] = None
    min_size: int = 2
    max_size: int = 10


# Knowledge Base (схема import_validation)
KB_DB_CONFIG = DBConfig(
    host=os.getenv("KB_DB_HOST", "81.30.105.134"),
    port=int(os.getenv("KB_DB_PORT", "5401")),
    database=os.getenv("KB_DB_NAME", "ebay_validation_info"),
    user=os.getenv("KB_DB_USER", "admin"),
    password=os.getenv("KB_DB_PASSWORD", "Password123"),
    schema="import_validation",
)

# Smart таблица (только чтение)
SMART_DB_CONFIG = DBConfig(
    host=os.getenv("SMART_DB_HOST", "81.30.105.134"),
    port=int(os.getenv("SMART_DB_PORT", "5404")),
    database=os.getenv("SMART_DB_NAME", "parts_info"),
    user=os.getenv("SMART_DB_USER", "admin"),
    password=os.getenv("SMART_DB_PASSWORD", "Password123"),
    schema="public",
    min_size=1,
    max_size=5,
)


@dataclass
class OrchestratorConfig:
    """Конфигурация Orchestrator."""
    agent1_semaphore: int = 3      # Семафор для Agent 1
    websearch_semaphore: int = 5   # Семафор для Web Search
    agent2_semaphore: int = 2      # Семафор для Agent 2
    agent2_timeout: int = 300      # Timeout Agent 2 (секунды)


ORCHESTRATOR_CONFIG = OrchestratorConfig(
    agent1_semaphore=int(os.getenv("AGENT1_SEMAPHORE", "3")),
    websearch_semaphore=int(os.getenv("WEBSEARCH_SEMAPHORE", "5")),
    agent2_semaphore=int(os.getenv("AGENT2_SEMAPHORE", "2")),
    agent2_timeout=int(os.getenv("AGENT2_TIMEOUT", "300")),
)


# @scenario:infrastructure:database-schema#article-processing-table-structure
class ProcessingStage:
    """Этапы обработки."""
    KB_CHECK = "KB_CHECK"
    AVITO_PARSER = "AVITO_PARSER"
    AGENT_1 = "AGENT_1"
    WEB_SEARCH = "WEB_SEARCH"
    AGENT_2 = "AGENT_2"
    DECISION = "DECISION"
    DONE = "DONE"

    ALL_STAGES = [KB_CHECK, AVITO_PARSER, AGENT_1, WEB_SEARCH, AGENT_2, DECISION, DONE]


# @scenario:infrastructure:database-schema#article-processing-table-structure
class OverallStatus:
    """Статусы обработки item."""
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    ERROR = "ERROR"


# @scenario:infrastructure:database-schema#sessions-table-structure
class SessionStatus:
    """Статусы сессии."""
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


# @scenario:infrastructure:database-schema#stage-history-table-structure
class StageHistoryStatus:
    """Статусы в истории этапов."""
    STARTED = "STARTED"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


# @scenario:agent2:final-decision#decision-buy
# @scenario:agent2:final-decision#decision-reject
# @scenario:agent2:final-decision#decision-clarify
class Decision:
    """Решения Agent 2."""
    BUY = "buy"
    REJECT = "reject"
    CLARIFY = "clarify"


# @scenario:infrastructure:database-schema#validation-history-table-structure
class RejectType:
    """Типы отказа."""
    FAKE = "fake"
    PRICE = "price"
    QUALITY = "quality"
    INCOMPLETE = "incomplete"
    USA_CHEAPER = "usa_cheaper"
    NO_AVITO_LISTINGS = "no_avito_listings"
    NO_ORIGINALS = "no_originals"
    INSUFFICIENT_ORIGINALS = "insufficient_originals"
    CACHED_INSUFFICIENT_ORIGINALS = "cached_insufficient_originals"
    MODEL_ERROR = "model_error"


# @scenario:infrastructure:database-schema#smart-article-status-table-structure
class AvitoStatus:
    """Статусы от Agent 1."""
    OK = "ok"
    INSUFFICIENT_ORIGINALS = "insufficient_originals"
    NO_ORIGINALS = "no_originals"
    MODEL_ERROR = "model_error"
