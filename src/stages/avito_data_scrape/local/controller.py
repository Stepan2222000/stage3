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
import random
from decimal import Decimal
from typing import List, Optional, Dict, Any, Tuple
from pathlib import Path

from ..container.app.models import TaskData, ZamerSysItems, ArticleResult, Listing, PreFilterStats, ArticleFilterStats
from ..container.app.database import Database
from src.db.queries import PASSED_LISTINGS_CTE
from src.config import (
    ZAMER_SYS,
    EBAY_THE_NEWESTT,
    MARGIN_PERCENT,
    MARGIN_MIN_USD,
    EBAY_PRICE_STRATEGY,
    EBAY_MIN_VALID_PRICE,
    EBAY_DYNAMIC_THRESHOLD_PERCENT,
    EbayPriceStrategy,
    DB_BATCH_SIZE,
    DB_MAX_CONCURRENT_BATCHES,
)
from src.stages.formulas import calculate_max_buy_price
import asyncio
import time

# Настройка логирования
logger = logging.getLogger(__name__)

# Путь к файлу прокси (относительно модуля)
PROXIES_FILE = Path(__file__).parent.parent / "proxies.txt"

# Пути для автодеплоя
SERVERS_YAML = Path(__file__).parent.parent / "servers.yaml"
CONTAINER_PATH = Path(__file__).parent.parent / "container"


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
        self._ebay_pool: Optional[asyncpg.Pool] = None
        self._ebay_pool_lock: Optional[asyncio.Lock] = None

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

    async def _get_ebay_pool(self) -> asyncpg.Pool:
        """
        Получение connection pool для ebay_the_newestt.

        Конфигурация: src/config.py (EBAY_THE_NEWESTT)
        Защита от race condition через asyncio.Lock.

        Returns:
            asyncpg.Pool для ebay_the_newestt
        """
        # Ленивая инициализация Lock
        if self._ebay_pool_lock is None:
            self._ebay_pool_lock = asyncio.Lock()

        # Double-checked locking
        if self._ebay_pool is not None:
            return self._ebay_pool

        async with self._ebay_pool_lock:
            if self._ebay_pool is None:
                self._ebay_pool = await asyncpg.create_pool(
                    host=EBAY_THE_NEWESTT.host,
                    port=EBAY_THE_NEWESTT.port,
                    database=EBAY_THE_NEWESTT.database,
                    user=EBAY_THE_NEWESTT.user,
                    password=EBAY_THE_NEWESTT.password,
                    min_size=EBAY_THE_NEWESTT.min_size,
                    max_size=EBAY_THE_NEWESTT.max_size,
                )
                logger.info(f"Connected to ebay_the_newestt: {EBAY_THE_NEWESTT.dsn}")
            return self._ebay_pool

    async def close(self) -> None:
        """Закрытие всех соединений."""
        if self._zamer_pool is not None:
            self._zamer_pool.terminate()
            self._zamer_pool = None
        if self._ebay_pool is not None:
            self._ebay_pool.terminate()
            self._ebay_pool = None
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

    # ========================================
    # eBay prices (pre-filtering)
    # ========================================

    async def get_ebay_prices_batch(
        self, articles: List[str]
    ) -> Dict[str, List[Decimal]]:
        """
        Загрузка цен eBay для списка артикулов.

        SQL запрос использует GIN индекс на articles для эффективного поиска.

        Args:
            articles: Список артикулов

        Returns:
            Dict[articulum] -> List[total_price] (все цены для артикула)
        """
        if not articles:
            return {}

        pool = await self._get_ebay_pool()

        rows = await pool.fetch(
            """
            SELECT
                unnest(articles) as article,
                total_price
            FROM items
            WHERE is_active = true
              AND articles && $1::varchar[]
              AND total_price IS NOT NULL
            ORDER BY article, total_price
            """,
            articles,
        )

        # Группировка цен по артикулам
        result: Dict[str, List[Decimal]] = {art: [] for art in articles}
        for row in rows:
            article = row["article"]
            if article in result:
                result[article].append(Decimal(str(row["total_price"])))

        # Логирование (минимальное — только сводка)
        articles_with_prices = sum(1 for prices in result.values() if prices)
        total_prices = sum(len(prices) for prices in result.values())
        logger.info(
            f"[eBay PRICES] Loaded {total_prices} prices for "
            f"{articles_with_prices}/{len(articles)} articles"
        )

        return result

    # ========================================
    # Batched DB Loading (performance optimization)
    # ========================================

    async def _load_data_for_chunk(
        self,
        chunk: List[str],
    ) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, List[Decimal]], Dict[str, List[Listing]]]:
        """
        Параллельная загрузка из 3 БД для одного chunk артикулов.

        Args:
            chunk: Список артикулов (обычно 20-30 штук)

        Returns:
            Tuple из 3 словарей:
            - zamer_data: Dict[articulum] -> List[{avito_item_id, price}]
            - ebay_prices: Dict[articulum] -> List[Decimal]
            - cached_data: Dict[articulum] -> List[Listing]
        """
        return await asyncio.gather(
            self.query_zamer_sys_batch_with_prices(chunk),
            self.get_ebay_prices_batch(chunk),
            Database.get_cached_listings_batch(chunk),
        )

    async def _load_all_data_batched(
        self,
        articles: List[str],
        batch_size: int = DB_BATCH_SIZE,
        max_concurrent: int = DB_MAX_CONCURRENT_BATCHES,
    ) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, List[Decimal]], Dict[str, List[Listing]]]:
        """@alg: avito-parser/load-data-from-databases
        Загрузка данных батчами с ограничением параллельности.

        Алгоритм:
        1. Разбить articles на chunks по batch_size
        2. Запустить chunks параллельно (max_concurrent через Semaphore)
        3. Для каждого chunk — 3 запроса параллельно (zamer, ebay, cache)
        4. Объединить результаты

        Args:
            articles: Полный список артикулов
            batch_size: Размер одного batch (по умолчанию из конфига)
            max_concurrent: Максимум параллельных batches (по умолчанию из конфига)

        Returns:
            Tuple из 3 объединённых словарей
        """
        if not articles:
            return {}, {}, {}

        # Разбиение на chunks
        chunks = [articles[i:i + batch_size] for i in range(0, len(articles), batch_size)]

        # Явный вывод в консоль для отладки
        batch_info = f"[BATCHED LOAD] {len(articles)} articles -> {len(chunks)} batches (size={batch_size}, concurrent={max_concurrent})"
        print(batch_info)
        logger.info(batch_info)

        load_start = time.time()

        # Semaphore для ограничения параллельности
        semaphore = asyncio.Semaphore(max_concurrent)

        async def process_chunk(chunk_idx: int, chunk: List[str]):
            async with semaphore:
                start = time.time()
                result = await self._load_data_for_chunk(chunk)
                elapsed = time.time() - start
                logger.debug(f"[BATCHED LOAD] Batch {chunk_idx + 1}/{len(chunks)}: {len(chunk)} articles in {elapsed:.1f}s")
                return result

        # Запуск всех chunks параллельно
        results = await asyncio.gather(*[
            process_chunk(idx, chunk) for idx, chunk in enumerate(chunks)
        ])

        # Объединение результатов
        zamer_data: Dict[str, List[Dict[str, Any]]] = {}
        ebay_prices: Dict[str, List[Decimal]] = {}
        cached_data: Dict[str, List[Listing]] = {}

        for zamer, ebay, cached in results:
            zamer_data.update(zamer)
            ebay_prices.update(ebay)
            cached_data.update(cached)

        load_elapsed = time.time() - load_start
        complete_info = f"[BATCHED LOAD] Complete in {load_elapsed:.1f}s: {len(zamer_data)} zamer, {len(ebay_prices)} ebay, {len(cached_data)} cached"
        print(complete_info)
        logger.info(complete_info)

        return zamer_data, ebay_prices, cached_data

    def _calculate_ebay_price_for_article(
        self,
        prices: List[Decimal],
        strategy: Optional[EbayPriceStrategy] = None,
        min_valid_price: Optional[float] = None,
        dynamic_threshold_pct: Optional[float] = None,
    ) -> Optional[Decimal]:
        """@alg: avito-parser/calculate-ebay-prices
        Рассчитать цену eBay для артикула по выбранной стратегии.

        Три стратегии:
        - MIN: минимальная цена (консервативно)
        - AVG: средняя цена
        - DYNAMIC: средняя × (1 + threshold%)

        Args:
            prices: Список total_price всех товаров eBay для артикула
            strategy: Стратегия (из конфига если None)
            min_valid_price: Минимум для фильтра мусора (из конфига если None)
            dynamic_threshold_pct: Процент для dynamic (из конфига если None)

        Returns:
            Рассчитанная цена или None если нет валидных товаров
        """
        if not prices:
            return None

        # Параметры из конфига если не переданы
        strat = strategy if strategy is not None else EBAY_PRICE_STRATEGY
        min_price = min_valid_price if min_valid_price is not None else EBAY_MIN_VALID_PRICE
        threshold = dynamic_threshold_pct if dynamic_threshold_pct is not None else EBAY_DYNAMIC_THRESHOLD_PERCENT

        # Фильтр мусора (< абсолютного минимума)
        valid_prices = [p for p in prices if p >= Decimal(str(min_price))]
        if not valid_prices:
            return None

        # Применяем стратегию
        if strat == EbayPriceStrategy.MIN:
            return min(valid_prices)

        elif strat == EbayPriceStrategy.AVG:
            return sum(valid_prices) / len(valid_prices)

        elif strat == EbayPriceStrategy.DYNAMIC:
            avg = sum(valid_prices) / len(valid_prices)
            multiplier = Decimal(str(1 + threshold / 100))
            return avg * multiplier

        else:
            raise ValueError(f"Unknown strategy: {strat}")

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

        return calculate_max_buy_price(
            avito_price_usd=avito_price_usd,
            margin_percent=Decimal(str(pct)),
            margin_min_usd=Decimal(str(min_usd)),
        )

    async def _filter_listings_by_price(
        self,
        items_with_prices: List[Dict[str, Any]],
        ebay_price: Decimal,
        articulum: str,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
    ) -> tuple[List[str], int, int, int]:
        """@alg: avito-parser/pre-filter-by-price
        Фильтрация объявлений по экономической выгодности.

        Args:
            items_with_prices: Список {avito_item_id, price (RUB или None)}
            ebay_price: Рассчитанная цена eBay для ЭТОГО артикула в USD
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
                # Ошибка конвертации → пропускаем объявление (консервативно)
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
            if ebay_price <= max_buy_price:
                passed_ids.append(avito_item_id)
            else:
                filtered_count += 1
                logger.debug(
                    f"[PRE-FILTER] {articulum}/{avito_item_id}: "
                    f"FILTERED (ebay=${ebay_price} > max=${max_buy_price})"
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
        """@alg: avito-parser/load-proxies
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
        """@alg: avito-parser/deploy-workers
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

    async def process_articles_with_cache(
        self,
        articles: List[str],
        poll_interval: int = 5,
        ebay_strategy: Optional[EbayPriceStrategy] = None,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
        enable_progress_bar: bool = False,
        log_callback: Optional[Any] = None,
        max_per_articulum: int = 0,
    ) -> Tuple[Dict[str, ArticleResult], PreFilterStats]:
        """@alg: avito-parser/start
        Обработка списка артикулов с кэшированием и pre-filtering по ценам eBay.

        Алгоритм:
        1. Параллельная загрузка из 3 БД: zamer_sys, ebay_the_newestt, validation_info
        2. Расчёт цены eBay для каждого артикула по стратегии
        3. Фильтрация объявлений Avito по экономической выгодности
        4. Сравнить с кэшем (listings)
        5. Если новых нет — вернуть из кэша
        6. Если есть новые — создать задачи, дождаться парсинга, вернуть всё

        Args:
            articles: Список артикулов
            poll_interval: Интервал проверки статусов (секунды)
            ebay_strategy: Стратегия расчёта цены eBay (из конфига если None)
            margin_percent: Процент маржи для расчёта (из конфига, по умолчанию 0.10)
            margin_min: Минимальная маржа в USD (из конфига, по умолчанию 20.0)

        Returns:
            Tuple[Dict[articulum] → ArticleResult, PreFilterStats]
        """
        if not articles:
            return {}, PreFilterStats()

        # Автодеплой воркеров (каждый запуск)
        deployed = await self._ensure_workers_deployed()
        if deployed == 0:
            raise RuntimeError("Deployment failed: no servers available")

        # Пауза для инициализации воркеров (после docker compose up)
        await asyncio.sleep(3)

        # Автозагрузка прокси (удаляет старые, загружает новые)
        await self._reload_proxies()

        results: Dict[str, ArticleResult] = {}
        tasks_to_parse: List[TaskData] = []

        # Определяем стратегию (из параметра или конфига)
        strategy = ebay_strategy if ebay_strategy is not None else EBAY_PRICE_STRATEGY
        logger.info(f"Processing {len(articles)} articles with cache...")
        logger.info(f"[eBay PRICES] Strategy: {strategy.value}")

        # 1. Параллельная загрузка из 3 БД (батчами для производительности)
        zamer_data_with_prices, ebay_prices_raw, cached_data = await self._load_all_data_batched(
            articles,
            batch_size=DB_BATCH_SIZE,
            max_concurrent=DB_MAX_CONCURRENT_BATCHES,
        )

        # 2. Расчёт цены eBay для каждого артикула
        ebay_prices: Dict[str, Optional[Decimal]] = {}
        for articulum in articles:
            raw_prices = ebay_prices_raw.get(articulum, [])
            ebay_prices[articulum] = self._calculate_ebay_price_for_article(
                raw_prices,
                strategy=strategy
            )

        # Статистика по eBay ценам
        articles_with_ebay = sum(1 for p in ebay_prices.values() if p is not None)
        articles_no_ebay = len(articles) - articles_with_ebay
        logger.info(
            f"[eBay PRICES] Calculated: {articles_with_ebay} with prices, "
            f"{articles_no_ebay} without (will be skipped)"
        )

        # 3. Фильтрация объявлений Avito по цене eBay
        zamer_data: Dict[str, ZamerSysItems] = {}
        prefilter_stats = PreFilterStats()

        for articulum, items in zamer_data_with_prices.items():
            ebay_price = ebay_prices.get(articulum)
            items_count = len(items) if items else 0

            # Инициализируем статистику для артикула
            art_stats = ArticleFilterStats(
                articulum=articulum,
                before=items_count,
                ebay_price=float(ebay_price) if ebay_price else None,
            )
            prefilter_stats.total_before += items_count

            # Нет данных eBay — пропускаем весь артикул
            if ebay_price is None:
                prefilter_stats.filtered_no_ebay += items_count
                art_stats.after = 0
                zamer_data[articulum] = ZamerSysItems(passed=[])
                prefilter_stats.by_articulum[articulum] = art_stats
                logger.debug(f"[PRE-FILTER] {articulum}: SKIP (no eBay data)")
                continue

            # Фильтрация по цене
            passed_ids, filtered, null_count, conv_errors = await self._filter_listings_by_price(
                items_with_prices=items,
                ebay_price=ebay_price,
                articulum=articulum,
                margin_percent=margin_percent,
                margin_min=margin_min,
            )
            zamer_data[articulum] = ZamerSysItems(passed=passed_ids)

            # Обновляем статистику
            art_stats.after = len(passed_ids)
            art_stats.filtered_by_price = filtered
            art_stats.filtered_null_price = null_count
            art_stats.filtered_conv_error = conv_errors

            prefilter_stats.total_after += len(passed_ids)
            prefilter_stats.filtered_by_price += filtered
            prefilter_stats.filtered_null_price += null_count
            prefilter_stats.filtered_conv_error += conv_errors
            prefilter_stats.by_articulum[articulum] = art_stats

        logger.info(
            f"[PRE-FILTER] Summary: {prefilter_stats.total_after} passed, "
            f"{prefilter_stats.filtered_by_price} filtered, {prefilter_stats.filtered_no_ebay} no_ebay, "
            f"{prefilter_stats.filtered_null_price} null_avito, {prefilter_stats.filtered_conv_error} conv_errors"
        )

        # 3. Для каждого артикула — сравнение с кэшем
        for articulum in articles:
            zamer_items = zamer_data.get(articulum, ZamerSysItems())
            all_avito_ids = set(zamer_items.passed)  # прошедшие валидацию (AI приоритет)

            # Получить кэшированные из batch результата
            cached_listings = cached_data.get(articulum, [])
            cached_avito_ids = {listing.avito_item_id for listing in cached_listings}

            # Найти новые
            new_avito_ids = all_avito_ids - cached_avito_ids

            # Подсчитать PASSED в кэше (removed не считаем!)
            ok_in_cache = sum(1 for l in cached_listings if l.validation_status.value == "passed")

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
                # Применить лимит на количество объявлений
                new_ids_list = list(new_avito_ids)

                if max_per_articulum > 0:
                    need_to_parse = max(0, max_per_articulum - ok_in_cache)

                    if need_to_parse == 0:
                        # Лимит достигнут за счёт кэша — возвращаем кэш как результат
                        results[articulum] = ArticleResult(
                            articulum=articulum,
                            listings=cached_listings,
                            from_cache=len(cached_listings),
                            newly_parsed=0,
                        )
                        logger.info(
                            f"  {articulum}: лимит {max_per_articulum} достигнут, "
                            f"в кэше {ok_in_cache} ok, пропускаем {len(new_avito_ids)} новых"
                        )
                        continue  # Следующий артикул

                    if len(new_ids_list) > need_to_parse:
                        # Выбираем случайные до лимита
                        new_ids_list = random.sample(new_ids_list, need_to_parse)
                        logger.info(
                            f"  {articulum}: лимит {max_per_articulum}, "
                            f"в кэше {ok_in_cache} ok, парсим {need_to_parse} из {len(new_avito_ids)} новых"
                        )

                # Создать tasks для выбранных
                for avito_id in new_ids_list:
                    tasks_to_parse.append(TaskData(
                        articulum=articulum,
                        avito_item_id=avito_id,
                    ))

                # Запомнить для объединения после парсинга
                results[articulum] = ArticleResult(
                    articulum=articulum,
                    cached_listings=cached_listings,
                    pending_ids=new_ids_list,
                    from_cache=len(cached_listings),
                )
                logger.info(
                    f"Articulum {articulum}: {len(cached_listings)} cached, "
                    f"{len(new_ids_list)} to parse"
                )

        # 4. Создать задачи для парсинга
        if tasks_to_parse:
            created = await Database.create_tasks_bulk(tasks_to_parse)
            logger.info(f"Created {created} tasks for new listings")

            # 5. Дождаться завершения
            pending_ids = [t.avito_item_id for t in tasks_to_parse]
            final_statuses = await self.wait_for_tasks_completion(
                pending_ids,
                poll_interval=poll_interval,
                enable_progress_bar=enable_progress_bar,
                log_callback=log_callback,
            )

            # 6. Получить новые спарсенные данные
            for articulum, result in results.items():
                if result.pending_ids:
                    new_listings = await Database.get_listings_by_avito_ids(result.pending_ids)
                    result.listings = result.cached_listings + new_listings
                    result.newly_parsed = len(new_listings)

                    # Посчитать метрики: failed, removed, pending отдельно
                    for avito_id in result.pending_ids:
                        status = final_statuses.get(avito_id, "unknown")
                        if status == "failed":
                            result.failed += 1
                        elif status == "removed":
                            result.removed += 1
                        elif status in ("timeout", "pending", "unknown"):
                            result.pending += 1

                    logger.info(
                        f"Articulum {articulum}: final {len(result.listings)} "
                        f"({result.from_cache} cache + {result.newly_parsed} new, "
                        f"removed={result.removed}, failed={result.failed}, pending={result.pending})"
                    )

        return results, prefilter_stats

    async def wait_for_tasks_completion(
        self,
        avito_ids: List[str],
        poll_interval: int = 5,
        enable_progress_bar: bool = False,
        log_callback: Optional[Any] = None,
        inactivity_timeout: int = 300,
    ) -> Dict[str, str]:
        """@alg: avito-parser/wait-for-completion
        Ожидание завершения парсинга задач.

        Args:
            avito_ids: Список avito_item_id для отслеживания
            poll_interval: Интервал проверки статусов
            enable_progress_bar: Включить tqdm progress bar
            log_callback: Функция для вывода логов (обычно tqdm.write)
            inactivity_timeout: Таймаут по неактивности (если нет прогресса N секунд — выход)

        Returns:
            Dict[avito_item_id] → final_status (completed, failed, removed, timeout)
        """
        if not avito_ids:
            return {}

        start_time = time.time()
        pending_ids = set(avito_ids)
        final_statuses: Dict[str, str] = {}
        last_progress_time = time.time()
        last_done_count = 0

        logger.info(f"Waiting for {len(avito_ids)} tasks (inactivity_timeout={inactivity_timeout}s)...")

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

                # Вычислить прогресс
                done = len(avito_ids) - len(pending_ids)

                # Обновление progress bar (ВСЕГДА, включая финальное состояние перед break)
                ok_count = sum(1 for s in final_statuses.values() if s == "completed")
                removed_count = sum(1 for s in final_statuses.values() if s == "removed")
                fail_count = sum(1 for s in final_statuses.values() if s == "failed")

                if pbar:
                    pbar.n = done
                    pbar.set_postfix(ok=ok_count, removed=removed_count, fail=fail_count)
                    pbar.refresh()
                else:
                    elapsed = time.time() - start_time
                    logger.info(f"Parsing progress: {done}/{len(avito_ids)} done ({len(pending_ids)} pending) [{elapsed:.0f}s]")

                if not pending_ids:
                    break

                # Проверить таймаут по неактивности
                if done > last_done_count:
                    # Есть прогресс — сбрасываем таймер
                    last_progress_time = time.time()
                    last_done_count = done
                else:
                    # Нет прогресса — проверяем таймаут
                    inactive_seconds = time.time() - last_progress_time
                    if inactive_seconds > inactivity_timeout:
                        elapsed = time.time() - start_time
                        msg = f"No progress for {inactive_seconds:.0f}s (total {elapsed:.0f}s), {len(pending_ids)} tasks still pending"
                        logger.warning(msg)
                        if pbar and log_callback:
                            log_callback(msg)
                        for avito_id in pending_ids:
                            final_statuses[avito_id] = "timeout"
                        break

                await asyncio.sleep(poll_interval)

        finally:
            if pbar:
                pbar.close()

        completed = sum(1 for s in final_statuses.values() if s == "completed")
        failed = sum(1 for s in final_statuses.values() if s == "failed")
        removed = sum(1 for s in final_statuses.values() if s == "removed")
        pending = sum(1 for s in final_statuses.values() if s in ("timeout", "pending"))
        elapsed = time.time() - start_time

        # Финальный отчёт
        if log_callback:
            from datetime import datetime
            timestamp = datetime.now().strftime("%H:%M:%S")
            log_callback(f"[{timestamp}] [AVITO] Parsing complete: {len(avito_ids)} tasks")
            log_callback(f"  Успешно: {completed}, Удалено: {removed}, Ошибок: {failed}, В работе: {pending}")
        else:
            logger.info(
                f"Parsing done: {completed} success, {failed} failed, {removed} removed [{elapsed:.0f}s]"
            )

        return final_statuses
