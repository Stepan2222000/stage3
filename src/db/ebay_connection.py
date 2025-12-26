"""
Подключение к базе данных eBay парсера.

База: ebay_the_newestt на 81.30.105.134:6432
"""
import asyncio
import os
from decimal import Decimal
from typing import Optional

import asyncpg
import structlog

from .queries import PASSED_ARTICULS_CTE, PASSED_LISTINGS_COUNT_CTE

log = structlog.get_logger(__name__)

# Конфигурация eBay БД
EBAY_DB_CONFIG = {
    'host': os.getenv('EBAY_DB_HOST', '81.30.105.134'),
    'port': int(os.getenv('EBAY_DB_PORT', '6432')),
    'database': os.getenv('EBAY_DB_NAME', 'ebay_the_newestt'),
    'user': os.getenv('EBAY_DB_USER', 'admin'),
    'password': os.getenv('EBAY_DB_PASSWORD', 'Password123'),
}

# Конфигурация Avito БД (zamer_sys)
AVITO_DB_CONFIG = {
    'host': os.getenv('AVITO_DB_HOST', '81.30.105.134'),
    'port': int(os.getenv('AVITO_DB_PORT', '5419')),
    'database': os.getenv('AVITO_DB_NAME', 'zamer_sys'),
    'user': os.getenv('AVITO_DB_USER', 'admin'),
    'password': os.getenv('AVITO_DB_PASSWORD', 'Password123'),
}

_ebay_pool: Optional[asyncpg.Pool] = None
_avito_pool: Optional[asyncpg.Pool] = None
_ebay_pool_lock: Optional[asyncio.Lock] = None
_avito_pool_lock: Optional[asyncio.Lock] = None


async def get_ebay_pool() -> asyncpg.Pool:
    """
    Получить пул соединений к eBay БД.
    Защита от race condition через asyncio.Lock.
    """
    global _ebay_pool, _ebay_pool_lock

    # Ленивая инициализация Lock
    if _ebay_pool_lock is None:
        _ebay_pool_lock = asyncio.Lock()

    # Double-checked locking
    if _ebay_pool is not None:
        return _ebay_pool

    async with _ebay_pool_lock:
        if _ebay_pool is None:
            _ebay_pool = await asyncpg.create_pool(
                **EBAY_DB_CONFIG,
                min_size=1,
                max_size=5,
                command_timeout=60,  # таймаут на SQL запросы
                max_inactive_connection_lifetime=60.0,  # автоудаление неактивных соединений
            )
            log.info("ebay_pool_created", database=EBAY_DB_CONFIG['database'])
        return _ebay_pool


async def get_avito_pool() -> asyncpg.Pool:
    """
    Получить пул соединений к Avito БД (zamer_sys).
    Защита от race condition через asyncio.Lock.
    """
    global _avito_pool, _avito_pool_lock

    # Ленивая инициализация Lock
    if _avito_pool_lock is None:
        _avito_pool_lock = asyncio.Lock()

    # Double-checked locking
    if _avito_pool is not None:
        return _avito_pool

    async with _avito_pool_lock:
        if _avito_pool is None:
            _avito_pool = await asyncpg.create_pool(
                **AVITO_DB_CONFIG,
                min_size=1,
                max_size=5,
            )
            log.info("avito_pool_created", database=AVITO_DB_CONFIG['database'])
        return _avito_pool


async def close_pools():
    """Закрыть все пулы соединений."""
    global _ebay_pool, _avito_pool, _ebay_pool_lock, _avito_pool_lock
    if _ebay_pool:
        await _ebay_pool.close()
        _ebay_pool = None
        _ebay_pool_lock = None
    if _avito_pool:
        await _avito_pool.close()
        _avito_pool = None
        _avito_pool_lock = None


async def get_available_articles() -> list[dict]:
    """
    Получить артикулы которые есть в обеих базах (eBay + Avito).

    ОПТИМИЗИРОВАНО: Использует GROUP BY вместо цикла.
    Было: ~4000 последовательных запросов (2 на артикул × 2000 артикулов)
    Стало: 4 запроса параллельно

    Returns:
        Список словарей: {article, ebay_count, avito_count}
        Отсортирован по ebay_count DESC
    """
    import asyncio

    ebay_pool = await get_ebay_pool()
    avito_pool = await get_avito_pool()

    log.info("loading_articles_start")

    # Параллельно получаем все данные за 4 запроса
    async def get_ebay_articles():
        """Все артикулы из eBay."""
        async with ebay_pool.acquire() as conn:
            return await conn.fetch('''
                SELECT DISTINCT unnest(articles) as article FROM items
            ''')

    async def get_ebay_counts():
        """Количество items для каждого артикула в eBay (GROUP BY)."""
        async with ebay_pool.acquire() as conn:
            return await conn.fetch('''
                SELECT article, COUNT(*) as cnt
                FROM (
                    SELECT unnest(articles) as article FROM items
                ) sub
                GROUP BY article
            ''')

    async def get_avito_articles():
        """Артикулы с прошедшими валидацию объявлениями (AI приоритет над mechanical)."""
        async with avito_pool.acquire() as conn:
            return await conn.fetch(
                PASSED_ARTICULS_CTE + """
                SELECT articulum FROM ai_passed
                UNION
                SELECT articulum FROM mech_only
                """
            )

    async def get_avito_counts():
        """Количество ПРОШЕДШИХ валидацию listings для каждого артикула (AI приоритет над mechanical)."""
        async with avito_pool.acquire() as conn:
            return await conn.fetch(
                PASSED_LISTINGS_COUNT_CTE + """
                SELECT articulum, COUNT(*) as cnt
                FROM all_passed
                GROUP BY articulum
                """
            )

    # Запускаем все 4 запроса параллельно
    ebay_rows, ebay_count_rows, avito_rows, avito_count_rows = await asyncio.gather(
        get_ebay_articles(),
        get_ebay_counts(),
        get_avito_articles(),
        get_avito_counts(),
    )

    log.info(
        "db_queries_complete",
        ebay_articles=len(ebay_rows),
        avito_articles=len(avito_rows),
    )

    # Строим словари counts
    ebay_counts = {r['article']: r['cnt'] for r in ebay_count_rows}
    avito_counts = {r['articulum']: r['cnt'] for r in avito_count_rows}

    # Множества артикулов
    ebay_articles = set(r['article'] for r in ebay_rows)
    avito_articles = set(r['articulum'] for r in avito_rows)

    # Пересечение
    common = ebay_articles & avito_articles

    # Формируем результат (без дополнительных запросов!)
    results = []
    for article in common:
        results.append({
            'article': article,
            'ebay_count': ebay_counts.get(article, 0),
            'avito_count': avito_counts.get(article, 0),
        })

    # Сортировка по количеству eBay items
    results.sort(key=lambda x: x['ebay_count'], reverse=True)

    log.info(
        "available_articles_found",
        count=len(results),
        total_ebay=sum(r['ebay_count'] for r in results),
    )

    return results


async def load_ebay_items(articles: list[str], limit: int = None) -> list[dict]:
    """
    Загрузить eBay items из БД по списку артикулов.

    Args:
        articles: Список артикулов для загрузки
        limit: Максимальное количество items (опционально)

    Returns:
        Список словарей с данными eBay items
    """
    ebay_pool = await get_ebay_pool()

    # Формируем условие WHERE для массива артикулов
    # articles && ARRAY['art1', 'art2'] — проверка пересечения массивов
    async with ebay_pool.acquire() as conn:
        query = '''
            SELECT
                i.id,
                i.ebay_item_id,
                i.title,
                i.description,
                i.price,
                i.shipping_price,
                i.total_price,
                i.condition,
                i.location,
                i.articles,
                s.seller_name
            FROM items i
            LEFT JOIN sellers s ON i.seller_id = s.id
            WHERE i.articles && $1::varchar[]
            ORDER BY i.id DESC
        '''
        if limit:
            query += f' LIMIT {limit}'

        rows = await conn.fetch(query, articles)

    items = []
    for r in rows:
        # Находим smart артикул (первый из пересечения)
        item_articles = r['articles'] or []
        smart = None
        for art in articles:
            if art in item_articles:
                smart = art
                break

        item = {
            'id': r['id'],
            'number': r['ebay_item_id'],
            'title': r['title'],
            'description': r['description'] or '',
            'price': float(r['total_price'] or r['price'] or 0),
            'price_without_delivery': float(r['price'] or 0),
            'delivery_price': float(r['shipping_price'] or 0),
            'condition': r['condition'] or 'New',
            'location': r['location'] or '',
            'seller': r['seller_name'] or '',
            'articles': item_articles,
            'matched_articles_from_db': [smart] if smart else [],
            'smart': smart,
        }
        items.append(item)

    log.info(
        "ebay_items_loaded",
        articles=articles,
        count=len(items),
        limit=limit,
    )

    return items


async def load_ebay_items_per_article(
    articles: list[str],
    items_per_article: int = 20,
    batch_size: int = 50,  # unused, kept for compatibility
) -> list[dict]:
    """
    Загрузить eBay items с лимитом на КАЖДЫЙ артикул.

    ОПТИМИЗИРОВАНО: Один запрос с LATERAL JOIN вместо N запросов.
    Было: 300 артикулов = 300 запросов (таймаут соединения)
    Стало: 300 артикулов = 1 запрос

    Args:
        articles: Список артикулов для загрузки
        items_per_article: Максимум items на каждый артикул
        batch_size: Не используется (для обратной совместимости)

    Returns:
        Список словарей с данными eBay items
    """
    if not articles:
        return []

    ebay_pool = await get_ebay_pool()

    log.debug(
        "loading_ebay_items_lateral",
        articles_count=len(articles),
        items_per_article=items_per_article,
    )

    # Один запрос с LATERAL JOIN: top N items для каждого артикула
    async with ebay_pool.acquire() as conn:
        rows = await conn.fetch('''
            SELECT sub.*
            FROM unnest($1::varchar[]) AS art(article)
            CROSS JOIN LATERAL (
                SELECT
                    i.id,
                    i.ebay_item_id,
                    i.title,
                    i.description,
                    i.price,
                    i.shipping_price,
                    i.total_price,
                    i.condition,
                    i.location,
                    i.articles,
                    s.seller_name,
                    art.article as matched_article
                FROM items i
                LEFT JOIN sellers s ON i.seller_id = s.id
                WHERE art.article = ANY(i.articles)
                ORDER BY i.id DESC
                LIMIT $2
            ) sub
        ''', articles, items_per_article)

    all_items = []
    for r in rows:
        item = {
            'id': r['id'],
            'number': r['ebay_item_id'],
            'title': r['title'],
            'description': r['description'] or '',
            'price': float(r['total_price'] or r['price'] or 0),
            'price_without_delivery': float(r['price'] or 0),
            'delivery_price': float(r['shipping_price'] or 0),
            'condition': r['condition'] or 'New',
            'location': r['location'] or '',
            'seller': r['seller_name'] or '',
            'articles': r['articles'] or [],
            'matched_articles_from_db': [r['matched_article']],
            'smart': r['matched_article'],
        }
        all_items.append(item)

    log.info(
        "ebay_items_loaded_per_article",
        articles_count=len(articles),
        items_per_article=items_per_article,
        total_items=len(all_items),
    )

    return all_items
