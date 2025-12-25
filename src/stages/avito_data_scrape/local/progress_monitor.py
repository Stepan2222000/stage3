"""
Progress Monitor - мониторинг прогресса обработки задач.

REQ-INF-003: tqdm progress bar с поллингом БД каждые 10 секунд.
"""
import asyncio
from dataclasses import dataclass
from typing import Optional
import structlog
from tqdm import tqdm

logger = structlog.get_logger(__name__)


# ============================================================================
# Data classes
# ============================================================================

@dataclass
class TaskStats:
    """Статистика задач."""
    pending: int = 0
    processing: int = 0
    completed: int = 0
    failed: int = 0
    removed: int = 0

    @property
    def total(self) -> int:
        """Общее количество задач."""
        return self.pending + self.processing + self.completed + self.failed + self.removed

    @property
    def done(self) -> int:
        """Завершённые задачи (completed + failed + removed)."""
        return self.completed + self.failed + self.removed

    def is_finished(self) -> bool:
        """Все задачи обработаны?"""
        return self.pending == 0 and self.processing == 0


# ============================================================================
# Progress Monitor
# ============================================================================

class ProgressMonitor:
    """
    Мониторинг прогресса обработки задач.

    REQ-INF-003:
    - Поллинг БД каждые 10 секунд
    - tqdm прогресс бар
    - Завершение при pending=0 AND processing=0
    - Финальный отчёт
    """

    def __init__(
        self,
        db_pool=None,
        poll_interval: float = 10.0,
        schema: str = "image_scraper"
    ):
        self.db_pool = db_pool
        self.poll_interval = poll_interval
        self.schema = schema

        self._pbar: Optional[tqdm] = None
        self._polling_active = False
        self._current_stats: Optional[TaskStats] = None

    async def poll_database(self) -> TaskStats:
        """
        Запрос статистики из БД.

        REQ-INF-003-1: SELECT status, COUNT(*) FROM tasks GROUP BY status.
        """
        query = f"""
            SELECT status, COUNT(*)
            FROM {self.schema}.tasks
            GROUP BY status
        """

        stats = TaskStats()

        if self.db_pool:
            async with self.db_pool.acquire() as conn:
                rows = await conn.fetch(query)
                for row in rows:
                    status = row["status"]
                    count = row["count"]
                    if hasattr(stats, status):
                        setattr(stats, status, count)
        else:
            # Mock mode для тестирования без БД
            if self._current_stats:
                stats = self._current_stats

        self._current_stats = stats
        self._update_progress_bar(stats)

        logger.debug(
            "Database polled",
            pending=stats.pending,
            processing=stats.processing,
            completed=stats.completed,
            failed=stats.failed,
            removed=stats.removed
        )

        return stats

    def _update_progress_bar(self, stats: TaskStats):
        """
        Обновление tqdm прогресс бара.

        REQ-INF-003-2: tqdm с done/total.
        """
        if self._pbar is None:
            # Создаём progress bar при первом обновлении
            self._pbar = tqdm(
                total=stats.total,
                desc=self._format_description(stats),
                unit="tasks",
                dynamic_ncols=True
            )
            self._pbar.n = stats.done
            self._pbar.refresh()
        else:
            # Обновляем существующий
            if stats.total != self._pbar.total:
                self._pbar.total = stats.total
            self._pbar.n = stats.done
            self._pbar.set_description(self._format_description(stats))
            self._pbar.refresh()

    def _format_description(self, stats: TaskStats) -> str:
        """Форматирование описания для tqdm."""
        return f"pending={stats.pending} processing={stats.processing} failed={stats.failed}"

    def log(self, message: str, source: str = "AVITO"):
        """
        Вывод лога над progress bar.

        Использует tqdm.write() чтобы логи появлялись над progress bar,
        а сам progress bar оставался закреплённым внизу терминала.
        """
        from datetime import datetime
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{timestamp}] [{source}] {message}"

        if self._pbar:
            tqdm.write(formatted)
        else:
            print(formatted)

    def log_summary(self, completed: int, failed: int, total: int, source: str = "AVITO"):
        """
        Вывод финальной статистики парсинга.
        """
        self.log(f"Parsing complete: {total} tasks", source)
        if self._pbar:
            tqdm.write(f"  Completed: {completed}")
            tqdm.write(f"  Failed: {failed}")
        else:
            print(f"  Completed: {completed}")
            print(f"  Failed: {failed}")

    async def start_monitoring(self) -> TaskStats:
        """
        Запуск мониторинга с поллингом.

        REQ-INF-003-1: Поллинг каждые 10 секунд.
        REQ-INF-003-3: Завершение при pending=0 AND processing=0.
        """
        logger.info("Starting progress monitoring", poll_interval=self.poll_interval)
        self._polling_active = True

        while self._polling_active:
            stats = await self.poll_database()

            # Проверяем условие завершения
            if stats.is_finished():
                logger.info("All tasks processed, stopping monitoring")
                self._polling_active = False
                self._print_final_report(stats)
                break

            # Ждём перед следующим поллингом
            await asyncio.sleep(self.poll_interval)

        self._close_progress_bar()
        return self._current_stats

    def stop_monitoring(self):
        """Принудительная остановка мониторинга."""
        self._polling_active = False

    def _print_final_report(self, stats: TaskStats):
        """
        Вывод финального отчёта.

        REQ-INF-003-3: Финальный отчёт.
        Использует tqdm.write() для корректного отображения над progress bar.
        """
        lines = [
            "",
            "=" * 50,
            "Scraping completed!",
            f"Total: {stats.total}, Completed: {stats.completed}, "
            f"Failed: {stats.failed}, Removed: {stats.removed}",
            "=" * 50,
        ]

        if self._pbar:
            for line in lines:
                tqdm.write(line)
        else:
            for line in lines:
                print(line)

        logger.info(
            "Scraping completed",
            total=stats.total,
            completed=stats.completed,
            failed=stats.failed,
            removed=stats.removed
        )

    def _close_progress_bar(self):
        """Закрытие progress bar."""
        if self._pbar:
            self._pbar.close()
            self._pbar = None

    async def collect_results(self) -> TaskStats:
        """
        Сбор финальных результатов.

        REQ-INF-003-4: Возврат TaskStats с финальными метриками.
        """
        if self._current_stats is None:
            await self.poll_database()
        return self._current_stats

    def display_progress(self, stats: TaskStats):
        """
        Отображение прогресса (для внешнего использования).

        REQ-INF-003-2: tqdm display.
        """
        self._current_stats = stats
        self._update_progress_bar(stats)

    def set_stats(self, stats: TaskStats):
        """Установка статистики (для тестов)."""
        self._current_stats = stats


# ============================================================================
# Utility functions
# ============================================================================

async def monitor_progress(db_pool=None, poll_interval: float = 10.0) -> TaskStats:
    """
    Запуск мониторинга прогресса.

    Convenience function для запуска мониторинга.
    """
    monitor = ProgressMonitor(db_pool=db_pool, poll_interval=poll_interval)
    return await monitor.start_monitoring()
