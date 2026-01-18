#!/usr/bin/env python3
"""
Линейный отчёт Wave 3 (Web Search) — плоская JSON структура.

Для каждого артикула показывает ВСЕ ссылки:
- Источник (PRICE / WEIGHT / PRICE + WEIGHT)
- Title, Snippet
- Статус (PASSED / REJECTED с причиной)
- Извлечённый вес (если есть)
- Флаги needs_price, needs_weight
- SKIP пометка (если оба флага false)

Использование:
    # С жёстко закодированными артикулами (по умолчанию)
    python lab/runners/wave-3-linear-report.py

    # С артикулами из wave5-articles.json
    python lab/runners/wave-3-linear-report.py --articles-file docs/data/wave5-articles.json

    # С лимитом
    python lab/runners/wave-3-linear-report.py --articles-file docs/data/wave5-articles.json --limit 20
"""

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime
from pathlib import Path
import httpx

project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.config import (
    SERPER_API_KEY,
    SERPER_GL,
    SERPER_HL,
    SERPER_NUM_RESULTS,
)
from src.stages.web_search.filters import filter_aftermarket_results
from src.stages.web_search.weight_extractor import try_extract_weight_from_snippets
from src.stages.web_search.serper_client import SerperResult

SERPER_URL = "https://google.serper.dev/search"

# Тестовые артикулы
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

SEMAPHORE = asyncio.Semaphore(3)


async def serper_request(query: str) -> list[SerperResult]:
    """Запрос к Serper API."""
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

    response = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(SERPER_URL, json=payload, headers=headers)
            break
        except (httpx.TimeoutException, httpx.ReadTimeout):
            if attempt == 2:
                return []
            await asyncio.sleep(2 ** attempt)

    if response is None or response.status_code != 200:
        return []

    data = response.json()
    return [
        SerperResult(
            link=item["link"],
            title=item.get("title", ""),
            snippet=item.get("snippet", ""),
        )
        for item in data.get("organic", [])
        if item.get("link")
    ]


async def process_article(article: str, index: int, total: int) -> dict:
    """Обработка артикула с линейным выводом всех URL."""

    async with SEMAPHORE:
        start_time = time.time()
        print(f"\n[{index}/{total}] {article} — обработка...")

        result = {
            "article": article,
            "timestamp": datetime.now().isoformat(),
            "urls": [],
            "summary": {
                "total": 0,
                "passed": 0,
                "rejected": 0,
                "with_weight": 0,
                "pending": 0,
                "skipped": 0,
            },
        }

        # Параллельные запросы к Serper
        price_query = f'"{article}" OEM price buy in usa'
        weight_query = f'"{article}" weight'

        price_results, weight_results = await asyncio.gather(
            serper_request(price_query),
            serper_request(weight_query),
        )

        # Множества URL по источникам
        price_urls = {r.link for r in price_results}
        weight_urls = {r.link for r in weight_results}

        # Объединяем все результаты (с сохранением информации об источнике)
        all_results_map: dict[str, SerperResult] = {}
        for r in price_results + weight_results:
            if r.link not in all_results_map:
                all_results_map[r.link] = r

        all_results = list(all_results_map.values())

        if not all_results:
            print(f"    ⚠️  Нет результатов от Serper")
            return result

        # Фильтрация
        filtered = filter_aftermarket_results(all_results)

        # Извлечение веса из snippet (только для passed)
        passed_filtered = [f for f in filtered if f.passed]
        extracted_weights = try_extract_weight_from_snippets(passed_filtered)
        urls_with_weight = {w.url: w for w in extracted_weights}

        # Формируем линейный список URL
        for f in filtered:
            url = f.url

            # Определяем источник
            in_price = url in price_urls
            in_weight = url in weight_urls
            if in_price and in_weight:
                source = "PRICE + WEIGHT"
            elif in_price:
                source = "PRICE"
            else:
                source = "WEIGHT"

            # Базовая структура
            url_entry = {
                "url": url,
                "source": source,
                "title": f.title,
                "snippet": f.snippet,
                "status": "PASSED" if f.passed else "REJECTED",
                "reject_reason": f.filter_reason if not f.passed else None,
                "extracted_weight": None,
                "needs_price": None,
                "needs_weight": None,
                "skip": False,
                "skip_reason": None,
            }

            if f.passed:
                result["summary"]["passed"] += 1

                # Извлечённый вес
                if url in urls_with_weight:
                    w = urls_with_weight[url]
                    url_entry["extracted_weight"] = {
                        "value": w.value,
                        "unit": w.unit,
                        "kg": w.value_kg,
                    }
                    result["summary"]["with_weight"] += 1

                # Флаги по источнику
                needs_price = in_price
                needs_weight = in_weight and url not in urls_with_weight

                url_entry["needs_price"] = needs_price
                url_entry["needs_weight"] = needs_weight

                # SKIP логика
                if not needs_price and not needs_weight:
                    url_entry["skip"] = True
                    if url in urls_with_weight:
                        url_entry["skip_reason"] = "weight_already_extracted"
                    else:
                        url_entry["skip_reason"] = "no_flags_needed"
                    result["summary"]["skipped"] += 1
                else:
                    result["summary"]["pending"] += 1
            else:
                result["summary"]["rejected"] += 1

            result["urls"].append(url_entry)

        result["summary"]["total"] = len(filtered)
        elapsed = time.time() - start_time

        print(
            f"    ✅ Total: {result['summary']['total']} | "
            f"Passed: {result['summary']['passed']} | "
            f"Rejected: {result['summary']['rejected']} | "
            f"Weight: {result['summary']['with_weight']} | "
            f"Pending: {result['summary']['pending']} | "
            f"Skip: {result['summary']['skipped']} [{elapsed:.1f}s]"
        )

        return result


def load_articles_from_file(file_path: Path) -> list[str]:
    """Загрузка articles из JSON файла."""
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # Поддержка формата wave5-articles.json
    if 'all_articles' in data:
        return data['all_articles']
    # Поддержка списка
    if isinstance(data, list):
        return data
    # Поддержка формата с oem/non_oem
    if 'oem_articles' in data and 'non_oem_articles' in data:
        return list(set(data['oem_articles'] + data['non_oem_articles']))

    raise ValueError(f"Неподдерживаемый формат файла: {file_path}")


async def main():
    parser = argparse.ArgumentParser(description="Wave 3 Linear Report")
    parser.add_argument('--articles-file', type=Path, help='JSON файл с артикулами')
    parser.add_argument('--limit', type=int, help='Лимит артикулов для обработки')
    parser.add_argument('--output', type=Path, help='Путь к выходному файлу')
    args = parser.parse_args()

    # Определяем список артикулов
    if args.articles_file:
        if not args.articles_file.exists():
            print(f"❌ Файл не найден: {args.articles_file}")
            sys.exit(1)
        articles = load_articles_from_file(args.articles_file)
        print(f"📂 Загружено {len(articles)} артикулов из {args.articles_file.name}")
    else:
        articles = TEST_ARTICLES
        print(f"📋 Используются встроенные тестовые артикулы ({len(articles)} шт)")

    if args.limit:
        articles = articles[:args.limit]
        print(f"⚠️  Лимит: {args.limit} артикулов")

    start_time = datetime.now()

    print("=" * 80)
    print("  WAVE 3 LINEAR REPORT")
    print(f"  Время: {start_time.isoformat()}")
    print(f"  Артикулов: {len(articles)}")
    print("=" * 80)

    # Обработка
    tasks = [
        process_article(article, i + 1, len(articles))
        for i, article in enumerate(articles)
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Обработка исключений
    processed = []
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            processed.append({
                "article": articles[i],
                "error": str(r),
                "urls": [],
                "summary": {"total": 0, "passed": 0, "rejected": 0, "with_weight": 0, "pending": 0, "skipped": 0},
            })
        else:
            processed.append(r)

    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    # Общая статистика
    total_urls = sum(r["summary"]["total"] for r in processed)
    total_passed = sum(r["summary"]["passed"] for r in processed)
    total_rejected = sum(r["summary"]["rejected"] for r in processed)
    total_weight = sum(r["summary"]["with_weight"] for r in processed)
    total_pending = sum(r["summary"]["pending"] for r in processed)
    total_skipped = sum(r["summary"]["skipped"] for r in processed)

    report = {
        "meta": {
            "report_type": "Wave 3 Linear Report (Wave 5 data)",
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "duration_seconds": round(duration, 2),
            "articles_count": len(articles),
            "articles_source": str(args.articles_file) if args.articles_file else "builtin",
        },
        "totals": {
            "urls": total_urls,
            "passed": total_passed,
            "rejected": total_rejected,
            "with_weight_extracted": total_weight,
            "pending_for_scraping": total_pending,
            "skipped": total_skipped,
        },
        "articles": processed,
    }

    # Сохранение
    if args.output:
        output_file = args.output
    else:
        output_dir = project_root / "lab" / "results"
        output_dir.mkdir(exist_ok=True)
        output_file = output_dir / f"wave3-linear-{start_time.strftime('%Y%m%d-%H%M%S')}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # Итоги
    print(f"\n{'=' * 80}")
    print("  ИТОГИ")
    print("=" * 80)
    print(f"\n  Артикулов: {len(articles)}")
    print(f"  Время: {duration:.1f} сек")
    print(f"\n  Всего URL: {total_urls}")
    print(f"  ├─ Passed: {total_passed}")
    print(f"  │  ├─ С извлечённым весом: {total_weight}")
    print(f"  │  ├─ Pending (на скрейпинг): {total_pending}")
    print(f"  │  └─ Skip (не нужен): {total_skipped}")
    print(f"  └─ Rejected: {total_rejected}")
    print(f"\n  Файл: {output_file}")
    print("=" * 80)

    return report


if __name__ == "__main__":
    asyncio.run(main())
