#!/usr/bin/env python3
"""
Полный тест Wave 3: Serper → Scrapfly → валидация → агрегация → сохранение.

Тестирует полный пайплайн web-search включая:
- Поиск через Serper
- Фильтрация aftermarket
- Скрейпинг через Scrapfly AI extraction
- Конвертация валют через Exchange API
- Валидация цен и весов
- Агрегация результатов
- Сохранение в БД

Результаты сохраняются в JSON файл для каждого артикула.
"""

import asyncio
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.config import VALIDATION_INFO, OEM_BRANDS, SCRAPFLY_API_KEY
from src.stages.web_search.search import (
    full_web_search,
    NoSearchFlagsError,
    FatalAPIError,
    ExchangeAPIFailed,
)
from src.stages.web_search.scrapfly_client import ScrapflyFatalError, ScrapflyCreditsExhausted
from src.stages.web_search.pending import clear_pending_urls, close_pool as close_pending_pool
from src.stages.web_search.results_storage import close_pool as close_results_pool

# Артикулы для теста (меньше чем в полном тесте — экономим Scrapfly credits)
TEST_ARTICLES = [
    "A0009052504",  # Mercedes
    "LR011710",     # Land Rover
    "4M1820021C",   # Audi
    "703500806",    # BMW
    "420893796",    # Porsche
]

# Семафор для параллельных запросов (экономим API)
SEMAPHORE = asyncio.Semaphore(2)  # Максимум 2 артикула одновременно


def decimal_to_float(obj):
    """Конвертер Decimal для JSON."""
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


async def process_article(article: str, index: int, total: int) -> dict:
    """Обработка одного артикула через полный пайплайн."""

    async with SEMAPHORE:
        start_time = datetime.now()
        print(f"\n[{index}/{total}] {article} — начало обработки...")

        result = {
            "article": article,
            "timestamp": start_time.isoformat(),
            "success": False,
            "error": None,
            "duration_seconds": 0,
            "pipeline": {
                "serper_phase": {},
                "scrapfly_phase": {},
                "validation_phase": {},
                "aggregation_phase": {},
            },
            "final_result": {
                "min_price_usd": None,
                "min_price_source": None,
                "min_price_brand": None,
                "weight_kg": None,
                "weight_source": None,
                "status": None,
            },
        }

        try:
            # Очистка старых данных
            await clear_pending_urls(article)

            # Полный пайплайн
            web_result = await full_web_search(
                smart_article=article,
                search_price=True,
                search_weight=True,
            )

            # Записываем результаты
            result["pipeline"]["serper_phase"] = {
                "pending_urls_count": len(web_result.pending_urls),
                "snippet_weights_count": len(web_result.extracted_weights),
                "is_recovery_mode": web_result.is_recovery_mode,
            }

            if web_result.aggregated:
                agg = web_result.aggregated

                result["pipeline"]["aggregation_phase"] = {
                    "valid_prices": agg.search_stats.get("valid_prices", 0),
                    "invalid_prices": agg.search_stats.get("invalid_prices", 0),
                    "total_prices": agg.search_stats.get("total_prices", 0),
                    "all_prices": agg.all_prices[:5],  # Первые 5 для краткости
                }

                result["final_result"] = {
                    "min_price_usd": float(agg.min_price_usa) if agg.min_price_usa else None,
                    "min_price_source": agg.min_price_source_url,
                    "min_price_brand": agg.min_price_brand,
                    "weight_kg": float(agg.weight_kg) if agg.weight_kg else None,
                    "weight_source": agg.weight_source,
                    "status": web_result.status,
                }

            result["success"] = True
            elapsed = (datetime.now() - start_time).total_seconds()
            result["duration_seconds"] = round(elapsed, 2)

            price_str = f"${result['final_result']['min_price_usd']:.2f}" if result['final_result']['min_price_usd'] else "N/A"
            weight_str = f"{result['final_result']['weight_kg']:.3f}kg" if result['final_result']['weight_kg'] else "N/A"

            print(f"    ✅ price={price_str}, weight={weight_str}, "
                  f"status={result['final_result']['status']} [{elapsed:.1f}s]")

        except NoSearchFlagsError as e:
            result["error"] = f"NoSearchFlagsError: {e}"
            print(f"    ❌ {result['error']}")

        except FatalAPIError as e:
            result["error"] = f"FatalAPIError (Serper): {e}"
            print(f"    ❌ {result['error']}")

        except ScrapflyFatalError as e:
            result["error"] = f"ScrapflyFatalError: {e}"
            print(f"    🛑 FATAL: {result['error']}")
            raise  # Прерываем весь батч

        except ScrapflyCreditsExhausted as e:
            result["error"] = f"ScrapflyCreditsExhausted: {e}"
            print(f"    💰 {result['error']}")
            # Не прерываем — результаты частично сохранены

        except ExchangeAPIFailed as e:
            result["error"] = f"ExchangeAPIFailed: {e}"
            print(f"    🛑 FATAL: {result['error']}")
            raise  # Прерываем весь батч

        except Exception as e:
            result["error"] = f"{type(e).__name__}: {e}"
            print(f"    ❌ {result['error']}")

        return result


async def main():
    start_time = datetime.now()

    print("="*80)
    print("  WAVE 3 FULL PIPELINE TEST (Serper + Scrapfly)")
    print(f"  Время запуска: {start_time.isoformat()}")
    print(f"  Артикулов: {len(TEST_ARTICLES)}")
    print(f"  БД: {VALIDATION_INFO.dsn}")
    print(f"  Scrapfly API: {'*' * 10}{SCRAPFLY_API_KEY[-10:] if len(SCRAPFLY_API_KEY) > 10 else '***'}")
    print("="*80)

    # Последовательная обработка (экономим credits)
    results = []
    fatal_error = None

    for i, article in enumerate(TEST_ARTICLES):
        try:
            result = await process_article(article, i+1, len(TEST_ARTICLES))
            results.append(result)
        except (ScrapflyFatalError, ExchangeAPIFailed) as e:
            fatal_error = str(e)
            results.append({
                "article": article,
                "success": False,
                "error": f"FATAL: {e}",
            })
            break  # Прерываем на fatal ошибке

    # Закрытие пулов
    await close_pending_pool()
    await close_results_pool()

    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Статистика
    successful = sum(1 for r in results if r.get("success"))
    with_price = sum(1 for r in results if r.get("final_result", {}).get("min_price_usd"))
    with_weight = sum(1 for r in results if r.get("final_result", {}).get("weight_kg"))

    # Формирование итогового отчёта
    report = {
        "meta": {
            "test_name": "Wave 3 Full Pipeline (Serper + Scrapfly)",
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": round(duration, 2),
            "articles_count": len(TEST_ARTICLES),
            "processed_count": len(results),
            "fatal_error": fatal_error,
        },
        "summary": {
            "successful": successful,
            "failed": len(results) - successful,
            "with_price": with_price,
            "with_weight": with_weight,
        },
        "config": {
            "oem_brands": list(OEM_BRANDS)[:10],
            "scrapfly_key_suffix": SCRAPFLY_API_KEY[-10:] if len(SCRAPFLY_API_KEY) > 10 else "***",
        },
        "results": results,
    }

    # Сохранение в JSON
    output_dir = Path(__file__).parent / "results"
    output_dir.mkdir(exist_ok=True)

    output_file = output_dir / f"wave3-scrapfly-{start_time.strftime('%Y%m%d-%H%M%S')}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=decimal_to_float)

    # Вывод итогов
    print(f"\n{'='*80}")
    print("  ИТОГИ")
    print("="*80)
    print(f"\n  Успешно: {successful}/{len(results)}")
    print(f"  С ценой: {with_price}")
    print(f"  С весом: {with_weight}")
    print(f"  Время: {duration:.1f} секунд")
    if fatal_error:
        print(f"\n  ⚠️  FATAL ERROR: {fatal_error}")
    print(f"\n  Результаты сохранены: {output_file}")
    print("="*80)

    return report


if __name__ == "__main__":
    asyncio.run(main())
