"""
Detector Handler - обработка 9 детекторов из avito-library.

Реализует Algorithm 2 из design.md:
- Приоритетная обработка детекторов через Strategy Pattern
- Решение капчи через resolve_captcha_flow
- Возврат Action объекта для Worker

Validates: REQ-PAR-001

Refactored with Strategy Pattern (Task 3.8)
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional, TYPE_CHECKING, Dict, Type

# Условный импорт для type hints
if TYPE_CHECKING:
    from playwright.async_api import Page, Response

from .models import Task, Proxy
from .database import Database
from .logging_config import get_logger

logger = get_logger(__name__)

# Константы детекторов (из avito-library)
PROXY_BLOCK_403_DETECTOR = "proxy_block_403_detector"
PROXY_AUTH_407_DETECTOR = "proxy_auth_407_detector"
PROXY_BLOCK_429_DETECTOR = "proxy_block_429_detector"
CAPTCHA_GEETEST_DETECTOR = "captcha_geetest_detector"
CONTINUE_BUTTON_DETECTOR = "continue_button_detector"
REMOVED_OR_NOT_FOUND_DETECTOR = "removed_or_not_found_detector"
CARD_FOUND_DETECTOR = "card_found_detector"
NOT_DETECTED = "not_detected"

# Максимальное количество попыток задачи
MAX_TASK_ATTEMPTS = 5
# Максимальное количество попыток решения капчи
MAX_CAPTCHA_ATTEMPTS = 10


class ActionType(str, Enum):
    """Типы действий для воркера после обработки детектора."""
    RETRY_WITH_NEW_PROXY = "RETRY_WITH_NEW_PROXY"  # Блокировка прокси, новый retry
    RETRY_TASK = "RETRY_TASK"  # Освобождение прокси, возврат задачи в очередь
    MARK_REMOVED = "MARK_REMOVED"  # Объявление удалено
    SAVE_DATA = "SAVE_DATA"  # Карточка найдена, парсинг
    MARK_FAILED = "MARK_FAILED"  # Задача провалена


@dataclass
class Action:
    """
    Результат обработки детектора.

    Attributes:
        type: Тип действия (ActionType)
        reason: Причина действия (для логирования)
        error: Текст ошибки (для last_error в БД)
        html: HTML страницы (для парсинга при SAVE_DATA)
    """
    type: ActionType
    reason: str
    error: Optional[str] = None
    html: Optional[str] = None


# Импорт avito-library функций
# При отсутствии библиотеки используем заглушки для тестов
try:
    from avito_library import detect_page_state, resolve_captcha_flow
except ImportError:
    logger.warning("avito-library not installed, using stubs for testing")

    async def detect_page_state(page, last_response=None) -> str:
        """Заглушка для detect_page_state."""
        return NOT_DETECTED

    async def resolve_captcha_flow(page, max_attempts: int = 3) -> tuple:
        """Заглушка для resolve_captcha_flow."""
        return ("<html>stub</html>", False)


# ==============================================================================
# STRATEGY PATTERN: Базовый класс и стратегии
# ==============================================================================

class DetectorStrategy(ABC):
    """
    Абстрактная стратегия для обработки детектора.

    Каждый детектор имеет свою стратегию обработки.
    """

    def __init__(self, worker_id: str):
        self.worker_id = worker_id

    @abstractmethod
    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        """
        Обработка состояния детектора.

        Args:
            page: Playwright Page
            task: Задача
            proxy: Прокси
            state: Состояние детектора
            handler: Родительский DetectorHandler для рекурсивных вызовов

        Returns:
            Action
        """
        pass


class ProxyBlockStrategy(DetectorStrategy):
    """
    Стратегия для proxy_block_403 и proxy_auth_407.

    Validates: REQ-PAR-001-2, REQ-PAR-001-3
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        logger.warning(
            "Proxy blocked",
            worker_id=self.worker_id,
            proxy_id=proxy.id,
            task_id=task.id,
            detector=state,
            action="RETRY_WITH_NEW_PROXY",
        )

        # Блокировка прокси в БД
        await Database.block_proxy(proxy.id)

        return Action(
            type=ActionType.RETRY_WITH_NEW_PROXY,
            reason=f"Proxy blocked ({state})",
        )


class CaptchaStrategy(DetectorStrategy):
    """
    Стратегия для captcha_geetest, proxy_block_429, continue_button.

    Validates: REQ-PAR-001-4, REQ-PAR-001-5, REQ-PAR-001-6, REQ-PAR-001-7
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        logger.info(
            "Attempting captcha solve",
            worker_id=self.worker_id,
            task_id=task.id,
            detector=state,
            max_attempts=MAX_CAPTCHA_ATTEMPTS,
        )

        # Попытка решения капчи
        html, success = await resolve_captcha_flow(page, max_attempts=MAX_CAPTCHA_ATTEMPTS)

        if success:
            logger.info(
                "Captcha solved, re-detecting state",
                worker_id=self.worker_id,
                task_id=task.id,
            )

            # Рекурсивная детекция нового состояния
            new_state = await detect_page_state(page, last_response=None)
            return await handler._handle_state(page, task, proxy, new_state)

        else:
            logger.warning(
                "Captcha not solved",
                worker_id=self.worker_id,
                task_id=task.id,
                attempts=MAX_CAPTCHA_ATTEMPTS,
                action="RETRY_TASK",
            )

            # ВАЖНО: НЕ освобождаем прокси здесь!
            # Worker продолжает использовать self.proxy для следующих задач.
            # Прокси освобождается только в worker._cleanup() при завершении воркера.
            # Капча может не решаться по разным причинам (не только из-за прокси),
            # поэтому возвращаем задачу в очередь с тем же прокси.

            return Action(
                type=ActionType.RETRY_TASK,
                reason=f"Captcha not solved after {MAX_CAPTCHA_ATTEMPTS} attempts",
            )


class RemovedStrategy(DetectorStrategy):
    """
    Стратегия для removed_or_not_found.

    Validates: REQ-PAR-001-8
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        logger.info(
            "Listing removed or not found",
            worker_id=self.worker_id,
            task_id=task.id,
            avito_item_id=task.avito_item_id,
            action="MARK_REMOVED",
        )

        return Action(
            type=ActionType.MARK_REMOVED,
            reason="Listing removed or not found (404/410)",
        )


class CardFoundStrategy(DetectorStrategy):
    """
    Стратегия для card_found.

    Validates: REQ-PAR-001-9
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        logger.info(
            "Card found, preparing for parsing",
            worker_id=self.worker_id,
            task_id=task.id,
            avito_item_id=task.avito_item_id,
            action="SAVE_DATA",
        )

        # Получаем HTML для парсера
        html = await page.content()

        return Action(
            type=ActionType.SAVE_DATA,
            reason="Card found, proceed to parsing",
            html=html,
        )


class NotDetectedStrategy(DetectorStrategy):
    """
    Стратегия для not_detected.

    Validates: REQ-PAR-001-10, REQ-PAR-004-2
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        new_attempts = task.attempts + 1

        if new_attempts >= MAX_TASK_ATTEMPTS:
            logger.warning(
                "Task failed after max attempts",
                worker_id=self.worker_id,
                task_id=task.id,
                avito_item_id=task.avito_item_id,
                attempts=new_attempts,
                max_attempts=MAX_TASK_ATTEMPTS,
                detector="not_detected",
                action="MARK_FAILED",
            )

            return Action(
                type=ActionType.MARK_FAILED,
                reason=f"Max attempts ({MAX_TASK_ATTEMPTS}) reached with not_detected",
                error=f"Unknown page state for task {task.id}, "
                      f"avito_item_id {task.avito_item_id}",
            )

        else:
            logger.info(
                "Page state not detected, retrying",
                worker_id=self.worker_id,
                task_id=task.id,
                attempt=new_attempts,
                max_attempts=MAX_TASK_ATTEMPTS,
                action="RETRY_TASK",
            )

            return Action(
                type=ActionType.RETRY_TASK,
                reason=f"Page state not detected, retry attempt {new_attempts}",
                error="Unknown page state, retrying",
            )


class UnknownStrategy(DetectorStrategy):
    """
    Стратегия для неизвестных детекторов (edge case).
    """

    async def handle(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
        handler: "DetectorHandler",
    ) -> Action:
        logger.error(
            "Unknown detector state",
            worker_id=self.worker_id,
            task_id=task.id,
            detector=state,
            action="MARK_FAILED",
        )

        return Action(
            type=ActionType.MARK_FAILED,
            reason=f"Unknown detector state: {state}",
            error=f"Detector returned unexpected state: {state}",
        )


# ==============================================================================
# DETECTOR HANDLER
# ==============================================================================

class DetectorHandler:
    """
    Обработчик детекторов avito-library с Strategy Pattern.

    Реализует Algorithm 2 из design.md:
    1. proxy_block_403/407 → RETRY_WITH_NEW_PROXY
    2. captcha/429/continue → resolve_captcha_flow() → рекурсивная обработка
    3. removed_or_not_found → MARK_REMOVED
    4. card_found → SAVE_DATA
    5. not_detected → RETRY_TASK или MARK_FAILED

    Attributes:
        worker_id: ID воркера для логирования
        strategies: Словарь стратегий для каждого детектора

    Validates: REQ-PAR-001
    """

    # Маппинг детекторов на стратегии
    DETECTOR_STRATEGIES: Dict[str, Type[DetectorStrategy]] = {
        PROXY_BLOCK_403_DETECTOR: ProxyBlockStrategy,
        PROXY_AUTH_407_DETECTOR: ProxyBlockStrategy,
        PROXY_BLOCK_429_DETECTOR: CaptchaStrategy,
        CAPTCHA_GEETEST_DETECTOR: CaptchaStrategy,
        CONTINUE_BUTTON_DETECTOR: CaptchaStrategy,
        REMOVED_OR_NOT_FOUND_DETECTOR: RemovedStrategy,
        CARD_FOUND_DETECTOR: CardFoundStrategy,
        NOT_DETECTED: NotDetectedStrategy,
    }

    def __init__(self, worker_id: str):
        """
        Инициализация DetectorHandler.

        Args:
            worker_id: Уникальный идентификатор воркера
        """
        self.worker_id = worker_id

        # Инициализация стратегий
        self._strategies: Dict[str, DetectorStrategy] = {}
        for detector, strategy_class in self.DETECTOR_STRATEGIES.items():
            self._strategies[detector] = strategy_class(worker_id)

        # Стратегия по умолчанию для неизвестных детекторов
        self._unknown_strategy = UnknownStrategy(worker_id)

    async def handle(
        self,
        page: "Page",
        response: "Response",
        task: Task,
        proxy: Proxy,
    ) -> Action:
        """
        Обработка состояния страницы.

        Вызывает detect_page_state из avito-library и обрабатывает
        результат по приоритетам.

        Args:
            page: Playwright Page объект
            response: Response от page.goto()
            task: Текущая задача
            proxy: Текущий прокси

        Returns:
            Action: Действие для воркера

        Validates: REQ-PAR-001-1
        """
        # Шаг 1: Детекция состояния
        state = await detect_page_state(page, last_response=response)

        logger.info(
            "Page state detected",
            worker_id=self.worker_id,
            task_id=task.id,
            avito_item_id=task.avito_item_id,
            detector=state,
        )

        # Шаг 2: Обработка через стратегию
        return await self._handle_state(page, task, proxy, state)

    async def _handle_state(
        self,
        page: "Page",
        task: Task,
        proxy: Proxy,
        state: str,
    ) -> Action:
        """
        Обработка конкретного состояния детектора через стратегию.

        Args:
            page: Playwright Page
            task: Задача
            proxy: Прокси
            state: Состояние от detect_page_state

        Returns:
            Action

        Validates: REQ-PAR-001-2 через REQ-PAR-001-10
        """
        # Получаем стратегию для данного детектора
        strategy = self._strategies.get(state, self._unknown_strategy)

        # Выполняем стратегию
        return await strategy.handle(page, task, proxy, state, self)
