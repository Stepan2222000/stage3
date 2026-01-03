"""
Worker Pool - управление N воркерами как asyncio subprocesses.

Реализует:
- Запуск N воркеров в отдельных процессах
- Изоляция с Xvfb (уникальный display для каждого воркера)
- Мониторинг падений и автоматический перезапуск
- Graceful shutdown с timeout 30 сек
- HeartbeatMonitor для восстановления зависших задач

Validates: REQ-INF-002, REQ-DB-004
"""

import asyncio
import os
import signal
import sys
from typing import List, Optional, Dict

import logging

from .heartbeat_monitor import HeartbeatMonitor

logger = logging.getLogger(__name__)

# Конфигурация из переменных окружения
WORKERS_COUNT = int(os.getenv("WORKERS_COUNT", "3"))
GRACEFUL_SHUTDOWN_TIMEOUT = int(os.getenv("GRACEFUL_SHUTDOWN_TIMEOUT", "30"))
WORKER_MONITOR_INTERVAL = int(os.getenv("WORKER_MONITOR_INTERVAL", "5"))
HEARTBEAT_TIMEOUT_MINUTES = int(os.getenv("HEARTBEAT_TIMEOUT_MINUTES", "5"))
HEARTBEAT_CHECK_INTERVAL = int(os.getenv("HEARTBEAT_CHECK_INTERVAL", "60"))

# Xvfb конфигурация
XVFB_SCREEN = "1920x1080x24"
XVFB_DISPLAY_START = 1  # Начинаем с :1


class WorkerPool:
    """
    Управление N воркерами как asyncio subprocesses с Xvfb изоляцией.

    Каждый воркер:
    - Запускается в отдельном subprocess
    - Имеет уникальный Xvfb display (:1, :2, ..., :N)
    - Автоматически перезапускается при падении
    - Получает graceful shutdown при SIGTERM

    Attributes:
        workers_count: Количество воркеров
        worker_processes: Список worker subprocess'ов
        xvfb_processes: Список Xvfb subprocess'ов
        running: Флаг работы пула

    Validates: REQ-INF-002-1, REQ-INF-002-2, REQ-INF-002-3, REQ-INF-002-4
    """

    def __init__(self, workers_count: int = WORKERS_COUNT):
        """
        Инициализация WorkerPool.

        Args:
            workers_count: Количество воркеров для запуска
        """
        self.workers_count = workers_count
        self.worker_processes: Dict[int, asyncio.subprocess.Process] = {}
        self.xvfb_processes: Dict[int, asyncio.subprocess.Process] = {}
        self.running = False
        self._heartbeat_monitor: Optional[HeartbeatMonitor] = None
        self._monitor_task: Optional[asyncio.Task] = None
        # Защита от повторных вызовов graceful_shutdown при множественных SIGTERM
        self._shutdown_in_progress = False

    async def start(self) -> None:
        """
        Запуск Worker Pool.

        Validates: REQ-INF-002-1, REQ-INF-002-2
        """
        logger.info(f"Starting Worker Pool workers_count={self.workers_count}")

        self.running = True

        # Установка обработчиков сигналов
        self._setup_signal_handlers()

        # Запуск HeartbeatMonitor
        await self._start_heartbeat_monitor()

        # Запуск воркеров
        await self.start_workers()

        # Запуск мониторинга воркеров
        self._monitor_task = asyncio.create_task(self._monitor_workers())

        logger.info(f"Worker Pool started active_workers={len(self.worker_processes)}")

        # Ожидание завершения
        await self._wait_for_shutdown()

    async def start_workers(self) -> None:
        """
        Запуск всех воркеров.

        Validates: REQ-INF-002-1, REQ-INF-002-2
        """
        for worker_id in range(1, self.workers_count + 1):
            await self._create_worker(worker_id)

    async def _create_worker(self, worker_id: int) -> None:
        """
        Создание одного воркера с уникальным Xvfb дисплеем.

        Validates: REQ-INF-002-2

        Args:
            worker_id: ID воркера (1, 2, ..., N)
        """
        display_num = XVFB_DISPLAY_START + worker_id - 1
        display = f":{display_num}"

        logger.info(f"Creating worker worker_id={worker_id} display={display}")

        try:
            # Шаг 1: Запуск Xvfb для этого воркера
            xvfb_proc = await self._start_xvfb(worker_id, display_num)
            self.xvfb_processes[worker_id] = xvfb_proc

            # Пауза для инициализации Xvfb
            await asyncio.sleep(0.5)

            # Проверка что Xvfb успешно запустился
            if xvfb_proc.returncode is not None:
                raise RuntimeError(
                    f"Xvfb for worker-{worker_id} failed to start "
                    f"(exit code {xvfb_proc.returncode})"
                )

            # Шаг 2: Запуск воркера с DISPLAY переменной окружения
            worker_proc = await self._start_worker_process(worker_id, display)
            self.worker_processes[worker_id] = worker_proc

            logger.info(f"Worker started worker_id={worker_id} pid={worker_proc.pid} display={display}")

        except Exception as e:
            logger.error(f"Failed to create worker worker_id={worker_id} error={e}")
            # Очистка при ошибке
            await self._cleanup_worker(worker_id)
            raise

    async def _start_xvfb(self, worker_id: int, display_num: int) -> asyncio.subprocess.Process:
        """
        Запуск Xvfb процесса.

        Args:
            worker_id: ID воркера
            display_num: Номер дисплея

        Returns:
            Xvfb subprocess
        """
        # BUG-013 FIX: Очистка stale lock-файлов перед запуском
        await self._cleanup_stale_xvfb_locks(display_num)

        cmd = [
            "Xvfb",
            f":{display_num}",
            "-screen", "0", XVFB_SCREEN,
            "-nolisten", "tcp",
        ]

        logger.debug(f"Starting Xvfb cmd={' '.join(cmd)}")

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        return proc

    async def _cleanup_stale_xvfb_locks(self, display_num: int) -> None:
        """
        Очистка stale lock-файлов Xvfb перед запуском.

        Lock-файлы остаются если контейнер крашнулся или Xvfb был убит SIGKILL.
        Без очистки новый Xvfb не сможет занять display.
        """
        lock_file = f"/tmp/.X{display_num}-lock"
        socket_file = f"/tmp/.X11-unix/X{display_num}"

        if not os.path.exists(lock_file):
            return

        # Читаем PID из lock-файла
        try:
            with open(lock_file, 'r') as f:
                pid_str = f.read().strip()
                if pid_str:
                    pid = int(pid_str)

                    # Проверяем жив ли процесс
                    try:
                        os.kill(pid, 0)  # Проверка без убийства
                        # Процесс жив — убиваем его
                        logger.warning(f"Killing stale Xvfb display_num={display_num} pid={pid}")
                        os.kill(pid, signal.SIGKILL)
                        await asyncio.sleep(0.5)
                    except ProcessLookupError:
                        # Процесс мёртв — просто stale lock
                        logger.info(f"Removing stale Xvfb lock display_num={display_num}")

        except (ValueError, IOError) as e:
            logger.warning(f"Error reading lock file display_num={display_num} error={e}")

        # Удаляем lock и socket
        for path in [lock_file, socket_file]:
            try:
                if os.path.exists(path):
                    os.unlink(path)
            except OSError:
                pass

    async def _start_worker_process(
        self, worker_id: int, display: str
    ) -> asyncio.subprocess.Process:
        """
        Запуск worker subprocess.

        Args:
            worker_id: ID воркера
            display: Значение DISPLAY переменной

        Returns:
            Worker subprocess
        """
        # Формирование переменных окружения
        env = os.environ.copy()
        env["DISPLAY"] = display
        env["WORKER_ID"] = f"worker-{worker_id}"

        # Команда запуска воркера
        cmd = [sys.executable, "-m", "app.worker"]

        logger.debug(f"Starting worker subprocess cmd={' '.join(cmd)} display={display}")

        # ВАЖНО: Используем DEVNULL вместо PIPE чтобы избежать блокировки
        # subprocess при переполнении буфера (64KB).
        # Worker использует свой logging, который можно настроить отдельно.
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        return proc

    async def _monitor_workers(self) -> None:
        """
        Мониторинг воркеров и автоматический перезапуск при падении.

        Validates: REQ-INF-002-3
        """
        logger.info("Starting worker monitor...")

        while self.running:
            try:
                for worker_id in list(self.worker_processes.keys()):
                    proc = self.worker_processes.get(worker_id)

                    if proc is None:
                        continue

                    # Проверка, завершился ли процесс
                    if proc.returncode is not None:
                        logger.warning(f"Worker crashed, restarting worker_id={worker_id} returncode={proc.returncode}")

                        # Перезапуск воркера
                        await self._cleanup_worker(worker_id)
                        await self._create_worker(worker_id)

                # Пауза между проверками
                await asyncio.sleep(WORKER_MONITOR_INTERVAL)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in worker monitor error={e}")
                await asyncio.sleep(1)

    async def graceful_shutdown(self) -> None:
        """
        Graceful shutdown всех воркеров.

        Validates: REQ-INF-002-4, REQ-INF-001-6

        Последовательность:
        1. SIGTERM всем воркерам
        2. Ожидание завершения (макс GRACEFUL_SHUTDOWN_TIMEOUT секунд)
        3. SIGKILL для незавершившихся
        4. Cleanup Xvfb
        """
        # Атомарная проверка и установка флага для защиты от race condition
        if self._shutdown_in_progress:
            logger.debug("Graceful shutdown already in progress, skipping")
            return
        self._shutdown_in_progress = True

        logger.info("Starting graceful shutdown...")

        self.running = False

        # Остановка монитора воркеров
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

        # Остановка HeartbeatMonitor
        if self._heartbeat_monitor is not None:
            await self._heartbeat_monitor.stop()

        # Шаг 1: SIGTERM всем воркерам
        for worker_id, proc in self.worker_processes.items():
            if proc.returncode is None:
                logger.info(f"Sending SIGTERM to worker worker_id={worker_id}")
                try:
                    proc.send_signal(signal.SIGTERM)
                except ProcessLookupError:
                    pass  # Процесс уже завершился

        # Шаг 2: Ожидание завершения
        logger.info(f"Waiting for workers to finish timeout={GRACEFUL_SHUTDOWN_TIMEOUT}")

        try:
            await asyncio.wait_for(
                self._wait_for_all_workers(),
                timeout=GRACEFUL_SHUTDOWN_TIMEOUT,
            )
            logger.info("All workers finished gracefully")

        except asyncio.TimeoutError:
            # Шаг 3: SIGKILL для незавершившихся
            logger.warning("Timeout waiting for workers, sending SIGKILL...")
            await self._kill_all_workers()

        # Шаг 4: Cleanup Xvfb
        await self._cleanup_all_xvfb()

        logger.info("Graceful shutdown complete")

    async def _wait_for_all_workers(self) -> None:
        """Ожидание завершения всех воркеров."""
        tasks = []
        for worker_id, proc in self.worker_processes.items():
            if proc.returncode is None:
                tasks.append(proc.wait())

        if tasks:
            await asyncio.gather(*tasks)

    async def _kill_all_workers(self) -> None:
        """SIGKILL для всех незавершившихся воркеров."""
        killed_procs = []

        for worker_id, proc in self.worker_processes.items():
            if proc.returncode is None:
                logger.warning(f"Sending SIGKILL to worker worker_id={worker_id}")
                try:
                    proc.kill()
                    killed_procs.append(proc)
                except ProcessLookupError:
                    pass  # Процесс уже завершился

        # ВАЖНО: Явно ждём завершения убитых процессов чтобы избежать zombie
        # wait() собирает exit status и позволяет ОС освободить ресурсы процесса
        if killed_procs:
            await asyncio.gather(*[proc.wait() for proc in killed_procs])

    async def _cleanup_all_xvfb(self) -> None:
        """Cleanup всех Xvfb процессов."""
        for worker_id, proc in self.xvfb_processes.items():
            if proc.returncode is None:
                logger.debug(f"Terminating Xvfb for worker worker_id={worker_id}")
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass

        # Ожидание завершения
        await asyncio.sleep(0.5)

        # SIGKILL если не завершились
        for worker_id, proc in self.xvfb_processes.items():
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass

        self.xvfb_processes.clear()
        logger.info("All Xvfb processes cleaned up")

    async def _cleanup_worker(self, worker_id: int) -> None:
        """
        Cleanup ресурсов одного воркера.

        Args:
            worker_id: ID воркера
        """
        # Cleanup worker process
        proc = self.worker_processes.pop(worker_id, None)
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
                # Ждём завершения worker process
                await proc.wait()
            except ProcessLookupError:
                pass

        # Cleanup Xvfb
        xvfb = self.xvfb_processes.pop(worker_id, None)
        if xvfb is not None and xvfb.returncode is None:
            try:
                xvfb.terminate()
                # Ждём завершения Xvfb с таймаутом (защита от race condition)
                try:
                    await asyncio.wait_for(xvfb.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    # Если не завершился за 2 сек — принудительно убиваем
                    logger.warning(f"Xvfb did not terminate, killing worker_id={worker_id}")
                    xvfb.kill()
                    await xvfb.wait()
            except ProcessLookupError:
                pass

    async def _start_heartbeat_monitor(self) -> None:
        """Запуск HeartbeatMonitor."""
        self._heartbeat_monitor = HeartbeatMonitor(
            timeout_minutes=HEARTBEAT_TIMEOUT_MINUTES,
            check_interval=HEARTBEAT_CHECK_INTERVAL,
        )
        await self._heartbeat_monitor.start()
        logger.info("HeartbeatMonitor started")

    async def _wait_for_shutdown(self) -> None:
        """Ожидание сигнала завершения."""
        while self.running:
            await asyncio.sleep(1)

    def _setup_signal_handlers(self) -> None:
        """Установка обработчиков сигналов."""
        loop = asyncio.get_event_loop()

        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(
                sig,
                lambda s=sig: asyncio.create_task(self._handle_signal(s))
            )

    async def _handle_signal(self, sig: signal.Signals) -> None:
        """Обработчик сигналов."""
        # Защита от race condition: если shutdown уже запущен, игнорируем повторные сигналы
        if self._shutdown_in_progress:
            logger.debug(f"Shutdown already in progress, ignoring signal={sig.name}")
            return

        logger.info(f"Received signal, initiating graceful shutdown signal={sig.name}")
        await self.graceful_shutdown()

    def get_stats(self) -> dict:
        """Получение статистики Worker Pool."""
        worker_stats = {}
        for worker_id, proc in self.worker_processes.items():
            worker_stats[f"worker-{worker_id}"] = {
                "pid": proc.pid,
                "running": proc.returncode is None,
                "returncode": proc.returncode,
            }

        return {
            "running": self.running,
            "workers_count": self.workers_count,
            "active_workers": sum(1 for p in self.worker_processes.values() if p.returncode is None),
            "workers": worker_stats,
            "heartbeat_monitor": (
                self._heartbeat_monitor.get_stats()
                if self._heartbeat_monitor else None
            ),
        }


async def main():
    """Entry point для запуска Worker Pool."""
    # Настройка стандартного логирования
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    # Уменьшаем шум от asyncio и playwright
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    logging.getLogger("playwright").setLevel(logging.WARNING)

    logger.info(
        f"Avito Image Scraper - Worker Pool starting "
        f"workers_count={WORKERS_COUNT} "
        f"graceful_shutdown_timeout={GRACEFUL_SHUTDOWN_TIMEOUT} "
        f"heartbeat_timeout_minutes={HEARTBEAT_TIMEOUT_MINUTES}"
    )

    pool = WorkerPool(workers_count=WORKERS_COUNT)
    await pool.start()


if __name__ == "__main__":
    asyncio.run(main())
