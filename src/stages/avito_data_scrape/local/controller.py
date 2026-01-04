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
import logging
from decimal import Decimal
from typing import List, Optional, Dict, Any
from pathlib import Path

from ..container.app.models import TaskData, ZamerSysItems, ArticleResult, Listing
from ..container.app.database import Database
from src.db.queries import PASSED_LISTINGS_CTE
from src.config import ZAMER_SYS, MARGIN_PERCENT, MARGIN_MIN_USD
import asyncio
import time

# Настройка логирования
logger = logging.getLogger(__name__)

# Путь к файлу прокси (относительно модуля)
PROXIES_FILE = Path(__file__).parent.parent / "proxies.txt"

# Пути для автодеплоя
SERVERS_YAML = Path(__file__).parent.parent / "servers.yaml"
CONTAINER_PATH = Path(__file__).parent.parent / "container"

# Batch processing настройки
BATCH_SIZE = 5  # Артикулов в одном батче
MAX_CONCURRENT_BATCHES = 3  # Параллельных батчей одновременно


class Controller:
    """
    Контроллер для управления процессом скрапинга.

    Responsibilities:
    - Загрузка артикулов из входных данных
    - Запрос к zamer_sys для получения объявлений
    - Формирование задач в image_scraper.tasks
    - Загрузка прокси из файла
    - Мониторинг прогресса

    Конфигурация БД: src/config.py (ZAMER_SYS)
    """

    def __init__(self):
        """Инициализация контроллера."""
        self._zamer_pool: Optional[asyncpg.Pool] = None
        self._zamer_pool_lock: Optional[asyncio.Lock] = None

    async def _get_zamer_pool(self) -> asyncpg.Pool:
        """
        Получение connection pool для zamer_sys.

        Конфигурация: src/config.py (ZAMER_SYS)
        Защита от race condition через asyncio.Lock.

        Returns:
            asyncpg.Pool для zamer_sys
        """
        # Ленивая инициализация Lock
        if self._zamer_pool_lock is None:
            self._zamer_pool_lock = asyncio.Lock()

        # Double-checked locking
        if self._zamer_pool is not None:
            return self._zamer_pool

        async with self._zamer_pool_lock:
            if self._zamer_pool is None:
                self._zamer_pool = await asyncpg.create_pool(
                    host=ZAMER_SYS.host,
                    port=ZAMER_SYS.port,
                    database=ZAMER_SYS.database,
                    user=ZAMER_SYS.user,
                    password=ZAMER_SYS.password,
                    min_size=ZAMER_SYS.min_size,
                    max_size=ZAMER_SYS.max_size,
                )
                logger.info(f"Connected to zamer_sys: {ZAMER_SYS.dsn}")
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
        Запрос к zamer_sys для получения прошедших валидацию объявлений.

        Бизнес-логика: AI приоритет над mechanical.
        Источник: validation_results + catalog_listings + articulums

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
            PASSED_LISTINGS_CTE + """
            SELECT avito_item_id, articulum
            FROM all_passed
            WHERE articulum = ANY($1)
            """,
            articles,
        )

        tasks = [TaskData(articulum=row["articulum"], avito_item_id=row["avito_item_id"]) for row in rows]

        logger.info(f"Found {len(tasks)} tasks for {len(articles)} articles (validation_results)")
        return tasks

    async def query_zamer_sys_batch(self, articles: List[str]) -> Dict[str, ZamerSysItems]:
        """
        Batch запрос прошедших валидацию объявлений для списка артикулов.

        Бизнес-логика: AI приоритет над mechanical.
        Источник: validation_results + catalog_listings + articulums

        Args:
            articles: Список артикулов

        Returns:
            Dict[articulum] → ZamerSysItems (только passed)
        """
        if not articles:
            return {}

        pool = await self._get_zamer_pool()

        rows = await pool.fetch(
            PASSED_LISTINGS_CTE + """
            SELECT articulum, avito_item_id
            FROM all_passed
            WHERE articulum = ANY($1)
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
            f"Batch query: {len(articles)} articles, {total_passed} passed (validation_results)"
        )
        return result

    async def query_zamer_sys_batch_with_prices(
        self, articles: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Batch запрос прошедших валидацию объявлений с ценами для pre-filtering.

        Бизнес-логика: AI приоритет над mechanical.
        Источник: validation_results + catalog_listings + articulums
        Цена из catalog_listings.price (RUB).

        Args:
            articles: Список артикулов

        Returns:
            Dict[articulum] -> List[{avito_item_id, price}]
            price может быть None если не указана
        """
        if not articles:
            return {}

        pool = await self._get_zamer_pool()

        rows = await pool.fetch(
            PASSED_LISTINGS_CTE + """
            SELECT articulum, avito_item_id, price
            FROM all_passed
            WHERE articulum = ANY($1)
            """,
            articles,
        )

        result: Dict[str, List[Dict[str, Any]]] = {art: [] for art in articles}
        for row in rows:
            articulum = row["articulum"]
            if articulum in result:
                result[articulum].append({
                    "avito_item_id": row["avito_item_id"],
                    "price": row["price"],  # RUB или None (из catalog_listings)
                })

        total_items = sum(len(items) for items in result.values())
        logger.info(
            f"Batch query with prices: {len(articles)} articles, {total_items} items (validation_results)"
        )
        return result

    def _calculate_max_buy_price(
        self,
        avito_price_usd: Decimal,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
    ) -> Decimal:
        """
        Расчёт максимальной цены покупки на eBay.

        Формула (без delivery, т.к. веса нет в zamer_sys):
        max_buy_price = avito_price_usd - margin

        где margin = MAX(avito_price × MARGIN_PERCENT, MARGIN_MIN_USD)

        Параметры берутся из src/config.py, но могут быть переопределены.
        """
        # Используем значения из конфига если не переданы явно
        pct = margin_percent if margin_percent is not None else MARGIN_PERCENT
        min_usd = margin_min if margin_min is not None else MARGIN_MIN_USD

        margin_by_percent = avito_price_usd * Decimal(str(pct))
        margin = max(margin_by_percent, Decimal(str(min_usd)))
        return avito_price_usd - margin

    async def _filter_listings_by_price(
        self,
        items_with_prices: List[Dict[str, Any]],
        min_ebay_price: Decimal,
        articulum: str,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
    ) -> tuple[List[str], int, int, int]:
        """
        Фильтрация объявлений по экономической выгодности.

        Args:
            items_with_prices: Список {avito_item_id, price (RUB или None)}
            min_ebay_price: Минимальная цена eBay в USD
            articulum: Артикул (для логирования)
            margin_percent: Процент маржи (из конфига, по умолчанию 0.10)
            margin_min: Минимальная маржа в USD (из конфига, по умолчанию 20.0)

        Returns:
            (passed_ids, filtered_count, null_price_count, conversion_error_count)
            - passed_ids: avito_item_id которые прошли фильтр
            - filtered_count: сколько отфильтровано по цене
            - null_price_count: сколько с price=NULL (отфильтрованы)
            - conversion_error_count: сколько ошибок конвертации валюты
        """
        from ...currency import get_usd_rate, rub_to_usd

        # Получаем курс ОДИН РАЗ перед циклом
        rate = await get_usd_rate()

        passed_ids: List[str] = []
        filtered_count = 0
        null_price_count = 0
        conversion_error_count = 0

        for item in items_with_prices:
            avito_item_id = item["avito_item_id"]
            price_rub = item["price"]

            # NULL цена — объявление не интересно, фильтруем
            if price_rub is None:
                null_price_count += 1
                continue

            # Конвертируем RUB → USD (синхронно, курс уже получен)
            avito_price_usd = rub_to_usd(price_rub, rate)
            if avito_price_usd is None or avito_price_usd <= 0:
                passed_ids.append(avito_item_id)
                conversion_error_count += 1
                continue

            # Рассчитываем max_buy_price (используем переданные параметры или дефолтные)
            calc_kwargs = {}
            if margin_percent is not None:
                calc_kwargs["margin_percent"] = margin_percent
            if margin_min is not None:
                calc_kwargs["margin_min"] = margin_min
            max_buy_price = self._calculate_max_buy_price(avito_price_usd, **calc_kwargs)

            # Проверка: eBay цена <= max_buy_price?
            if min_ebay_price <= max_buy_price:
                passed_ids.append(avito_item_id)
            else:
                filtered_count += 1
                logger.debug(
                    f"[PRE-FILTER] {articulum}/{avito_item_id}: "
                    f"FILTERED (ebay=${min_ebay_price} > max=${max_buy_price})"
                )

        # Итоговый лог на уровне INFO
        logger.info(
            f"[PRE-FILTER] {articulum}: {len(passed_ids)} passed, "
            f"{filtered_count} filtered, {null_price_count} null, "
            f"{conversion_error_count} conv_errors"
        )

        return passed_ids, filtered_count, null_price_count, conversion_error_count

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

    async def _reload_proxies(self) -> int:
        """
        Автозагрузка прокси при каждом запуске.

        Удаляет старые прокси и загружает новые из файла PROXIES_FILE.
        Вызывается автоматически в начале process_articles_with_cache.

        Returns:
            Количество загруженных прокси
        """
        if not PROXIES_FILE.exists():
            logger.warning(f"Proxies file not found: {PROXIES_FILE}")
            return 0

        count = await self.load_proxies(str(PROXIES_FILE))
        logger.info(f"Proxies reloaded: {count} (old proxies deleted)")
        return count

    async def _ensure_workers_deployed(self) -> int:
        """
        Автодеплой воркеров на серверы.

        Выполняется при каждом запуске:
        1. rsync container/ → сервер
        2. docker compose build
        3. docker compose up -d

        Идемпотентно: если контейнер уже работает,
        docker compose up -d просто проверит состояние.

        Returns:
            Количество успешно развёрнутых серверов

        Raises:
            RuntimeError: Если sshpass не установлен
            FileNotFoundError: Если servers.yaml не найден
        """
        from .deployment_controller import DeploymentController

        if not SERVERS_YAML.exists():
            logger.error(f"servers.yaml not found: {SERVERS_YAML}")
            raise FileNotFoundError(f"servers.yaml not found: {SERVERS_YAML}")

        if not CONTAINER_PATH.exists():
            logger.error(f"container path not found: {CONTAINER_PATH}")
            raise FileNotFoundError(f"container path not found: {CONTAINER_PATH}")

        logger.info("Starting auto-deploy workflow...")
        logger.info(f"  servers.yaml: {SERVERS_YAML}")
        logger.info(f"  container: {CONTAINER_PATH}")

        controller = DeploymentController(
            servers_yaml_path=str(SERVERS_YAML),
            local_container_path=str(CONTAINER_PATH) + "/",
            remote_path="/root/avito-scraper"
        )

        # Загрузить конфигурацию и развернуть
        controller.load_config()
        deploy_results = await controller.deploy()

        # Подсчитать успешные
        success_count = sum(1 for r in deploy_results if r.success)
        total_workers = sum(r.workers for r in deploy_results if r.success)

        # Логировать результаты
        for result in deploy_results:
            if result.success:
                logger.info(f"Deploy OK: {result.server} ({result.workers} workers)")
            else:
                logger.error(f"Deploy FAILED: {result.server} - {result.error}")

        logger.info(f"Auto-deploy complete: {success_count}/{len(deploy_results)} servers, {total_workers} workers")

        return success_count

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
    # Caching Operations (REQ-CACHE)
    # ========================================

    async def _process_articles_batch(
        self,
        batch_articles: List[str],
        min_ebay_price: Optional[Decimal],
        margin_percent: Optional[float],
        margin_min: Optional[float],
        semaphore: asyncio.Semaphore,
        batch_num: int,
    ) -> tuple[Dict[str, ArticleResult], List[TaskData], dict]:
        """
        Обработка одного батча артикулов.

        Returns:
            (results, tasks_to_parse, stats)
        """
        async with semaphore:
            logger.info(f"[Batch {batch_num}] Processing {len(batch_articles)} articles...")

            results: Dict[str, ArticleResult] = {}
            tasks_to_parse: List[TaskData] = []
            stats = {"filtered": 0, "null_prices": 0, "conv_errors": 0}

            # Параллельный запрос к zamer_sys и кэшу
            if min_ebay_price is not None:
                zamer_data_with_prices, cached_data = await asyncio.gather(
                    self.query_zamer_sys_batch_with_prices(batch_articles),
                    Database.get_cached_listings_batch(batch_articles),
                )

                zamer_data: Dict[str, ZamerSysItems] = {}
                for articulum, items in zamer_data_with_prices.items():
                    passed_ids, filtered, null_count, conv_errors = await self._filter_listings_by_price(
                        items_with_prices=items,
                        min_ebay_price=min_ebay_price,
                        articulum=articulum,
                        margin_percent=margin_percent,
                        margin_min=margin_min,
                    )
                    zamer_data[articulum] = ZamerSysItems(passed=passed_ids)
                    stats["filtered"] += filtered
                    stats["null_prices"] += null_count
                    stats["conv_errors"] += conv_errors
            else:
                zamer_data, cached_data = await asyncio.gather(
                    self.query_zamer_sys_batch(batch_articles),
                    Database.get_cached_listings_batch(batch_articles),
                )

            # Сравнение с кэшем
            for articulum in batch_articles:
                zamer_items = zamer_data.get(articulum, ZamerSysItems())
                all_avito_ids = set(zamer_items.passed)

                cached_listings = cached_data.get(articulum, [])
                cached_avito_ids = {listing.avito_item_id for listing in cached_listings}

                new_avito_ids = all_avito_ids - cached_avito_ids

                if not new_avito_ids:
                    results[articulum] = ArticleResult(
                        articulum=articulum,
                        listings=cached_listings,
                        from_cache=len(cached_listings),
                        newly_parsed=0,
                    )
                else:
                    for avito_id in new_avito_ids:
                        tasks_to_parse.append(TaskData(
                            articulum=articulum,
                            avito_item_id=avito_id,
                        ))
                    results[articulum] = ArticleResult(
                        articulum=articulum,
                        cached_listings=cached_listings,
                        pending_ids=list(new_avito_ids),
                        from_cache=len(cached_listings),
                    )

            logger.info(f"[Batch {batch_num}] Done: {len(results)} articles, {len(tasks_to_parse)} new tasks")
            return results, tasks_to_parse, stats

    async def process_articles_with_cache(
        self,
        articles: List[str],
        timeout_seconds: int = 300,
        poll_interval: int = 5,
        min_ebay_price: Optional[Decimal] = None,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
        enable_progress_bar: bool = False,
        log_callback: Optional[Any] = None,
    ) -> Dict[str, ArticleResult]:
        """
        Обработка списка артикулов с кэшированием.

        Использует параллельную обработку батчами для ускорения.

        Args:
            articles: Список артикулов
            timeout_seconds: Таймаут ожидания парсинга
            poll_interval: Интервал проверки статусов
            min_ebay_price: Минимальная цена eBay для pre-filtering
            margin_percent: Процент маржи
            margin_min: Минимальная маржа в USD

        Returns:
            Dict[articulum] → ArticleResult
        """
        if not articles:
            return {}

        if min_ebay_price is not None and min_ebay_price <= 0:
            raise ValueError("min_ebay_price must be positive")

        # Автодеплой воркеров
        deployed = await self._ensure_workers_deployed()
        if deployed == 0:
            raise RuntimeError("Deployment failed: no servers available")

        await asyncio.sleep(3)
        await self._reload_proxies()

        # Разбиваем на батчи
        batches = [articles[i:i + BATCH_SIZE] for i in range(0, len(articles), BATCH_SIZE)]
        logger.info(f"Processing {len(articles)} articles in {len(batches)} batches (batch_size={BATCH_SIZE}, concurrency={MAX_CONCURRENT_BATCHES})")

        # Semaphore для ограничения параллельности
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_BATCHES)

        # Параллельная обработка батчей
        batch_tasks = [
            self._process_articles_batch(
                batch_articles=batch,
                min_ebay_price=min_ebay_price,
                margin_percent=margin_percent,
                margin_min=margin_min,
                semaphore=semaphore,
                batch_num=i + 1,
            )
            for i, batch in enumerate(batches)
        ]

        batch_results = await asyncio.gather(*batch_tasks)

        # Объединяем результаты всех батчей
        results: Dict[str, ArticleResult] = {}
        all_tasks_to_parse: List[TaskData] = []
        total_stats = {"filtered": 0, "null_prices": 0, "conv_errors": 0}

        for batch_result, tasks, stats in batch_results:
            results.update(batch_result)
            all_tasks_to_parse.extend(tasks)
            for key in total_stats:
                total_stats[key] += stats[key]

        if min_ebay_price is not None:
            logger.info(
                f"[PRE-FILTER] Summary: {total_stats['filtered']} filtered, "
                f"{total_stats['null_prices']} null, {total_stats['conv_errors']} conv_errors"
            )

        # Создать задачи для парсинга
        if all_tasks_to_parse:
            created = await Database.create_tasks_bulk(all_tasks_to_parse)
            logger.info(f"Created {created} tasks for new listings")

            # Дождаться завершения
            pending_ids = [t.avito_item_id for t in all_tasks_to_parse]
            final_statuses = await self.wait_for_tasks_completion(
                pending_ids,
                timeout_seconds=timeout_seconds,
                poll_interval=poll_interval,
                enable_progress_bar=enable_progress_bar,
                log_callback=log_callback,
            )

            # Получить новые спарсенные данные
            for articulum, result in results.items():
                if result.pending_ids:
                    new_listings = await Database.get_listings_by_avito_ids(result.pending_ids)
                    result.listings = result.cached_listings + new_listings
                    result.newly_parsed = len(new_listings)

                    for avito_id in result.pending_ids:
                        status = final_statuses.get(avito_id, "unknown")
                        if status in ("failed", "timeout"):
                            result.failed += 1

        return results

    async def wait_for_tasks_completion(
        self,
        avito_ids: List[str],
        timeout_seconds: int = 300,
        poll_interval: int = 5,
        enable_progress_bar: bool = False,
        log_callback: Optional[Any] = None,
    ) -> Dict[str, str]:
        """
        Ожидание завершения парсинга задач.

        Args:
            avito_ids: Список avito_item_id для отслеживания
            timeout_seconds: Максимальное время ожидания
            poll_interval: Интервал проверки статусов
            enable_progress_bar: Включить tqdm progress bar
            log_callback: Функция для вывода логов (обычно tqdm.write)

        Returns:
            Dict[avito_item_id] → final_status (completed, failed, removed, timeout)
        """
        if not avito_ids:
            return {}

        start_time = time.time()
        pending_ids = set(avito_ids)
        final_statuses: Dict[str, str] = {}

        logger.info(f"Waiting for {len(avito_ids)} tasks (timeout={timeout_seconds}s)...")

        # Инициализация tqdm если включён progress bar
        pbar = None
        if enable_progress_bar:
            from tqdm import tqdm
            pbar = tqdm(
                total=len(avito_ids),
                desc="Avito Parsing",
                unit="tasks",
                position=0,
                leave=True,
            )

        try:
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
                    msg = f"Timeout after {elapsed:.1f}s, {len(pending_ids)} tasks still pending"
                    logger.warning(msg)
                    if pbar and log_callback:
                        log_callback(msg)
                    for avito_id in pending_ids:
                        final_statuses[avito_id] = "timeout"
                    break

                # Обновление progress bar
                done = len(avito_ids) - len(pending_ids)
                completed_count = sum(1 for s in final_statuses.values() if s == "completed")
                failed_count = sum(1 for s in final_statuses.values() if s in ("failed", "removed", "timeout"))

                if pbar:
                    pbar.n = done
                    pbar.set_postfix(completed=completed_count, failed=failed_count)
                    pbar.refresh()
                else:
                    elapsed = time.time() - start_time
                    logger.info(f"Parsing progress: {done}/{len(avito_ids)} done ({len(pending_ids)} pending) [{elapsed:.0f}s]")

                await asyncio.sleep(poll_interval)

        finally:
            if pbar:
                pbar.close()

        completed = sum(1 for s in final_statuses.values() if s == "completed")
        failed = sum(1 for s in final_statuses.values() if s in ("failed", "timeout"))
        removed = sum(1 for s in final_statuses.values() if s == "removed")
        elapsed = time.time() - start_time

        # Финальный отчёт
        if log_callback:
            from datetime import datetime
            timestamp = datetime.now().strftime("%H:%M:%S")
            log_callback(f"[{timestamp}] [AVITO] Parsing complete: {len(avito_ids)} tasks")
            log_callback(f"  Completed: {completed}")
            log_callback(f"  Failed: {failed} (removed: {removed})")
        else:
            logger.info(
                f"Parsing done: {completed} success, {failed} failed, {removed} removed [{elapsed:.0f}s]"
            )

        return final_statuses
