#!/usr/bin/env python3
"""
Извлечение articles из eBay items по item_ids.

Связывает item_ids из wave5-test-items.json с articles из БД.

Использование:
    python lab/scripts/extract_articles.py
    python lab/scripts/extract_articles.py --input docs/data/wave5-test-items.json
"""

import asyncio
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from collections import defaultdict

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


async def extract_articles(input_path: Path, output_path: Path) -> dict:
    """Извлечь articles для item_ids из БД."""
    start_time = datetime.now()

    logger.info("=" * 60)
    logger.info("Извлечение articles из eBay items")
    logger.info("=" * 60)

    # Загрузка item_ids
    logger.info(f"Загрузка item_ids из: {input_path}")
    with open(input_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    oem_item_ids = data.get('oem_item_ids', [])
    non_oem_item_ids = data.get('non_oem_item_ids', [])
    all_item_ids = oem_item_ids + non_oem_item_ids

    logger.info(f"  OEM item_ids: {len(oem_item_ids)}")
    logger.info(f"  Non-OEM item_ids: {len(non_oem_item_ids)}")
    logger.info(f"  Всего: {len(all_item_ids)}")

    # Подключение к БД
    logger.info(f"\nПодключение к БД {EBAY_THE_NEWESTT.database}...")
    conn = await asyncpg.connect(
        host=EBAY_THE_NEWESTT.host,
        port=EBAY_THE_NEWESTT.port,
        database=EBAY_THE_NEWESTT.database,
        user=EBAY_THE_NEWESTT.user,
        password=EBAY_THE_NEWESTT.password,
        timeout=60
    )

    try:
        # Запрос articles
        logger.info("Запрос articles из items...")
        rows = await conn.fetch("""
            SELECT ebay_item_id, articles, title
            FROM items
            WHERE ebay_item_id = ANY($1::text[])
              AND articles IS NOT NULL
              AND array_length(articles, 1) > 0
        """, all_item_ids)

        logger.info(f"Найдено items с articles: {len(rows)}")

        # Построение маппинга
        item_to_articles = {}
        article_to_items = defaultdict(list)
        all_articles = set()

        for row in rows:
            item_id = row['ebay_item_id']
            articles = row['articles']
            title = row['title']

            item_to_articles[item_id] = {
                'articles': articles,
                'primary_article': articles[0] if articles else None,
                'title': title,
            }

            for article in articles:
                all_articles.add(article)
                article_to_items[article].append(item_id)

        # Разделение по категориям
        oem_articles = set()
        non_oem_articles = set()

        for item_id in oem_item_ids:
            if item_id in item_to_articles:
                for article in item_to_articles[item_id]['articles']:
                    oem_articles.add(article)

        for item_id in non_oem_item_ids:
            if item_id in item_to_articles:
                for article in item_to_articles[item_id]['articles']:
                    non_oem_articles.add(article)

        # Статистика
        logger.info("\n" + "=" * 60)
        logger.info("СТАТИСТИКА")
        logger.info("=" * 60)
        logger.info(f"Items с articles: {len(item_to_articles)} из {len(all_item_ids)}")
        logger.info(f"Уникальных articles: {len(all_articles)}")
        logger.info(f"  OEM articles: {len(oem_articles)}")
        logger.info(f"  Non-OEM articles: {len(non_oem_articles)}")
        logger.info(f"  Пересечение: {len(oem_articles & non_oem_articles)}")

        # Items без articles
        missing = set(all_item_ids) - set(item_to_articles.keys())
        if missing:
            logger.warning(f"\nItems БЕЗ articles: {len(missing)}")
            for item_id in list(missing)[:5]:
                logger.warning(f"  {item_id}")

        # Примеры
        logger.info("\nПримеры маппинга (первые 5):")
        for item_id, info in list(item_to_articles.items())[:5]:
            logger.info(f"  {item_id} → {info['primary_article']} ({len(info['articles'])} articles)")

    finally:
        await conn.close()

    # Формирование результата
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    result = {
        'meta': {
            'extracted_at': start_time.isoformat(),
            'duration_seconds': round(duration, 2),
            'source_file': str(input_path),
        },
        'stats': {
            'input_item_ids': len(all_item_ids),
            'items_with_articles': len(item_to_articles),
            'unique_articles': len(all_articles),
            'oem_articles': len(oem_articles),
            'non_oem_articles': len(non_oem_articles),
        },
        'all_articles': sorted(all_articles),
        'oem_articles': sorted(oem_articles),
        'non_oem_articles': sorted(non_oem_articles),
        'item_to_articles': item_to_articles,
        'article_to_items': {k: v for k, v in article_to_items.items()},
    }

    # Сохранение
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    logger.info(f"\n✅ Сохранено: {output_path}")

    return result


async def main():
    parser = argparse.ArgumentParser(description="Извлечение articles из eBay items")
    parser.add_argument('--input', type=Path,
                        default=project_root / 'docs' / 'data' / 'wave5-test-items.json')
    parser.add_argument('--output', type=Path,
                        default=project_root / 'docs' / 'data' / 'wave5-articles.json')
    args = parser.parse_args()

    if not args.input.exists():
        logger.error(f"Входной файл не найден: {args.input}")
        sys.exit(1)

    await extract_articles(args.input, args.output)


if __name__ == "__main__":
    asyncio.run(main())
