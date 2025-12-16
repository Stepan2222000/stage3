"""
Controller для Avito Image Scraper.

Управление процессом скрапинга:
- Загрузка данных из zamer_sys
- Формирование задач
- Загрузка прокси
- Мониторинг прогресса

Validates: REQ-DB-001, REQ-DB-005, REQ-INF-003
"""

import asyncpg
import os
import logging
from typing import List, Optional, Dict, Any
from pathlib import Path

from .models import TaskData, ZamerSysItems, ArticleResult, Listing
from .database import Database
import asyncio
import time

# Настройка логирования
logger = logging.getLogger(__name__)


class Controller:
    """
    Контроллер для управления процессом скрапинга.

    Responsibilities:
    - Загрузка артикулов из входных данных
    - Запрос к zamer_sys для получения объявлений
    - Формирование задач в image_scraper.tasks
    - Загрузка прокси из файла
    - Мониторинг прогресса
    """

    # Конфигурация zamer_sys (источник данных)
    ZAMER_SYS_CONFIG = {
        "host": "81.30.105.134",
        "port": 5419,
        "database": "zamer_sys",
        "user": "admin",
        "password": "Password123",
    }

    def __init__(self):
        """Инициализация контроллера."""
        self._zamer_pool: Optional[asyncpg.Pool] = None

    async def _get_zamer_pool(self) -> asyncpg.Pool:
        """
        Получение connection pool для zamer_sys.

        Returns:
            asyncpg.Pool для zamer_sys
        """
        if self._zamer_pool is None:
            config = self.ZAMER_SYS_CONFIG
            self._zamer_pool = await asyncpg.create_pool(
                host=os.getenv("ZAMER_HOST", str(config["host"])),
                port=int(os.getenv("ZAMER_PORT", str(config["port"]))),
                database=os.getenv("ZAMER_DB", str(config["database"])),
                user=os.getenv("ZAMER_USER", str(config["user"])),
                password=os.getenv("ZAMER_PASSWORD", str(config["password"])),
                min_size=1,
                max_size=5,
            )
            logger.info("Connected to zamer_sys")
        return self._zamer_pool

    async def close(self) -> None:
        """Закрытие всех соединений."""
        if self._zamer_pool is not None:
            self._zamer_pool.terminate()
            self._zamer_pool = None
        await Database.close_pool()
        logger.info("Controller closed")

    # ========================================
    # Query zamer_sys (REQ-DB-001)
    # ========================================

    async def query_zamer_sys(self, articles: List[str]) -> List[TaskData]:
        """
        Запрос к zamer_sys для получения объявлений с final_passed=true.

        Args:
            articles: Список артикулов для поиска

        Returns:
            Список TaskData с avito_item_id и articulum

        Validates: REQ-DB-001-2, REQ-DB-001-3
        """
        if not articles:
            return []

        pool = await self._get_zamer_pool()

        rows = await pool.fetch(
            """
            SELECT DISTINCT avito_item_id, articulum
            FROM analytics_articulum_report
            WHERE articulum = ANY($1)
            AND final_passed = true
            """,
            articles,
        )

        tasks = [TaskData(articulum=row["articulum"], avito_item_id=row["avito_item_id"]) for row in rows]

        logger.info(f"Found {len(tasks)} tasks for {len(articles)} articles (final_passed=true)")
        return tasks

    async def query_zamer_sys_all_passed(self, limit: Optional[int] = None) -> List[TaskData]:
        """
        Запрос всех объявлений с final_passed=true.

        Args:
            limit: Максимальное количество записей (опционально)

        Returns:
            Список TaskData
        """
        pool = await self._get_zamer_pool()

        if limit:
            rows = await pool.fetch(
                """
                SELECT DISTINCT avito_item_id, articulum
                FROM analytics_articulum_report
                WHERE final_passed = true
                LIMIT $1
                """,
                limit,
            )
        else:
            rows = await pool.fetch(
                """
                SELECT DISTINCT avito_item_id, articulum
                FROM analytics_articulum_report
                WHERE final_passed = true
                """
            )

        tasks = [TaskData(articulum=row["articulum"], avito_item_id=row["avito_item_id"]) for row in rows]

        logger.info(f"Found {len(tasks)} tasks with final_passed=true")
        return tasks

    async def query_zamer_sys_all(self, articulum: str) -> ZamerSysItems:
        """
        DEPRECATED: Запрос ВСЕХ объявлений для артикула (passed + rejected).

        ВНИМАНИЕ: Этот метод возвращает ОБА типа объявлений.
        Для основного flow используйте query_zamer_sys_batch() — только passed.

        Args:
            articulum: Артикул товара

        Returns:
            ZamerSysItems с passed и rejected списками
        """
        pool = await self._get_zamer_pool()

        rows = await pool.fetch(
            """
            SELECT DISTINCT avito_item_id, final_passed
            FROM analytics_articulum_report
            WHERE articulum = $1
            """,
            articulum,
        )

        result = ZamerSysItems()
        for row in rows:
            if row["final_passed"]:
                result.passed.append(row["avito_item_id"])
            else:
                result.rejected.append(row["avito_item_id"])

        logger.info(
            f"Found {len(result.passed)} passed + {len(result.rejected)} rejected "
            f"for articulum {articulum}"
        )
        return result

    async def query_zamer_sys_batch(self, articles: List[str]) -> Dict[str, ZamerSysItems]:
        """
        Batch запрос объявлений с final_passed=true для списка артикулов.

        Args:
            articles: Список артикулов

        Returns:
            Dict[articulum] → ZamerSysItems (только passed)
        """
        if not articles:
            return {}

        pool = await self._get_zamer_pool()

        rows = await pool.fetch(
            """
            SELECT DISTINCT articulum, avito_item_id
            FROM analytics_articulum_report
            WHERE articulum = ANY($1)
            AND final_passed = true
            """,
            articles,
        )

        result: Dict[str, ZamerSysItems] = {art: ZamerSysItems() for art in articles}
        for row in rows:
            articulum = row["articulum"]
            if articulum not in result:
                result[articulum] = ZamerSysItems()
            result[articulum].passed.append(row["avito_item_id"])

        total_passed = sum(len(z.passed) for z in result.values())
        logger.info(
            f"Batch query: {len(articles)} articles, {total_passed} passed (final_passed=true)"
        )
        return result

    # ========================================
    # Create tasks (REQ-DB-001)
    # ========================================

    async def create_tasks(self, tasks: List[TaskData]) -> int:
        """
        Создание задач в image_scraper.tasks.

        Использует ON CONFLICT DO NOTHING для пропуска дубликатов.

        Args:
            tasks: Список TaskData для создания

        Returns:
            Количество созданных задач

        Validates: REQ-DB-001-4, REQ-DB-001-5
        """
        if not tasks:
            return 0

        count = await Database.create_tasks_bulk(tasks)
        return count

    async def create_tasks_from_articles(self, articles: List[str]) -> int:
        """
        Загрузка задач из zamer_sys по списку артикулов.

        Комбинирует query_zamer_sys() и create_tasks().

        Args:
            articles: Список артикулов

        Returns:
            Количество созданных задач
        """
        tasks = await self.query_zamer_sys(articles)
        if not tasks:
            logger.warning("No tasks found for provided articles")
            return 0

        count = await self.create_tasks(tasks)
        return count

    # ========================================
    # Load proxies (REQ-DB-005)
    # ========================================

    async def load_proxies(self, file_path: str) -> int:
        """
        Загрузка прокси из файла в БД.

        Полностью заменяет существующие прокси.
        Формат файла: ip:port:user:password (по строке на прокси)

        Args:
            file_path: Путь к файлу proxies.txt

        Returns:
            Количество загруженных прокси

        Validates: REQ-DB-005-1, REQ-DB-005-2, REQ-DB-005-3
        """
        path = Path(file_path)
        if not path.exists():
            logger.error(f"Proxy file not found: {file_path}")
            raise FileNotFoundError(f"Proxy file not found: {file_path}")

        proxies = []
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    # Валидация формата ip:port:user:password
                    parts = line.split(":")
                    if len(parts) >= 2:
                        proxies.append(line)
                    else:
                        logger.warning(f"Invalid proxy format, skipping: {line}")

        if not proxies:
            logger.warning(f"No valid proxies found in {file_path}")
            return 0

        count = await Database.load_proxies_bulk(proxies)
        logger.info(f"Loaded {count} proxies from {file_path}")
        return count

    # ========================================
    # Load articles from file
    # ========================================

    def load_articles_from_file(self, file_path: str) -> List[str]:
        """
        Загрузка списка артикулов из файла.

        Поддерживает форматы:
        - txt: по строке на артикул
        - csv: первый столбец — артикул

        Args:
            file_path: Путь к файлу

        Returns:
            Список артикулов
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Articles file not found: {file_path}")

        articles = []
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    # Для CSV берём первый столбец
                    if "," in line:
                        line = line.split(",")[0].strip()
                    if line:
                        articles.append(line)

        logger.info(f"Loaded {len(articles)} articles from {file_path}")
        return articles

    # ========================================
    # Monitoring (REQ-INF-003)
    # ========================================

    async def get_progress(self) -> dict:
        """
        Получение текущего прогресса обработки.

        Returns:
            Dict с ключами: pending, processing, completed, failed, removed, total
        """
        return await Database.get_task_stats()

    async def get_proxy_status(self) -> dict:
        """
        Получение статуса прокси пула.

        Returns:
            Dict с ключами: total, available, blocked, in_use
        """
        return await Database.get_proxy_stats()

    def print_progress(self, stats: dict) -> None:
        """
        Вывод прогресса в консоль.

        Args:
            stats: Статистика задач
        """
        total = stats.get("total", 0)
        completed = stats.get("completed", 0)
        failed = stats.get("failed", 0)
        removed = stats.get("removed", 0)
        pending = stats.get("pending", 0)
        processing = stats.get("processing", 0)

        done = completed + failed + removed
        percent = (done / total * 100) if total > 0 else 0

        print(f"\rProgress: [{done}/{total}] {percent:.1f}% | "
              f"pending={pending} processing={processing} "
              f"completed={completed} failed={failed} removed={removed}", end="")

    # ========================================
    # Caching Operations (REQ-CACHE)
    # ========================================

    async def process_articles_with_cache(
        self,
        articles: List[str],
        timeout_seconds: int = 300,
        poll_interval: int = 5,
    ) -> Dict[str, ArticleResult]:
        """
        Обработка списка артикулов с кэшированием.

        Алгоритм:
        1. Для каждого артикула получить passed avito_item_id из zamer_sys (final_passed=true)
        2. Сравнить с кэшем (listings)
        3. Если новых нет — вернуть из кэша
        4. Если есть новые — создать задачи, дождаться парсинга, вернуть всё

        Args:
            articles: Список артикулов
            timeout_seconds: Таймаут ожидания парсинга (по умолчанию 5 минут)
            poll_interval: Интервал проверки статусов (секунды)

        Returns:
            Dict[articulum] → ArticleResult
        """
        if not articles:
            return {}

        results: Dict[str, ArticleResult] = {}
        tasks_to_parse: List[TaskData] = []

        # 1. Batch запрос к zamer_sys
        logger.info(f"Processing {len(articles)} articles with cache...")
        zamer_data = await self.query_zamer_sys_batch(articles)

        # 2. Batch запрос кэшированных листингов (1 запрос вместо N)
        cached_data = await Database.get_cached_listings_batch(articles)

        # 3. Для каждого артикула — сравнение с кэшем
        for articulum in articles:
            zamer_items = zamer_data.get(articulum, ZamerSysItems())
            all_avito_ids = set(zamer_items.passed)  # только passed (final_passed=true)

            # Получить кэшированные из batch результата
            cached_listings = cached_data.get(articulum, [])
            cached_avito_ids = {listing.avito_item_id for listing in cached_listings}

            # Найти новые
            new_avito_ids = all_avito_ids - cached_avito_ids

            if not new_avito_ids:
                # Всё в кэше
                results[articulum] = ArticleResult(
                    articulum=articulum,
                    listings=cached_listings,
                    from_cache=len(cached_listings),
                    newly_parsed=0,
                )
                logger.info(f"Articulum {articulum}: {len(cached_listings)} from cache (no new)")
            else:
                # Нужно парсить новые (все с final_passed=true)
                for avito_id in new_avito_ids:
                    tasks_to_parse.append(TaskData(
                        articulum=articulum,
                        avito_item_id=avito_id,
                        # validation_status по умолчанию = PASSED
                    ))

                # Запомнить кэшированные
                results[articulum] = ArticleResult(
                    articulum=articulum,
                    cached_listings=cached_listings,
                    pending_ids=list(new_avito_ids),
                    from_cache=len(cached_listings),
                )
                logger.info(
                    f"Articulum {articulum}: {len(cached_listings)} cached, "
                    f"{len(new_avito_ids)} new to parse"
                )

        # 4. Создать задачи для парсинга
        if tasks_to_parse:
            created = await Database.create_tasks_bulk(tasks_to_parse)
            logger.info(f"Created {created} tasks for new listings")

            # 5. Дождаться завершения
            pending_ids = [t.avito_item_id for t in tasks_to_parse]
            final_statuses = await self.wait_for_tasks_completion(
                pending_ids,
                timeout_seconds=timeout_seconds,
                poll_interval=poll_interval,
            )

            # 6. Получить новые спарсенные данные
            for articulum, result in results.items():
                if result.pending_ids:
                    new_listings = await Database.get_listings_by_avito_ids(result.pending_ids)
                    result.listings = result.cached_listings + new_listings
                    result.newly_parsed = len(new_listings)

                    # Посчитать failed
                    for avito_id in result.pending_ids:
                        status = final_statuses.get(avito_id, "unknown")
                        if status in ("failed", "timeout"):
                            result.failed += 1

                    logger.info(
                        f"Articulum {articulum}: final {len(result.listings)} "
                        f"({result.from_cache} cache + {result.newly_parsed} new, "
                        f"{result.failed} failed)"
                    )

        # 7. Загрузка фото (BYTEA) для всех listings
        await self._load_photos_for_results(results)

        return results

    async def _load_photos_for_results(
        self, results: Dict[str, "ArticleResult"]
    ) -> None:
        """
        Загрузка фото из БД для всех listings в результатах.

        Фото уже сохранены скрапером в image_scraper.images.
        Этот метод читает их и заполняет поле photos в каждом Listing.
        """
        # Собираем все listing_ids
        all_listing_ids = []
        for result in results.values():
            all_listing_ids.extend(l.id for l in result.listings)

        if not all_listing_ids:
            return

        # Загружаем все фото одним запросом
        photos_map = await Database.get_images_by_listing_ids(all_listing_ids)

        # Заполняем photos в каждом listing
        for result in results.values():
            for listing in result.listings:
                listing.photos = photos_map.get(listing.id, [])

        total_photos = sum(len(imgs) for imgs in photos_map.values())
        logger.info(f"Loaded {total_photos} photos for {len(all_listing_ids)} listings")

    async def wait_for_tasks_completion(
        self,
        avito_ids: List[str],
        timeout_seconds: int = 300,
        poll_interval: int = 5,
    ) -> Dict[str, str]:
        """
        Ожидание завершения парсинга задач.

        Args:
            avito_ids: Список avito_item_id для отслеживания
            timeout_seconds: Максимальное время ожидания
            poll_interval: Интервал проверки статусов

        Returns:
            Dict[avito_item_id] → final_status (completed, failed, removed, timeout)
        """
        if not avito_ids:
            return {}

        start_time = time.time()
        pending_ids = set(avito_ids)
        final_statuses: Dict[str, str] = {}

        logger.info(f"Waiting for {len(avito_ids)} tasks to complete (timeout={timeout_seconds}s)...")

        while pending_ids:
            # Проверить статусы
            statuses = await Database.get_task_statuses_by_avito_ids(list(pending_ids))

            # Обработать завершённые
            for avito_id in list(pending_ids):
                status = statuses.get(avito_id, "unknown")
                if status in ("completed", "failed", "removed"):
                    final_statuses[avito_id] = status
                    pending_ids.discard(avito_id)

            if not pending_ids:
                break

            # Проверить таймаут
            elapsed = time.time() - start_time
            if elapsed > timeout_seconds:
                logger.warning(
                    f"Timeout after {elapsed:.1f}s, {len(pending_ids)} tasks still pending"
                )
                for avito_id in pending_ids:
                    final_statuses[avito_id] = "timeout"
                break

            # Вывести прогресс
            done = len(avito_ids) - len(pending_ids)
            logger.debug(f"Progress: {done}/{len(avito_ids)} tasks done, {len(pending_ids)} pending")

            await asyncio.sleep(poll_interval)

        completed = sum(1 for s in final_statuses.values() if s == "completed")
        failed = sum(1 for s in final_statuses.values() if s in ("failed", "timeout"))
        removed = sum(1 for s in final_statuses.values() if s == "removed")

        logger.info(
            f"Tasks completed: {completed} success, {failed} failed, {removed} removed"
        )
        return final_statuses

    async def get_article_results(self, articulum: str) -> ArticleResult:
        """
        Получить результаты для одного артикула (только кэш, без парсинга).

        Args:
            articulum: Артикул товара

        Returns:
            ArticleResult с данными из кэша
        """
        cached_listings = await Database.get_cached_listings(articulum)
        return ArticleResult(
            articulum=articulum,
            listings=cached_listings,
            from_cache=len(cached_listings),
            newly_parsed=0,
        )


# ========================================
# Standalone functions
# ========================================

async def run_scraping_workflow(
    articles_file: Optional[str] = None,
    proxies_file: str = "proxies.txt",
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Запуск полного workflow скрапинга.

    Args:
        articles_file: Путь к файлу с артикулами (если None — все с final_passed=true)
        proxies_file: Путь к файлу с прокси
        limit: Лимит задач (для тестирования)

    Returns:
        Dict с результатами: tasks_created, proxies_loaded
    """
    controller = Controller()
    result: Dict[str, Any] = {}

    try:
        # 1. Загрузка прокси
        proxies_count = await controller.load_proxies(proxies_file)
        result["proxies_loaded"] = proxies_count

        # 2. Загрузка задач
        if articles_file:
            articles = controller.load_articles_from_file(articles_file)
            tasks_count = await controller.create_tasks_from_articles(articles)
        else:
            tasks = await controller.query_zamer_sys_all_passed(limit=limit)
            tasks_count = await controller.create_tasks(tasks)

        result["tasks_created"] = tasks_count

        # 3. Вывод статистики
        stats = await controller.get_progress()
        proxy_stats = await controller.get_proxy_status()

        result["task_stats"] = stats
        result["proxy_stats"] = proxy_stats

        logger.info(f"Workflow completed: {result}")
        return result

    finally:
        await controller.close()


async def run_scraping_workflow_with_cache(
    articles_file: str,
    proxies_file: str = "proxies.txt",
    timeout_seconds: int = 300,
    output_file: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Запуск workflow скрапинга с кэшированием.

    Алгоритм:
    1. Загрузить артикулы из файла
    2. Для каждого артикула: сравнить zamer_sys с кэшем
    3. Парсить только новые объявления
    4. Вернуть все данные (кэш + новые)

    Args:
        articles_file: Путь к файлу с артикулами
        proxies_file: Путь к файлу с прокси
        timeout_seconds: Таймаут ожидания парсинга
        output_file: Путь для сохранения результатов (JSON)

    Returns:
        Dict с результатами
    """
    import json as json_module

    controller = Controller()
    result: Dict[str, Any] = {}

    try:
        # 1. Загрузка прокси
        proxies_count = await controller.load_proxies(proxies_file)
        result["proxies_loaded"] = proxies_count

        # 2. Загрузка артикулов
        articles = controller.load_articles_from_file(articles_file)
        result["articles_count"] = len(articles)

        # 3. Обработка с кэшированием
        article_results = await controller.process_articles_with_cache(
            articles,
            timeout_seconds=timeout_seconds,
        )

        # 4. Статистика
        total_listings = sum(len(r.listings) for r in article_results.values())
        from_cache = sum(r.from_cache for r in article_results.values())
        newly_parsed = sum(r.newly_parsed for r in article_results.values())
        failed = sum(r.failed for r in article_results.values())

        result["total_listings"] = total_listings
        result["from_cache"] = from_cache
        result["newly_parsed"] = newly_parsed
        result["failed"] = failed
        result["results"] = {k: v.to_dict() for k, v in article_results.items()}

        # 5. Сохранение в файл
        if output_file:
            with open(output_file, "w", encoding="utf-8") as f:
                json_module.dump(result, f, ensure_ascii=False, indent=2, default=str)
            logger.info(f"Results saved to {output_file}")

        logger.info(
            f"Workflow with cache completed: "
            f"{len(articles)} articles, {total_listings} listings "
            f"({from_cache} cache + {newly_parsed} new, {failed} failed)"
        )
        return result

    finally:
        await controller.close()
