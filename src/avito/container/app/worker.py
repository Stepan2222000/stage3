"""
Worker - основной цикл обработки задач.

Реализует:
- Захват прокси при старте
- Создание браузера
- Цикл: захват задачи → обработка через parse_card → heartbeat
- Graceful shutdown

Iteration 4: Миграция на новый API avito-library.
- Вся логика детекции, капчи и парсинга теперь внутри parse_card()
- DetectorHandler удалён

Validates: REQ-DB-002, REQ-PAR-001, REQ-PAR-002, REQ-PAR-003, REQ-PAR-004
"""

import asyncio
import signal
import os
from typing import Optional, Any
from dataclasses import dataclass
from enum import Enum

from .database import Database
from .models import Task, TaskStatus, Proxy
from .browser_manager import BrowserManager
from .heartbeat_monitor import HeartbeatUpdater
from .parser import Parser
from .logging_config import get_logger

# =============================================================================
# ИМПОРТ avito-library ИЛИ ЗАГЛУШКИ ДЛЯ ТЕСТОВ
# =============================================================================

try:
    from avito_library import parse_card, CardParseStatus
    AVITO_LIBRARY_AVAILABLE = True
except ImportError:
    AVITO_LIBRARY_AVAILABLE = False

    # Заглушки для тестов когда библиотека не установлена
    class CardParseStatus(Enum):
        """Статусы парсинга карточки (заглушка)."""
        SUCCESS = "success"
        CAPTCHA_FAILED = "captcha_failed"
        PROXY_BLOCKED = "proxy_blocked"
        NOT_FOUND = "not_found"
        PAGE_NOT_DETECTED = "page_not_detected"

    @dataclass
    class CardData:
        """Данные карточки (заглушка)."""
        title: Optional[str] = None
        price: Optional[int] = None
        seller: Optional[dict] = None
        description: Optional[str] = None
        characteristics: Optional[dict] = None
        images: Optional[list] = None
        images_errors: Optional[list] = None

    @dataclass
    class CardParseResult:
        """Результат парсинга (заглушка)."""
        status: CardParseStatus
        data: Optional[CardData] = None

    async def parse_card(page: Any, *, last_response: Any, fields, max_captcha_attempts: int = 30, include_html: bool = False):
        """Заглушка для parse_card."""
        return CardParseResult(
            status=CardParseStatus.SUCCESS,
            data=CardData(
                title="Stub Title",
                price=0,
                seller={"name": "Stub Seller", "profile_url": None},
                description="Stub Description",
                characteristics={},
                images=[],
                images_errors=[],
            )
        )

logger = get_logger(__name__)

# Константы
AVITO_CARD_URL_TEMPLATE = "https://www.avito.ru/items/{avito_item_id}"
PAGE_TIMEOUT = 60000  # 60 секунд
MAX_TASK_ATTEMPTS = 5
PROXY_WAIT_INTERVAL = 10  # секунд между попытками захвата прокси


class Worker:
    """
    Основной воркер для обработки задач скрапинга.

    Жизненный цикл:
    1. Инициализация (захват прокси, создание браузера)
    2. Основной цикл (захват задач, обработка через parse_card)
    3. Завершение (освобождение ресурсов)

    Iteration 4: Вся логика детекции, капчи и парсинга теперь в avito_library.parse_card().

    Attributes:
        worker_id: Уникальный идентификатор воркера
        browser_manager: Менеджер браузера
        proxy: Текущий прокси
        running: Флаг работы воркера
        parser: Сохранение данных в БД

    Validates: REQ-DB-002, REQ-PAR-001, REQ-PAR-002, REQ-PAR-003
    """

    def __init__(self, worker_id: str):
        """
        Инициализация Worker.

        Args:
            worker_id: Уникальный идентификатор воркера
        """
        self.worker_id = worker_id
        self.browser_manager: Optional[BrowserManager] = None
        self.proxy: Optional[Proxy] = None
        self.running = True
        self._tasks_processed = 0
        self._tasks_failed = 0
        # Event для немедленного пробуждения при shutdown (вместо долгого sleep)
        self._shutdown_event = asyncio.Event()

        # Parser для сохранения данных в БД
        self.parser = Parser(worker_id)

    async def run(self) -> None:
        """
        Основной метод запуска воркера.

        Validates: REQ-DB-002, REQ-PAR-003
        """
        logger.info("Worker starting", worker_id=self.worker_id)

        # Установка обработчиков сигналов
        self._setup_signal_handlers()

        try:
            # Шаг 1: Инициализация
            await self._initialize()

            # Шаг 2: Основной цикл обработки
            await self._main_loop()

        except Exception as e:
            logger.error("Worker error", worker_id=self.worker_id, error=str(e))
            raise

        finally:
            # Шаг 3: Очистка ресурсов
            await self._cleanup()

        logger.info(
            "Worker finished",
            worker_id=self.worker_id,
            tasks_processed=self._tasks_processed,
            tasks_failed=self._tasks_failed,
        )

    async def _initialize(self) -> None:
        """
        Инициализация воркера: захват прокси и создание браузера.

        Validates: REQ-DB-003, REQ-PAR-003-1
        """
        logger.info("Worker initializing", worker_id=self.worker_id)

        # Захват прокси (с ожиданием если нет свободных)
        self.proxy = await self._acquire_proxy_with_wait()

        # Создание браузера с прокси
        self.browser_manager = BrowserManager(self.worker_id)
        await self.browser_manager.create_browser(self.proxy)

        logger.info("Worker initialization complete", worker_id=self.worker_id)

    async def _acquire_proxy_with_wait(self) -> Proxy:
        """
        Захват прокси с ожиданием если нет свободных.

        Returns:
            Proxy instance

        Raises:
            RuntimeError: Если воркер остановлен во время ожидания
        """
        while self.running:
            proxy = await Database.acquire_proxy(self.worker_id)

            if proxy is not None:
                logger.info("Acquired proxy", worker_id=self.worker_id, proxy_id=proxy.id)
                return proxy

            logger.debug(
                "No free proxy available, waiting",
                worker_id=self.worker_id,
                wait_interval=PROXY_WAIT_INTERVAL,
            )

            # Ждём либо timeout (для повторной попытки), либо shutdown event
            # Это позволяет немедленно выйти при получении SIGTERM вместо ожидания 10 сек
            try:
                await asyncio.wait_for(
                    self._shutdown_event.wait(),
                    timeout=PROXY_WAIT_INTERVAL
                )
                # Если wait_for завершился без timeout - значит получен shutdown
                break
            except asyncio.TimeoutError:
                # Таймаут - повторяем попытку захвата прокси
                continue

        raise RuntimeError(f"[{self.worker_id}] Worker stopped while waiting for proxy")

    async def _main_loop(self) -> None:
        """
        Основной цикл обработки задач.

        Завершается когда:
        - Нет доступных задач (task IS NULL)
        - Получен сигнал остановки (self.running = False)
        - Возникла критическая ошибка

        Validates: REQ-DB-002, Algorithm 1 step 2.2
        """
        logger.info("Starting main loop", worker_id=self.worker_id)

        while self.running:
            try:
                # Захват задачи
                task = await self._acquire_task()

                if task is None:
                    # Algorithm 1, step 2.2: IF task IS NULL: BREAK
                    # Нет задач — завершаем воркер, освобождаем ресурсы
                    logger.info("No tasks available, exiting main loop", worker_id=self.worker_id)
                    break

                # Обработка задачи
                await self._process_task(task)

            except asyncio.CancelledError:
                logger.info("Main loop cancelled", worker_id=self.worker_id)
                break

            except Exception as e:
                logger.error("Error in main loop", worker_id=self.worker_id, error=str(e))
                await asyncio.sleep(1)  # Пауза перед повторной попыткой

    async def _acquire_task(self) -> Optional[Task]:
        """
        Захват задачи из очереди.

        Validates: REQ-DB-002-1, REQ-DB-002-2, REQ-DB-002-3

        Returns:
            Task или None если нет доступных задач
        """
        try:
            task = await Database.acquire_task(self.worker_id)

            if task:
                logger.info(
                    "Acquired task",
                    worker_id=self.worker_id,
                    task_id=task.id,
                    avito_item_id=task.avito_item_id,
                )

            return task

        except Exception as e:
            logger.error("Error acquiring task", worker_id=self.worker_id, error=str(e))
            return None

    async def _process_task(self, task: Task) -> None:
        """
        Обработка одной задачи.

        Validates: REQ-PAR-001, REQ-PAR-002, REQ-DB-004-1

        Args:
            task: Задача для обработки
        """
        logger.info("Processing task", worker_id=self.worker_id, task_id=task.id)

        # Запуск heartbeat updater
        async with HeartbeatUpdater(task.id) as heartbeat:
            try:
                # Создание страницы
                page = await self.browser_manager.new_page()

                try:
                    # Переход на страницу объявления
                    url = AVITO_CARD_URL_TEMPLATE.format(avito_item_id=task.avito_item_id)
                    logger.debug("Navigating to URL", worker_id=self.worker_id, url=url)

                    response = await page.goto(url, timeout=PAGE_TIMEOUT)

                    # ============================================================
                    # ИТЕРАЦИЯ 4: ПРЯМОЙ ВЫЗОВ parse_card ИЗ avito-library
                    # Вся логика детекции, капчи и парсинга внутри библиотеки
                    # ============================================================
                    await self._process_page(task, page, response)

                finally:
                    # BUG-011 FIX: page.close() с таймаутом
                    # page.close() может зависнуть если:
                    # 1. SIGTERM пришёл во время playwright операции
                    # 2. На странице есть beforeunload dialog
                    # 3. Браузер в non-headless режиме (наш случай с Xvfb)
                    try:
                        await asyncio.wait_for(page.close(), timeout=10.0)
                    except asyncio.TimeoutError:
                        logger.warning(
                            "page.close() timed out, forcing browser recreate",
                            worker_id=self.worker_id,
                        )
                        # При таймауте page.close() безопаснее пересоздать браузер
                        await self.browser_manager.recreate_browser(
                            self.proxy, "page.close() timeout"
                        )
                    except Exception as e:
                        logger.warning(
                            "page.close() failed",
                            worker_id=self.worker_id,
                            error=str(e),
                        )

                self._tasks_processed += 1

            except Exception as e:
                logger.error("Error processing task", worker_id=self.worker_id, task_id=task.id, error=str(e))
                await self._handle_task_error(task, str(e))
                self._tasks_failed += 1

    async def _process_page(self, task: Task, page, response) -> None:
        """
        Обработка страницы через parse_card из avito-library.

        Iteration 4: Единый вызов parse_card для детекции, капчи и парсинга.

        Validates: REQ-PAR-001, REQ-PAR-002, REQ-PAR-004

        Args:
            task: Текущая задача
            page: Playwright Page
            response: Response от page.goto()
        """
        if response is None:
            logger.warning("No response for task", worker_id=self.worker_id, task_id=task.id)
            await self._handle_task_error(task, "No response from page.goto()")
            return

        # Вызов parse_card из avito-library
        # Функция автоматически: определяет состояние, решает капчу, парсит данные
        result = await parse_card(
            page,
            last_response=response,
            fields=['title', 'price', 'description', 'seller', 'characteristics', 'images'],
            max_captcha_attempts=30,
        )

        logger.info(
            "parse_card result",
            worker_id=self.worker_id,
            task_id=task.id,
            status=result.status.value,
        )

        # Обработка результата по статусу
        if result.status == CardParseStatus.SUCCESS:
            # Карточка успешно спарсена — сохраняем данные
            await self._save_card_data(task, result.data)

        elif result.status == CardParseStatus.PROXY_BLOCKED:
            # Прокси заблокирован (403/407)
            await self._handle_proxy_block(task, "Proxy blocked (parse_card)")

        elif result.status == CardParseStatus.NOT_FOUND:
            # Объявление удалено или не найдено (404/410)
            await Database.update_task_status(task.id, TaskStatus.REMOVED)
            logger.info("Task marked as REMOVED", worker_id=self.worker_id, task_id=task.id)

        elif result.status == CardParseStatus.CAPTCHA_FAILED:
            # Капча не решена — повторить БЕЗ увеличения attempts
            await self._handle_captcha_failed(task)

        elif result.status == CardParseStatus.PAGE_NOT_DETECTED:
            # Неизвестное состояние страницы — повторить С увеличением attempts
            await self._handle_task_retry(task, "Page state not detected")

    async def _save_card_data(self, task: Task, card_data) -> None:
        """
        Сохранение данных карточки в БД.

        Args:
            task: Задача
            card_data: CardData от parse_card

        Validates: REQ-PAR-002
        """
        try:
            listing_id, errors = await self.parser.save_card_data(task, card_data)

            if listing_id is not None:
                # Успешно сохранено
                last_error = None
                if errors:
                    # Частичный парсинг — были ошибки с изображениями
                    last_error = f"Images failed: {'; '.join(errors)}"
                    logger.warning(
                        "Task completed with warnings",
                        worker_id=self.worker_id,
                        task_id=task.id,
                        warnings=last_error,
                    )

                await Database.update_task_status(
                    task.id,
                    TaskStatus.COMPLETED,
                    last_error=last_error,
                )
                logger.info(
                    "Task COMPLETED",
                    worker_id=self.worker_id,
                    task_id=task.id,
                    listing_id=listing_id,
                )
            else:
                # Сохранение полностью провалилось
                error_msg = errors[0] if errors else "Unknown save error"
                await self._handle_task_error(task, f"Save failed: {error_msg}")

        except Exception as e:
            logger.error("Task save_card_data error", worker_id=self.worker_id, task_id=task.id, error=str(e))
            await self._handle_task_error(task, str(e))

    async def _handle_captcha_failed(self, task: Task) -> None:
        """
        Обработка неудачного решения капчи.

        Капча не решена — возвращаем задачу в очередь БЕЗ увеличения attempts.
        Прокси НЕ блокируем (капча могла не решиться по разным причинам).

        Args:
            task: Задача

        Validates: REQ-PAR-004
        """
        await Database.update_task_status(
            task.id,
            TaskStatus.PENDING,
            last_error="Captcha not solved after 30 attempts",
        )
        logger.warning(
            "Task returned to queue (captcha failed)",
            worker_id=self.worker_id,
            task_id=task.id,
        )

    async def _handle_proxy_block(self, task: Task, reason: str) -> None:
        """
        Обработка блокировки прокси.

        Validates: REQ-PAR-003-3, REQ-PAR-004-1

        Args:
            task: Текущая задача
            reason: Причина блокировки
        """
        logger.warning(
            "Proxy blocked",
            worker_id=self.worker_id,
            proxy_id=self.proxy.id,
            reason=reason,
        )

        # Блокируем прокси в БД
        await Database.block_proxy(self.proxy.id)

        # Задача возвращается в очередь БЕЗ увеличения attempts
        await Database.update_task_status(task.id, TaskStatus.PENDING)

        # Захват нового прокси
        self.proxy = await self._acquire_proxy_with_wait()

        # Пересоздание браузера с новым прокси
        await self.browser_manager.recreate_browser(self.proxy, reason)

    async def _handle_task_retry(self, task: Task, error: str) -> None:
        """
        Возврат задачи в очередь с увеличением attempts.

        Args:
            task: Задача
            error: Текст ошибки

        Validates: REQ-PAR-004-2
        """
        new_attempts = task.attempts + 1

        if new_attempts >= MAX_TASK_ATTEMPTS:
            # Превышено максимальное количество попыток
            await Database.update_task_status(
                task.id,
                TaskStatus.FAILED,
                last_error=error,
                increment_attempts=True,
            )
            logger.warning(
                "Task FAILED after max attempts",
                worker_id=self.worker_id,
                task_id=task.id,
                attempts=new_attempts,
                error=error,
            )
        else:
            # Возврат в очередь для повторной попытки
            await Database.update_task_status(
                task.id,
                TaskStatus.PENDING,
                last_error=error,
                increment_attempts=True,
            )
            logger.info(
                "Task returned to queue",
                worker_id=self.worker_id,
                task_id=task.id,
                attempt=new_attempts,
                max_attempts=MAX_TASK_ATTEMPTS,
                error=error,
            )

    async def _handle_task_error(self, task: Task, error: str) -> None:
        """
        Обработка ошибки при выполнении задачи.

        Args:
            task: Задача с ошибкой
            error: Текст ошибки
        """
        await self._handle_task_retry(task, error)

    async def _cleanup(self) -> None:
        """Очистка ресурсов при завершении."""
        logger.info("Worker cleaning up", worker_id=self.worker_id)

        # Закрытие браузера
        if self.browser_manager is not None:
            await self.browser_manager.close_browser()

        # Освобождение прокси (без блокировки - прокси можно использовать снова)
        if self.proxy is not None:
            await Database.release_proxy(self.proxy.id)
            logger.info("Released proxy", worker_id=self.worker_id, proxy_id=self.proxy.id)

        logger.info("Worker cleanup complete", worker_id=self.worker_id)

    def _setup_signal_handlers(self) -> None:
        """Установка обработчиков сигналов для graceful shutdown."""
        loop = asyncio.get_event_loop()

        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self._handle_shutdown_signal)

    def _handle_shutdown_signal(self) -> None:
        """Обработчик сигналов завершения."""
        logger.info("Shutdown signal received", worker_id=self.worker_id)
        self.running = False
        # Немедленно пробуждаем все ожидающие sleep через Event
        self._shutdown_event.set()

    def stop(self) -> None:
        """Остановка воркера."""
        logger.info("Stop requested", worker_id=self.worker_id)
        self.running = False

    def get_stats(self) -> dict:
        """Получение статистики воркера."""
        return {
            "worker_id": self.worker_id,
            "running": self.running,
            "proxy_id": self.proxy.id if self.proxy else None,
            "tasks_processed": self._tasks_processed,
            "tasks_failed": self._tasks_failed,
            "browser_active": (
                self.browser_manager.is_active if self.browser_manager else False
            ),
        }


async def main():
    """Entry point для запуска воркера как subprocess."""
    from .logging_config import configure_logging

    # Получение worker_id из переменной окружения
    worker_id = os.getenv("WORKER_ID", "worker-1")

    # Настройка структурированного логирования
    configure_logging()

    # Запуск воркера
    worker = Worker(worker_id)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
