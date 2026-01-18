#!/usr/bin/env python3
"""
Скрипт сбора данных для Agent 2.

Собирает Agent2Dossier из всех источников:
1. eBay items с фотографиями (ebay_the_newestt.items + ebay_photos)
2. Reference photos (из результатов Agent1)
3. Web Search данные (weight)

Результат: JSON файл с готовыми dossiers для тестирования Agent2.

Использование:
    python lab/scripts/collect_agent2_data.py
    python lab/scripts/collect_agent2_data.py --limit 50
"""

import asyncio
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

import asyncpg
import logging

from src.config import EBAY_THE_NEWESTT

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


async def get_ebay_items_with_articles(item_ids: list[str]) -> dict:
    """Получить eBay items с их articles для заданных item_id."""
    conn = await asyncpg.connect(
        host=EBAY_THE_NEWESTT.host,
        port=EBAY_THE_NEWESTT.port,
        database=EBAY_THE_NEWESTT.database,
        user=EBAY_THE_NEWESTT.user,
        password=EBAY_THE_NEWESTT.password,
        timeout=30
    )

    try:
        rows = await conn.fetch("""
            SELECT
                ebay_item_id,
                title,
                price,
                shipping_price,
                total_price,
                condition,
                seller_id,
                articles,
                location
            FROM items
            WHERE ebay_item_id = ANY($1::text[])
              AND articles IS NOT NULL
              AND array_length(articles, 1) > 0
        """, item_ids)

        result = {}
        for row in rows:
            result[row['ebay_item_id']] = {
                'ebay_item_id': row['ebay_item_id'],
                'title': row['title'],
                'price': float(row['price']) if row['price'] else None,
                'shipping_price': float(row['shipping_price']) if row['shipping_price'] else None,
                'total_price': float(row['total_price']) if row['total_price'] else None,
                'condition': row['condition'],
                'seller_id': row['seller_id'],
                'articles': row['articles'],
                'location': row['location'],
            }
        return result
    finally:
        await conn.close()


async def get_seller_info(seller_ids: list[int]) -> dict:
    """Получить информацию о продавцах."""
    if not seller_ids:
        return {}

    conn = await asyncpg.connect(
        host=EBAY_THE_NEWESTT.host,
        port=EBAY_THE_NEWESTT.port,
        database=EBAY_THE_NEWESTT.database,
        user=EBAY_THE_NEWESTT.user,
        password=EBAY_THE_NEWESTT.password,
        timeout=30
    )

    try:
        rows = await conn.fetch("""
            SELECT id, seller_name, feedback_score, positive_feedback_percent
            FROM sellers
            WHERE id = ANY($1::int[])
        """, seller_ids)

        result = {}
        for row in rows:
            result[row['id']] = {
                'name': row['seller_name'],
                'feedback_score': row['feedback_score'],
                'feedback_percentage': float(row['positive_feedback_percent']) if row['positive_feedback_percent'] else None,
            }
        return result
    finally:
        await conn.close()


def load_ebay_photos_metadata(results_dir: Path) -> dict:
    """Загрузить метаданные экспортированных eBay фото."""
    metadata_file = results_dir / "ebay_photos_export_metadata.json"

    if not metadata_file.exists():
        logger.warning(f"Metadata file not found: {metadata_file}")
        return {}

    with open(metadata_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    result = {}
    for item in data.get('items', []):
        result[item['item_id']] = {
            'photos_count': item['photos_count'],
            'photos': item['photos'],
            'directory': item['directory'],
        }
    return result


def load_agent1_results(results_dir: Path) -> dict:
    """Загрузить результаты Agent1 с reference_photos."""
    wave2_files = sorted(results_dir.glob("wave2-*.json"), reverse=True)

    if not wave2_files:
        logger.warning("No wave2-*.json files found")
        return {}

    latest = wave2_files[0]
    logger.info(f"Loading Agent1 results from: {latest.name}")

    with open(latest, 'r', encoding='utf-8') as f:
        data = json.load(f)

    result = {}
    for item in data.get('results', []):
        articulum = item.get('articulum')
        if articulum:
            result[articulum] = {
                'result': item.get('result'),
                'original_count': item.get('original_count'),
                'reference_photos': item.get('reference_photos', []),
            }
    return result


def load_web_search_results(results_dir: Path) -> dict:
    """Загрузить результаты Web Search (поддержка обоих форматов)."""
    # Пробуем новый формат wave3-linear-*.json
    ws_files = sorted(results_dir.glob("wave3-linear-*.json"), reverse=True)

    if ws_files:
        latest = ws_files[0]
        logger.info(f"Loading Web Search results from: {latest.name} (wave3-linear format)")

        with open(latest, 'r', encoding='utf-8') as f:
            data = json.load(f)

        result = {}
        for article_data in data.get('articles', []):
            article = article_data.get('article')
            if not article:
                continue

            # Извлекаем вес из URL с extracted_weight
            weight_kg = None
            for url_entry in article_data.get('urls', []):
                if url_entry.get('extracted_weight'):
                    weight_kg = url_entry['extracted_weight'].get('kg')
                    if weight_kg:
                        break

            result[article] = {
                'weight_kg': weight_kg,
                'urls_total': article_data.get('summary', {}).get('total', 0),
                'urls_passed': article_data.get('summary', {}).get('passed', 0),
                'with_weight': article_data.get('summary', {}).get('with_weight', 0),
            }
        return result

    # Fallback: старый формат web-search-*.json
    ws_files = sorted(results_dir.glob("web-search-*.json"), reverse=True)

    if not ws_files:
        logger.warning("No web-search-*.json or wave3-linear-*.json files found")
        return {}

    latest = ws_files[0]
    logger.info(f"Loading Web Search results from: {latest.name} (legacy format)")

    with open(latest, 'r', encoding='utf-8') as f:
        data = json.load(f)

    result = {}
    for item in data.get('results', []):
        article = item.get('smart_article')
        if article:
            result[article] = {
                'weight_kg': item.get('weight'),
                'best_price_usd': item.get('best_price'),
                'status': item.get('status'),
            }
    return result


async def collect_dossiers(
    results_dir: Path,
    output_path: Path,
    limit: Optional[int] = None,
) -> dict:
    """Собрать Agent2Dossier из всех источников."""
    start_time = datetime.now()

    logger.info("=" * 60)
    logger.info("Сбор данных для Agent2 Dossiers")
    logger.info("=" * 60)

    # 1. Загрузить метаданные eBay фото
    logger.info("[1/5] Загрузка метаданных eBay фото...")
    ebay_photos = load_ebay_photos_metadata(results_dir)
    logger.info(f"  Найдено: {len(ebay_photos)} items с фото")

    if not ebay_photos:
        logger.error("Нет экспортированных eBay фото! Запустите export_ebay_photos.py")
        return {"error": "no_ebay_photos", "dossiers": []}

    # 2. Получить articles из items
    logger.info("[2/5] Получение articles из eBay items...")
    item_ids = list(ebay_photos.keys())
    if limit:
        item_ids = item_ids[:limit]

    ebay_items = await get_ebay_items_with_articles(item_ids)
    logger.info(f"  Найдено: {len(ebay_items)} items с articles")

    # 3. Получить информацию о продавцах
    logger.info("[3/5] Загрузка информации о продавцах...")
    seller_ids = [item['seller_id'] for item in ebay_items.values() if item.get('seller_id')]
    sellers = await get_seller_info(seller_ids)
    logger.info(f"  Найдено: {len(sellers)} продавцов")

    # 4. Загрузить Agent1 результаты
    logger.info("[4/5] Загрузка результатов Agent1 (reference_photos)...")
    agent1_results = load_agent1_results(results_dir)
    logger.info(f"  Найдено: {len(agent1_results)} артикулов")

    # 5. Загрузить Web Search результаты
    logger.info("[5/5] Загрузка результатов Web Search...")
    web_search = load_web_search_results(results_dir)
    logger.info(f"  Найдено: {len(web_search)} артикулов")

    # Собираем dossiers
    logger.info("\nСборка dossiers...")
    dossiers = []
    stats = {
        'total_items': len(item_ids),
        'with_articles': 0,
        'with_agent1': 0,
        'with_reference_photos': 0,
        'with_web_search': 0,
        'complete': 0,
    }

    ebay_export_dir = results_dir / "ebay_photos_export"

    for item_id in item_ids:
        ebay_item = ebay_items.get(item_id)
        ebay_photo_data = ebay_photos.get(item_id)

        if not ebay_item or not ebay_photo_data:
            continue

        stats['with_articles'] += 1
        primary_article = ebay_item['articles'][0] if ebay_item['articles'] else None

        if not primary_article:
            continue

        # Пути к eBay фото
        ebay_photo_paths = [
            str(ebay_export_dir / item_id / p['filename'])
            for p in ebay_photo_data['photos']
        ]

        # Данные Agent1
        agent1 = agent1_results.get(primary_article, {})
        if agent1:
            stats['with_agent1'] += 1
        reference_photos = agent1.get('reference_photos', [])
        if reference_photos:
            stats['with_reference_photos'] += 1

        # Web Search данные
        ws = web_search.get(primary_article, {})
        if ws:
            stats['with_web_search'] += 1

        # Продавец
        seller = sellers.get(ebay_item.get('seller_id'), {})

        # Формируем dossier
        dossier = {
            'ebay_item_id': item_id,
            'smart_article': primary_article,
            'all_articles': ebay_item['articles'],
            'ebay_title': ebay_item['title'],
            'ebay_price_usd': ebay_item['total_price'] or ebay_item['price'],
            'ebay_condition': ebay_item['condition'],
            'ebay_location': ebay_item['location'],
            'ebay_photos': ebay_photo_paths,
            'ebay_photos_count': len(ebay_photo_paths),
            'seller_name': seller.get('name'),
            'seller_feedback_score': seller.get('feedback_score'),
            'seller_feedback_percentage': seller.get('feedback_percentage'),
            'agent1_result': agent1.get('result'),
            'reference_photos': reference_photos,
            'reference_photos_count': len(reference_photos),
            'weight_kg': ws.get('weight_kg'),
            'web_search_price_usd': ws.get('best_price_usd'),
            'has_ebay_photos': len(ebay_photo_paths) > 0,
            'has_reference_photos': len(reference_photos) > 0,
            'has_weight': ws.get('weight_kg') is not None,
            'is_complete': len(ebay_photo_paths) > 0 and len(reference_photos) > 0,
        }

        if dossier['is_complete']:
            stats['complete'] += 1

        dossiers.append(dossier)

    # Результат
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    result = {
        'meta': {
            'collected_at': start_time.isoformat(),
            'duration_seconds': round(duration, 2),
            'results_dir': str(results_dir),
        },
        'stats': stats,
        'dossiers': dossiers,
    }

    # Сохранение
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # Статистика
    logger.info("\n" + "=" * 60)
    logger.info("РЕЗУЛЬТАТЫ")
    logger.info("=" * 60)
    logger.info(f"Всего items:              {stats['total_items']}")
    logger.info(f"С articles:               {stats['with_articles']}")
    logger.info(f"С Agent1 результатами:    {stats['with_agent1']}")
    logger.info(f"С reference_photos:       {stats['with_reference_photos']}")
    logger.info(f"С Web Search:             {stats['with_web_search']}")
    logger.info(f"ПОЛНЫЕ dossiers:          {stats['complete']}")
    logger.info(f"\nСохранено: {output_path}")

    return result


async def main():
    parser = argparse.ArgumentParser(description="Сбор данных для Agent2 Dossiers")
    parser.add_argument('--results-dir', type=Path, default=project_root / 'lab' / 'results')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()

    output = args.output or (args.results_dir / f'agent2-dossiers-{datetime.now().strftime("%Y%m%d-%H%M%S")}.json')

    await collect_dossiers(args.results_dir, output, args.limit)


if __name__ == "__main__":
    asyncio.run(main())
