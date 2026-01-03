#!/usr/bin/env python3
"""
Раннер для тестирования Avito Parser.

Загружает passed артикулы из zamer_sys и передаёт в Controller для парсинга.

Режимы запуска:
    # Интерактивный режим
    python run_avito_parser.py

    # CLI с конкретными артикулами
    python run_avito_parser.py --articles 0004218700,0005061300 --limit 10

    # CLI со всеми passed артикулами (с лимитом)
    python run_avito_parser.py --all --limit 100

    # С pre-filtering по цене (опционально)
    python run_avito_parser.py --all --limit 50 --min-ebay-price 15.0

Требования:
    1. БД zamer_sys доступна (порт 5419)
    2. БД ebay_validation_info доступна (порт 5401)
    3. Воркеры на сервере должны быть запущены (для парсинга)
"""

import asyncio
import argparse
import sys
from pathlib import Path
from decimal import Decimal
from datetime import datetime
from typing import List, Optional, Dict, Any
import json

# Добавляем корень проекта в путь
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

import asyncpg
import structlog

from src.config import ZAMER_SYS, VALIDATION_INFO
from src.db.queries import PASSED_LISTINGS_CTE
from src.stages.avito_data_scrape.local.controller import Controller
from src.stages.avito_data_scrape.container.app.database import Database

logger = structlog.get_logger(__name__)


async def get_passed_articles(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Получить список passed артикулов из zamer_sys.

    Логика: AI валидация приоритет над mechanical.
    - Если есть AI и passed=true → подходит
    - Если нет AI, но mechanical passed=true → подходит

    Returns:
        List[{articulum, avito_count}] отсортированный по количеству объявлений
    """
    pool = await asyncpg.create_pool(
        host=ZAMER_SYS.host,
        port=ZAMER_SYS.port,
        database=ZAMER_SYS.database,
        user=ZAMER_SYS.user,
        password=ZAMER_SYS.password,
        min_size=1,
        max_size=3,
    )

    try:
        query = PASSED_LISTINGS_CTE + """
        SELECT articulum, COUNT(DISTINCT avito_item_id) as avito_count
        FROM all_passed
        GROUP BY articulum
        ORDER BY avito_count DESC
        """

        if limit:
            query += f" LIMIT {limit}"

        rows = await pool.fetch(query)

        return [{"articulum": row["articulum"], "avito_count": row["avito_count"]} for row in rows]
    finally:
        await pool.close()


async def get_articles_with_stats(articles: List[str]) -> List[Dict[str, Any]]:
    """
    Получить статистику по конкретным артикулам.

    Args:
        articles: Список артикулов

    Returns:
        List[{articulum, avito_count}]
    """
    pool = await asyncpg.create_pool(
        host=ZAMER_SYS.host,
        port=ZAMER_SYS.port,
        database=ZAMER_SYS.database,
        user=ZAMER_SYS.user,
        password=ZAMER_SYS.password,
        min_size=1,
        max_size=3,
    )

    try:
        rows = await pool.fetch(
            PASSED_LISTINGS_CTE + """
            SELECT articulum, COUNT(DISTINCT avito_item_id) as avito_count
            FROM all_passed
            WHERE articulum = ANY($1)
            GROUP BY articulum
            ORDER BY avito_count DESC
            """,
            articles,
        )

        return [{"articulum": row["articulum"], "avito_count": row["avito_count"]} for row in rows]
    finally:
        await pool.close()


async def interactive_mode() -> Dict[str, Any]:
    """
    Интерактивный режим выбора параметров теста.

    Returns:
        Dict с параметрами: articles, timeout, enable_progress
    """
    print("=" * 60)
    print("AVITO PARSER TEST — ИНТЕРАКТИВНЫЙ РЕЖИМ")
    print("=" * 60)

    # Загрузка топ артикулов
    print("\nЗагрузка passed артикулов из zamer_sys...")
    available = await get_passed_articles(limit=50)

    if not available:
        print("Нет passed артикулов!")
        sys.exit(1)

    total_avito = sum(a["avito_count"] for a in available)
    print(f"\nТоп 20 артикулов (всего {len(available)}, {total_avito} Avito объявлений):\n")

    print(f"  {'#':<3} {'Артикул':<20} {'Avito':>8}")
    print("  " + "-" * 35)
    for i, art in enumerate(available[:20], 1):
        print(f"  {i:<3} {art['articulum']:<20} {art['avito_count']:>8}")

    # Выбор артикулов
    print(f"\n  all = все {len(available)} артикулов")
    choice = input("\nВыберите артикулы [1,2,3 или all]: ").strip().lower()

    if choice == "all" or choice == "":
        selected = [a["articulum"] for a in available]
    else:
        try:
            indices = [int(x.strip()) - 1 for x in choice.split(",")]
            selected = [available[i]["articulum"] for i in indices if 0 <= i < len(available)]
        except (ValueError, IndexError):
            print("Неверный ввод, используем первые 10")
            selected = [a["articulum"] for a in available[:10]]

    print(f"\nВыбрано артикулов: {len(selected)}")

    # Таймаут
    timeout_input = input("Таймаут парсинга (сек) [300]: ").strip()
    timeout = int(timeout_input) if timeout_input else 300

    # Progress bar
    progress_input = input("Показывать progress bar? [Y/n]: ").strip().lower()
    enable_progress = progress_input != "n"

    return {
        "articles": selected,
        "timeout": timeout,
        "enable_progress": enable_progress,
    }


async def run_parser_test(
    articles: List[str],
    timeout_seconds: int = 300,
    poll_interval: int = 5,
    min_ebay_price: Optional[Decimal] = None,
    enable_progress_bar: bool = True,
) -> Dict[str, Any]:
    """
    Запуск теста парсера Avito.

    Args:
        articles: Список артикулов для парсинга
        timeout_seconds: Таймаут ожидания (сек)
        poll_interval: Интервал проверки статусов (сек)
        min_ebay_price: Минимальная цена eBay для pre-filtering (опционально)
        enable_progress_bar: Показывать progress bar

    Returns:
        Результаты теста
    """
    start_time = datetime.now()
    results = {
        "start_time": start_time.isoformat(),
        "articles_count": len(articles),
        "articles": articles[:20],  # первые 20 для логов
        "timeout_seconds": timeout_seconds,
        "min_ebay_price": float(min_ebay_price) if min_ebay_price else None,
    }

    print("\n" + "=" * 60)
    print("ЗАПУСК ПАРСЕРА")
    print("=" * 60)
    print(f"Артикулов: {len(articles)}")
    print(f"Таймаут: {timeout_seconds} сек")
    if min_ebay_price:
        print(f"Pre-filtering: eBay >= ${min_ebay_price}")

    # Создание контроллера
    controller = Controller()

    try:
        # Запуск парсинга
        print("\n[1/3] Запрос к zamer_sys + проверка кэша...")

        article_results = await controller.process_articles_with_cache(
            articles=articles,
            timeout_seconds=timeout_seconds,
            poll_interval=poll_interval,
            min_ebay_price=min_ebay_price,
            enable_progress_bar=enable_progress_bar,
        )

        # Сбор статистики
        total_listings = 0
        total_from_cache = 0
        total_newly_parsed = 0
        total_failed = 0

        articles_stats = []
        for articulum, result in article_results.items():
            total_listings += len(result.listings)
            total_from_cache += result.from_cache
            total_newly_parsed += result.newly_parsed
            total_failed += result.failed

            articles_stats.append({
                "articulum": articulum,
                "total": len(result.listings),
                "from_cache": result.from_cache,
                "newly_parsed": result.newly_parsed,
                "failed": result.failed,
            })

        results["status"] = "success"
        results["total_listings"] = total_listings
        results["from_cache"] = total_from_cache
        results["newly_parsed"] = total_newly_parsed
        results["failed"] = total_failed
        results["articles_stats"] = articles_stats

        print(f"\n[2/3] Парсинг завершён!")
        print(f"  Всего объявлений: {total_listings}")
        print(f"  Из кэша: {total_from_cache}")
        print(f"  Новых спарсено: {total_newly_parsed}")
        print(f"  Ошибок: {total_failed}")

    except Exception as e:
        logger.exception("Parser test failed", error=str(e))
        results["status"] = "failed"
        results["error"] = str(e)
        print(f"\nОШИБКА: {e}")

    finally:
        # Закрытие соединений
        print("\n[3/3] Закрытие соединений...")
        await controller.close()

    # Время выполнения
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    results["end_time"] = end_time.isoformat()
    results["duration_seconds"] = duration

    # Вывод результатов
    print("\n" + "=" * 60)
    print("РЕЗУЛЬТАТЫ")
    print("=" * 60)
    print(f"Статус: {results.get('status', 'unknown')}")
    print(f"Время: {duration:.1f} сек")
    print(f"Артикулов: {len(articles)}")

    if results.get("status") == "success":
        print(f"\n--- Объявления ---")
        print(f"  Всего:     {results['total_listings']}")
        print(f"  Из кэша:   {results['from_cache']}")
        print(f"  Новых:     {results['newly_parsed']}")
        print(f"  Ошибок:    {results['failed']}")

        if articles_stats:
            print(f"\n--- По артикулам (топ 10) ---")
            for stat in articles_stats[:10]:
                print(f"  {stat['articulum']}: {stat['total']} (cache:{stat['from_cache']}, new:{stat['newly_parsed']}, fail:{stat['failed']})")

    if results.get("error"):
        print(f"\nОшибка: {results['error']}")

    return results


async def main():
    parser = argparse.ArgumentParser(
        description="Тест Avito Parser",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python run_avito_parser.py                              # Интерактивный режим
  python run_avito_parser.py --all --limit 100           # Все passed (лимит 100)
  python run_avito_parser.py --articles 0004218700       # Конкретный артикул
  python run_avito_parser.py --all --limit 50 --min-ebay-price 15.0  # С pre-filter
        """,
    )
    parser.add_argument(
        "--articles",
        help="Артикулы через запятую (например: 0004218700,0005061300)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Использовать все passed артикулы из zamer_sys",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Лимит артикулов (по умолчанию: 50)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Таймаут парсинга в секундах (по умолчанию: 300)",
    )
    parser.add_argument(
        "--poll-interval",
        type=int,
        default=5,
        help="Интервал проверки статусов (по умолчанию: 5 сек)",
    )
    parser.add_argument(
        "--min-ebay-price",
        type=float,
        default=None,
        help="Минимальная цена eBay для pre-filtering (опционально)",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Отключить progress bar",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Сохранить результаты в JSON файл",
    )

    args = parser.parse_args()

    try:
        # Определяем режим работы
        if args.articles:
            # CLI режим с конкретными артикулами
            selected_articles = [a.strip() for a in args.articles.split(",")]
            print(f"Артикулы: {selected_articles}")

            # Проверяем что они есть в passed
            stats = await get_articles_with_stats(selected_articles)
            if not stats:
                print("Указанные артикулы не найдены в passed!")
                sys.exit(1)

            articles = [s["articulum"] for s in stats]

        elif args.all:
            # CLI режим со всеми passed
            print(f"Загрузка passed артикулов (лимит: {args.limit})...")
            available = await get_passed_articles(limit=args.limit)
            articles = [a["articulum"] for a in available]
            print(f"Загружено: {len(articles)} артикулов")

        else:
            # Интерактивный режим
            params = await interactive_mode()
            articles = params["articles"]
            args.timeout = params["timeout"]
            args.no_progress = not params["enable_progress"]

        if not articles:
            print("Нет артикулов для тестирования!")
            sys.exit(1)

        # Запуск теста
        min_ebay_price = Decimal(str(args.min_ebay_price)) if args.min_ebay_price else None

        results = await run_parser_test(
            articles=articles,
            timeout_seconds=args.timeout,
            poll_interval=args.poll_interval,
            min_ebay_price=min_ebay_price,
            enable_progress_bar=not args.no_progress,
        )

        # Сохранение результатов
        if args.output:
            output_path = Path(args.output)
            with open(output_path, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=2, default=str)
            print(f"\nРезультаты сохранены: {output_path}")

    except KeyboardInterrupt:
        print("\n\nПрервано пользователем")
        sys.exit(1)
    except Exception as e:
        logger.exception("Runner failed", error=str(e))
        print(f"\nКритическая ошибка: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
