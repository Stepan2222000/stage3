"""
Конфигурация логирования для Avito Image Scraper.

Простой человекочитаемый формат:
- timestamp: ISO 8601 время (UTC)
- level: уровень логирования
- worker_id: ID воркера (если есть)
- message: сообщение

Validates: NFR-004 (Maintainability)
"""

import logging
import sys
import os
from datetime import datetime, timezone
from typing import Optional


class WorkerFormatter(logging.Formatter):
    """
    Форматтер с timestamp и worker_id.

    Формат: 2024-01-15T12:34:56.789Z | INFO    | worker-1 | Message here
    """

    def format(self, record: logging.LogRecord) -> str:
        # Timestamp в ISO 8601 (UTC)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        # Worker ID из env
        worker_id = os.getenv("WORKER_ID", "")
        worker_part = f" | {worker_id}" if worker_id else ""

        # Уровень с выравниванием
        level = record.levelname

        # Сообщение
        message = record.getMessage()

        # Exception info если есть
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            message = f"{message}\n{record.exc_text}"

        return f"{ts} | {level:<7}{worker_part} | {message}"


def configure_logging(
    level: str = "INFO",
    worker_id: Optional[str] = None,
) -> None:
    """
    Настройка логирования.

    Args:
        level: Уровень логирования (DEBUG, INFO, WARNING, ERROR)
        worker_id: ID воркера для добавления в контекст
    """
    # Установка worker_id в env если передан
    if worker_id:
        os.environ["WORKER_ID"] = worker_id

    # Определение уровня логирования
    log_level = getattr(logging, level.upper(), logging.INFO)

    # Настройка root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Удаление существующих handlers (чтобы не дублировать)
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Добавление нового handler
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    handler.setFormatter(WorkerFormatter())
    root_logger.addHandler(handler)

    # Приглушение шумных библиотек
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    logging.getLogger("playwright").setLevel(logging.WARNING)


def get_logger(name: str = None) -> logging.Logger:
    """
    Получение логгера.

    Args:
        name: Имя логгера (опционально)

    Returns:
        logging.Logger
    """
    return logging.getLogger(name)


# Пример использования:
#
# from app.logging_config import configure_logging, get_logger
#
# # В main.py:
# configure_logging(level="INFO", worker_id="worker-1")
#
# # В любом модуле:
# logger = get_logger(__name__)
# logger.info(f"Task started: task_id={task_id}, status={status}")
#
# # Вывод:
# 2024-01-15T12:34:56.789Z | INFO    | worker-1 | Task started: task_id=123, status=processing
