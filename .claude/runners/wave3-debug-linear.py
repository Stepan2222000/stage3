#!/usr/bin/env python3
"""Debug Runner для Wave 4 Web Search с линейным JSON выводом.

Линейная структура: каждый URL содержит ВСЮ информацию о себе:
- serper: откуда пришёл (title, snippet, source)
- filter: прошёл ли фильтрацию
- pending: флаги needs_price/needs_weight
- scrapfly: результат скрейпинга
- validation: результат валидации

Запуск:
    python .claude/runners/wave4-debug-linear.py

Результат сохраняется в .claude/runners/results/wave4-debug-{timestamp}.json
"""

import asyncio
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

# Добавляем корень проекта в PYTHONPATH
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.stages.web_search.search import full_web_search, WebSearchResult
from src.stages.web_search.results_storage import close_pool

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-5s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("wave4-debug")

# Тестовые артикулы
TEST_ARTICLES = [
    "31305A3C0D0",
    "A6420948897",
    "31446791",
    "A6421403487",
    "A2709060500",
    "A2224200772",
    "11127553210",
    "A222330680064",
    "009153502864",
    "3W0601025"
]

# ВРЕМЕННО: Исключаем маркетплейсы из JSON (не загрязняют аналитику)
EXCLUDED_DOMAINS = [
    "amazon.com",
    "amazon.co",
    # "ebay.com",  # ВРЕМЕННО включён для анализа
    # "ebay.co",
    "aliexpress.com",
    "alibaba.com",
]


def _is_excluded_marketplace(url: str) -> bool:
    """Проверить является ли URL маркетплейсом (исключаем из аналитики)."""
    url_lower = url.lower()
    return any(domain in url_lower for domain in EXCLUDED_DOMAINS)


def build_linear_urls(result: WebSearchResult) -> list[dict]:
    """Построить линейный список URL с ВСЕЙ информацией по каждому.

    Каждый URL содержит:
    - serper: данные от Serper (title, snippet, source)
    - filter: результат фильтрации (passed, reason)
    - pending: флаги Scrapfly (needs_price, needs_weight)
    - scrapfly: результат скрейпинга
    - validation: результат валидации (price и/или weight)

    ВРЕМЕННО: Исключает amazon, ebay, aliexpress, alibaba.
    """
    # Индексируем данные по URL для быстрого доступа
    serper_by_url = {r["url"]: r for r in result.debug_serper_results}
    filter_by_url = {r["url"]: r for r in result.debug_filtered_results}
    pending_by_url = {p.url: p for p in result.pending_urls}
    scrapfly_by_url = {r["url"]: r for r in result.debug_scrapfly_results}
    validated_prices_by_url = {r["url"]: r for r in result.debug_validated_prices}
    validated_weights_by_url = {r["url"]: r for r in result.debug_validated_weights}

    # Собираем все уникальные URL (в порядке появления)
    all_urls = []
    seen = set()

    # Сначала из serper (порядок поиска)
    for r in result.debug_serper_results:
        url = r["url"]
        # ВРЕМЕННО: Пропускаем маркетплейсы
        if url not in seen and not _is_excluded_marketplace(url):
            all_urls.append(url)
            seen.add(url)

    # Затем из pending (если есть)
    for p in result.pending_urls:
        # ВРЕМЕННО: Пропускаем маркетплейсы
        if p.url not in seen and not _is_excluded_marketplace(p.url):
            all_urls.append(p.url)
            seen.add(p.url)

    # Строим линейный список
    linear_urls = []

    for url in all_urls:
        entry = {"url": url}

        # Serper данные
        if url in serper_by_url:
            s = serper_by_url[url]
            entry["serper"] = {
                "title": s.get("title"),
                "snippet": s.get("snippet"),
                "source": s.get("source"),  # price_search или weight_search
            }

        # Filter данные
        if url in filter_by_url:
            f = filter_by_url[url]
            entry["filter"] = {
                "passed": f.get("passed"),
                "reason": f.get("filter_reason"),
            }

        # Pending данные
        if url in pending_by_url:
            p = pending_by_url[url]
            entry["pending"] = {
                "needs_price": p.needs_price,
                "needs_weight": p.needs_weight,
            }

        # Scrapfly данные
        if url in scrapfly_by_url:
            sf = scrapfly_by_url[url]
            entry["scrapfly"] = {
                "success": sf.get("success"),
                "price": sf.get("price"),
                "currency": sf.get("currency"),
                "is_oem": sf.get("is_oem"),
                "brand": sf.get("brand"),
                "article_found": sf.get("article_found"),
                "in_stock": sf.get("in_stock"),
                "weight": sf.get("weight"),
                "weight_unit": sf.get("weight_unit"),
                "error": sf.get("error"),
                "exception": sf.get("exception"),  # Полный текст ошибки (без ограничения)
            }

        # Validation данные (price и/или weight)
        validation = {}
        if url in validated_prices_by_url:
            vp = validated_prices_by_url[url]
            validation["price"] = {
                "price_original": vp.get("price_original"),
                "currency": vp.get("currency"),
                "price_usd": vp.get("price_usd"),
                "brand": vp.get("brand"),
                "is_valid": vp.get("is_valid"),
                "reason": vp.get("validation_reason"),
            }
        if url in validated_weights_by_url:
            vw = validated_weights_by_url[url]
            validation["weight"] = {
                "weight": vw.get("weight"),
                "weight_unit": vw.get("weight_unit"),
                "weight_kg": vw.get("weight_kg"),
                "is_valid": vw.get("is_valid"),
                "reason": vw.get("validation_reason"),
            }
        if validation:
            entry["validation"] = validation

        linear_urls.append(entry)

    return linear_urls


async def process_article(article: str) -> dict:
    """Обработать один артикул и вернуть структурированный результат."""
    start = datetime.now()

    try:
        result = await full_web_search(
            smart_article=article,
            search_price=True,
            search_weight=True,
        )

        duration = (datetime.now() - start).total_seconds()

        # Строим линейный список URL
        linear_urls = build_linear_urls(result)

        # Snippet weights (отдельно, так как не привязаны к URL в том же формате)
        snippet_weights = [
            {
                "url": w.url,
                "value": w.value,
                "unit": w.unit,
                "value_kg": float(w.value_kg) if w.value_kg else None,
                "source": "snippet",
            }
            for w in result.extracted_weights
        ]

        # Финальный результат
        final_result = None
        if result.aggregated:
            agg = result.aggregated
            final_result = {
                "min_price_usd": float(agg.min_price_usa) if agg.min_price_usa else None,
                "min_price_source": agg.min_price_source_url,
                "min_price_brand": agg.min_price_brand,
                "weight_kg": float(agg.weight_kg) if agg.weight_kg else None,
                "weight_source": agg.weight_source,
                "status": result.status,
            }

        return {
            "article": article,
            "success": True,
            "error": None,
            "duration_seconds": round(duration, 2),
            "urls": linear_urls,
            "snippet_weights": snippet_weights,
            "final_result": final_result,
            "stats": {
                "serper_results": len(result.debug_serper_results),
                "filtered_passed": sum(1 for f in result.debug_filtered_results if f.get("passed")),
                "filtered_rejected": sum(1 for f in result.debug_filtered_results if not f.get("passed")),
                "pending_urls": len(result.pending_urls),
                "scrapfly_scraped": len(result.debug_scrapfly_results),
                "validated_prices": len(result.debug_validated_prices),
                "validated_weights": len(result.debug_validated_weights),
            },
        }

    except Exception as e:
        duration = (datetime.now() - start).total_seconds()
        logger.exception(f"Error processing {article}")
        return {
            "article": article,
            "success": False,
            "error": str(e),
            "duration_seconds": round(duration, 2),
            "urls": [],
            "snippet_weights": [],
            "final_result": None,
            "stats": {},
        }


async def main():
    """Основная точка входа."""
    logger.info("=" * 60)
    logger.info("Wave 4 Debug Runner (Linear JSON)")
    logger.info("=" * 60)

    start_time = datetime.now()

    results = []
    for article in TEST_ARTICLES:
        logger.info(f"\n{'='*40}")
        logger.info(f"Processing: {article}")
        logger.info(f"{'='*40}")

        result = await process_article(article)
        results.append(result)

        # Краткий вывод
        if result["success"]:
            stats = result["stats"]
            final = result["final_result"] or {}
            logger.info(
                f"✓ {article}: "
                f"serper={stats.get('serper_results', 0)}, "
                f"passed={stats.get('filtered_passed', 0)}, "
                f"scraped={stats.get('scrapfly_scraped', 0)}, "
                f"price=${final.get('min_price_usd', 'N/A')}, "
                f"weight={final.get('weight_kg', 'N/A')}kg"
            )
        else:
            logger.error(f"✗ {article}: {result['error']}")

    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Формируем итоговый JSON
    output = {
        "meta": {
            "test_name": "Wave 4 Debug Runner (Linear)",
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": round(duration, 2),
            "articles_count": len(TEST_ARTICLES),
        },
        "results": results,
    }

    # Сохраняем в файл
    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(exist_ok=True)

    timestamp = start_time.strftime("%Y%m%d-%H%M%S")
    output_file = results_dir / f"wave4-debug-{timestamp}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logger.info(f"\n{'='*60}")
    logger.info(f"Results saved to: {output_file}")
    logger.info(f"Total duration: {duration:.1f}s")
    logger.info(f"{'='*60}")

    # Закрываем пул соединений
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
