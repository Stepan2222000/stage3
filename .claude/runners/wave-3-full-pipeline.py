#!/usr/bin/env python3
"""
Полный тест пайплайна Wave 4 (Web Search) на реальных артикулах.
Сохраняет результаты в JSON файл.
"""

import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.config import (
    SERPER_API_KEY,
    SERPER_GL,
    SERPER_HL,
    SERPER_NUM_RESULTS,
    PRIORITY_DOMAINS,
    DOMAIN_BLOCKLIST,
    VALIDATION_INFO,
)
from src.stages.web_search.filters import filter_aftermarket_results
from src.stages.web_search.weight_extractor import try_extract_weight_from_snippets
from src.stages.web_search.pending import (
    clear_pending_urls,
    save_pending_urls,
    load_pending_urls,
    check_pending_urls,
    close_pool as close_pending_pool,
)
from src.stages.web_search.storage import save_filter_audit_batch
from src.stages.web_search.search import _merge_prioritize_urls
from src.stages.web_search.serper_client import SerperResult

SERPER_URL = "https://google.serper.dev/search"

# Артикулы из .claude/context/1.md
TEST_ARTICLES = [
    "A0009052504",
    "507032478",
    "4M1820021C",
    "295100863",
    "703500806",
    "420893796",
    "A0009055205",
    "A0009054503",
    "703500814",
    "LR011710",
    "505073438",
    "267000648",
    "278003606",
    "706001373",
    "5143629-067",
    "512061233",
    "860201728",
    "515178038",
    "1520836",
    "2410615",
    "715003585",
    "715000550",
    "715004450",
    "3211066",
    "703500923",
    "5135113",
    "420611407",
    "888761Q04",
    "420632371",
    "715002459",
]

# Семафор для параллельных запросов
SEMAPHORE = asyncio.Semaphore(3)  # Максимум 3 артикула одновременно


async def serper_request(query: str, search_type: str) -> tuple[list[SerperResult], dict]:
    """Запрос к Serper API с retry."""

    payload = {
        "q": query,
        "gl": SERPER_GL,
        "hl": SERPER_HL,
        "num": SERPER_NUM_RESULTS,
    }

    headers = {
        "X-API-KEY": SERPER_API_KEY,
        "Content-Type": "application/json",
    }

    start_time = time.time()

    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(SERPER_URL, json=payload, headers=headers)
            break
        except (httpx.TimeoutException, httpx.ReadTimeout) as e:
            if attempt == 2:
                return [], {"status_code": 0, "elapsed_ms": 0, "error": str(e)}
            await asyncio.sleep(2 ** attempt)

    elapsed = time.time() - start_time

    http_info = {
        "status_code": response.status_code,
        "elapsed_ms": round(elapsed * 1000),
        "response_size": len(response.content),
    }

    if response.status_code != 200:
        http_info["error"] = response.text[:200]
        return [], http_info

    data = response.json()

    results = []
    for item in data.get("organic", []):
        if item.get("link"):
            results.append(SerperResult(
                link=item["link"],
                title=item.get("title", ""),
                snippet=item.get("snippet", ""),
            ))

    return results, http_info


async def process_article(article: str, index: int, total: int) -> dict:
    """Обработка одного артикула через полный пайплайн."""

    async with SEMAPHORE:
        start_time = time.time()
        print(f"\n[{index}/{total}] {article} — начало обработки...")

        result = {
            "article": article,
            "timestamp": datetime.now().isoformat(),
            "success": False,
            "error": None,
            "http_price": {},
            "http_weight": {},
            "serper_results": 0,
            "filtered_count": 0,
            "rejected_count": 0,
            "rejected_reasons": [],
            "weights_extracted": [],
            "pending_urls_count": 0,
            "pending_urls": [],
            "db_operations": {
                "pending_saved": False,
                "audit_saved": False,
            },
        }

        try:
            # Очистка старых данных
            await clear_pending_urls(article)

            # Параллельные запросы к Serper
            price_query = f'"{article}" OEM price buy in usa'
            weight_query = f'"{article}" weight'

            price_task = serper_request(price_query, "price")
            weight_task = serper_request(weight_query, "weight")

            (price_results, price_http), (weight_results, weight_http) = await asyncio.gather(
                price_task, weight_task
            )

            result["http_price"] = price_http
            result["http_weight"] = weight_http

            all_results = price_results + weight_results
            result["serper_results"] = len(all_results)

            # Собираем множества URL по источникам
            price_urls = {r.link for r in price_results}
            weight_urls = {r.link for r in weight_results}

            if not all_results:
                result["error"] = "No results from Serper"
                print(f"    ⚠️  Нет результатов от Serper")
                return result

            # Фильтрация
            filtered = filter_aftermarket_results(all_results)
            passed = [f for f in filtered if f.passed]
            rejected = [f for f in filtered if not f.passed]

            result["filtered_count"] = len(passed)
            result["rejected_count"] = len(rejected)
            result["rejected_reasons"] = [
                {"url": r.url, "reason": r.filter_reason}
                for r in rejected
            ]

            # Сохранение аудита фильтрации (REQ-12)
            if rejected:
                audit_data = [
                    (r.url, r.filter_reason or "unknown", r.title, r.snippet)
                    for r in rejected
                ]
                await save_filter_audit_batch(article, audit_data)
                result["db_operations"]["audit_saved"] = True

            # Извлечение веса
            extracted = try_extract_weight_from_snippets(passed)
            urls_with_weight = {w.url for w in extracted}

            result["weights_extracted"] = [
                {"value": w.value, "unit": w.unit, "kg": w.value_kg, "url": w.url}
                for w in extracted
            ]

            # Формирование pending URLs с флагами по источнику
            pending = _merge_prioritize_urls(passed, price_urls, weight_urls, urls_with_weight)

            result["pending_urls_count"] = len(pending)
            result["pending_urls"] = [
                {
                    "url": p.url,
                    "needs_price": p.needs_price,
                    "needs_weight": p.needs_weight,
                    "title": p.title[:100] if p.title else None,
                    "snippet": p.snippet[:150] if p.snippet else None,
                }
                for p in pending[:10]  # Первые 10 для краткости
            ]

            # Сохранение в БД (REQ-16)
            if pending:
                await save_pending_urls(article, pending)
                result["db_operations"]["pending_saved"] = True

            result["success"] = True
            elapsed = time.time() - start_time

            print(f"    ✅ Serper: {len(all_results)} → Filtered: {len(passed)} → "
                  f"Weights: {len(extracted)} → Pending: {len(pending)} [{elapsed:.1f}s]")

        except Exception as e:
            result["error"] = str(e)
            print(f"    ❌ Ошибка: {e}")

        return result


async def main():
    start_time = datetime.now()

    print("="*80)
    print("  WAVE 4 FULL PIPELINE TEST")
    print(f"  Время запуска: {start_time.isoformat()}")
    print(f"  Артикулов: {len(TEST_ARTICLES)}")
    print(f"  БД: {VALIDATION_INFO.dsn}")
    print("="*80)

    # Обработка всех артикулов
    tasks = [
        process_article(article, i+1, len(TEST_ARTICLES))
        for i, article in enumerate(TEST_ARTICLES)
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Обработка исключений
    processed_results = []
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            processed_results.append({
                "article": TEST_ARTICLES[i],
                "success": False,
                "error": str(r),
            })
        else:
            processed_results.append(r)

    # Закрытие пула
    await close_pending_pool()

    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Статистика
    successful = sum(1 for r in processed_results if r.get("success"))
    total_serper = sum(r.get("serper_results", 0) for r in processed_results)
    total_filtered = sum(r.get("filtered_count", 0) for r in processed_results)
    total_rejected = sum(r.get("rejected_count", 0) for r in processed_results)
    total_weights = sum(len(r.get("weights_extracted", [])) for r in processed_results)
    total_pending = sum(r.get("pending_urls_count", 0) for r in processed_results)

    # Формирование итогового отчёта
    report = {
        "meta": {
            "test_name": "Wave 4 Full Pipeline Test",
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": round(duration, 2),
            "articles_count": len(TEST_ARTICLES),
        },
        "summary": {
            "successful": successful,
            "failed": len(TEST_ARTICLES) - successful,
            "total_serper_results": total_serper,
            "total_filtered": total_filtered,
            "total_rejected": total_rejected,
            "total_weights_extracted": total_weights,
            "total_pending_urls": total_pending,
        },
        "config": {
            "serper_num_results": SERPER_NUM_RESULTS,
            "domain_blocklist": DOMAIN_BLOCKLIST,
            "priority_domains": PRIORITY_DOMAINS,
        },
        "results": processed_results,
    }

    # Сохранение в JSON
    output_dir = Path(__file__).parent / "results"
    output_dir.mkdir(exist_ok=True)

    output_file = output_dir / f"wave4-{start_time.strftime('%Y%m%d-%H%M%S')}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # Вывод итогов
    print(f"\n{'='*80}")
    print("  ИТОГИ")
    print("="*80)
    print(f"\n  Успешно: {successful}/{len(TEST_ARTICLES)}")
    print(f"  Время: {duration:.1f} секунд")
    print(f"\n  Serper результатов: {total_serper}")
    print(f"  После фильтрации: {total_filtered}")
    print(f"  Отклонено: {total_rejected}")
    print(f"  Весов извлечено: {total_weights}")
    print(f"  Pending URLs: {total_pending}")
    print(f"\n  Результаты сохранены: {output_file}")
    print("="*80)

    return report


if __name__ == "__main__":
    asyncio.run(main())
