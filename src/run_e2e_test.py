#!/usr/bin/env python3
"""
E2E тест полного пайплайна валидации.

Режимы запуска:
    # Интерактивный режим (без аргументов)
    python run_e2e_test.py

    # CLI режим с конкретными артикулами
    python run_e2e_test.py --articles LR108984,A0993200104 --limit 20

    # CLI режим со всеми артикулами из пересечения
    python run_e2e_test.py --all-articles --limit 50

    # Загрузка из JSON файла (legacy)
    python run_e2e_test.py --data test_data/e2e_real_test.json --limit 10

Требования:
    1. Воркеры на сервере 64.188.67.76 должны быть запущены
    2. БД ebay_validation_info доступна
    3. БД ebay_the_newestt доступна (для загрузки eBay items)
"""

import asyncio
import json
import argparse
import sys
from dataclasses import replace
from pathlib import Path
from decimal import Decimal
from datetime import datetime

import structlog

# Добавляем корень проекта в путь (для импорта src.*)
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.models import EbayListing
from src.orchestrator.orchestrator import Orchestrator
from src.config import config, Config
from src.db.connection import get_pool, load_min_prices_from_cache
from src.db.ebay_connection import (
    get_available_articles,
    load_ebay_items,
    load_ebay_items_per_article,
    close_pools as close_ebay_pools,
)

# Путь к src для файлов данных
src_path = Path(__file__).parent

logger = structlog.get_logger(__name__)


async def fetch_detailed_results(db_pool, session_id: int) -> dict:
    """Загрузка детальных результатов валидации из БД."""
    async with db_pool.acquire() as conn:
        rows = await conn.fetch('''
            SELECT
                id, ebay_item_id, smart_article, decision, reject_type,
                reject_reason, max_buy_price, reasoning, created_at
            FROM public.validation_history
            WHERE session_id = $1
            ORDER BY id DESC
        ''', session_id)

    items = []
    articles_data = {}

    for row in rows:
        item = {
            'ebay_item_id': row['ebay_item_id'],
            'smart_article': row['smart_article'],
            'decision': row['decision'],
            'reject_type': row['reject_type'],
            'reject_reason': row['reject_reason'],
            'max_buy_price': float(row['max_buy_price']) if row['max_buy_price'] else None,
            'reasoning': row['reasoning'],
            'created_at': row['created_at'].isoformat() if row['created_at'] else None,
        }
        items.append(item)

        article = row['smart_article']
        if article not in articles_data:
            articles_data[article] = {
                'total': 0, 'buy': 0, 'reject': 0, 'clarify': 0,
                'reject_reasons': {},
            }
        articles_data[article]['total'] += 1
        decision = row['decision']
        if decision in ('buy', 'reject', 'clarify'):
            articles_data[article][decision] += 1
        if decision == 'reject' and row['reject_type']:
            reason = row['reject_type']
            articles_data[article]['reject_reasons'][reason] = \
                articles_data[article]['reject_reasons'].get(reason, 0) + 1

    summary = {
        'total': len(items),
        'buy': sum(1 for i in items if i['decision'] == 'buy'),
        'reject': sum(1 for i in items if i['decision'] == 'reject'),
        'clarify': sum(1 for i in items if i['decision'] == 'clarify'),
    }

    return {'summary': summary, 'articles': articles_data, 'items': items}


def load_ebay_listings_from_json(file_path: str, limit: int = None) -> list[EbayListing]:
    """Загрузка EbayListing из JSON файла (legacy)."""
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    items = data.get('items', [])
    if limit:
        items = items[:limit]

    listings = []
    for item in items:
        listing = EbayListing(
            id=item['id'],
            number=item['number'],
            query=item.get('query', item.get('smart', '')),
            title=item['title'],
            description=item.get('description', ''),
            price=Decimal(str(item['price'])),
            price_without_delivery=Decimal(str(item['price_without_delivery'])),
            delivery_price=Decimal(str(item['delivery_price'])),
            condition=item.get('condition', 'New'),
            location=item.get('location', ''),
            seller=item.get('seller', ''),
            seller_id=item.get('seller_id'),
            item_specifics=item.get('item_specifics', {}),
            brand_values=item.get('brand_values', []),
            article_values=item.get('article_values', []),
            country_region=item.get('country_region', ''),
            articles=item.get('articles', []),
            matched_articles_from_db=item.get('matched_articles_from_db', []),
            smart=item.get('smart'),
        )
        listings.append(listing)
    return listings


def convert_db_items_to_listings(db_items: list[dict]) -> list[EbayListing]:
    """Конвертация items из БД в EbayListing."""
    listings = []
    for item in db_items:
        listing = EbayListing(
            id=item['id'],
            number=item['number'],
            query=item.get('smart', ''),
            title=item['title'],
            description=item.get('description', ''),
            price=Decimal(str(item['price'])),
            price_without_delivery=Decimal(str(item['price_without_delivery'])),
            delivery_price=Decimal(str(item['delivery_price'])),
            condition=item.get('condition', 'New'),
            location=item.get('location', ''),
            seller=item.get('seller', ''),
            seller_id=None,
            item_specifics={},
            brand_values=[],
            article_values=[],
            country_region='',
            articles=item.get('articles', []),
            matched_articles_from_db=item.get('matched_articles_from_db', []),
            smart=item.get('smart'),
        )
        listings.append(listing)
    return listings


async def pre_filter_listings(
    listings: list[EbayListing],
    pool,
    margin_percent: float = 0.40,
    delivery_usd: float = 18.0,
) -> tuple[list[EbayListing], dict]:
    """
    Предварительная фильтрация eBay объявлений по экономической формуле.

    Формула: ebay_price <= min_price_avito × (1 - margin) - delivery

    Args:
        listings: список eBay объявлений
        pool: asyncpg connection pool
        margin_percent: маржа (0.40 = 40%)
        delivery_usd: стоимость доставки в USD

    Returns:
        (filtered_listings, stats)
    """
    # 1. Собираем уникальные smart_article
    smart_articles = list({l.smart for l in listings if l.smart})

    # 2. Загружаем min_price_avito из кэша
    min_prices = await load_min_prices_from_cache(pool, smart_articles)

    # 3. Фильтруем объявления
    filtered = []
    stats = {
        "total": len(listings),
        "no_smart": 0,
        "no_cache": 0,
        "price_too_high": 0,
        "passed": 0,
        "by_article": {},  # статистика по артикулам
    }

    for listing in listings:
        # Нет smart_article — пропускаем
        if not listing.smart:
            stats["no_smart"] += 1
            continue

        # Инициализируем статистику артикула
        if listing.smart not in stats["by_article"]:
            stats["by_article"][listing.smart] = {
                "total": 0, "passed": 0, "rejected": 0, "no_cache": 0
            }
        stats["by_article"][listing.smart]["total"] += 1

        # Нет в кэше — пропускаем
        min_price = min_prices.get(listing.smart)
        if min_price is None:
            stats["no_cache"] += 1
            stats["by_article"][listing.smart]["no_cache"] += 1
            continue

        # Расчёт max_buy_price = min_price × 0.60 - $18
        multiplier = Decimal(str(1 - margin_percent))
        delivery = Decimal(str(delivery_usd))
        max_buy = min_price * multiplier - delivery

        # Проверка
        if listing.price <= max_buy:
            filtered.append(listing)
            stats["passed"] += 1
            stats["by_article"][listing.smart]["passed"] += 1
        else:
            stats["price_too_high"] += 1
            stats["by_article"][listing.smart]["rejected"] += 1

    return filtered, stats


async def interactive_mode() -> dict:
    """
    Интерактивный режим выбора параметров теста.

    Returns:
        dict с параметрами: articles, limit, use_real_avito, use_real_agent1
    """
    print("=" * 60)
    print("E2E ТЕСТ ВАЛИДАЦИИ — ИНТЕРАКТИВНЫЙ РЕЖИМ")
    print("=" * 60)

    # Загрузка доступных артикулов
    print("\nЗагрузка доступных артикулов (eBay + Avito)...")
    available = await get_available_articles()

    if not available:
        print("❌ Нет артикулов в пересечении eBay и Avito!")
        sys.exit(1)

    total_ebay = sum(a['ebay_count'] for a in available)
    print(f"\nНайдено {len(available)} артикулов ({total_ebay} eBay items):\n")

    print(f"  {'#':<3} {'Артикул':<15} {'eBay':>6} {'Avito':>6}")
    print("  " + "-" * 35)
    for i, art in enumerate(available, 1):
        print(f"  {i:<3} {art['article']:<15} {art['ebay_count']:>6} {art['avito_count']:>6}")

    # Выбор артикулов
    print(f"\n  all = все артикулы")
    choice = input("\nВыберите артикулы [1,2,3 или all]: ").strip().lower()

    if choice == 'all' or choice == '':
        selected_articles = [a['article'] for a in available]
    else:
        try:
            indices = [int(x.strip()) - 1 for x in choice.split(',')]
            selected_articles = [available[i]['article'] for i in indices if 0 <= i < len(available)]
        except (ValueError, IndexError):
            print("❌ Неверный ввод, используем все артикулы")
            selected_articles = [a['article'] for a in available]

    print(f"\nВыбрано артикулов: {len(selected_articles)}")

    # Лимит артикулов
    default_limit = 10
    limit_input = input(f"Лимит артикулов [{default_limit}]: ").strip()
    limit = int(limit_input) if limit_input else default_limit

    # Режим работы
    use_real = input("Использовать реальный Agent 1? [Y/n]: ").strip().lower()
    use_real_agent1 = use_real != 'n'

    use_avito = input("Использовать реальный Avito Parser? [Y/n]: ").strip().lower()
    use_real_avito = use_avito != 'n'

    return {
        'articles': selected_articles,
        'limit': limit,
        'use_real_avito': use_real_avito,
        'use_real_agent1': use_real_agent1,
    }


async def run_e2e_test(
    listings: list[EbayListing],
    use_real_avito: bool = True,
    use_real_agent1: bool = True,
    source: str = "db",
    top_cheapest: int = None,
) -> dict:
    """
    Запуск E2E теста.

    Args:
        listings: Список EbayListing для тестирования
        use_real_avito: Использовать реальный Avito Parser
        use_real_agent1: Использовать реальный Agent 1
        source: Источник данных ("db" или путь к файлу)
        top_cheapest: Оставить только N самых дешёвых объявлений (None = все)

    Returns:
        Результаты теста
    """
    start_time = datetime.now()
    results = {
        'start_time': start_time.isoformat(),
        'source': source,
        'use_real_avito': use_real_avito,
        'use_real_agent1': use_real_agent1,
        'total_listings': len(listings),
    }

    # Статистика по артикулам
    articles = set()
    for l in listings:
        if l.smart:
            articles.add(l.smart)
    results['unique_articles'] = len(articles)
    results['articles_list'] = list(articles)

    print("\n" + "=" * 60)
    print("ЗАПУСК ПАЙПЛАЙНА")
    print("=" * 60)
    print(f"Items: {len(listings)}")
    print(f"Артикулов: {len(articles)}")
    print(f"Real Avito: {use_real_avito}")
    print(f"Real Agent 1: {use_real_agent1}")

    # Подключение к БД
    print("\n[1/4] Подключение к БД...")
    db_pool = None
    try:
        db_pool = await get_pool()
        print("      БД подключена")
    except Exception as e:
        print(f"      ОШИБКА подключения к БД: {e}")
        results['error'] = f"DB connection failed: {e}"
        return results

    # Создание Orchestrator
    print("\n[2/4] Создание Orchestrator...")

    # Кастомный config если задан top_cheapest
    custom_config = None
    if top_cheapest is not None:
        custom_config = replace(config, AGENT1_TOP_CHEAPEST=top_cheapest)
        print(f"      Top cheapest: {top_cheapest} объявлений")

    orchestrator = Orchestrator(
        use_real_avito_parser=use_real_avito,
        use_real_agent1=use_real_agent1,
        db_pool=db_pool,
        custom_config=custom_config,
    )

    # Запуск пайплайна
    print("\n[3/4] Запуск пайплайна...")
    print("      (это может занять время)")
    print("-" * 60)

    try:
        session_id = await orchestrator.process_batch(listings)
        results['session_id'] = session_id
        results['status'] = 'success'
        print(f"\n✅ Пайплайн завершён! Session ID: {session_id}")

        # Загрузка детальных результатов
        if db_pool and session_id:
            print("\n[4/4] Загрузка детальных результатов...")
            detailed = await fetch_detailed_results(db_pool, session_id)
            results['summary'] = detailed['summary']
            results['articles'] = detailed['articles']
            results['items'] = detailed['items']
            print(f"      Загружено {len(detailed['items'])} результатов")

    except Exception as e:
        logger.exception("Pipeline failed", error=str(e))
        results['status'] = 'failed'
        results['error'] = str(e)
        print(f"\n❌ Ошибка пайплайна: {e}")

    # Закрытие соединений
    if hasattr(orchestrator, 'avito_parser') and hasattr(orchestrator.avito_parser, 'close'):
        await orchestrator.avito_parser.close()

    # Время выполнения
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    results['end_time'] = end_time.isoformat()
    results['duration_seconds'] = duration

    # Вывод результатов
    print("\n" + "=" * 60)
    print("РЕЗУЛЬТАТЫ")
    print("=" * 60)
    print(f"Статус: {results.get('status', 'unknown')}")
    print(f"Время: {duration:.1f} сек")
    print(f"Items: {results['total_listings']}")
    print(f"Артикулов: {results['unique_articles']}")
    if results.get('session_id'):
        print(f"Session ID: {results['session_id']}")

    if results.get('summary'):
        s = results['summary']
        print(f"\n--- Решения ---")
        print(f"  BUY:     {s['buy']}")
        print(f"  REJECT:  {s['reject']}")
        print(f"  CLARIFY: {s['clarify']}")

    if results.get('articles'):
        print(f"\n--- По артикулам ---")
        for article, data in results['articles'].items():
            reasons = ', '.join(f"{k}:{v}" for k, v in data['reject_reasons'].items())
            print(f"  {article}: {data['total']} items (buy:{data['buy']}, reject:{data['reject']}) {reasons}")

    if results.get('error'):
        print(f"\nОшибка: {results['error']}")

    return results


async def main():
    parser = argparse.ArgumentParser(
        description='E2E тест пайплайна валидации',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python run_e2e_test.py                              # Интерактивный режим
  python run_e2e_test.py --all-articles --limit 50   # Все артикулы, 50 items
  python run_e2e_test.py --articles LR108984 --limit 10
  python run_e2e_test.py --data test_data/e2e_real_test.json  # Из JSON (legacy)
        """
    )
    parser.add_argument(
        '--articles',
        help='Артикулы через запятую (например: LR108984,A0993200104)'
    )
    parser.add_argument(
        '--all-articles',
        action='store_true',
        help='Использовать все артикулы из пересечения eBay + Avito'
    )
    parser.add_argument(
        '--data',
        help='Путь к JSON файлу с тестовыми данными (legacy режим)'
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=10,
        help='Ограничить количество артикулов (по умолчанию: 10)'
    )
    parser.add_argument(
        '--items-per-article',
        type=int,
        default=20,
        help='Максимум eBay items на каждый артикул (по умолчанию: 20)'
    )
    parser.add_argument(
        '--mock-avito',
        action='store_true',
        help='Использовать mock вместо реального Avito Parser'
    )
    parser.add_argument(
        '--mock-agent1',
        action='store_true',
        help='Использовать mock вместо реального Agent 1'
    )
    parser.add_argument(
        '--top-cheapest',
        type=int,
        default=None,
        help='Оставить только N самых дешёвых объявлений для расчёта min_price (по умолчанию: все)'
    )
    parser.add_argument(
        '--pre-filter',
        action='store_true',
        help='Предварительная фильтрация: оставить только объявления, которые могут пройти валидацию по цене (маржа 40%%, доставка $18)'
    )

    args = parser.parse_args()

    try:
        # Определяем режим работы
        if args.data:
            # Legacy режим — загрузка из JSON
            data_path = Path(args.data)
            if not data_path.is_absolute():
                data_path = src_path / args.data
            if not data_path.exists():
                print(f"❌ Файл не найден: {data_path}")
                sys.exit(1)

            print(f"Загрузка из JSON: {data_path}")
            listings = load_ebay_listings_from_json(str(data_path), args.limit)
            source = str(data_path)

        elif args.articles or args.all_articles:
            # CLI режим — загрузка из БД
            if args.all_articles:
                print("Загрузка всех артикулов из пересечения...")
                available = await get_available_articles()
                # --limit ограничивает количество АРТИКУЛОВ
                if args.limit and args.limit < len(available):
                    selected_articles = [a['article'] for a in available[:args.limit]]
                else:
                    selected_articles = [a['article'] for a in available]
            else:
                selected_articles = [a.strip() for a in args.articles.split(',')]

            print(f"Артикулов: {len(selected_articles)}")
            print(f"Items на артикул: {args.items_per_article}")
            if len(selected_articles) <= 10:
                print(f"Артикулы: {selected_articles}")

            print("\nЗагрузка eBay items из БД...")
            # Загружаем items с лимитом на каждый артикул
            db_items = await load_ebay_items_per_article(
                selected_articles,
                items_per_article=args.items_per_article
            )
            listings = convert_db_items_to_listings(db_items)
            print(f"Загружено items: {len(listings)}")
            source = f"db:{len(selected_articles)}_articles"

        else:
            # Интерактивный режим
            params = await interactive_mode()
            # limit в интерактивном режиме = количество артикулов
            selected_articles = params['articles'][:params['limit']] if params['limit'] else params['articles']
            print(f"\nЗагрузка eBay items из БД...")
            db_items = await load_ebay_items_per_article(
                selected_articles,
                items_per_article=20  # default для интерактивного режима
            )
            listings = convert_db_items_to_listings(db_items)
            print(f"Загружено items: {len(listings)}")
            source = f"db:{len(selected_articles)}_articles"
            args.mock_avito = not params['use_real_avito']
            args.mock_agent1 = not params['use_real_agent1']

        if not listings:
            print("❌ Нет данных для тестирования!")
            sys.exit(1)

        # Предварительная фильтрация (если включена)
        if args.pre_filter:
            print("\n" + "=" * 60)
            print("ПРЕДВАРИТЕЛЬНАЯ ФИЛЬТРАЦИЯ")
            print("=" * 60)
            print("Формула: ebay_price <= min_price_avito × 0.60 - $18")
            print("  (маржа 40%, доставка $18)")

            # Подключаемся к БД для получения min_price из кэша
            try:
                db_pool = await get_pool()
            except Exception as e:
                print(f"\n❌ Ошибка подключения к БД: {e}")
                sys.exit(1)

            original_count = len(listings)
            listings, stats = await pre_filter_listings(listings, db_pool)

            print(f"\n--- Результаты ---")
            print(f"  Всего объявлений:      {stats['total']}")
            print(f"  Без smart_article:     {stats['no_smart']}")
            print(f"  Нет в кэше:            {stats['no_cache']}")
            print(f"  Цена слишком высокая:  {stats['price_too_high']}")
            print(f"  ✅ Прошли фильтр:      {stats['passed']}")

            if stats["by_article"]:
                print(f"\n--- По артикулам ---")
                for article, data in stats["by_article"].items():
                    if data["no_cache"] > 0:
                        print(f"  {article}: нет в кэше ({data['no_cache']})")
                    else:
                        print(f"  {article}: {data['passed']}/{data['total']} прошли")

            if not listings:
                print("\n❌ Ни одно объявление не прошло предфильтрацию!")
                print("   Возможные причины:")
                print("   - min_price_avito не заполнен в кэше")
                print("   - eBay цены выше расчётного max_buy_price")
                sys.exit(1)

            print(f"\n✅ После фильтрации: {len(listings)} из {original_count}")

        # Запуск теста
        results = await run_e2e_test(
            listings=listings,
            use_real_avito=not args.mock_avito,
            use_real_agent1=not args.mock_agent1,
            source=source,
            top_cheapest=args.top_cheapest,
        )

        # Сохранение результатов
        results_file = src_path / 'test_data' / 'e2e_results.json'
        with open(results_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2, default=str)
        print(f"\nРезультаты сохранены: {results_file}")

    finally:
        # Закрытие пулов соединений
        await close_ebay_pools()


if __name__ == '__main__':
    asyncio.run(main())
