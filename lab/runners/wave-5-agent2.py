#!/usr/bin/env python3
"""
Wave 5 Runner: Тестирование Agent 2 (Final Purchase Arbiter).

Agent 2 принимает решение BUY/REJECT/CLARIFY на основе:
- eBay фотографий товара
- Reference photos от Agent 1 (эталонные фото оригинала)
- Информации о продавце
- Цен (eBay, Avito, Web Search)
- Веса товара

Использование:
    # Тестирование на собранных dossiers
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json

    # С лимитом
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json --limit 10

    # Только полные dossiers (с reference_photos)
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json --complete-only

Перед запуском:
    1. Запустите lab/scripts/collect_agent2_data.py для сбора dossiers
    2. Убедитесь что есть reference_photos (запустите wave-2-agent1.py)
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

import logging

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


# TODO: Импортировать Agent2 когда будет реализован
# from src.stages.agent2 import Agent2, Agent2Dossier, Agent2Result


async def run_agent2_test(
    dossiers_path: Path,
    output_path: Path,
    limit: Optional[int] = None,
    complete_only: bool = False,
) -> dict:
    """
    Запустить тестирование Agent 2 на собранных dossiers.

    Args:
        dossiers_path: Путь к JSON с dossiers
        output_path: Путь для сохранения результатов
        limit: Лимит dossiers для тестирования
        complete_only: Тестировать только полные dossiers
    """
    start_time = datetime.now()

    logger.info("=" * 60)
    logger.info("WAVE 5: Agent 2 Testing")
    logger.info("=" * 60)

    # Загрузка dossiers
    logger.info(f"Загрузка dossiers из: {dossiers_path}")
    with open(dossiers_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    dossiers = data.get('dossiers', [])
    logger.info(f"Всего dossiers: {len(dossiers)}")

    # Фильтрация
    if complete_only:
        dossiers = [d for d in dossiers if d.get('is_complete')]
        logger.info(f"Полных dossiers: {len(dossiers)}")

    if limit:
        dossiers = dossiers[:limit]
        logger.info(f"После лимита: {len(dossiers)}")

    if not dossiers:
        logger.error("Нет dossiers для тестирования!")
        return {"error": "no_dossiers", "results": []}

    # Статистика входных данных
    stats = {
        'total': len(dossiers),
        'with_reference_photos': sum(1 for d in dossiers if d.get('reference_photos')),
        'with_weight': sum(1 for d in dossiers if d.get('weight_kg')),
        'complete': sum(1 for d in dossiers if d.get('is_complete')),
    }

    logger.info("\nСтатистика входных данных:")
    logger.info(f"  Всего: {stats['total']}")
    logger.info(f"  С reference_photos: {stats['with_reference_photos']}")
    logger.info(f"  С весом: {stats['with_weight']}")
    logger.info(f"  Полных: {stats['complete']}")

    # TODO: Реализовать вызов Agent2
    # Пока выводим структуру dossiers для проверки
    logger.info("\n" + "=" * 60)
    logger.info("ПРИМЕРЫ DOSSIERS (Agent2 ещё не реализован)")
    logger.info("=" * 60)

    results = []
    for i, dossier in enumerate(dossiers[:5], 1):
        logger.info(f"\n[{i}] {dossier['ebay_item_id']}")
        logger.info(f"    Article: {dossier['smart_article']}")
        logger.info(f"    eBay price: ${dossier.get('ebay_price_usd', 'N/A')}")
        logger.info(f"    eBay photos: {dossier['ebay_photos_count']}")
        logger.info(f"    Reference photos: {dossier['reference_photos_count']}")
        logger.info(f"    Seller: {dossier.get('seller_name', 'N/A')}")
        logger.info(f"    Weight: {dossier.get('weight_kg', 'N/A')} kg")
        logger.info(f"    Complete: {dossier['is_complete']}")

        # Заглушка результата
        result = {
            'ebay_item_id': dossier['ebay_item_id'],
            'smart_article': dossier['smart_article'],
            'input_complete': dossier['is_complete'],
            # TODO: Заполнить когда Agent2 будет реализован
            'decision': None,  # BUY / REJECT / CLARIFY
            'max_price': None,
            'reasoning_summary': None,
            'error': 'Agent2 not implemented yet',
        }
        results.append(result)

    # Формирование отчёта
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    report = {
        'meta': {
            'test_name': 'Wave 5 Agent2 Test',
            'started_at': start_time.isoformat(),
            'finished_at': end_time.isoformat(),
            'duration_seconds': round(duration, 2),
            'dossiers_path': str(dossiers_path),
        },
        'input_stats': stats,
        'output_stats': {
            'processed': len(results),
            'buy': 0,  # TODO
            'reject': 0,  # TODO
            'clarify': 0,  # TODO
            'errors': len(results),  # Все пока ошибки (не реализовано)
        },
        'results': results,
    }

    # Сохранение
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info("\n" + "=" * 60)
    logger.info("ИТОГИ")
    logger.info("=" * 60)
    logger.info(f"Обработано: {len(results)}")
    logger.info(f"Результаты сохранены: {output_path}")
    logger.info("\n⚠️  Agent2 ещё не реализован - это тестовый прогон структуры данных")

    return report


async def main():
    parser = argparse.ArgumentParser(
        description="Wave 5: Тестирование Agent 2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json --limit 10
    python lab/runners/wave-5-agent2.py --dossiers lab/results/agent2-dossiers-*.json --complete-only

Перед запуском:
    1. python lab/scripts/collect_agent2_data.py  # собрать dossiers
    2. python lab/runners/wave-2-agent1.py        # получить reference_photos (если нет)
        """
    )

    parser.add_argument('--dossiers', type=Path, required=True, help='Путь к JSON с dossiers')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--complete-only', action='store_true', help='Только полные dossiers')

    args = parser.parse_args()

    if not args.dossiers.exists():
        # Попробуем найти последний файл
        results_dir = project_root / 'lab' / 'results'
        dossier_files = sorted(results_dir.glob('agent2-dossiers-*.json'), reverse=True)
        if dossier_files:
            args.dossiers = dossier_files[0]
            logger.info(f"Используем последний файл: {args.dossiers}")
        else:
            logger.error(f"Файл не найден: {args.dossiers}")
            logger.error("Запустите сначала: python lab/scripts/collect_agent2_data.py")
            sys.exit(1)

    output = args.output or (
        project_root / 'lab' / 'results' / f'wave5-agent2-{datetime.now().strftime("%Y%m%d-%H%M%S")}.json'
    )

    await run_agent2_test(args.dossiers, output, args.limit, args.complete_only)


if __name__ == "__main__":
    asyncio.run(main())
