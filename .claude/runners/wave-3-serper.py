#!/usr/bin/env python3
"""Runner для тестирования Web Search модуля (tasks 3.1-3.13)."""

import asyncio
import logging
import sys
from pathlib import Path

# Добавляем корень проекта в path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.stages.web_search import search_web
from src.stages.web_search.search import NoSearchFlagsError, FatalAPIError

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)


async def test_search(article: str, search_price: bool, search_weight: bool):
    """Тестовый запуск поиска."""
    print(f"\n{'='*60}")
    print(f"Тест: {article}")
    print(f"  search_price={search_price}, search_weight={search_weight}")
    print(f"{'='*60}")

    try:
        result = await search_web(article, search_price, search_weight)

        print(f"\n✅ Результат:")
        print(f"  is_recovery_mode: {result.is_recovery_mode}")
        print(f"  pending_urls: {len(result.pending_urls)}")
        print(f"  extracted_weights: {len(result.extracted_weights)}")

        if result.pending_urls:
            print("\n  Pending URLs:")
            for i, url in enumerate(result.pending_urls[:5], 1):
                print(f"    {i}. {url.url[:60]}...")
                print(f"       needs_price={url.needs_price}, needs_weight={url.needs_weight}")
            if len(result.pending_urls) > 5:
                print(f"    ... и ещё {len(result.pending_urls) - 5}")

        if result.extracted_weights:
            print("\n  Извлечённые веса (из snippet):")
            for w in result.extracted_weights[:3]:
                print(f"    - {w.value} {w.unit} ({w.value_kg} kg) — {w.url[:50]}...")

        return result

    except NoSearchFlagsError as e:
        print(f"\n⚠️ NoSearchFlagsError: {e}")
        return None
    except FatalAPIError as e:
        print(f"\n❌ FatalAPIError: {e}")
        return None
    except Exception as e:
        print(f"\n❌ Ошибка: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return None


async def main():
    print("="*60)
    print("  Web Search Runner (tasks 3.1-3.13)")
    print("="*60)

    # Тест 1: Поиск цены и веса для реального артикула
    # Используем артикул автозапчасти для теста
    await test_search("4G0907217A", search_price=True, search_weight=True)

    # Тест 2: Только цена
    await test_search("4G0907217A", search_price=True, search_weight=False)

    # Тест 3: Только вес
    await test_search("06E103547AC", search_price=False, search_weight=True)

    # Тест 4: Ошибка — оба флага false
    await test_search("TEST123", search_price=False, search_weight=False)

    print("\n" + "="*60)
    print("  Runner завершён")
    print("="*60)


if __name__ == "__main__":
    asyncio.run(main())
