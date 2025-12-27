"""
Heartbeat Monitor для восстановления зависших задач.

Реализует:
- Фоновый мониторинг зависших задач (heartbeat > 5 минут)
- Возврат зависших задач в очередь (status='pending')
- Периодическая проверка каждые 60 секунд

Validates: REQ-DB-004
"""

import asyncio
from typing import List, Optional

from .database import Database
from .logging_config import get_logger

logger = get_logger(__name__)


class HeartbeatMonitor:
    """
    Фоновый мониторинг и восстановление зависших задач.

    Запускается как фоновая asyncio задача и периодически проверяет
    задачи со статусом 'processing', у которых heartbeat_at старше
    заданного timeout.

    Attributes:
        timeout_minutes: Таймаут heartbeat в минутах (default: 5)
        check_interval: Интервал проверки в секундах (default: 60)
        running: Флаг работы монитора

    Validates: REQ-DB-004-1, REQ-DB-004-2, REQ-DB-004-3, REQ-DB-004-4
    """

    def __init__(
        self,
        timeout_minutes: int = 5,
        check_interval: int = 60,
    ):
        """
        Инициализация HeartbeatMonitor.

        Args:
            timeout_minutes: Таймаут heartbeat в минутах
            check_interval: Интервал проверки в секундах
        """
        self.timeout_minutes = timeout_minutes
        self.check_interval = check_interval
        self.running = False
        self._task: Optional[asyncio.Task] = None
        self._check_count = 0
        self._total_recovered = 0

    async def start(self) -> None:
        """
        Запуск мониторинга в фоновом режиме.

        Validates: REQ-DB-004-4 (проверка каждые 60 секунд)
        """
        if self.running:
            logger.warning("HeartbeatMonitor already running")
            return

        self.running = True
        self._task = asyncio.create_task(self._monitor_loop())
        logger.info(
            "HeartbeatMonitor started",
            timeout_minutes=self.timeout_minutes,
            check_interval=self.check_interval,
        )

    async def stop(self) -> None:
        """Остановка мониторинга."""
        self.running = False

        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        logger.info(
            "HeartbeatMonitor stopped",
            total_checks=self._check_count,
            total_recovered=self._total_recovered,
        )

    async def _monitor_loop(self) -> None:
        """Основной цикл мониторинга."""
        while self.running:
            try:
                # Проверка зависших задач
                stuck_task_ids = await self.check_stuck_tasks()

                if stuck_task_ids:
                    # Восстановление зависших задач
                    recovered_count = await self.reset_stuck_tasks(stuck_task_ids)
                    self._total_recovered += recovered_count

                self._check_count += 1

            except Exception as e:
                logger.error("HeartbeatMonitor error", error=str(e))

            # Ожидание до следующей проверки
            # Validates: REQ-DB-004-4
            try:
                await asyncio.sleep(self.check_interval)
            except asyncio.CancelledError:
                break

    async def check_stuck_tasks(self) -> List[int]:
        """
        Поиск зависших задач.

        Validates: REQ-DB-004-2

        Выполняет SQL запрос:
        SELECT id FROM tasks
        WHERE status='processing'
        AND heartbeat_at < NOW() - INTERVAL '5 minutes'

        Returns:
            Список ID зависших задач
        """
        try:
            stuck_task_ids = await Database.get_stuck_tasks(
                timeout_minutes=self.timeout_minutes
            )

            if stuck_task_ids:
                logger.warning(
                    "Found stuck tasks",
                    count=len(stuck_task_ids),
                    task_ids=stuck_task_ids,
                )
            else:
                logger.debug("No stuck tasks found")

            return stuck_task_ids

        except Exception as e:
            logger.error("Error checking stuck tasks", error=str(e))
            return []

    async def reset_stuck_tasks(self, task_ids: List[int]) -> int:
        """
        Возврат зависших задач в очередь.

        Validates: REQ-DB-004-3

        Передаёт timeout_minutes в Database для повторной проверки условия
        (защита от race condition).

        Args:
            task_ids: Список ID задач для сброса

        Returns:
            Количество сброшенных задач
        """
        if not task_ids:
            return 0

        try:
            # Передаём timeout_minutes для повторной проверки условия в UPDATE
            recovered_count = await Database.reset_stuck_tasks(
                task_ids, timeout_minutes=self.timeout_minutes
            )
            if recovered_count > 0:
                logger.info(
                    "Recovered stuck tasks back to pending queue",
                    recovered_count=recovered_count,
                )
            return recovered_count

        except Exception as e:
            logger.error("Error resetting stuck tasks", error=str(e))
            return 0

    def get_stats(self) -> dict:
        """
        Получение статистики работы монитора.

        Returns:
            Dict со статистикой
        """
        return {
            "running": self.running,
            "timeout_minutes": self.timeout_minutes,
            "check_interval": self.check_interval,
            "check_count": self._check_count,
            "total_recovered": self._total_recovered,
        }


class HeartbeatUpdater:
    """
    Обновление heartbeat для активной задачи.

    Запускается как фоновая asyncio задача воркером при обработке
    каждой задачи. Обновляет heartbeat_at каждые 30 секунд.

    Validates: REQ-DB-004-1
    """

    def __init__(self, task_id: int, update_interval: int = 30):
        """
        Инициализация HeartbeatUpdater.

        Args:
            task_id: ID задачи для обновления heartbeat
            update_interval: Интервал обновления в секундах (default: 30)
        """
        self.task_id = task_id
        self.update_interval = update_interval
        self.running = False
        self._task: Optional[asyncio.Task] = None
        self._update_count = 0

    async def start(self) -> None:
        """
        Запуск обновления heartbeat в фоновом режиме.

        Validates: REQ-DB-004-1
        """
        if self.running:
            return

        self.running = True
        self._task = asyncio.create_task(self._update_loop())
        logger.debug("HeartbeatUpdater started", task_id=self.task_id)

    async def stop(self) -> None:
        """Остановка обновления heartbeat."""
        self.running = False

        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        logger.debug(
            "HeartbeatUpdater stopped",
            task_id=self.task_id,
            updates_sent=self._update_count,
        )

    async def _update_loop(self) -> None:
        """Цикл обновления heartbeat."""
        while self.running:
            try:
                await asyncio.sleep(self.update_interval)

                if not self.running:
                    break

                await Database.update_heartbeat(self.task_id)
                self._update_count += 1

                logger.debug(
                    "Heartbeat updated",
                    task_id=self.task_id,
                    update_count=self._update_count,
                )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error updating heartbeat", task_id=self.task_id, error=str(e))

    async def __aenter__(self):
        """Async context manager entry."""
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        await self.stop()
