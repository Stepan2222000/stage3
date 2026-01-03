"""
SSH streaming логов воркеров с удалённых серверов.

Подключается к серверам через SSH и читает docker logs в реальном времени.
Фильтрует ключевые события и выводит их через callback (обычно tqdm.write).
"""
import asyncio
import json
from datetime import datetime
from typing import Callable, Optional, Set

import structlog

logger = structlog.get_logger(__name__)

# События для показа
KEY_EVENTS: Set[str] = {
    "Worker starting",
    "Worker finished",
    "Proxy blocked",
    "CRITICAL",
    "browser crashed",
}

# Игнорируемые события (слишком частые)
IGNORE_EVENTS: Set[str] = {
    "Task COMPLETED",
    "Task acquired",
    "Heartbeat updated",
    "Navigating to URL",
    "Task processing started",
    "Processing task",
}


class LogStreamer:
    """
    SSH streaming логов из Docker контейнера на удалённом сервере.

    Использует sshpass для аутентификации с паролем.
    Парсит JSON логи воркеров и фильтрует ключевые события.
    """

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        container_name: str = "avito-image-scraper",
        log_callback: Optional[Callable[[str], None]] = None,
    ):
        """
        Args:
            host: IP адрес сервера
            user: SSH пользователь
            password: SSH пароль
            container_name: Имя Docker контейнера
            log_callback: Функция для вывода логов (обычно tqdm.write или print)
        """
        self.host = host
        self.user = user
        self.password = password
        self.container_name = container_name
        self.log_callback = log_callback

        self._process: Optional[asyncio.subprocess.Process] = None
        self._running = False
        self._read_task: Optional[asyncio.Task] = None

        # Агрегация worker starting/finished
        self._workers_started = 0
        self._workers_finished = 0

    async def start(self):
        """Запуск SSH streaming."""
        self._running = True

        cmd = [
            "sshpass", "-p", self.password,
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            f"{self.user}@{self.host}",
            f"docker logs -f {self.container_name} 2>&1"
        ]

        try:
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            self._read_task = asyncio.create_task(self._read_stream())
            logger.info("log_streamer_started", host=self.host)

        except Exception as e:
            self._running = False  # Сбросить при ошибке!
            logger.error("log_streamer_start_failed", host=self.host, error=str(e))
            self._emit_log(f"SSH connection failed: {e}")

    async def _read_stream(self):
        """Чтение потока логов."""
        while self._running and self._process and self._process.stdout:
            try:
                line = await asyncio.wait_for(
                    self._process.stdout.readline(),
                    timeout=1.0
                )

                if not line:
                    # EOF — процесс завершился
                    break

                self._process_line(line.decode().strip())

            except asyncio.TimeoutError:
                # Нормально — просто нет новых логов
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("log_streamer_read_error", host=self.host, error=str(e))
                break

    def _process_line(self, line: str):
        """Парсинг и фильтрация JSON лога."""
        if not line:
            return

        try:
            data = json.loads(line)
            event = data.get("event", "")

            # Игнорируем ненужные события
            if any(ignore in event for ignore in IGNORE_EVENTS):
                return

            # Агрегация workers starting (ТОЧНОЕ совпадение)
            if event.startswith("Worker starting"):
                self._workers_started += 1
                return

            # Агрегация workers finished (ТОЧНОЕ совпадение)
            if event.startswith("Worker finished"):
                self._workers_finished += 1
                return

            # Ключевые события — выводим сразу
            if any(key.lower() in event.lower() for key in KEY_EVENTS):
                self._emit_event(event, data)

        except json.JSONDecodeError:
            # Не JSON — возможно обычный текстовый лог
            if any(key.lower() in line.lower() for key in KEY_EVENTS):
                self._emit_log(line)

    def _emit_event(self, event: str, data: dict):
        """Форматирование и вывод события."""
        worker_id = data.get("worker_id", "")
        if worker_id:
            message = f"{worker_id}: {event}"
        else:
            message = event

        self._emit_log(message)

    def _emit_log(self, message: str):
        """Вывод лога через callback с форматированием."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{timestamp}] [{self.host}] {message}"

        if self.log_callback:
            self.log_callback(formatted)
        else:
            print(formatted)  # Fallback если callback не задан

    async def stop(self):
        """Остановка streaming и вывод агрегированной статистики."""
        self._running = False

        # Вывести агрегированные события
        if self._workers_started > 0:
            self._emit_log(f"Workers started: {self._workers_started}")
        if self._workers_finished > 0:
            self._emit_log(f"Workers finished: {self._workers_finished}")

        # Отменить задачу чтения
        if self._read_task:
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass

        # Завершить SSH процесс
        if self._process:
            self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self._process.kill()

        logger.info("log_streamer_stopped", host=self.host)


class MultiServerLogStreamer:
    """
    Streaming логов с нескольких серверов одновременно.
    """

    def __init__(
        self,
        servers: list[dict],
        container_name: str = "avito-image-scraper",
        log_callback: Optional[Callable[[str], None]] = None,
    ):
        """
        Args:
            servers: Список словарей с host, user, password
            container_name: Имя Docker контейнера
            log_callback: Функция для вывода логов
        """
        self.streamers: list[LogStreamer] = []

        for server in servers:
            streamer = LogStreamer(
                host=server["host"],
                user=server["user"],
                password=server["password"],
                container_name=container_name,
                log_callback=log_callback,
            )
            self.streamers.append(streamer)

    async def start_all(self):
        """Запуск streaming со всех серверов."""
        await asyncio.gather(
            *[s.start() for s in self.streamers],
            return_exceptions=True
        )

    async def stop_all(self):
        """Остановка streaming со всех серверов."""
        await asyncio.gather(
            *[s.stop() for s in self.streamers],
            return_exceptions=True
        )
