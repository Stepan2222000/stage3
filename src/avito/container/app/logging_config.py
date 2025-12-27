"""
Structured Logging Configuration для Avito Image Scraper.

Настройка JSON логирования с полями:
- timestamp: ISO 8601 время
- level: уровень логирования
- worker_id: ID воркера (если есть)
- task_id: ID задачи (если есть)
- message: сообщение
- context: дополнительный контекст

Validates: NFR-004 (Maintainability)
"""

import logging
import sys
import os
from datetime import datetime, timezone
from typing import Optional

import structlog
from structlog.typing import EventDict


def add_timestamp(
    logger: logging.Logger, method_name: str, event_dict: EventDict
) -> EventDict:
    """Добавление timestamp в ISO 8601 формате."""
    event_dict["timestamp"] = datetime.now(timezone.utc).isoformat()
    return event_dict


def add_worker_context(
    logger: logging.Logger, method_name: str, event_dict: EventDict
) -> EventDict:
    """Добавление worker_id из переменной окружения."""
    worker_id = os.getenv("WORKER_ID")
    if worker_id:
        event_dict["worker_id"] = worker_id
    return event_dict


def configure_logging(
    level: str = "INFO",
    json_format: bool = True,
    worker_id: Optional[str] = None,
) -> None:
    """
    Настройка structured logging.

    Args:
        level: Уровень логирования (DEBUG, INFO, WARNING, ERROR)
        json_format: Использовать JSON формат (True) или human-readable (False)
        worker_id: ID воркера для добавления в контекст
    """
    # Установка worker_id в env если передан
    if worker_id:
        os.environ["WORKER_ID"] = worker_id

    # Определение уровня логирования
    log_level = getattr(logging, level.upper(), logging.INFO)

    # Общие processors
    shared_processors = [
        structlog.stdlib.add_log_level,
        add_timestamp,
        add_worker_context,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
    ]

    if json_format:
        # JSON формат для production
        shared_processors.append(structlog.processors.JSONRenderer())
    else:
        # Human-readable формат для development
        shared_processors.append(
            structlog.dev.ConsoleRenderer(
                colors=True,
                exception_formatter=structlog.dev.rich_traceback,
            )
        )

    # Конфигурация structlog
    structlog.configure(
        processors=shared_processors,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Конфигурация стандартного logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    # Установка уровня для asyncio (чтобы не спамить)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    # Установка уровня для playwright (чтобы не спамить)
    logging.getLogger("playwright").setLevel(logging.WARNING)


def get_logger(name: str = None) -> structlog.stdlib.BoundLogger:
    """
    Получение configured logger.

    Args:
        name: Имя логгера (опционально)

    Returns:
        structlog BoundLogger
    """
    return structlog.get_logger(name)


# Пример использования:
#
# from app.logging_config import configure_logging, get_logger
#
# # В main.py:
# configure_logging(level="INFO", json_format=True)
#
# # В любом модуле:
# logger = get_logger(__name__)
# logger.info("Task started", task_id=123, status="processing")
#
# # Вывод (JSON):
# {
#     "timestamp": "2024-01-15T12:34:56.789012+00:00",
#     "level": "info",
#     "worker_id": "worker-1",
#     "task_id": 123,
#     "status": "processing",
#     "event": "Task started"
# }
