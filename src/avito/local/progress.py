"""
Rich Progress Bar для парсинга Avito.

Graceful fallback если Rich недоступен или нет TTY.
"""

import logging
import sys
from contextlib import contextmanager
from typing import Optional, List

logger = logging.getLogger(__name__)

# Import guard
try:
    from rich.progress import (
        Progress,
        SpinnerColumn,
        TextColumn,
        BarColumn,
        TaskProgressColumn,
        TimeElapsedColumn,
        MofNCompleteColumn,
    )
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False

# Логгеры которые подавляем на время работы прогресс-бара
LOGGERS_TO_SUPPRESS: List[str] = [
    "src.kb_check",
    "src.db",
    "src.currency",
]


class ParsingProgress:
    """Прогресс-бар для парсинга Avito.

    Использует Rich Progress Bar если доступен и есть TTY.
    Иначе — fallback на обычное логирование (только при изменениях).
    """

    def __init__(self):
        self._progress: Optional["Progress"] = None
        self._task_id = None
        self._use_rich = RICH_AVAILABLE and sys.stdout.isatty()
        self._original_levels: dict = {}

    def is_available(self) -> bool:
        """Rich доступен и есть TTY."""
        return self._use_rich

    def _suppress_loggers(self) -> None:
        """Подавить INFO логи других модулей на время прогресса."""
        for name in LOGGERS_TO_SUPPRESS:
            log = logging.getLogger(name)
            self._original_levels[name] = log.level
            log.setLevel(logging.WARNING)

    def _restore_loggers(self) -> None:
        """Восстановить уровни логов после прогресса."""
        for name, level in self._original_levels.items():
            logging.getLogger(name).setLevel(level)
        self._original_levels.clear()

    @contextmanager
    def track(self, title: str = "Парсинг Avito"):
        """Context manager для прогресс-бара.

        При входе создаёт Rich Progress Bar (если доступен).
        При выходе — корректно завершает.
        """
        if not self._use_rich:
            yield
            return

        # Подавляем логи других модулей
        self._suppress_loggers()

        self._progress = Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TextColumn("[dim]|"),
            MofNCompleteColumn(),
            TextColumn("[dim]|"),
            TextColumn("[yellow]wait {task.fields[processing]}"),
            TextColumn("[dim]|"),
            TextColumn("[red]err {task.fields[failed]}"),
            TextColumn("[dim]|"),
            TimeElapsedColumn(),
            transient=False,  # Оставить после завершения
        )

        try:
            self._progress.start()
            self._task_id = self._progress.add_task(
                title,
                total=100,
                processing=0,
                failed=0,
            )
            yield
        finally:
            if self._progress:
                self._progress.stop()
                self._progress = None
                self._task_id = None
            # Восстанавливаем логи
            self._restore_loggers()

    def update(
        self,
        total: int,
        completed: int,
        processing: int,
        failed: int,
    ) -> None:
        """Обновление прогресс-бара.

        Args:
            total: Общее количество задач
            completed: Успешно завершённых
            processing: В обработке сейчас
            failed: Завершились с ошибкой
        """
        if not self._progress or self._task_id is None:
            return

        # completed + failed = фактически завершённые (для прогресс-бара)
        done = completed + failed

        self._progress.update(
            self._task_id,
            total=total,
            completed=done,
            processing=processing,
            failed=failed,
        )
