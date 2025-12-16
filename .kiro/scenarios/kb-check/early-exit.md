---
id: "@scenario:kb-check:early-exit"
domain: kb-check
name: early-exit
title: "Early Exit при наличии всех данных в KB"
status: implemented
source: greenfield
validates:
  - US-2
implemented_by:
  # Scenario: Все данные в KB — early exit активируется
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#all-data-in-kb"
  # Scenario: Нет reference_photos — early exit НЕ активируется
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#no-reference-photos"
  # Scenario: Нет web_search_data — early exit НЕ активируется
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#no-web-search-data"
  # Scenario: avito_status != 'ok' — early exit НЕ активируется
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#avito-status-not-ok"
  # Scenario: Точка 1 — расчёт выгодности при early exit
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#point1-calculate-profitability"
  # Scenario: Точка 1 — невыгодно по max_buy_price
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#point1-unprofitable-price"
  # Scenario: Точка 1 — дешевле в USA
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#point1-usa-cheaper"
  # Scenario: Точка 1 — min_price_usa отсутствует
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#point1-no-usa-price"
navigation:
  previous: "@scenario:kb-check:fast-reject"
  next: "@scenario:avito-parser:cached-parsing"
---

# Early Exit при наличии всех данных в KB

> **ID:** `@scenario:kb-check:early-exit`
> **Status:** approved
> **Validates:** US-2

## Обзор процесса

Если все необходимые данные уже есть в Knowledge Base (reference_photos, web_search_data, avito_status='ok'), можно пропустить Avito Parser и Agent 1, сразу перейдя к экономическому расчёту.

## Алгоритм

```gherkin
Feature: Early Exit при наличии данных в KB
  """
  Оптимизация: пропуск затратных этапов если данные уже собраны.
  Точка 1 экономической проверки.
  """

  Background:
    Given быстрый отказ НЕ применён
    And smart_article определён

  # ═══════════════════════════════════════════════════════════════
  # 1. ПРОВЕРКА УСЛОВИЙ EARLY EXIT
  # ═══════════════════════════════════════════════════════════════

  Scenario: Все данные в KB — early exit активируется
    """
    Условие: reference_photos + web_search_data + avito_status='ok'
    """
    Given smart_article = 'SMART_123'
    And в smart_article_status:
      | avito_status | 'ok' |
    And в reference_photos есть записи для smart_article
    And в web_search_data есть запись для smart_article

    When проверяются условия early exit:
      """
      has_reference_photos = EXISTS(SELECT 1 FROM reference_photos WHERE smart_article = ...)
      has_web_search = EXISTS(SELECT 1 FROM web_search_data WHERE smart_article = ...)
      avito_ok = (SELECT avito_status FROM smart_article_status WHERE smart_article = ...) = 'ok'

      early_exit = has_reference_photos AND has_web_search AND avito_ok
      """

    Then early exit = TRUE
    And переход к Точке 1 экономической проверки

  Scenario: Нет reference_photos — early exit НЕ активируется
    Given smart_article = 'SMART_123'
    And reference_photos для smart_article ОТСУТСТВУЮТ
    And web_search_data существует
    And avito_status = 'ok'

    When проверяются условия early exit

    Then early exit = FALSE
    And переход к Avito Parser

  Scenario: Нет web_search_data — early exit НЕ активируется
    Given smart_article = 'SMART_123'
    And reference_photos существуют
    And web_search_data для smart_article ОТСУТСТВУЕТ
    And avito_status = 'ok'

    When проверяются условия early exit

    Then early exit = FALSE
    And переход к Avito Parser

  Scenario: avito_status != 'ok' — early exit НЕ активируется
    """
    Статусы 'insufficient_originals', 'no_originals', 'model_error'
    означают что данные неполные.
    """
    Given smart_article = 'SMART_123'
    And reference_photos существуют
    And web_search_data существует
    And avito_status = 'insufficient_originals'

    When проверяются условия early exit

    Then early exit = FALSE
    And переход к Avito Parser

  # ═══════════════════════════════════════════════════════════════
  # 2. ТОЧКА 1: ПОЛНЫЙ РАСЧЁТ ЭКОНОМИКИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Точка 1 — расчёт выгодности при early exit
    """
    Полный расчёт с учётом доставки и цены USA.
    """
    Given early exit = TRUE
    And из KB получены данные:
      | min_price_avito_usd | 120.00 |
      | weight_kg           | 0.8    |
      | min_price_usa       | 45.00  |
    And ebay_price = 50.00

    When рассчитывается экономика:
      """
      delivery_to_russia = weight_kg * 18 = 0.8 * 18 = 14.4 USD
      required_margin = MAX(120 * 0.10, 20) = MAX(12, 20) = 20 USD
      max_buy_price = 120 - 14.4 - 20 = 85.6 USD

      is_profitable = ebay_price <= max_buy_price
      usa_cheaper = ebay_price >= min_price_usa
      """

    Then max_buy_price = 85.6 USD
    And ebay_price (50) < max_buy_price (85.6)
    And ebay_price (50) > min_price_usa (45) — НЕ дешевле в USA
    And результат: ВЫГОДНО
    And переход к Agent 2 (пропуск Avito/Agent1/WebSearch)

  Scenario: Точка 1 — невыгодно по max_buy_price
    Given early exit = TRUE
    And из KB:
      | min_price_avito_usd | 80.00 |
      | weight_kg           | 2.0   |
    And ebay_price = 70.00

    When рассчитывается экономика:
      """
      delivery_to_russia = 2.0 * 18 = 36 USD
      required_margin = MAX(80 * 0.10, 20) = MAX(8, 20) = 20 USD
      max_buy_price = 80 - 36 - 20 = 24 USD
      """

    Then max_buy_price = 24 USD
    And ebay_price (70) > max_buy_price (24)
    And результат: НЕВЫГОДНО
    And REJECT с причиной "Невыгодно по данным из KB (early exit)"
    And Agent 2 НЕ вызывается

  Scenario: Точка 1 — дешевле в USA
    """
    Если ebay_price >= min_price_usa, смысла покупать нет.
    """
    Given early exit = TRUE
    And из KB:
      | min_price_usa | 45.00 |
    And ebay_price = 50.00

    When ebay_price >= min_price_usa

    Then REJECT с причиной "В США дешевле: $45"
    And reject_type = 'usa_cheaper'

  Scenario: Точка 1 — min_price_usa отсутствует
    """
    Если цена USA не найдена — пропускаем эту проверку.
    """
    Given early exit = TRUE
    And из KB:
      | min_price_avito_usd | 120.00 |
      | weight_kg           | 0.8    |
      | min_price_usa       | NULL   |
    And ebay_price = 50.00

    When min_price_usa IS NULL

    Then проверка "дешевле в USA" ПРОПУСКАЕТСЯ
    And если max_buy_price выгоден — переход к Agent 2
```

## Диаграмма решений

```mermaid
flowchart TD
    A[Early Exit?] -->|Да| B{Точка 1: Расчёт}
    A -->|Нет| C[Avito Parser]

    B -->|ebay >= usa_price| D[REJECT: USA дешевле]
    B -->|ebay > max_buy| E[REJECT: Невыгодно]
    B -->|Выгодно| F[Agent 2]
```

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Fast Reject](fast-reject.md) | Early Exit | [Cached Parsing](../avito-parser/cached-parsing.md) |
