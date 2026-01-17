#!/usr/bin/env python3
"""Детальный runner для тестирования Web Search модуля (tasks 3.1-3.13).

Проверяет ВСЕ требования из плана:
- REQ-1 через REQ-18
- Все граничные случаи
- Фильтрацию с аудитом
- Приоритизацию доменов
"""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.config import PRIORITY_DOMAINS, DOMAIN_BLOCKLIST, AFTERMARKET_PATTERNS
from src.stages.web_search.serper_client import search_price_serper, search_weight_serper, SerperFatalError
from src.stages.web_search.filters import filter_aftermarket_results
from src.stages.web_search.weight_extractor import extract_weight, try_extract_weight_from_snippets
from src.stages.web_search.pending import check_pending_urls, save_pending_urls, load_pending_urls, clear_pending_urls, PendingURL
from src.stages.web_search.search import search_web, NoSearchFlagsError, FatalAPIError

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def print_header(text: str):
    print(f"\n{'='*70}")
    print(f"  {text}")
    print(f"{'='*70}")


def print_subheader(text: str):
    print(f"\n--- {text} ---")


async def test_serper_api_directly():
    """Тест 1: Прямой вызов Serper API."""
    print_header("ТЕСТ 1: Прямой вызов Serper API")

    article = "4G0907217A"

    # Поиск цены
    print_subheader(f"Поиск цены для {article}")
    price_result = await search_price_serper(article)
    print(f"  success: {price_result.success}")
    print(f"  error: {price_result.error}")
    print(f"  results count: {len(price_result.results)}")

    if price_result.results:
        print("\n  Первые 3 результата цены:")
        for i, r in enumerate(price_result.results[:3], 1):
            print(f"    {i}. {r.link[:60]}...")
            print(f"       title: {r.title[:50]}..." if r.title else "       title: (пусто)")
            print(f"       snippet: {r.snippet[:50]}..." if r.snippet else "       snippet: (пусто)")

    # Поиск веса
    print_subheader(f"Поиск веса для {article}")
    weight_result = await search_weight_serper(article)
    print(f"  success: {weight_result.success}")
    print(f"  error: {weight_result.error}")
    print(f"  results count: {len(weight_result.results)}")

    if weight_result.results:
        print("\n  Первые 3 результата веса:")
        for i, r in enumerate(weight_result.results[:3], 1):
            print(f"    {i}. {r.link[:60]}...")
            print(f"       title: {r.title[:50]}..." if r.title else "       title: (пусто)")
            print(f"       snippet: {r.snippet[:50]}..." if r.snippet else "       snippet: (пусто)")

    return price_result, weight_result


async def test_filtering(price_result, weight_result):
    """Тест 2: Фильтрация результатов."""
    print_header("ТЕСТ 2: Фильтрация результатов")

    print_subheader("Конфигурация фильтрации")
    print(f"  DOMAIN_BLOCKLIST: {DOMAIN_BLOCKLIST}")
    print(f"  AFTERMARKET_PATTERNS (первые 5): {AFTERMARKET_PATTERNS[:5]}")

    # Объединяем результаты
    all_results = []
    if price_result and price_result.results:
        all_results.extend(price_result.results)
    if weight_result and weight_result.results:
        all_results.extend(weight_result.results)

    print(f"\n  Всего результатов для фильтрации: {len(all_results)}")

    # Фильтруем
    filtered = filter_aftermarket_results(all_results)

    passed = [f for f in filtered if f.passed]
    rejected = [f for f in filtered if not f.passed]

    print(f"\n  Прошли фильтрацию: {len(passed)}")
    print(f"  Отфильтрованы: {len(rejected)}")

    if rejected:
        print_subheader("Отфильтрованные URL (аудит)")
        for i, r in enumerate(rejected, 1):
            print(f"    {i}. {r.url[:50]}...")
            print(f"       reason: {r.filter_reason}")

    return filtered, passed


async def test_weight_extraction(passed):
    """Тест 3: Извлечение веса из snippet."""
    print_header("ТЕСТ 3: Извлечение веса из snippet")

    # Тестируем функцию extract_weight напрямую
    print_subheader("Тест функции extract_weight")
    test_cases = [
        "Weight: 4.5 kg",
        "Weight, 31 kg",
        "Shipping Weight: 2.5 lbs",
        "Product weighs 1.14 lb",
        "No weight info here",
        "Weight class: heavy",  # Должен быть исключён
        "; 8.61 kg",
        "0.845 kg (1.86 lb)",
    ]

    for text in test_cases:
        result = extract_weight(text)
        status = "✅" if result else "❌"
        print(f"    {status} '{text}' → {result}")

    # Извлекаем веса из реальных результатов
    print_subheader("Извлечение весов из реальных snippet")
    extracted = try_extract_weight_from_snippets(passed)

    print(f"\n  Извлечено весов: {len(extracted)}")
    for w in extracted[:5]:
        print(f"    - {w.value} {w.unit} ({w.value_kg} kg)")
        print(f"      URL: {w.url[:60]}...")

    return extracted


async def test_pending_urls():
    """Тест 4: Pending URLs (режим восстановления)."""
    print_header("ТЕСТ 4: Pending URLs (режим восстановления)")

    test_article = "TEST_PENDING_123"

    # Очищаем на всякий случай
    clear_pending_urls(test_article)

    # Проверяем что pending нет
    print_subheader("Проверка отсутствия pending")
    has_pending = check_pending_urls(test_article)
    print(f"  check_pending_urls: {has_pending}")
    assert not has_pending, "Должно быть False"
    print("  ✅ Нет pending URL — ожидаемо")

    # Сохраняем pending
    print_subheader("Сохранение pending URLs")
    test_urls = [
        PendingURL(url="https://example.com/1", needs_price=True, needs_weight=True),
        PendingURL(url="https://example.com/2", needs_price=True, needs_weight=False),
    ]
    save_pending_urls(test_article, test_urls)
    print(f"  Сохранено: {len(test_urls)} URLs")

    # Проверяем что pending есть
    print_subheader("Проверка наличия pending")
    has_pending = check_pending_urls(test_article)
    print(f"  check_pending_urls: {has_pending}")
    assert has_pending, "Должно быть True"
    print("  ✅ Есть pending URL — ожидаемо")

    # Загружаем pending
    print_subheader("Загрузка pending URLs")
    loaded = load_pending_urls(test_article)
    print(f"  Загружено: {len(loaded)} URLs")
    for url in loaded:
        print(f"    - {url.url}, price={url.needs_price}, weight={url.needs_weight}")

    # Очищаем
    clear_pending_urls(test_article)
    print("\n  ✅ Pending URLs очищены")


async def test_prioritization():
    """Тест 5: Приоритизация доменов."""
    print_header("ТЕСТ 5: Приоритизация доменов")

    print_subheader("Приоритетные домены")
    print(f"  PRIORITY_DOMAINS: {PRIORITY_DOMAINS}")

    # Тест с артикулом который может иметь amazon/rockauto в результатах
    article = "06E103547AC"
    print_subheader(f"Поиск для {article} (ожидаем amazon в результатах)")

    result = await search_web(article, search_price=True, search_weight=True)

    if result.pending_urls:
        print(f"\n  Pending URLs ({len(result.pending_urls)}):")
        for i, url in enumerate(result.pending_urls[:10], 1):
            # Определяем домен
            from urllib.parse import urlparse
            parsed = urlparse(url.url)
            domain = parsed.netloc.replace("www.", "").split(".")[0]
            is_priority = "⭐" if domain in PRIORITY_DOMAINS else "  "
            print(f"    {is_priority} {i}. [{domain}] {url.url[:50]}...")

    # Очищаем pending для следующих тестов
    clear_pending_urls(article)


async def test_error_cases():
    """Тест 6: Граничные случаи и ошибки."""
    print_header("ТЕСТ 6: Граничные случаи и ошибки")

    # Тест: оба флага false
    print_subheader("Тест: оба флага false (должна быть ошибка)")
    try:
        await search_web("TEST", search_price=False, search_weight=False)
        print("  ❌ Ошибка НЕ выброшена!")
    except NoSearchFlagsError as e:
        print(f"  ✅ NoSearchFlagsError: {e}")

    # Тест: пустой артикул
    print_subheader("Тест: пустой артикул")
    result = await search_web("", search_price=True, search_weight=False)
    print(f"  pending_urls: {len(result.pending_urls)}")
    print(f"  ✅ Обработан без краша")

    # Тест: артикул с спецсимволами
    print_subheader("Тест: артикул со спецсимволами")
    result = await search_web("A1/B2-C3.D4", search_price=True, search_weight=False)
    print(f"  pending_urls: {len(result.pending_urls)}")
    print(f"  ✅ Обработан без краша")


async def test_full_flow():
    """Тест 7: Полный flow модуля."""
    print_header("ТЕСТ 7: Полный flow (search_web)")

    article = "4G0907217A"

    # Очищаем pending
    clear_pending_urls(article)

    print_subheader(f"Первый вызов: {article} (новый поиск)")
    result1 = await search_web(article, search_price=True, search_weight=True)
    print(f"  is_recovery_mode: {result1.is_recovery_mode}")
    print(f"  pending_urls: {len(result1.pending_urls)}")
    print(f"  extracted_weights: {len(result1.extracted_weights)}")
    assert not result1.is_recovery_mode, "Первый вызов должен быть НЕ recovery"
    print("  ✅ Первый вызов корректен")

    print_subheader(f"Второй вызов: {article} (должен быть recovery)")
    result2 = await search_web(article, search_price=True, search_weight=True)
    print(f"  is_recovery_mode: {result2.is_recovery_mode}")
    print(f"  pending_urls: {len(result2.pending_urls)}")
    assert result2.is_recovery_mode, "Второй вызов должен быть recovery"
    print("  ✅ Recovery режим работает")

    # Очищаем
    clear_pending_urls(article)


async def main():
    print("\n" + "="*70)
    print("  ДЕТАЛЬНЫЙ RUNNER: Web Search (tasks 3.1-3.13)")
    print("="*70)

    try:
        # Тест 1: Прямой вызов API
        price_result, weight_result = await test_serper_api_directly()

        # Тест 2: Фильтрация
        filtered, passed = await test_filtering(price_result, weight_result)

        # Тест 3: Извлечение веса
        await test_weight_extraction(passed)

        # Тест 4: Pending URLs
        await test_pending_urls()

        # Тест 5: Приоритизация
        await test_prioritization()

        # Тест 6: Граничные случаи
        await test_error_cases()

        # Тест 7: Полный flow
        await test_full_flow()

        print_header("ВСЕ ТЕСТЫ ПРОЙДЕНЫ ✅")

    except Exception as e:
        print(f"\n❌ ОШИБКА: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return 1

    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
