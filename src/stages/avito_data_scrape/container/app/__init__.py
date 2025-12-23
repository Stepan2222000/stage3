"""
Avito Image Scraper Container Application.

This package contains all components for scraping Avito listings:

**Core Infrastructure (Iteration 1):**
- Database: Singleton PostgreSQL connection pool (asyncpg)
- Task, TaskStatus, Listing, Image, Proxy, TaskData: Data models
- Controller: Scraping process management

**Worker Infrastructure (Iteration 2):**
- WorkerPool: Manages N workers as asyncio subprocesses with Xvfb isolation
- Worker: Main task processing loop with heartbeat updates
- BrowserManager: Playwright browser lifecycle management
- HeartbeatMonitor: Stuck task recovery
- HeartbeatUpdater: Background heartbeat updates during task processing

**Detection & Parsing (Iteration 3):**
- DetectorHandler: Handles 9 detectors from avito-library
- Parser: Parses card data and saves to DB with SHA256 image deduplication
- Action, ActionType: Worker actions after detection

Validates: REQ-DB-001, REQ-DB-002, REQ-DB-003, REQ-DB-004, REQ-DB-005,
           REQ-PAR-001, REQ-PAR-002, REQ-PAR-003, REQ-PAR-004,
           REQ-INF-002, REQ-INF-003
"""

__version__ = "4.0.0"

# Экспорт моделей данных (Iteration 1 + Caching)
from .models import (
    Task, TaskStatus, Listing, Image, Proxy, TaskData,
    ValidationStatus, ArticleResult, ZamerSysItems,
)

# Экспорт Database (Iteration 1)
from .database import Database

# Экспорт Controller (Iteration 1 + Caching)
from .controller import Controller, run_scraping_workflow, run_scraping_workflow_with_cache

# =============================================================================
# Worker Infrastructure (Iteration 2) — ЛЕНИВЫЙ ИМПОРТ
# Эти модули требуют Playwright, который не нужен для Controller/Database.
# При прямом импорте используйте: from .worker import Worker (явно)
# =============================================================================

# Логирование доступно всегда
from .logging_config import configure_logging, get_logger


def __getattr__(name: str):
    """
    Ленивый импорт модулей, требующих Playwright.

    Позволяет использовать Controller и Database без установки Playwright.
    Worker, BrowserManager, DetectorHandler, Parser загружаются только при обращении.
    """
    # Worker Infrastructure (требует Playwright)
    if name == "WorkerPool":
        from .main import WorkerPool
        return WorkerPool
    if name == "Worker":
        from .worker import Worker
        return Worker
    if name == "BrowserManager":
        from .browser_manager import BrowserManager
        return BrowserManager
    if name == "HeartbeatMonitor":
        from .heartbeat_monitor import HeartbeatMonitor
        return HeartbeatMonitor
    if name == "HeartbeatUpdater":
        from .heartbeat_monitor import HeartbeatUpdater
        return HeartbeatUpdater

    # Detection & Parsing (требует Playwright)
    if name == "DetectorHandler":
        from .detector_handler import DetectorHandler
        return DetectorHandler
    if name == "Action":
        from .detector_handler import Action
        return Action
    if name == "ActionType":
        from .detector_handler import ActionType
        return ActionType
    if name == "Parser":
        from .parser import Parser
        return Parser
    if name == "CardData":
        from .parser import CardData
        return CardData

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    # Models
    "Task",
    "TaskStatus",
    "Listing",
    "Image",
    "Proxy",
    "TaskData",
    # Caching Models
    "ValidationStatus",
    "ArticleResult",
    "ZamerSysItems",
    # Database
    "Database",
    # Controller
    "Controller",
    "run_scraping_workflow",
    "run_scraping_workflow_with_cache",
    # Worker Infrastructure
    "WorkerPool",
    "Worker",
    "BrowserManager",
    "HeartbeatMonitor",
    "HeartbeatUpdater",
    # Detection & Parsing (Iteration 3)
    "DetectorHandler",
    "Action",
    "ActionType",
    "Parser",
    "CardData",
    # Logging
    "configure_logging",
    "get_logger",
]
