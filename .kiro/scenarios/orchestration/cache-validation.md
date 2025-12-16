---
id: "@scenario:orchestration:cache-validation"
domain: orchestration
name: cache-validation
title: "Проверка валидности кэша после Avito Parser (D_CACHE_OK)"
status: implemented
source: greenfield
validates:
  - US-1
  - US-3
implemented_by:
  # Scenario: newly_parsed > 0 - запуск Agent 1
  - path: src/orchestrator/orchestrator.py
    method: _run_pipeline
    scenario: "#newly-parsed-run-agent1"
  # Scenario: Валидация кэша - всё ОК
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cache-valid-ok"
  # Scenario: Валидация кэша - avito_status != 'ok' - REJECT
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cache-invalid-status-reject"
  # Scenario: Валидация кэша - original_count < min - REJECT
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cache-insufficient-originals-reject"
  # Scenario: Валидация кэша - нет данных Agent 1 - первый раз
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cache-no-data-first-time"
  # Scenario: Нет объявлений вообще - REJECT
  - path: src/orchestrator/orchestrator.py
    method: _run_stage_avito_parser
    scenario: "#no-listings-reject"
  # Scenario: avito_status = 'no_originals' - REJECT
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cached-no-originals-reject"
  # Scenario: avito_status = 'model_error' - REJECT
  - path: src/orchestrator/orchestrator.py
    method: _check_cache_validity
    scenario: "#cached-model-error-reject"
navigation:
  previous: "@scenario:avito-parser:cached-parsing"
  next: "@scenario:agent1:filter-originals"
---

# Проверка валидности кэша после Avito Parser (D_CACHE_OK)

> **ID:** `@scenario:orchestration:cache-validation`
> **Status:** approved
> **Validates:** US-1, US-3

## Обзор процесса

После получения результата от Avito Parser система решает: нужен ли Agent 1 или можно использовать закэшированные данные. Это критический момент принятия решения D_CACHE_OK.

## Алгоритм

```gherkin
Feature: Проверка валидности кэша (D_CACHE_OK)
  """
  После Avito Parser определяем:
  - Если есть новые объявления (newly_parsed > 0) - нужен Agent 1
  - Если всё из кэша - проверяем валидность кэшированных данных Agent 1
  """

  Background:
    Given ArticleResult получен от Avito Parser
    And KB данные для smart_article загружены

  # ===================================================================
  # 1. ЕСТЬ НОВЫЕ ОБЪЯВЛЕНИЯ - НУЖЕН AGENT 1
  # ===================================================================

  Scenario: newly_parsed > 0 - запуск Agent 1
    """
    Появились новые объявления - нужен повторный анализ Agent 1.
    """
    Given ArticleResult:
      | articulum     | 'SMART_123' |
      | listings      | 10          |
      | from_cache    | 7           |
      | newly_parsed  | 3           |

    When newly_parsed > 0

    Then Agent 1 получает ВСЕ 10 listings (кэш + новые)
    And Agent 1 ЗАМЕНЯЕТ старые reference_photos
    And Agent 1 обновляет original_count
    And Agent 1 обновляет avito_status
    And переход к @scenario:agent1:filter-originals

  # ===================================================================
  # 2. ВСЁ ИЗ КЭША - ПРОВЕРКА D_CACHE_OK
  # ===================================================================

  Scenario: Валидация кэша - всё ОК
    """
    Данные Agent 1 в KB валидны - используем их.
    """
    Given ArticleResult:
      | articulum     | 'SMART_123' |
      | from_cache    | 10          |
      | newly_parsed  | 0           |
    And в smart_article_status:
      | avito_status   | 'ok'  |
      | original_count | 7     |
    And min_original_count = 5

    When newly_parsed = 0
    And avito_status = 'ok'
    And original_count >= min_original_count

    Then кэш ВАЛИДЕН
    And используем reference_photos из KB
    And используем min_price_avito из KB
    And Agent 1 НЕ вызывается
    And переход к D_WEB (проверка web_search_data)

  Scenario: Валидация кэша - avito_status != 'ok' - REJECT
    """
    Ранее Agent 1 не нашёл достаточно оригиналов.
    Без новых объявлений ситуация не изменится.
    """
    Given ArticleResult:
      | articulum     | 'SMART_123' |
      | from_cache    | 3           |
      | newly_parsed  | 0           |
    And в smart_article_status:
      | avito_status   | 'insufficient_originals' |
      | original_count | 2                        |

    When newly_parsed = 0
    And avito_status != 'ok'

    Then REJECT с причиной "Ранее недостаточно оригиналов"
    And reject_type = 'cached_insufficient_originals'
    And Agent 1 НЕ вызывается

  Scenario: Валидация кэша - original_count < min - REJECT
    """
    Даже если avito_status='ok', проверяем порог.
    """
    Given ArticleResult:
      | articulum     | 'SMART_123' |
      | from_cache    | 5           |
      | newly_parsed  | 0           |
    And в smart_article_status:
      | avito_status   | 'ok' |
      | original_count | 3    |
    And min_original_count = 5

    When newly_parsed = 0
    And original_count < min_original_count

    Then REJECT с причиной "Недостаточно оригиналов в кэше"
    And reject_type = 'cached_insufficient_originals'

  Scenario: Валидация кэша - нет данных Agent 1 - первый раз
    """
    Артикул обрабатывается впервые - нужен Agent 1.
    """
    Given ArticleResult:
      | articulum     | 'SMART_NEW' |
      | from_cache    | 0           |
      | newly_parsed  | 5           |
    And smart_article_status для 'SMART_NEW' НЕ существует

    When данные Agent 1 отсутствуют в KB

    Then Agent 1 вызывается
    And переход к @scenario:agent1:filter-originals

  # ===================================================================
  # 3. EDGE CASES
  # ===================================================================

  Scenario: Нет объявлений вообще - REJECT
    """
    Avito Parser не вернул ни одного объявления.
    """
    Given ArticleResult:
      | articulum     | 'SMART_123' |
      | listings      | []          |
      | from_cache    | 0           |
      | newly_parsed  | 0           |

    When listings пуст

    Then REJECT с причиной "Нет объявлений на Avito"
    And reject_type = 'no_avito_listings'

  Scenario: avito_status = 'no_originals' - REJECT
    """
    Все объявления были подделками.
    """
    Given ArticleResult с newly_parsed = 0
    And avito_status = 'no_originals'

    When кэш проверяется

    Then REJECT с причиной "Оригиналы не найдены (из кэша)"
    And reject_type = 'cached_no_originals'

  Scenario: avito_status = 'model_error' - REJECT
    """
    Предыдущий вызов Agent 1 завершился ошибкой.
    Без новых данных нет смысла повторять.
    """
    Given ArticleResult с newly_parsed = 0
    And avito_status = 'model_error'

    When кэш проверяется

    Then REJECT с причиной "Ошибка модели Agent 1 (из кэша)"
    And reject_type = 'cached_model_error'
```

## Логика принятия решений

```mermaid
flowchart TD
    A[ArticleResult от Avito Parser] --> B{newly_parsed > 0?}

    B -->|Да| C[Agent 1]
    B -->|Нет| D{listings пуст?}

    D -->|Да| E[REJECT: no_avito_listings]
    D -->|Нет| F{avito_status = 'ok'?}

    F -->|Нет| G[REJECT: cached_insufficient]
    F -->|Да| H{original_count >= min?}

    H -->|Нет| G
    H -->|Да| I[Кэш валиден - D_WEB]
```

## Статусы avito_status

| Статус | Описание | Действие при newly_parsed=0 |
|--------|----------|---------------------------|
| `ok` | Достаточно оригиналов | Проверить original_count |
| `insufficient_originals` | Мало оригиналов | REJECT |
| `no_originals` | Все подделки | REJECT |
| `model_error` | Ошибка Agent 1 | REJECT |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Cached Parsing](../avito-parser/cached-parsing.md) | Cache Validation | [Filter Originals](../agent1/filter-originals.md) или [Data Collection](../web-search/data-collection.md) |
