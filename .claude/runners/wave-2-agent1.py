#!/usr/bin/env python3
"""
Runner для тестирования Agent 1 (tasks 2.1-2.18) на РЕАЛЬНЫХ данных из БД.

Загружает данные из ebay_validation_info.image_scraper:
- listings — объявления Avito
- images — изображения (BYTEA)

Режимы запуска:
  python wave-2-agent1.py                         # Интерактивный режим
  python wave-2-agent1.py --count 3               # 3 артикула (со ВСЕМИ объявлениями)
  python wave-2-agent1.py --count all             # Все артикулы
  python wave-2-agent1.py --articulum A0009052504 # Конкретный артикул

ВАЖНО: --count это количество АРТИКУЛОВ, не объявлений!
Agent 1 работает с артикулами, каждый артикул содержит все свои объявления.

ПОДРОБНЫЙ ВЫВОД:
- Сохраняет JSON с полной информацией о каждом объявлении
- Сохраняет reference photos как файлы
- Показывает причины отклонения, типы фильтров, дубликаты
"""

import argparse
import asyncio
import hashlib
import json
import logging
import pickle
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import asyncpg

# Добавляем корень проекта в PYTHONPATH
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.models.base import ArticleResult, Image, Listing
from src.stages.agent1.classifier import classify_article, classify_batch, ClassificationResult

# Директория для результатов
RESULTS_DIR = project_root / "results"
RESULTS_DIR.mkdir(exist_ok=True)

# Директория для reference photos
PHOTOS_DIR = RESULTS_DIR / "reference_photos"
PHOTOS_DIR.mkdir(exist_ok=True)

# Директория для кэша изображений (147 MB — долго грузить каждый раз)
IMAGES_CACHE_DIR = project_root / ".cache" / "images"
IMAGES_CACHE_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("runner")

# Конфигурация БД
DB_CONFIG = {
    "host": "81.30.105.134",
    "port": 5401,
    "database": "ebay_validation_info",
    "user": "admin",
    "password": "Password123",
}

# Глобальный connection pool (инициализируется при первом использовании)
_db_pool: Optional[asyncpg.Pool] = None


def parse_characteristics(value: Union[str, Dict, None]) -> Dict[str, str]:
    """Парсит characteristics из БД.

    PostgreSQL jsonb может возвращаться как:
    - Словарь (если asyncpg правильно парсит)
    - JSON-строка (если поле text/varchar)
    - None

    Returns:
        Словарь characteristics или пустой словарь
    """
    if value is None:
        return {}

    if isinstance(value, dict):
        return value

    if isinstance(value, str):
        if not value.strip():
            return {}
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                return parsed
            return {}
        except json.JSONDecodeError:
            logger.warning(f"Невалидный JSON в characteristics: {value[:100]}")
            return {}

    return {}


async def get_db_pool() -> asyncpg.Pool:
    """Получает или создаёт глобальный connection pool."""
    global _db_pool
    if _db_pool is None:
        _db_pool = await asyncpg.create_pool(
            **DB_CONFIG,
            min_size=2,
            max_size=10,
            command_timeout=60,
        )
        logger.info("Connection pool создан (min=2, max=10)")
    return _db_pool


async def close_db_pool() -> None:
    """Закрывает connection pool."""
    global _db_pool
    if _db_pool is not None:
        await _db_pool.close()
        _db_pool = None
        logger.info("Connection pool закрыт")


async def get_available_articuls() -> List[Dict]:
    """Получает список доступных артикулов с количеством объявлений."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT articulum, COUNT(*) as count
            FROM image_scraper.listings
            GROUP BY articulum
            ORDER BY count DESC
        """)
        return [{"articulum": r["articulum"], "count": r["count"]} for r in rows]


async def get_total_stats() -> Dict:
    """Получает общую статистику по БД."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        stats = await conn.fetchrow("""
            SELECT
                (SELECT COUNT(*) FROM image_scraper.listings) as total_listings,
                (SELECT COUNT(*) FROM image_scraper.images) as total_images,
                (SELECT COUNT(DISTINCT articulum) FROM image_scraper.listings) as unique_articuls
        """)
        if not stats:
            return {"total_listings": 0, "total_images": 0, "unique_articuls": 0}
        return {
            "total_listings": stats["total_listings"],
            "total_images": stats["total_images"],
            "unique_articuls": stats["unique_articuls"],
        }


async def load_listings_from_db(
    articulum: Optional[str] = None,
    articles_limit: Optional[int] = None,
    use_cache: bool = True,
) -> Dict[str, ArticleResult]:
    """
    Загружает объявления с изображениями из БД.

    ОПТИМИЗИРОВАНО:
    - Connection pool вместо отдельных подключений
    - Параллельная batch-загрузка изображений

    Args:
        articulum: Конкретный артикул (или None для всех)
        articles_limit: Ограничение количества АРТИКУЛОВ (не объявлений!)

    Returns:
        Dict[smart_article] -> ArticleResult
    """
    pool = await get_db_pool()

    async with pool.acquire() as conn:
        # Если нужно ограничить количество артикулов — сначала получаем их список
        target_articuls: Optional[List[str]] = None
        if articles_limit and not articulum:
            articuls_query = """
                SELECT articulum, COUNT(*) as cnt
                FROM image_scraper.listings
                GROUP BY articulum
                ORDER BY cnt DESC
                LIMIT $1
            """
            articuls_rows = await conn.fetch(articuls_query, articles_limit)
            target_articuls = [r["articulum"] for r in articuls_rows]
            logger.info(f"Выбрано {len(target_articuls)} артикулов: {target_articuls}")

        # Запрос объявлений
        query = """
            SELECT
                l.id as listing_id,
                l.avito_item_id,
                l.articulum,
                l.title,
                l.description,
                l.price,
                l.seller_name,
                l.characteristics
            FROM image_scraper.listings l
        """
        params: List[Any] = []

        if articulum:
            query += " WHERE l.articulum = $1"
            params.append(articulum)
        elif target_articuls:
            query += " WHERE l.articulum = ANY($1)"
            params.append(target_articuls)

        query += " ORDER BY l.articulum, l.id"

        listings_rows = await conn.fetch(query, *params)

    if not listings_rows:
        logger.warning("Нет объявлений в БД")
        return {}

    logger.info(f"Загружено {len(listings_rows)} объявлений из БД")

    # Собираем listing_ids для загрузки изображений
    listing_ids = [r["listing_id"] for r in listings_rows]

    # === ЛОКАЛЬНОЕ КЭШИРОВАНИЕ ИЗОБРАЖЕНИЙ ===
    # 147 MB данных — кэшируем на диске для ускорения повторных запусков
    cache_key = "_".join(sorted(str(lid) for lid in listing_ids))
    cache_hash = hashlib.md5(cache_key.encode()).hexdigest()[:16]
    cache_file = IMAGES_CACHE_DIR / f"images_{cache_hash}.pkl"

    images_by_listing: Dict[int, List[Image]] = {}

    if use_cache and cache_file.exists():
        # Загружаем из кэша (быстро!)
        logger.info(f"Загрузка изображений из кэша: {cache_file.name}")
        with open(cache_file, "rb") as f:
            images_by_listing = pickle.load(f)
        logger.info(f"Загружено {sum(len(v) for v in images_by_listing.values())} изображений из кэша")
    else:
        # Загружаем из БД (медленно, ~5 минут для 147 MB)
        logger.info(f"Загрузка изображений из БД для {len(listing_ids)} объявлений (~147 MB)...")
        logger.info("  Первый запуск — это займёт несколько минут...")
        logger.info("  Данные будут закэшированы для следующих запусков.")

        # Создаём отдельное соединение без таймаута для изображений
        images_conn = await asyncpg.connect(
            **DB_CONFIG,
            command_timeout=None,  # Без таймаута!
        )

        try:
            images_rows = await images_conn.fetch(
                """
                SELECT listing_id, image_order, image_data, image_hash
                FROM image_scraper.images
                WHERE listing_id = ANY($1)
                ORDER BY listing_id, image_order
                """,
                listing_ids,
            )
        finally:
            await images_conn.close()

        logger.info(f"Загружено {len(images_rows)} изображений из БД")

        # Группируем изображения по listing_id
        for row in images_rows:
            lid = row["listing_id"]
            if lid not in images_by_listing:
                images_by_listing[lid] = []
            images_by_listing[lid].append(Image(
                image_order=row["image_order"],
                image_data=bytes(row["image_data"]),
                image_hash=row["image_hash"],
            ))

        # Сохраняем в кэш
        logger.info(f"Сохранение в кэш: {cache_file.name}")
        with open(cache_file, "wb") as f:
            pickle.dump(images_by_listing, f)
        cache_size_mb = cache_file.stat().st_size / 1024 / 1024
        logger.info(f"Кэш сохранён: {cache_size_mb:.1f} MB")

    # Группируем по артикулам
    articles: Dict[str, ArticleResult] = {}

    for row in listings_rows:
        art = row["articulum"]
        if art not in articles:
            articles[art] = ArticleResult(
                articulum=art,
                listings=[],
                from_cache=0,
                newly_parsed=0,
            )

        listing = Listing(
            avito_item_id=row["avito_item_id"],
            articulum=row["articulum"],
            title=row["title"] or "",
            description=row["description"] or "",
            price=row["price"] or 0,
            seller_name=row["seller_name"] or "",
            characteristics=parse_characteristics(row["characteristics"]),
            images=images_by_listing.get(row["listing_id"], []),
        )

        articles[art].listings.append(listing)
        articles[art].from_cache += 1

    return articles


def save_reference_photos(smart_article: str, reference_photos: List[bytes], timestamp: str) -> List[Dict]:
    """
    Сохраняет reference photos как файлы и возвращает метаданные.

    Returns:
        List of metadata dicts with file paths and sizes
    """
    if not reference_photos:
        return []

    # Создаём папку для артикула
    article_dir = PHOTOS_DIR / f"{smart_article}_{timestamp}"
    article_dir.mkdir(exist_ok=True)

    meta = []
    for i, photo_bytes in enumerate(reference_photos, 1):
        filename = f"ref_photo_{i}.jpg"
        filepath = article_dir / filename

        # Сохраняем файл
        with open(filepath, "wb") as f:
            f.write(photo_bytes)

        meta.append({
            "index": i,
            "filename": filename,
            "filepath": str(filepath),
            "size_bytes": len(photo_bytes),
            "size_kb": round(len(photo_bytes) / 1024, 2),
            "is_likely_uncompressed": len(photo_bytes) > 50000,  # >50KB = вероятно несжатое
        })

        logger.info(f"Saved reference photo: {filepath} ({len(photo_bytes)} bytes)")

    return meta


def determine_filter_type(detail, keyword_rejected: Dict[str, str], no_photos_ids: List[str]) -> str:
    """Определяет тип фильтра для объявления."""
    item_id = detail.avito_item_id

    if item_id in no_photos_ids:
        return "no_photo"

    if item_id in keyword_rejected:
        return "keyword"

    if detail.duplicate_of or detail.original_id:
        return "duplicate"

    return "model"  # Решение модели


def result_to_dict(result: ClassificationResult, timestamp: str) -> Dict[str, Any]:
    """Конвертирует результат в ПОДРОБНЫЙ сериализуемый словарь."""
    data: Dict[str, Any] = {
        "smart_article": result.smart_article,
        "success": result.success,
        "reject_reason": result.reject_reason,
        "error": result.error,
        "is_fatal": result.is_fatal,
        "timestamp": datetime.now().isoformat(),
    }

    # ═══════════════════════════════════════════════════════════════════
    # PREPARED DATA (подробно)
    # ═══════════════════════════════════════════════════════════════════
    if result.prepared_data:
        pd = result.prepared_data

        # Базовая статистика
        data["prepared"] = {
            "listings_for_model_count": len(pd.listings_for_model),
            "total_images": pd.total_images,
        }

        # Объявления без фото (полный список ID)
        data["prepared"]["no_photos"] = {
            "count": len(pd.listings_no_photos),
            "ids": pd.listings_no_photos,
        }

        # Хеш-дубликаты (полный маппинг)
        data["prepared"]["hash_duplicates"] = {
            "count": len(pd.dedup_map.duplicates),
            "mapping": pd.dedup_map.duplicates,  # {duplicate_id: original_id}
            "total_before_dedup": pd.dedup_map.total_before,
            "total_after_dedup": pd.dedup_map.total_after,
        }

        # Keyword rejected (если есть)
        keyword_rejected = getattr(pd, 'keyword_rejected', {})
        keyword_rejected_listings = getattr(pd, 'keyword_rejected_listings', [])

        data["prepared"]["keyword_rejected"] = {
            "count": len(keyword_rejected),
            "details": [
                {
                    "avito_item_id": listing.avito_item_id,
                    "reason": keyword_rejected.get(listing.avito_item_id, "unknown"),
                    "title": listing.title[:100] if listing.title else "",
                    "price": listing.price,
                }
                for listing in keyword_rejected_listings
            ],
        }

        # Original images info (для проверки сжатия)
        original_images = getattr(pd, 'original_images', {})
        if original_images:
            data["prepared"]["original_images_info"] = {
                "count": len(original_images),
                "total_size_bytes": sum(len(b) for b in original_images.values()),
                "samples": [
                    {
                        "key": f"{k[0]}:{k[1]}",
                        "size_bytes": len(v),
                        "size_kb": round(len(v) / 1024, 2),
                    }
                    for k, v in list(original_images.items())[:5]  # Первые 5 для примера
                ],
            }

    # ═══════════════════════════════════════════════════════════════════
    # CLASSIFICATION RESULT (подробно)
    # ═══════════════════════════════════════════════════════════════════
    if result.agent1_result:
        ar = result.agent1_result
        pd = result.prepared_data

        # Получаем keyword_rejected и no_photos для определения filter_type
        keyword_rejected = getattr(pd, 'keyword_rejected', {}) if pd else {}
        no_photos_ids = pd.listings_no_photos if pd else []

        # Базовая статистика
        data["classification"] = {
            "avito_count": ar.avito_count,
            "original_count": ar.original_count,
            "duplicate_groups_count": ar.duplicate_groups_count,
            "min_price_rub": ar.min_price_rub,
            "min_price_usd": float(ar.min_price_usd) if ar.min_price_usd else None,
            "insufficient_originals": ar.original_count < 5,
        }

        # Reference photos — сохраняем как файлы и метаданные
        ref_photos_meta = save_reference_photos(
            result.smart_article,
            ar.reference_photos,
            timestamp
        )
        data["classification"]["reference_photos"] = {
            "count": len(ar.reference_photos),
            "total_size_bytes": sum(len(p) for p in ar.reference_photos),
            "files": ref_photos_meta,
        }

        # Детали по КАЖДОМУ объявлению (с filter_type)
        data["classification"]["details"] = [
            {
                "avito_item_id": d.avito_item_id,
                "is_original": d.is_original,
                "is_new": d.is_new,
                "reason": d.reason,
                "filter_type": determine_filter_type(d, keyword_rejected, no_photos_ids),
                "duplicate_of": d.duplicate_of,
                "original_id": d.original_id,
                "price": d.price,
                "seller_name": d.seller_name,
            }
            for d in ar.details
        ]

        # Группы дубликатов
        data["classification"]["duplicate_groups"] = [
            {
                "original_id": dg.original_id,
                "duplicate_ids": dg.duplicate_ids,
                "source": dg.source,
                "group_size": 1 + len(dg.duplicate_ids),
            }
            for dg in ar.duplicate_groups
        ]

        # Статистика по filter_type
        filter_stats = {}
        for d in ar.details:
            ft = determine_filter_type(d, keyword_rejected, no_photos_ids)
            filter_stats[ft] = filter_stats.get(ft, 0) + 1
        data["classification"]["filter_type_stats"] = filter_stats

        # Статистика по is_original
        originals = [d for d in ar.details if d.is_original]
        fakes = [d for d in ar.details if not d.is_original]
        data["classification"]["originals_vs_fakes"] = {
            "originals_count": len(originals),
            "fakes_count": len(fakes),
            "originals_ids": [d.avito_item_id for d in originals],
            "fakes_ids": [d.avito_item_id for d in fakes],
        }

    return data


def save_results_json(results: Dict[str, ClassificationResult], articulum: Optional[str], limit: Optional[int]) -> Path:
    """Сохраняет результаты в JSON файл."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # Формируем имя файла
    if articulum:
        filename = f"agent1_{articulum}_{timestamp}.json"
    elif limit:
        filename = f"agent1_limit{limit}_{timestamp}.json"
    else:
        filename = f"agent1_all_{timestamp}.json"

    filepath = RESULTS_DIR / filename

    # Общая статистика
    total_originals = 0
    total_fakes = 0
    total_no_photos = 0
    total_keyword_rejected = 0
    total_hash_duplicates = 0

    for r in results.values():
        if r.agent1_result:
            total_originals += r.agent1_result.original_count
            total_fakes += r.agent1_result.avito_count - r.agent1_result.original_count
        if r.prepared_data:
            total_no_photos += len(r.prepared_data.listings_no_photos)
            total_hash_duplicates += len(r.prepared_data.dedup_map.duplicates)
            kw_rejected = getattr(r.prepared_data, 'keyword_rejected', {})
            total_keyword_rejected += len(kw_rejected)

    # Собираем данные
    output = {
        "run_info": {
            "timestamp": datetime.now().isoformat(),
            "articulum_filter": articulum,
            "limit": limit,
            "total_articles": len(results),
            "success_count": sum(1 for r in results.values() if r.success),
            "reject_count": sum(1 for r in results.values() if r.reject_reason),
            "error_count": sum(1 for r in results.values() if r.error),
            "fatal": any(r.is_fatal for r in results.values()),
        },
        "aggregate_stats": {
            "total_originals": total_originals,
            "total_fakes": total_fakes,
            "total_no_photos": total_no_photos,
            "total_keyword_rejected": total_keyword_rejected,
            "total_hash_duplicates": total_hash_duplicates,
        },
        "results": {
            smart_article: result_to_dict(result, timestamp)
            for smart_article, result in results.items()
        },
    }

    # Сохраняем
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logger.info(f"Результаты сохранены: {filepath}")
    return filepath


def print_result(result: ClassificationResult) -> None:
    """Выводит ПОДРОБНЫЙ результат классификации."""
    status = "✅ SUCCESS" if result.success else "❌ REJECT" if result.reject_reason else "💀 ERROR"

    print(f"\n{'='*70}")
    print(f"Артикул: {result.smart_article}")
    print(f"Статус: {status}")

    if result.reject_reason:
        print(f"Причина отклонения: {result.reject_reason}")

    if result.error:
        print(f"Ошибка: {result.error}")
        if result.is_fatal:
            print("⚠️  FATAL — программа должна остановиться")

    if result.prepared_data:
        pd = result.prepared_data
        print(f"\n📦 ПОДГОТОВКА:")
        print(f"   Объявлений для модели: {len(pd.listings_for_model)}")
        print(f"   Всего фото: {pd.total_images}")
        print(f"   Хеш-дубликатов: {len(pd.dedup_map.duplicates)}")
        print(f"   Без фото: {len(pd.listings_no_photos)}")

        # Keyword rejected
        kw_rejected = getattr(pd, 'keyword_rejected', {})
        if kw_rejected:
            print(f"   Keyword rejected: {len(kw_rejected)}")
            for item_id, reason in list(kw_rejected.items())[:3]:
                print(f"      • {item_id}: {reason}")

        # Хеш-дубликаты (первые 3)
        if pd.dedup_map.duplicates:
            print(f"   Хеш-дубликаты (первые 3):")
            for dup_id, orig_id in list(pd.dedup_map.duplicates.items())[:3]:
                print(f"      • {dup_id} -> {orig_id}")

    if result.agent1_result:
        ar = result.agent1_result
        print(f"\n📊 КЛАССИФИКАЦИЯ:")
        print(f"   Всего объявлений (avito_count): {ar.avito_count}")
        print(f"   Уникальных оригиналов: {ar.original_count}")
        print(f"   Групп дубликатов: {ar.duplicate_groups_count}")
        print(f"   Мин. цена RUB: {ar.min_price_rub}")
        print(f"   Мин. цена USD: {ar.min_price_usd}")
        print(f"   Reference photos: {len(ar.reference_photos)}")

        if ar.reference_photos:
            print(f"   Reference photos sizes:")
            for i, photo in enumerate(ar.reference_photos, 1):
                size_kb = len(photo) / 1024
                status = "✅ НЕСЖАТОЕ" if len(photo) > 50000 else "⚠️ возможно сжатое"
                print(f"      • Фото {i}: {len(photo)} bytes ({size_kb:.1f} KB) — {status}")

        # Статистика по типам
        if ar.details:
            originals = [d for d in ar.details if d.is_original]
            fakes = [d for d in ar.details if not d.is_original]
            print(f"\n📋 ДЕТАЛИ ({len(ar.details)} объявлений):")
            print(f"   OEM оригиналов: {len(originals)}")
            print(f"   Подделок/б/у: {len(fakes)}")

            # Показываем все объявления
            print(f"\n   Все объявления:")
            for d in ar.details:
                orig = "🟢 OEM" if d.is_original else "🔴 FAKE"
                new = "NEW" if d.is_new else "USED"
                dup_info = f" [dup of {d.original_id}]" if d.original_id else ""
                reason_short = d.reason[:60] + "..." if len(d.reason) > 60 else d.reason
                print(f"      {d.avito_item_id}: {orig}/{new}{dup_info}")
                print(f"         Цена: {d.price} RUB | Продавец: {d.seller_name[:30] if d.seller_name else 'N/A'}")
                print(f"         Причина: {reason_short}")


async def interactive_mode() -> tuple[Optional[str], Optional[int]]:
    """Интерактивный режим — спрашивает параметры у пользователя."""
    print("\n" + "="*70)
    print("🧪 RUNNER: Agent 1 (tasks 2.1-2.18) — ПОДРОБНЫЙ ВЫВОД")
    print("="*70)

    # Показываем статистику
    stats = await get_total_stats()
    print(f"\n📊 БД image_scraper:")
    print(f"   Объявлений: {stats['total_listings']}")
    print(f"   Изображений: {stats['total_images']}")
    print(f"   Артикулов: {stats['unique_articuls']}")

    # Показываем ВСЕ артикулы
    articuls = await get_available_articuls()
    print(f"\n📦 Все артикулы ({len(articuls)}):")
    for i, a in enumerate(articuls, 1):
        print(f"   {i:>2}. {a['articulum']:<20} : {a['count']} объявлений")

    # Спрашиваем режим
    print("\n🔧 Выберите режим:")
    print("   1-N)  Один артикул (номер из списка выше)")
    print("   N)    Первые N артикулов (например: 5)")
    print("   all)  Все артикулы")
    print("   q)    Выход")
    print("\n   Также можно ввести название артикула напрямую")

    choice = input("\n> ").strip().lower()

    if choice == 'q':
        return None, None

    if choice == 'all':
        return None, None  # Все данные

    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(articuls):
            # Выбор артикула по номеру
            return articuls[num - 1]["articulum"], None
        else:
            # Количество артикулов (например: 15 = первые 15 артикулов)
            return None, num

    # Попытка найти артикул по названию
    for a in articuls:
        if choice.upper() in a["articulum"].upper():
            return a["articulum"], None

    print(f"❌ Не найден артикул '{choice}'")
    return None, None


async def run_test(articulum: Optional[str], limit: Optional[int], use_cache: bool = True) -> None:
    """Запускает тест с указанными параметрами."""

    # Загружаем данные
    logger.info(f"Загрузка данных: articulum={articulum}, articles_limit={limit}, cache={use_cache}")
    articles_data = await load_listings_from_db(articulum=articulum, articles_limit=limit, use_cache=use_cache)

    if not articles_data:
        logger.error("Нет данных для тестирования")
        return

    total_listings = sum(len(a.listings) for a in articles_data.values())
    total_images = sum(
        sum(len(l.images) for l in a.listings)
        for a in articles_data.values()
    )

    print(f"\n📥 Загружено:")
    print(f"   Артикулов: {len(articles_data)}")
    print(f"   Объявлений: {total_listings}")
    print(f"   Изображений: {total_images}")

    # Запускаем классификацию
    print(f"\n🚀 Запуск классификации...")

    if len(articles_data) == 1:
        # Один артикул — детальный вывод
        smart_article = list(articles_data.keys())[0]
        article_result = articles_data[smart_article]

        result = await classify_article(smart_article, article_result, call_model=True)
        print_result(result)

        # Сохраняем в JSON
        results_dict = {smart_article: result}
        json_path = save_results_json(results_dict, articulum, limit)
        print(f"\n💾 Результаты сохранены: {json_path}")
    else:
        # Несколько артикулов — пакетная обработка
        results = await classify_batch(articles_data, call_model=True)

        success = sum(1 for r in results.values() if r.success)
        reject = sum(1 for r in results.values() if r.reject_reason)
        error = sum(1 for r in results.values() if r.error)
        fatal = any(r.is_fatal for r in results.values())

        print(f"\n📊 Итоги пакетной обработки:")
        print(f"   ✅ Успешно: {success}")
        print(f"   ❌ Отклонено: {reject}")
        print(f"   💀 Ошибок: {error}")

        if fatal:
            print("   ⚠️  FATAL ERROR — требуется остановка")

        # Детали каждого артикула
        for smart_article, result in results.items():
            print_result(result)

        # Сохраняем в JSON
        json_path = save_results_json(results, articulum, limit)
        print(f"\n💾 Результаты сохранены: {json_path}")

        # Показываем путь к reference photos
        print(f"📸 Reference photos: {PHOTOS_DIR}")


async def main():
    """Главная функция."""
    parser = argparse.ArgumentParser(description="Agent 1 Runner (подробный вывод)")
    parser.add_argument("--count", type=str, help="Количество АРТИКУЛОВ (число или 'all')")
    parser.add_argument("--articulum", type=str, help="Конкретный артикул")
    parser.add_argument("--interactive", "-i", action="store_true", help="Интерактивный режим")
    parser.add_argument("--no-cache", action="store_true", help="Игнорировать кэш изображений")
    parser.add_argument("--clear-cache", action="store_true", help="Очистить кэш перед запуском")

    args = parser.parse_args()

    # Очистка кэша
    if args.clear_cache:
        import shutil
        if IMAGES_CACHE_DIR.exists():
            shutil.rmtree(IMAGES_CACHE_DIR)
            IMAGES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            logger.info("Кэш изображений очищен")

    try:
        if args.interactive or (not args.count and not args.articulum):
            # Интерактивный режим
            articulum, limit = await interactive_mode()
            if articulum is None and limit is None:
                # Пользователь выбрал 'all' или 'q'
                if input("\nПродолжить со всеми данными? (y/n): ").lower() != 'y':
                    print("Отмена")
                    return
        else:
            # Параметры из командной строки
            articulum = args.articulum
            limit = None if args.count == "all" else int(args.count) if args.count else None

        use_cache = not getattr(args, 'no_cache', False)
        await run_test(articulum, limit, use_cache=use_cache)

        print("\n" + "="*70)
        print("✅ RUNNER ЗАВЕРШЁН")
        print("="*70)

    except KeyboardInterrupt:
        print("\n\n⚠️  Прервано пользователем")
    except Exception as e:
        logger.exception(f"❌ ОШИБКА: {e}")
        sys.exit(1)
    finally:
        # Закрываем connection pool
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
