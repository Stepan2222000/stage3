"""
Модуль Avito Parser — основная логика (LOCAL режим).

Tasks 3.10-3.16: получение объявлений, pre-filtering, парсинг, сбор результатов.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Set, Tuple

from src.db.connection import get_zamer_db_pool, get_validation_db_pool
from src.db.queries import PASSED_LISTINGS_CTE
from src.kb_check.calculations import calculate_max_buy_price
from src.currency.exchange import get_exchange_client

from .models import ArticleInput, AvitoParseResult

logger = logging.getLogger(__name__)


# =============================================================================
# Модели данных (inline, без отдельных файлов)
# =============================================================================


@dataclass
class ZamerListing:
    """Объявление из zamer_sys (грязные данные, первичный фильтр)."""
    avito_item_id: str
    articulum: str
    price_rub: int


@dataclass
class FilteredItem:
    """Отфильтрованное pre-filtering объявление."""
    avito_item_id: str
    articulum: str
    reason: str = "price_too_low"
    ebay_price_usd: Decimal = Decimal("0")
    avito_price_rub: int = 0
    max_buy_usd: Decimal = Decimal("0")


@dataclass
class ParseStats:
    """Статистика парсинга."""
    total: int = 0
    completed: int = 0
    failed: int = 0
    from_cache: int = 0


# =============================================================================
# Task 3.11: Получение объявлений из zamer_sys
# =============================================================================


async def fetch_from_zamer(
    articles: List[str],
    max_retries: int = 3,
) -> Dict[str, List[ZamerListing]]:
    """@alg: avito-parser/fetch-from-zamer

    Получить объявления из внешней БД zamer_sys.

    Логика AI/mechanical приоритета:
    - AI passed → берём
    - AI failed → НЕ берём
    - Только mechanical passed → берём
    """
    if not articles:
        return {}

    for attempt in range(max_retries):
        try:
            pool = await get_zamer_db_pool()
            query = (
                PASSED_LISTINGS_CTE
                + "SELECT avito_item_id, articulum, price FROM all_passed WHERE articulum = ANY($1)"
            )

            async with pool.acquire() as conn:
                rows = await conn.fetch(query, articles)

            result: Dict[str, List[ZamerListing]] = {a: [] for a in articles}
            for row in rows:
                art = row["articulum"]
                if art in result:
                    result[art].append(ZamerListing(
                        avito_item_id=str(row["avito_item_id"]),
                        articulum=art,
                        price_rub=int(row["price"]) if row["price"] else 0,
                    ))

            total = sum(len(v) for v in result.values())
            logger.info(f"zamer_sys: {total} объявлений для {len(articles)} артикулов")
            return result

        except Exception as e:
            if attempt < max_retries - 1:
                delay = 2 ** attempt
                logger.warning(f"zamer_sys ошибка (попытка {attempt + 1}): {e}, повтор через {delay}s")
                await asyncio.sleep(delay)
            else:
                raise RuntimeError(f"zamer_sys недоступен: {e}")

    return {}


# =============================================================================
# Task 3.12: Pre-filtering по экономике
# =============================================================================


async def pre_filter(
    listings: Dict[str, List[ZamerListing]],
    articles: List[ArticleInput],
) -> Tuple[Dict[str, List[ZamerListing]], Dict[str, List[FilteredItem]]]:
    """@alg: avito-parser/pre-filter

    Отсеивание невыгодных объявлений ДО парсинга.

    Формула: max_buy = price_avito - delivery - margin
    Если ebay_price > max_buy → объявление невыгодно.
    """
    if not listings:
        return {}, {}

    # Получаем курс валют
    exchange = get_exchange_client()
    rate = await exchange.get_usd_rub_rate()
    if not rate:
        logger.warning("Курс валют недоступен, используем 90 RUB/USD")
        rate = Decimal("90")

    # Маппинг articulum → ArticleInput для быстрого доступа
    article_map = {a.articulum: a for a in articles}

    passed: Dict[str, List[ZamerListing]] = {}
    filtered: Dict[str, List[FilteredItem]] = {}

    for articulum, items in listings.items():
        art_input = article_map.get(articulum)
        if not art_input:
            passed[articulum] = items
            continue

        ebay_price_usd = art_input.ebay_price_usd
        weight_kg = art_input.weight_kg

        passed[articulum] = []
        filtered[articulum] = []

        for item in items:
            # Если цена неизвестна (0) — пропускаем pre-filter,
            # объявление пойдёт на парсинг для получения актуальной цены
            if item.price_rub == 0:
                passed[articulum].append(item)
                logger.debug(f"[{articulum}] {item.avito_item_id}: SKIP (цена=0)")
                continue

            # Конвертируем цену Avito в USD
            avito_price_usd = Decimal(item.price_rub) / rate

            # Рассчитываем max_buy
            max_buy, delivery, margin = calculate_max_buy_price(avito_price_usd, weight_kg)

            # Детальное логирование
            if ebay_price_usd > max_buy:
                # Невыгодно
                filtered[articulum].append(FilteredItem(
                    avito_item_id=item.avito_item_id,
                    articulum=articulum,
                    ebay_price_usd=ebay_price_usd,
                    avito_price_rub=item.price_rub,
                    max_buy_usd=max_buy,
                ))
                logger.info(
                    f"[{articulum}] FILTERED: eBay=${ebay_price_usd:.0f} > max=${max_buy:.0f} "
                    f"(avito={item.price_rub}₽/${avito_price_usd:.0f}, delivery=${delivery:.0f}, margin=${margin:.0f})"
                )
            else:
                passed[articulum].append(item)
                logger.info(
                    f"[{articulum}] PASSED: eBay=${ebay_price_usd:.0f} <= max=${max_buy:.0f} "
                    f"(avito={item.price_rub}₽/${avito_price_usd:.0f}, delivery=${delivery:.0f}, margin=${margin:.0f})"
                )

    # Статистика
    total_passed = sum(len(v) for v in passed.values())
    total_filtered = sum(len(v) for v in filtered.values())
    logger.info(f"pre-filter: прошло {total_passed}, отфильтровано {total_filtered}")

    return passed, filtered


async def save_filter_results(filtered: Dict[str, List[FilteredItem]]) -> None:
    """Сохранение результатов pre-filtering в БД."""
    items = [item for items in filtered.values() for item in items]
    if not items:
        return

    pool = await get_validation_db_pool()

    query = """
        INSERT INTO kb.pre_filter_results
            (avito_item_id, articulum, reason, ebay_price_usd, avito_price_rub, calculated_max_buy)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (avito_item_id, articulum) DO UPDATE SET
            reason = EXCLUDED.reason,
            ebay_price_usd = EXCLUDED.ebay_price_usd,
            avito_price_rub = EXCLUDED.avito_price_rub,
            calculated_max_buy = EXCLUDED.calculated_max_buy,
            filtered_at = NOW()
    """

    async with pool.acquire() as conn:
        await conn.executemany(query, [
            (i.avito_item_id, i.articulum, i.reason, i.ebay_price_usd, i.avito_price_rub, i.max_buy_usd)
            for i in items
        ])

    logger.info(f"pre-filter: сохранено {len(items)} записей")


# =============================================================================
# Task 3.13: Проверка кэша и создание задач
# =============================================================================


async def check_cache_and_create_tasks(
    listings: Dict[str, List[ZamerListing]],
) -> Tuple[int, Set[str]]:
    """@alg: avito-parser/prepare-tasks

    Проверка кэша и создание задач на парсинг.

    Returns:
        (tasks_created, cached_ids): количество созданных задач, set кэшированных avito_item_id
    """
    all_ids = {item.avito_item_id for items in listings.values() for item in items}
    if not all_ids:
        return 0, set()

    pool = await get_validation_db_pool()

    # Проверяем что уже есть в кэше
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT avito_item_id FROM image_scraper.listings WHERE avito_item_id = ANY($1)",
            list(all_ids),
        )
        cached_ids = {row["avito_item_id"] for row in rows}

    need_parsing = all_ids - cached_ids
    if not need_parsing:
        logger.info(f"Все {len(cached_ids)} объявлений в кэше")
        return 0, cached_ids

    # Очистка ВСЕХ устаревших задач (> 1 час) перед созданием новых
    # Это предотвращает накопление "мусорных" задач от предыдущих запусков
    async with pool.acquire() as conn:
        result = await conn.execute("""
            DELETE FROM image_scraper.tasks
            WHERE status IN ('pending', 'failed')
            AND created_at < NOW() - INTERVAL '1 hour'
        """)
        if result != "DELETE 0":
            deleted_count = int(result.split()[-1]) if result.startswith("DELETE") else 0
            if deleted_count > 0:
                logger.info(f"Очищено {deleted_count} устаревших задач")

    # Сброс зависших прокси (is_in_use=true от предыдущих запусков)
    async with pool.acquire() as conn:
        result = await conn.execute("""
            UPDATE image_scraper.proxies
            SET is_in_use = false
            WHERE is_in_use = true
        """)
        if result != "UPDATE 0":
            released = int(result.split()[-1]) if result.startswith("UPDATE") else 0
            if released > 0:
                logger.info(f"Освобождено {released} зависших прокси")

    # Удаляем pending/failed задачи для текущих avito_item_id (могут быть свежие дубли)
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM image_scraper.tasks WHERE avito_item_id = ANY($1) AND status IN ('pending', 'failed')",
            list(need_parsing),
        )

    # Создаём новые задачи
    # Собираем пары (avito_item_id, articulum) для вставки
    tasks_to_create = []
    for items in listings.values():
        for item in items:
            if item.avito_item_id in need_parsing:
                tasks_to_create.append((item.avito_item_id, item.articulum))

    if tasks_to_create:
        async with pool.acquire() as conn:
            await conn.executemany(
                "INSERT INTO image_scraper.tasks (avito_item_id, articulum, status) VALUES ($1, $2, 'pending') ON CONFLICT DO NOTHING",
                tasks_to_create,
            )

    logger.info(f"Создано {len(tasks_to_create)} задач, в кэше {len(cached_ids)}")
    return len(tasks_to_create), cached_ids


# =============================================================================
# Task 3.14: Парсинг (SSH деплой)
# =============================================================================


async def run_parsing() -> ParseStats:
    """Запуск парсинга на удалённых серверах.

    Делегирует в ssh_deployer.SSHDeployer.deploy_and_run()
    где находится маркер @alg: avito-parser/run-parsing
    """
    from .ssh_deployer import SSHDeployer

    deployer = SSHDeployer()
    return await deployer.deploy_and_run()


async def wait_for_parsing_completion(poll_interval: int = 5) -> ParseStats:
    """Ожидание завершения парсинга (polling БД).

    Использует Rich Progress Bar если доступен, иначе — fallback логирование
    (только при изменении состояния, без спама одинаковых строк).
    """
    from .progress import ParsingProgress

    pool = await get_validation_db_pool()
    progress = ParsingProgress()
    prev_state = None  # Для fallback логирования

    with progress.track("Парсинг Avito"):
        while True:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("""
                    SELECT
                        COUNT(*) FILTER (WHERE status = 'pending') as pending,
                        COUNT(*) FILTER (WHERE status = 'processing') as processing,
                        COUNT(*) FILTER (WHERE status = 'completed') as completed,
                        COUNT(*) FILTER (WHERE status = 'failed') as failed
                    FROM image_scraper.tasks
                    WHERE created_at > NOW() - INTERVAL '1 hour'
                """)

            pending = row["pending"]
            processing = row["processing"]
            completed = row["completed"]
            failed = row["failed"]
            total = pending + processing + completed + failed

            if progress.is_available():
                # Rich прогресс-бар — обновляем без логов
                progress.update(total, completed, processing, failed)
            else:
                # Fallback: логируем ТОЛЬКО при изменении состояния
                state = (pending, processing, completed, failed)
                if state != prev_state and total > 0:
                    pct = 100 * completed // total if total > 0 else 0
                    logger.info(
                        f"Парсинг: {completed}/{total} ({pct}%) | "
                        f"pending={pending} processing={processing} failed={failed}"
                    )
                    prev_state = state

            if pending == 0 and processing == 0:
                return ParseStats(
                    total=total,
                    completed=completed,
                    failed=failed,
                )

            await asyncio.sleep(poll_interval)


# =============================================================================
# Task 3.15: Сбор результатов
# =============================================================================


async def collect_results(
    articles: List[str],
    cached_ids: Set[str],
    filtered: Dict[str, List[FilteredItem]],
) -> Dict[str, AvitoParseResult]:
    """@alg: avito-parser/collect-results

    Сбор результатов из БД.

    Загружаем:
    - listings с characteristics (JSONB)
    - images для каждого listing
    """
    from src.avito.container.app.models import Listing, Image

    pool = await get_validation_db_pool()

    # Получаем все listings для артикулов (включая characteristics)
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT l.*, t.articulum
            FROM image_scraper.listings l
            JOIN image_scraper.tasks t ON l.task_id = t.id
            WHERE t.articulum = ANY($1)
        """, articles)

    # Группируем по артикулу
    result: Dict[str, AvitoParseResult] = {a: AvitoParseResult(articulum=a) for a in articles}

    # Собираем listing_ids для загрузки images
    listing_ids = [row["id"] for row in rows]

    # Загружаем images для всех listings
    images_map: Dict[int, List[Image]] = {}
    if listing_ids:
        async with pool.acquire() as conn:
            image_rows = await conn.fetch("""
                SELECT * FROM image_scraper.images
                WHERE listing_id = ANY($1)
                ORDER BY listing_id, image_order
            """, listing_ids)

        for img_row in image_rows:
            lid = img_row["listing_id"]
            if lid not in images_map:
                images_map[lid] = []
            images_map[lid].append(Image.from_row(dict(img_row)))

    # Подсчёт статистики задач
    async with pool.acquire() as conn:
        stats_rows = await conn.fetch("""
            SELECT articulum, status, COUNT(*) as cnt
            FROM image_scraper.tasks
            WHERE articulum = ANY($1)
            GROUP BY articulum, status
        """, articles)

    stats_map: Dict[str, Dict[str, int]] = {}
    for row in stats_rows:
        art = row["articulum"]
        if art not in stats_map:
            stats_map[art] = {}
        stats_map[art][row["status"]] = row["cnt"]

    for row in rows:
        art = row["articulum"]
        if art in result:
            # Используем from_row для корректного парсинга characteristics
            listing = Listing.from_row(dict(row))
            # Добавляем images
            listing.images = images_map.get(row["id"], [])
            result[art].listings.append(listing)

    # Заполняем статистику
    for art, res in result.items():
        stats = stats_map.get(art, {})
        res.newly_parsed = stats.get("completed", 0)
        res.failed = stats.get("failed", 0)
        res.from_cache = len([l for l in res.listings if l.avito_item_id in cached_ids])
        res.filtered = len(filtered.get(art, []))

    return result


# =============================================================================
# Task 3.10, 3.16: Главная точка входа и exit
# =============================================================================


async def parse_articles_batch(
    articles: List[ArticleInput],
) -> Dict[str, AvitoParseResult]:
    """@alg: avito-parser/start

    Точка входа модуля Avito Parser.

    Этапы:
    1. Получение объявлений из zamer_sys (3.11)
    2. Pre-filtering по экономике (3.12)
    3. Проверка кэша, создание tasks (3.13)
    4. Деплой и парсинг (3.14)
    5. Сбор результатов (3.15)
    6. Возврат результатов (3.16)
    """
    if not articles:
        return {}

    article_names = [a.articulum for a in articles]
    logger.info(f"Avito Parser: начало ({len(articles)} артикулов)")

    # 3.11: Получение из zamer_sys
    zamer_listings = await fetch_from_zamer(article_names)

    if not any(zamer_listings.values()):
        logger.info("Avito Parser: нет объявлений в zamer_sys")
        return {a.articulum: AvitoParseResult(articulum=a.articulum) for a in articles}

    # 3.12: Pre-filtering
    passed, filtered = await pre_filter(zamer_listings, articles)
    await save_filter_results(filtered)

    # 3.13: Проверка кэша, создание tasks
    tasks_created, cached_ids = await check_cache_and_create_tasks(passed)

    # 3.14: Парсинг (если есть новые задачи)
    if tasks_created > 0:
        try:
            await run_parsing()
        except Exception as e:
            logger.error(f"Ошибка парсинга: {e}")
            # Продолжаем — соберём что есть

        await wait_for_parsing_completion()
    else:
        logger.info("Все объявления в кэше, парсинг не нужен")

    # 3.15: Сбор результатов
    results = await collect_results(article_names, cached_ids, filtered)

    # @alg: avito-parser/exit-results (Task 3.16)
    # Возврат результатов в Orchestrator
    total = sum(r.total for r in results.values())
    logger.info(f"Avito Parser: завершено ({total} объявлений)")

    return results
