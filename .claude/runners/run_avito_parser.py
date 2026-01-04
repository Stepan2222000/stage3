#!/usr/bin/env python3
"""
Раннер для Avito Parser с автоматическим экспортом результатов.

Загружает passed артикулы из zamer_sys, парсит объявления и сохраняет
результаты в удобном формате для проверки.

Режимы запуска:
    # Интерактивный режим
    python run_avito_parser.py

    # CLI со всеми passed артикулами (pre-filtering включён по умолчанию, $40)
    python run_avito_parser.py --all --limit 100

    # CLI с конкретными артикулами
    python run_avito_parser.py --articles 0004218700,0005061300

    # Изменить порог pre-filtering
    python run_avito_parser.py --all --limit 50 --min-ebay-price 30.0

    # Отключить pre-filtering
    python run_avito_parser.py --all --limit 50 --no-prefilter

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
import structlog

from src.config import ZAMER_SYS, VALIDATION_INFO, MARGIN_PERCENT, MARGIN_MIN_USD
from src.db.queries import PASSED_LISTINGS_CTE
from src.stages.avito_data_scrape.local.controller import Controller
from src.stages.avito_data_scrape.container.app.database import Database
from src.stages.currency import get_usd_rate, rub_to_usd

logger = structlog.get_logger(__name__)

# Папка для результатов
RESULTS_DIR = project_root / "results"


async def export_images_and_build_json(
    article_results: Dict[str, Any],
    output_dir: Path,
    min_ebay_price: Optional[float],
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
        min_ebay_price: Минимальная цена eBay (для метаданных)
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

    for articulum, result in article_results.items():
        total_from_cache += result.from_cache
        total_newly_parsed += result.newly_parsed
        total_failed += result.failed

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
            "min_ebay_price_usd": min_ebay_price,
            "margin_percent": MARGIN_PERCENT,
            "margin_min_usd": MARGIN_MIN_USD,
            "usd_rate": float(rate),
        },
        "summary": {
            "total_listings": len(listings_json),
            "from_cache": total_from_cache,
            "newly_parsed": total_newly_parsed,
            "failed": total_failed,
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
) -> tuple[Dict[str, Any], Dict[str, Any], datetime, datetime]:
    """
    Запуск теста парсера Avito.

    Args:
        articles: Список артикулов для парсинга
        timeout_seconds: Таймаут ожидания (сек)
        poll_interval: Интервал проверки статусов (сек)
        min_ebay_price: Минимальная цена eBay для pre-filtering (опционально)
        enable_progress_bar: Показывать progress bar

    Returns:
        (results_dict, article_results, start_time, end_time)
    """
    start_time = datetime.now()
    article_results = {}

    print("\n" + "=" * 60)
    print("ЗАПУСК ПАРСЕРА")
    print("=" * 60)
    print(f"Артикулов: {len(articles)}")
    print(f"Таймаут: {timeout_seconds} сек")
    if min_ebay_price:
        print(f"Pre-filtering: eBay >= ${min_ebay_price}")
    else:
        print("Pre-filtering: ОТКЛЮЧЕН")

    # Создание контроллера
    controller = Controller()

    results = {"status": "unknown"}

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

    return results, article_results, start_time, end_time


async def main():
    parser = argparse.ArgumentParser(
        description="Avito Parser с автоматическим экспортом результатов",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Примеры:
  python run_avito_parser.py                              # Интерактивный режим
  python run_avito_parser.py --all --limit 100            # Pre-filtering $40 (по умолчанию)
  python run_avito_parser.py --all --limit 50 --min-ebay-price 30.0  # Pre-filtering $30
  python run_avito_parser.py --all --limit 50 --no-prefilter         # Без pre-filtering
  python run_avito_parser.py --articles 0004218700        # Конкретный артикул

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
        default=40.0,
        help="Минимальная цена eBay для pre-filtering (по умолчанию: $40)",
    )
    parser.add_argument(
        "--no-prefilter",
        action="store_true",
        help="Отключить pre-filtering по цене",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="Отключить progress bar",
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

        # Определяем min_ebay_price (с учётом --no-prefilter)
        if args.no_prefilter:
            min_ebay_price = None
            print("Pre-filtering: ОТКЛЮЧЕН (--no-prefilter)")
        else:
            min_ebay_price = Decimal(str(args.min_ebay_price))
            print(f"Pre-filtering: eBay >= ${min_ebay_price}")

        # Запуск теста
        results, article_results, start_time, end_time = await run_parser_test(
            articles=articles,
            timeout_seconds=args.timeout,
            poll_interval=args.poll_interval,
            min_ebay_price=min_ebay_price,
            enable_progress_bar=not args.no_progress,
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
                min_ebay_price=float(min_ebay_price) if min_ebay_price else None,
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
        logger.exception("Runner failed", error=str(e))
        print(f"\nКритическая ошибка: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
