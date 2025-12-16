"""
Browser Manager для управления Playwright браузером.

Реализует:
- Создание браузера с прокси (headless=False для Xvfb)
- Долгоживущий браузер (переиспользование между задачами)
- Пересоздание браузера при блокировке прокси

Validates: REQ-PAR-003
"""

from typing import Optional

from playwright.async_api import async_playwright, Browser, BrowserContext, Playwright, Page

from .models import Proxy
from .logging_config import get_logger

logger = get_logger(__name__)


class BrowserManager:
    """
    Управление Playwright браузером для воркера.

    Браузер создаётся один раз при старте воркера и переиспользуется
    для всех задач до необходимости замены прокси.

    Attributes:
        worker_id: Идентификатор воркера
        browser: Playwright Browser instance
        context: Browser context с настройками прокси
        playwright: Playwright instance
        current_proxy: Текущий используемый прокси

    Validates: REQ-PAR-003-1, REQ-PAR-003-2, REQ-PAR-003-3, REQ-PAR-003-4
    """

    def __init__(self, worker_id: str):
        """
        Инициализация BrowserManager.

        Args:
            worker_id: Идентификатор воркера (для логирования)
        """
        self.worker_id = worker_id
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.playwright: Optional[Playwright] = None
        self.current_proxy: Optional[Proxy] = None
        self._page_count = 0

    async def create_browser(self, proxy: Proxy) -> Browser:
        """
        Создание Playwright браузера с прокси.

        Validates: REQ-PAR-003-1

        Args:
            proxy: Объект Proxy с данными для подключения

        Returns:
            Browser instance

        Raises:
            Exception: Если не удалось создать браузер
        """
        logger.info("Creating browser with proxy", worker_id=self.worker_id, proxy_id=proxy.id)

        # Парсинг адреса прокси
        proxy_data = proxy.parse_address()

        # Формирование конфигурации прокси для Playwright
        proxy_config = {
            "server": f"http://{proxy_data['host']}:{proxy_data['port']}",
        }

        # Добавляем credentials если есть
        if proxy_data["username"] and proxy_data["password"]:
            proxy_config["username"] = proxy_data["username"]
            proxy_config["password"] = proxy_data["password"]

        try:
            # Инициализация Playwright если ещё не инициализирован
            if self.playwright is None:
                self.playwright = await async_playwright().start()

            # Создание браузера с headless=False (для Xvfb)
            # REQ-PAR-003-1: Playwright браузер с прокси
            self.browser = await self.playwright.chromium.launch(
                headless=False,  # Используем Xvfb для рендеринга
                proxy=proxy_config,
            )

            # Создание контекста браузера
            self.context = await self.browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
            )

            self.current_proxy = proxy
            self._page_count = 0

            logger.info(
                "Browser created successfully",
                worker_id=self.worker_id,
                proxy_host=proxy_data['host'],
                proxy_port=proxy_data['port'],
            )

            return self.browser

        except Exception as e:
            logger.error("Failed to create browser", worker_id=self.worker_id, error=str(e))
            await self._cleanup()
            raise

    async def recreate_browser(self, new_proxy: Proxy, reason: str) -> Browser:
        """
        Пересоздание браузера с новым прокси.

        Validates: REQ-PAR-003-3

        Вызывается при:
        - proxy_block_403_detector
        - proxy_auth_407_detector

        Args:
            new_proxy: Новый прокси для браузера
            reason: Причина пересоздания (для логирования)

        Returns:
            Новый Browser instance
        """
        logger.warning(
            "Recreating browser",
            worker_id=self.worker_id,
            reason=reason,
            old_proxy_id=self.current_proxy.id if self.current_proxy else None,
            new_proxy_id=new_proxy.id,
        )

        # Закрытие текущего браузера
        await self.close_browser()

        # Создание нового браузера с новым прокси
        return await self.create_browser(new_proxy)

    async def new_page(self) -> Page:
        """
        Создание новой страницы в текущем контексте.

        Validates: REQ-PAR-003-2 (переиспользование браузера)

        Returns:
            Page instance

        Raises:
            RuntimeError: Если браузер не создан
        """
        if self.context is None:
            raise RuntimeError(f"Browser context not initialized for {self.worker_id}")

        page = await self.context.new_page()
        self._page_count += 1

        logger.debug(
            "Created page in browser context",
            worker_id=self.worker_id,
            page_number=self._page_count,
        )

        return page

    async def close_browser(self) -> None:
        """
        Закрытие браузера и освобождение ресурсов.

        Validates: REQ-PAR-003-4
        """
        logger.info(
            "Closing browser",
            worker_id=self.worker_id,
            total_pages_created=self._page_count,
        )

        await self._cleanup()

    async def _cleanup(self) -> None:
        """Внутренний метод для очистки ресурсов."""
        try:
            if self.context is not None:
                await self.context.close()
                self.context = None
        except Exception as e:
            logger.warning("Error closing context", worker_id=self.worker_id, error=str(e))

        try:
            if self.browser is not None:
                await self.browser.close()
                self.browser = None
        except Exception as e:
            logger.warning("Error closing browser", worker_id=self.worker_id, error=str(e))

        try:
            if self.playwright is not None:
                await self.playwright.stop()
                self.playwright = None
        except Exception as e:
            logger.warning("Error stopping playwright", worker_id=self.worker_id, error=str(e))

        self.current_proxy = None
        logger.debug("Browser resources cleaned up", worker_id=self.worker_id)

    @property
    def is_active(self) -> bool:
        """Проверка, активен ли браузер."""
        return self.browser is not None and self.context is not None

    def get_stats(self) -> dict:
        """Получение статистики браузера."""
        return {
            "worker_id": self.worker_id,
            "is_active": self.is_active,
            "proxy_id": self.current_proxy.id if self.current_proxy else None,
            "pages_created": self._page_count,
        }

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        await self.close_browser()
