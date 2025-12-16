---
id: "@scenario:economics:profit-calculation"
domain: economics
name: profit-calculation
title: "Расчёт экономики импорта"
status: approved
source: greenfield
validates:
  - US-5
implemented_by:
  # Scenario: Расчёт max_buy_price
  # (Реализация в будущем - economics calculator)
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#calculate-max-buy-price"
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#step2-recalculate-economics"
navigation:
  previous: "@scenario:agent1:filter-originals"
  next: "@scenario:web-search:data-collection"
---

# Расчёт экономики импорта

> **ID:** `@scenario:economics:profit-calculation`
> **Status:** approved
> **Validates:** US-5

## Обзор процесса

Economics Calculator рассчитывает экономическую целесообразность покупки в 4 точках пайплайна: Early Exit, После Agent 1, После Web Search, В Agent 2.

## Алгоритм

```gherkin
Feature: Расчёт экономики импорта
  """
  Две составляющие доставки:
  - ebay_price = товар + доставка до США (уже включена)
  - delivery_to_russia = weight × $18/кг

  Базовая формула:
  max_buy_price = min_price_avito - delivery_to_russia - required_margin
  """

  Background:
    Given параметры из конфига:
      | delivery_rate_per_kg | 18    |
      | margin_percent       | 0.10  |
      | margin_min_usd       | 20    |

  # ═══════════════════════════════════════════════════════════════
  # 1. КОНВЕРТАЦИЯ ВАЛЮТ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Конвертация RUB -> USD через Exchange API
    """
    Курс запрашивается ОДИН РАЗ на batch.
    """
    Given min_price_avito_rub = 10000 RUB

    When запрос к Exchange API:
      """
      URL: https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json
      Fallback: https://latest.currency-api.pages.dev/v1/currencies/usd.json
      """
    And получен курс: 1 USD = 100 RUB

    Then rate = 100
    And min_price_avito_usd = 10000 / 100 = 100 USD

  Scenario: Кэширование курса на batch
    """
    Один запрос курса на весь batch.
    """
    Given batch из 100 items

    When первый item запрашивает курс

    Then курс кэшируется в памяти
    And следующие 99 items используют кэшированный курс
    And следующий batch — новый запрос

  Scenario: Ошибка Exchange API
    Given основной URL недоступен

    When выполняется запрос

    Then переход на fallback URL
    And если fallback тоже недоступен — batch останавливается

  # ═══════════════════════════════════════════════════════════════
  # 2. РАСЧЁТ MAX_BUY_PRICE
  # ═══════════════════════════════════════════════════════════════

  Scenario: Полный расчёт max_buy_price
    """
    Формула: max_buy_price = min_price_avito - delivery - margin
    """
    Given данные:
      | min_price_avito_usd | 120.00 |
      | weight_kg           | 0.8    |

    When рассчитывается:
      """
      delivery_to_russia = weight_kg × delivery_rate_per_kg
                        = 0.8 × 18 = 14.4 USD

      required_margin = MAX(min_price_avito × margin_percent, margin_min_usd)
                      = MAX(120 × 0.10, 20)
                      = MAX(12, 20) = 20 USD

      max_buy_price = min_price_avito - delivery_to_russia - required_margin
                    = 120 - 14.4 - 20 = 85.6 USD
      """

    Then max_buy_price = 85.6 USD

  Scenario: Маржа по проценту больше минимума
    Given min_price_avito_usd = 300.00

    When required_margin = MAX(300 × 0.10, 20) = MAX(30, 20)

    Then required_margin = 30 USD (процент больше минимума)

  # ═══════════════════════════════════════════════════════════════
  # 3. ТОЧКА 1: EARLY EXIT
  # ═══════════════════════════════════════════════════════════════

  Scenario: Точка 1 — полный расчёт при early exit
    """
    Все данные в KB: можно сделать полный расчёт.
    Описано в @scenario:kb-check:early-exit
    """
    Given early exit активирован
    And все данные из KB:
      | min_price_avito_usd | 120.00 |
      | weight_kg           | 0.8    |
      | min_price_usa       | 45.00  |

    When рассчитывается экономика

    Then проверяется: ebay_price <= max_buy_price?
    And проверяется: ebay_price < min_price_usa?
    And если ОБА условия выполнены — переход к Agent 2
    And иначе — REJECT

  # ═══════════════════════════════════════════════════════════════
  # 4. ТОЧКА 2: ПОСЛЕ AGENT 1
  # ═══════════════════════════════════════════════════════════════

  Scenario: Точка 2 — предварительный расчёт (без доставки)
    """
    Weight ещё неизвестен — считаем БЕЗ доставки.
    Консервативная проверка: если уже невыгодно — нет смысла продолжать.
    """
    Given Agent 1 вернул min_price_avito_usd = 100.00
    And weight ещё НЕ известен
    And ebay_price = 95.00

    When рассчитывается без доставки:
      """
      delivery_to_russia = 0 (пока неизвестен)
      required_margin = MAX(100 × 0.10, 20) = 20 USD
      max_buy_price = 100 - 0 - 20 = 80 USD
      """

    Then max_buy_price = 80 USD (без доставки)
    And ebay_price (95) > max_buy_price (80)
    And REJECT с причиной "Цена выше максимальной (без учёта доставки)"

  Scenario: Точка 2 — проходит предварительную проверку
    Given min_price_avito_usd = 150.00
    And ebay_price = 70.00

    When max_buy_price = 150 - 0 - 20 = 130 USD

    Then ebay_price (70) < max_buy_price (130)
    And проверка пройдена
    And переход к Web Search

  Scenario: Точка 2 пропускается при early exit
    """
    Если early exit — мы уже сделали полный расчёт в Точке 1.
    """
    Given early exit был активирован

    When пайплайн идёт через early exit

    Then Точка 2 НЕ выполняется

  # ═══════════════════════════════════════════════════════════════
  # 5. ТОЧКА 3: ПОСЛЕ WEB SEARCH
  # ═══════════════════════════════════════════════════════════════

  Scenario: Точка 3 — сравнение с ценой USA
    """
    Если в USA дешевле — нет смысла покупать на eBay.
    """
    Given Web Search нашёл min_price_usa = 45.00 USD
    And ebay_price = 50.00 USD

    When ebay_price >= min_price_usa

    Then REJECT с причиной "В США дешевле: $45"
    And reject_type = 'usa_cheaper'

  Scenario: Точка 3 — eBay дешевле USA
    Given min_price_usa = 60.00 USD
    And ebay_price = 50.00 USD

    When ebay_price < min_price_usa

    Then проверка пройдена
    And переход к Agent 2

  Scenario: Точка 3 — min_price_usa не найден
    """
    Web Search не нашёл цену в USA — пропускаем проверку.
    """
    Given min_price_usa = NULL (не найден)

    When min_price_usa IS NULL

    Then Точка 3 ПРОПУСКАЕТСЯ
    And переход к Agent 2

  Scenario: Точка 3 пропускается если web_search_data уже был в KB
    """
    Проверка с USA уже была при early exit.
    """
    Given web_search_data был в KB
    And early exit НЕ сработал (по другой причине)

    When данные уже загружены из KB

    Then Точка 3 НЕ выполняется повторно

  # ═══════════════════════════════════════════════════════════════
  # 6. ТОЧКА 4: В AGENT 2
  # ═══════════════════════════════════════════════════════════════

  Scenario: Точка 4 — инструкция для Agent 2
    """
    Agent 2 получает предрассчитанные данные + формулу.
    Может пересчитать если изменит weight.
    """
    Given данные для Agent 2:
      | min_price_avito_usd   | 120.00        |
      | max_buy_price         | 85.6          |
      | weight_kg             | 0.8           |
      | weight_source         | 'web_average' |
      | delivery_to_russia    | 14.4          |
      | required_margin       | 20            |
      | min_price_usa         | 45.00         |

    When данные передаются в prompt Agent 2:
      """
      Формула для пересчёта:
      delivery_to_russia = weight_kg × 18 USD
      required_margin = MAX(min_price_avito × 10%, $20)
      max_buy_price = min_price_avito - delivery - margin
      """

    Then Agent 2 использует предрассчитанные данные
    And может пересчитать если изменит weight визуально
```

## Сводная таблица точек проверки

| Точка | Когда | Что проверяет | При STOP |
|-------|-------|---------------|----------|
| **1** | Early Exit | Полный расчёт (USA + delivery) | REJECT: "Невыгодно по KB" |
| **2** | После Agent 1 | Без доставки (консервативно) | REJECT: "Цена выше max" |
| **3** | После Web Search | Сравнение с USA | REJECT: "USA дешевле" |
| **4** | В Agent 2 | Финальный (reasoning) | Часть решения Agent 2 |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Filter Originals](../agent1/filter-originals.md) | Profit Calculation | [Data Collection](../web-search/data-collection.md) |
