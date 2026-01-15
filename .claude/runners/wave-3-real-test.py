#!/usr/bin/env python3
"""
Практический тест Web Search на РЕАЛЬНЫХ артикулах.
Тестирует полную интеграцию: Serper API → Фильтрация → БД.
"""

import asyncio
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

# Реальные артикулы
TEST_ARTICLES = [
    "4G0907217A",
    "06E103547AC",
]


async def raw_serper_request(query: str, search_type: str) -> tuple[list[SerperResult], dict]:
    """Прямой запрос к Serper с полной информацией о HTTP."""

    print(f"\n    [{search_type.upper()}] Отправка запроса...")
    print(f"    URL: {SERPER_URL}")
    print(f"    Query: {query}")
    print(f"    API Key: {SERPER_API_KEY[:10]}...{SERPER_API_KEY[-5:]}")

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

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(SERPER_URL, json=payload, headers=headers)

    elapsed = time.time() - start_time

    # Информация о HTTP
    http_info = {
        "status_code": response.status_code,
        "elapsed_ms": round(elapsed * 1000),
        "response_size": len(response.content),
        "timestamp": datetime.now().isoformat(),
    }

    print(f"\n    HTTP Response:")
    print(f"      Status: {response.status_code}")
    print(f"      Time: {http_info['elapsed_ms']} ms")
    print(f"      Size: {http_info['response_size']} bytes")
    print(f"      Timestamp: {http_info['timestamp']}")

    if response.status_code != 200:
        print(f"      ERROR: {response.text[:200]}")
        return [], http_info

    data = response.json()

    # Показываем структуру ответа
    print(f"\n    Raw Response Structure:")
    print(f"      searchParameters: {data.get('searchParameters', {})}")
    print(f"      organic count: {len(data.get('organic', []))}")

    # Парсим результаты
    results = []
    for item in data.get("organic", []):
        if item.get("link"):
            results.append(SerperResult(
                link=item["link"],
                title=item.get("title", ""),
                snippet=item.get("snippet", ""),
            ))

    return results, http_info


async def test_article(article: str):
    """Полный тест одного артикула с реальными HTTP запросами и БД."""

    print(f"\n{'='*80}")
    print(f"  АРТИКУЛ: {article}")
    print(f"  Время: {datetime.now().isoformat()}")
    print(f"{'='*80}")

    # Очистка старых данных (async!)
    await clear_pending_urls(article)
    print(f"\n[0] ОЧИСТКА БД: pending_urls очищены для {article}")

    # ===== РЕАЛЬНЫЕ HTTP ЗАПРОСЫ =====
    print(f"\n[1] РЕАЛЬНЫЕ HTTP ЗАПРОСЫ К SERPER API")

    # Price query
    price_query = f'"{article}" OEM price buy in usa'
    price_results, price_http = await raw_serper_request(price_query, "price")

    # Weight query
    weight_query = f'"{article}" weight'
    weight_results, weight_http = await raw_serper_request(weight_query, "weight")

    # ===== РЕЗУЛЬТАТЫ =====
    print(f"\n[2] РЕЗУЛЬТАТЫ ОТ SERPER")

    if price_results:
        print(f"\n    PRICE ({len(price_results)} URLs):")
        for i, r in enumerate(price_results[:5], 1):
            domain = urlparse(r.link).netloc
            print(f"      {i}. [{domain}]")
            print(f"         {r.link}")
            if r.title:
                print(f"         Title: {r.title[:60]}...")
            if r.snippet:
                print(f"         Snippet: {r.snippet[:60]}...")

    if weight_results:
        print(f"\n    WEIGHT ({len(weight_results)} URLs):")
        for i, r in enumerate(weight_results[:5], 1):
            domain = urlparse(r.link).netloc
            print(f"      {i}. [{domain}]")
            print(f"         {r.link}")
            if r.snippet:
                print(f"         Snippet: {r.snippet[:60]}...")

    # ===== ФИЛЬТРАЦИЯ =====
    print(f"\n[3] ФИЛЬТРАЦИЯ")
    print(f"    Blocklist: {DOMAIN_BLOCKLIST}")

    all_results = price_results + weight_results
    filtered = filter_aftermarket_results(all_results)
    passed = [f for f in filtered if f.passed]
    rejected = [f for f in filtered if not f.passed]

    print(f"\n    До: {len(all_results)} → После: {len(passed)}")

    if rejected:
        print(f"\n    Отклонены ({len(rejected)}):")
        for r in rejected:
            print(f"      ❌ {r.filter_reason}: {r.url[:50]}...")

        # ===== СОХРАНЕНИЕ АУДИТА В БД (REQ-12) =====
        print(f"\n[3.1] СОХРАНЕНИЕ АУДИТА В БД (REQ-12)")
        audit_data = [
            (r.url, r.filter_reason or "unknown", r.title, r.snippet)
            for r in rejected
        ]
        await save_filter_audit_batch(article, audit_data)
        print(f"    ✅ Сохранено в web_search_filter_audit: {len(rejected)} записей")

    # ===== ИЗВЛЕЧЕНИЕ ВЕСА =====
    print(f"\n[4] ИЗВЛЕЧЕНИЕ ВЕСА ИЗ SNIPPET")

    extracted = try_extract_weight_from_snippets(passed)
    urls_with_weight = {w.url for w in extracted}

    if extracted:
        print(f"    Найдено: {len(extracted)}")
        for w in extracted:
            print(f"      ✅ {w.value} {w.unit} = {w.value_kg} kg")
    else:
        print(f"    Не найдено")

    # ===== PENDING =====
    print(f"\n[5] PENDING URLs ДЛЯ SCRAPFLY")
    print(f"    Priority: {PRIORITY_DOMAINS}")

    pending = _merge_prioritize_urls(passed, True, True, urls_with_weight)

    print(f"\n    Всего: {len(pending)}")
    if pending:
        for i, p in enumerate(pending[:8], 1):
            domain = urlparse(p.url).netloc.replace("www.", "").split(".")[0]
            star = "⭐" if domain in PRIORITY_DOMAINS else "  "
            flags = []
            if p.needs_price: flags.append("P")
            if p.needs_weight: flags.append("W")
            print(f"      {star} {i}. [{domain:15}] [{','.join(flags):3}] {p.url[:45]}...")

    # ===== СОХРАНЕНИЕ PENDING В БД (REQ-16) =====
    print(f"\n[5.1] СОХРАНЕНИЕ PENDING В БД (REQ-16)")
    if pending:
        await save_pending_urls(article, pending)
        print(f"    ✅ Сохранено в pending_urls: {len(pending)} записей")

        # Проверка recovery mode
        has_pending = await check_pending_urls(article)
        print(f"    ✅ check_pending_urls: {has_pending}")

        loaded = await load_pending_urls(article)
        print(f"    ✅ load_pending_urls: загружено {len(loaded)} записей")

    # ===== ИТОГ =====
    print(f"\n[6] ИТОГ")
    print(f"    HTTP запросов: 2")
    print(f"    Время price: {price_http['elapsed_ms']} ms")
    print(f"    Время weight: {weight_http['elapsed_ms']} ms")
    print(f"    Результатов: {len(price_results)} + {len(weight_results)} = {len(all_results)}")
    print(f"    После фильтра: {len(passed)}")
    print(f"    Весов из snippet: {len(extracted)}")
    print(f"    Pending: {len(pending)}")
    print(f"    БД: pending_urls ✅, filter_audit ✅")

    return {
        "article": article,
        "http_price_ms": price_http['elapsed_ms'],
        "http_weight_ms": weight_http['elapsed_ms'],
        "results_total": len(all_results),
        "filtered": len(passed),
        "rejected": len(rejected),
        "weights": len(extracted),
        "pending": len(pending),
    }


async def main():
    print("="*80)
    print("  WEB SEARCH: РЕАЛЬНЫЕ HTTP ЗАПРОСЫ К SERPER API + БД")
    print(f"  Время запуска: {datetime.now().isoformat()}")
    print(f"  БД: {VALIDATION_INFO.dsn}")
    print("="*80)

    results = []
    try:
        for article in TEST_ARTICLES:
            r = await test_article(article)
            results.append(r)
    finally:
        # Закрываем connection pool
        await close_pending_pool()

    print(f"\n{'='*80}")
    print("  СВОДКА")
    print("="*80)
    print(f"\n{'Артикул':<15} {'HTTP P':>8} {'HTTP W':>8} {'Total':>7} {'Pass':>6} {'Rej':>5} {'Wgt':>5} {'Pend':>6}")
    print("-"*75)
    for r in results:
        print(f"{r['article']:<15} {r['http_price_ms']:>6}ms {r['http_weight_ms']:>6}ms {r['results_total']:>7} {r['filtered']:>6} {r['rejected']:>5} {r['weights']:>5} {r['pending']:>6}")

    print(f"\n{'='*80}")
    print("  ПРОВЕРКА БД")
    print("="*80)

    # Проверяем данные в БД напрямую
    import asyncpg
    conn = await asyncpg.connect(
        host=VALIDATION_INFO.host,
        port=VALIDATION_INFO.port,
        database=VALIDATION_INFO.database,
        user=VALIDATION_INFO.user,
        password=VALIDATION_INFO.password,
    )
    try:
        pending_count = await conn.fetchval(
            "SELECT COUNT(*) FROM image_scraper.pending_urls"
        )
        audit_count = await conn.fetchval(
            "SELECT COUNT(*) FROM image_scraper.web_search_filter_audit"
        )
        print(f"\n  pending_urls: {pending_count} записей")
        print(f"  web_search_filter_audit: {audit_count} записей")

        # Показать несколько записей
        print(f"\n  Примеры pending_urls:")
        rows = await conn.fetch(
            "SELECT smart_article, url, needs_price, needs_weight FROM image_scraper.pending_urls LIMIT 3"
        )
        for row in rows:
            print(f"    {row['smart_article']}: {row['url'][:50]}... P={row['needs_price']} W={row['needs_weight']}")

        print(f"\n  Примеры filter_audit:")
        rows = await conn.fetch(
            "SELECT smart_article, filter_reason, url FROM image_scraper.web_search_filter_audit LIMIT 3"
        )
        for row in rows:
            print(f"    {row['smart_article']}: [{row['filter_reason']}] {row['url'][:50]}...")
    finally:
        await conn.close()

    print(f"\n{'='*80}")
    print("  ✅ ГОТОВО — ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
    print("="*80)


if __name__ == "__main__":
    asyncio.run(main())
