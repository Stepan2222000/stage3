#!/usr/bin/env python3
"""
Раннер для Avito Parser с автоматическим экспортом результатов.

Загружает passed артикулы из zamer_sys, парсит объявления и сохраняет
результаты в удобном формате для проверки.

Pre-filtering использует реальные цены из БД ebay_the_newestt.
Три стратегии: min (минимальная), avg (средняя), dynamic (средняя + порог).

Режимы запуска:
    # Интерактивный режим
    python run_avito_parser.py

    # CLI со всеми passed артикулами (стратегия min по умолчанию)
    python run_avito_parser.py --all --limit 100

    # CLI с конкретными артикулами
    python run_avito_parser.py --articles 0004218700,0005061300

    # Изменить стратегию eBay
    python run_avito_parser.py --all --limit 50 --ebay-strategy avg
    python run_avito_parser.py --all --limit 50 --ebay-strategy dynamic

Результаты сохраняются в:
    results/run_{timestamp}/
    ├── results.json     # JSON с данными объявлений
    └── images/          # Изображения по папкам
        ├── {avito_id}_{articulum}/
        │   ├── 1.jpg
        │   └── 2.jpg
        └── ...

Требования:
    1. БД zamer_sys доступна (порт 5419)
    2. БД ebay_validation_info доступна (порт 5401)
    3. Воркеры на сервере запущены (автодеплой включён)
"""

import asyncio
import argparse
import sys
from pathlib import Path
from decimal import Decimal
from datetime import datetime
from typing import List, Optional, Dict, Any
import json
import os

# Добавляем корень проекта в путь
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

import asyncpg
import logging

from src.config import ZAMER_SYS, VALIDATION_INFO, MARGIN_PERCENT, MARGIN_MIN_USD, EbayPriceStrategy, MAX_LISTINGS_PER_ARTICULUM
from src.db.queries import PASSED_LISTINGS_CTE
from src.stages.avito_data_scrape.local.controller import Controller
from src.stages.avito_data_scrape.container.app.database import Database
from src.stages.avito_data_scrape.container.app.models import PreFilterStats
from src.stages.currency import get_usd_rate, rub_to_usd

logger = logging.getLogger(__name__)

# Папка для результатов
RESULTS_DIR = project_root / "results"


async def export_images_and_build_json(
    article_results: Dict[str, Any],
    output_dir: Path,
    ebay_strategy: str,
    start_time: datetime,
    end_time: datetime,
) -> Dict[str, Any]:
    """
    Экспорт изображений из БД в локальную папку и формирование JSON.

    Структура:
        output_dir/
        ├── results.json
        └── images/
            ├── {avito_item_id}_{articulum}/
            │   ├── 1.jpg
            │   └── 2.jpg
            └── ...

    Args:
        article_results: Результаты парсинга от Controller
        output_dir: Папка для сохранения
        ebay_strategy: Стратегия расчёта цены eBay (для метаданных)
        start_time: Время начала
        end_time: Время окончания

    Returns:
        Dict с полной структурой результатов для JSON
    """
    images_dir = output_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    # Получаем курс для конвертации
    rate = await get_usd_rate()

    # Собираем все listing_id для batch запроса изображений
    all_listings = []
    for articulum, result in article_results.items():
        for listing in result.listings:
            all_listings.append(listing)

    # Получаем изображения из БД (batch)
    listing_ids = [l.id for l in all_listings]
    images_map = await Database.get_images_by_listing_ids(listing_ids) if listing_ids else {}

    # Формируем JSON структуру
    listings_json = []
    total_images = 0
    total_from_cache = 0
    total_newly_parsed = 0
    total_failed = 0
    total_removed = 0
    total_pending = 0

    for articulum, result in article_results.items():
        total_from_cache += result.from_cache
        total_newly_parsed += result.newly_parsed
        total_failed += result.failed
        total_removed += result.removed
        total_pending += result.pending

        for listing in result.listings:
            # Папка для изображений этого объявления
            listing_images_dir = images_dir / f"{listing.avito_item_id}_{listing.articulum}"
            listing_images_dir.mkdir(parents=True, exist_ok=True)

            # Экспорт изображений
            image_paths = []
            images = images_map.get(listing.id, [])

            for img in images:
                # Сохраняем изображение
                img_filename = f"{img.image_order}.jpg"
                img_path = listing_images_dir / img_filename

                with open(img_path, "wb") as f:
                    f.write(img.image_data)

                # Относительный путь для JSON
                relative_path = f"images/{listing.avito_item_id}_{listing.articulum}/{img_filename}"
                image_paths.append(relative_path)
                total_images += 1

            # Конвертируем цену в USD
            price_usd = None
            if listing.price:
                price_usd = float(rub_to_usd(listing.price, rate))

            # Определяем источник (cache или parsed)
            source = "cache" if listing.avito_item_id in [l.avito_item_id for l in result.cached_listings] else "parsed"

            listings_json.append({
                "avito_item_id": listing.avito_item_id,
                "articulum": listing.articulum,
                "title": listing.title,
                "price_rub": listing.price,
                "price_usd": price_usd,
                "source": source,
                "images": image_paths,
                "images_count": len(image_paths),
                "seller_name": listing.seller_name,
                "url": f"https://www.avito.ru/{listing.avito_item_id}",
            })

    # Формируем финальный JSON
    duration = (end_time - start_time).total_seconds()

    result_json = {
        "meta": {
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": round(duration, 1),
            "articles_count": len(article_results),
            "ebay_strategy": ebay_strategy,
            "margin_percent": MARGIN_PERCENT,
            "margin_min_usd": MARGIN_MIN_USD,
            "usd_rate": float(rate),
        },
        "summary": {
            "total_listings": len(listings_json),
            "from_cache": total_from_cache,
            "newly_parsed": total_newly_parsed,
            "failed": total_failed,
            "removed": total_removed,
            "pending": total_pending,
            "total_images": total_images,
        },
        "listings": listings_json,
    }

    return result_json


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


def print_prefilter_stats(
    stats: PreFilterStats,
    strategy: str,
    margin_percent: float,
    margin_min: float,
) -> None:
    """
    Вывод статистики pre-filtering в консоль.

    Args:
        stats: Статистика pre-filter от controller
        strategy: Название стратегии eBay (min/avg/dynamic)
        margin_percent: Процент маржи
        margin_min: Минимальная маржа USD
    """
    print()
    print(f"[PRE-FILTER] Стратегия: {strategy}, маржа: {int(margin_percent * 100)}% / ${margin_min} min")
    print(f"[PRE-FILTER] Всего в zamer_sys: {stats.total_before} объявлений")
    print(f"[PRE-FILTER] После фильтрации: {stats.total_after} прошли ({stats.pass_rate:.0f}%)")
    print(f"    - Отфильтровано по цене: {stats.filtered_by_price} (невыгодно)")
    print(f"    - Без данных eBay: {stats.filtered_no_ebay} (артикул пропущен)")
    print(f"    - Без цены Avito: {stats.filtered_null_price} (null price)")
    if stats.filtered_conv_error > 0:
        print(f"    - Ошибки конвертации: {stats.filtered_conv_error}")

    # Топ-5 отфильтрованных артикулов
    top_filtered = stats.get_top_filtered(5)
    if top_filtered:
        print()
        print("[PRE-FILTER] Топ-5 отфильтрованных артикулов:")
        for i, art in enumerate(top_filtered, 1):
            if art.filter_rate > 0:
                print(f"    {i}. {art.articulum}: {art.before} -> {art.after} ({art.filter_rate:.0f}% filtered)")
    print()


async def interactive_mode() -> Dict[str, Any]:
    """
    Интерактивный режим выбора параметров теста.

    Returns:
        Dict с параметрами: articles, enable_progress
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

    # Progress bar
    progress_input = input("Показывать progress bar? [Y/n]: ").strip().lower()
    enable_progress = progress_input != "n"

    return {
        "articles": selected,
        "enable_progress": enable_progress,
    }


async def run_parser_test(
    articles: List[str],
    poll_interval: int = 5,
    ebay_strategy: Optional[EbayPriceStrategy] = None,
    enable_progress_bar: bool = True,
    max_per_articulum: int = 0,
    show_prefilter: bool = False,
) -> tuple[Dict[str, Any], Dict[str, Any], datetime, datetime, Optional[PreFilterStats]]:
    """
    Запуск теста парсера Avito.

    Args:
        articles: Список артикулов для парсинга
        poll_interval: Интервал проверки статусов (сек)
        ebay_strategy: Стратегия расчёта цены eBay (min/avg/dynamic)
        enable_progress_bar: Показывать progress bar
        show_prefilter: Показать статистику pre-filtering

    Returns:
        (results_dict, article_results, start_time, end_time, prefilter_stats)
    """
    start_time = datetime.now()
    article_results = {}
    prefilter_stats = None

    # Определяем стратегию (из параметра или по умолчанию)
    strategy = ebay_strategy if ebay_strategy is not None else EbayPriceStrategy.MIN

    print("\n" + "=" * 60)
    print("ЗАПУСК ПАРСЕРА")
    print("=" * 60)
    print(f"Артикулов: {len(articles)}")
    print(f"Pre-filtering: стратегия {strategy.value}")
    if max_per_articulum > 0:
        print(f"Лимит на артикул: {max_per_articulum}")
    else:
        print(f"Лимит на артикул: без ограничений")

    # Создание контроллера
    controller = Controller()

    results = {"status": "unknown"}

    try:
        # Запуск парсинга
        print("\n[1/3] Загрузка данных из 3 БД + фильтрация...")

        article_results, prefilter_stats = await controller.process_articles_with_cache(
            articles=articles,
            poll_interval=poll_interval,
            ebay_strategy=strategy,
            enable_progress_bar=enable_progress_bar,
            max_per_articulum=max_per_articulum,
        )

        # Вывод статистики pre-filter (если флаг включён)
        if show_prefilter and prefilter_stats:
            print_prefilter_stats(
                stats=prefilter_stats,
                strategy=strategy.value,
                margin_percent=MARGIN_PERCENT,
                margin_min=MARGIN_MIN_USD,
            )

        # Сбор статистики
        total_listings = 0
        total_from_cache = 0
        total_newly_parsed = 0
        total_failed = 0
        total_removed = 0
        total_pending = 0

        articles_stats = []
        for articulum, result in article_results.items():
            total_listings += len(result.listings)
            total_from_cache += result.from_cache
            total_newly_parsed += result.newly_parsed
            total_failed += result.failed
            total_removed += result.removed
            total_pending += result.pending

            articles_stats.append({
                "articulum": articulum,
                "total": len(result.listings),
                "from_cache": result.from_cache,
                "newly_parsed": result.newly_parsed,
                "failed": result.failed,
                "removed": result.removed,
                "pending": result.pending,
            })

        results["status"] = "success"
        results["total_listings"] = total_listings
        results["from_cache"] = total_from_cache
        results["newly_parsed"] = total_newly_parsed
        results["failed"] = total_failed
        results["removed"] = total_removed
        results["pending"] = total_pending
        results["articles_stats"] = articles_stats

        print(f"\n[2/3] Парсинг завершён!")
        print(f"  Успешно спарсено: {total_listings}")
        print(f"  Удалено на Avito: {total_removed}")
        print(f"  Ошибок: {total_failed}")
        print(f"  В работе: {total_pending}")

    except Exception as e:
        logger.exception(f"Parser test failed: {e}")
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

    # Вывод результатов
    print("\n" + "=" * 60)
    print("РЕЗУЛЬТАТЫ")
    print("=" * 60)
    print(f"Статус: {results.get('status', 'unknown')}")
    print(f"Время: {duration:.1f} сек")
    print(f"Артикулов: {len(articles)}")

    if results.get("status") == "success":
        print(f"\n--- Объявления ---")
        print(f"  Успешно:   {results['total_listings']}")
        print(f"  Удалено:   {results['removed']}")
        print(f"  Ошибок:    {results['failed']}")
        print(f"  В работе:  {results['pending']}")
        print(f"\n--- Детали ---")
        print(f"  Из кэша:   {results['from_cache']}")
        print(f"  Новых:     {results['newly_parsed']}")

        if articles_stats:
            print(f"\n--- По артикулам (топ 10) ---")
            for stat in articles_stats[:10]:
                print(f"  {stat['articulum']}: ok={stat['total']}, rm={stat['removed']}, fail={stat['failed']}")

    if results.get("error"):
        print(f"\nОшибка: {results['error']}")

    return results, article_results, start_time, end_time, prefilter_stats


async def main():
    parser = argparse.ArgumentParser(
        description="Avito Parser с автоматическим экспортом результатов",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python run_avito_parser.py                              # Интерактивный режим
  python run_avito_parser.py --all --limit 100            # Стратегия min (по умолчанию)
  python run_avito_parser.py --all --limit 50 --ebay-strategy avg      # Средняя цена
  python run_avito_parser.py --all --limit 50 --ebay-strategy dynamic  # Средняя + 20%
  python run_avito_parser.py --articles 0004218700        # Конкретный артикул

Стратегии eBay:
  min     - минимальная цена (консервативно, больше объявлений пройдёт)
  avg     - средняя цена
  dynamic - средняя + 20% (агрессивно, строже фильтрация)

Результаты сохраняются в: results/run_{timestamp}/
  - results.json  — JSON с данными объявлений
  - images/       — изображения по папкам {avito_id}_{articulum}/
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
        "--poll-interval",
        type=int,
        default=5,
        help="Интервал проверки статусов (по умолчанию: 5 сек)",
    )
    parser.add_argument(
        "--ebay-strategy",
        type=str,
        choices=["min", "avg", "dynamic"],
        default="min",
        help="Стратегия расчёта цены eBay: min, avg, dynamic (по умолчанию: min)",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Отключить progress bar",
    )
    parser.add_argument(
        "--max-per-articulum",
        type=int,
        default=None,
        help=f"Макс. объявлений на артикул (по умолчанию: {MAX_LISTINGS_PER_ARTICULUM}, 0 = без лимита)",
    )
    parser.add_argument(
        "--show-prefilter",
        action="store_true",
        help="Показать статистику pre-filtering (сколько отфильтровано и почему)",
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
            args.no_progress = not params["enable_progress"]

        if not articles:
            print("Нет артикулов для тестирования!")
            sys.exit(1)

        # Определяем стратегию eBay
        ebay_strategy = EbayPriceStrategy(args.ebay_strategy)
        print(f"Pre-filtering: стратегия {ebay_strategy.value}")

        # Определяем лимит на артикул
        max_per_art = args.max_per_articulum if args.max_per_articulum is not None else MAX_LISTINGS_PER_ARTICULUM

        # Запуск теста
        results, article_results, start_time, end_time, _ = await run_parser_test(
            articles=articles,
            poll_interval=args.poll_interval,
            ebay_strategy=ebay_strategy,
            enable_progress_bar=not args.no_progress,
            max_per_articulum=max_per_art,
            show_prefilter=args.show_prefilter,
        )

        # Автоматическое сохранение результатов
        if results.get("status") == "success" and article_results:
            # Создаём папку для результатов
            timestamp = start_time.strftime("%Y-%m-%d_%H-%M-%S")
            output_dir = RESULTS_DIR / f"run_{timestamp}"
            output_dir.mkdir(parents=True, exist_ok=True)

            print(f"\n[4/4] Экспорт изображений и сохранение результатов...")

            # Экспорт изображений и формирование JSON
            result_json = await export_images_and_build_json(
                article_results=article_results,
                output_dir=output_dir,
                ebay_strategy=ebay_strategy.value,
                start_time=start_time,
                end_time=end_time,
            )

            # Сохранение JSON
            json_path = output_dir / "results.json"
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(result_json, f, ensure_ascii=False, indent=2, default=str)

            print(f"\n" + "=" * 60)
            print("РЕЗУЛЬТАТЫ СОХРАНЕНЫ")
            print("=" * 60)
            print(f"Папка:       {output_dir}")
            print(f"JSON:        {json_path}")
            print(f"Изображения: {output_dir / 'images'}")
            print(f"Всего фото:  {result_json['summary']['total_images']}")

    except KeyboardInterrupt:
        print("\n\nПрервано пользователем")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Runner failed: {e}")
        print(f"\nКритическая ошибка: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
