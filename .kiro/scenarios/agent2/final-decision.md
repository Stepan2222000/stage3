---
id: "@scenario:agent2:final-decision"
domain: agent2
name: final-decision
title: "Финальный анализ и принятие решения (Agent 2)"
status: implemented
source: greenfield
validates:
  - US-7
implemented_by:
  # Scenario: Формирование входных данных
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#prepare-input-data"
  # Scenario: Шаг 1 - Оценка веса визуально
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#step1-visual-weight"
  # Scenario: Шаг 3 - Проверка оригинальности
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#step3-check-originality"
  # Scenario: Шаг 4 - Проверка комплектности
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#step4-check-completeness"
  # Scenario: Шаг 5 - Принятие решения
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#step5-make-decision"
  # Scenario: Решение BUY
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#decision-buy"
  # Scenario: REJECT - подделка
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#reject-fake"
  # Scenario: REJECT - невыгодно по цене
  - path: src/stages/agent_2.py
    method: Agent2Stub.analyze
    scenario: "#reject-price"
  # Scenario: Формат JSON ответа
  - path: src/stages/agent_2.py
    method: Agent2Result
    scenario: "#json-response-format"
  # Scenario: STOP batch - невалидный JSON
  - path: src/orchestrator/orchestrator.py
    method: InvalidAgent2JsonError
    scenario: "#stop-batch-invalid-json"
navigation:
  previous: "@scenario:web-search:data-collection"
  next: "@scenario:results:save-decision"
---

# Финальный анализ и принятие решения (Agent 2)

> **ID:** `@scenario:agent2:final-decision`
> **Status:** approved
> **Validates:** US-7

## Обзор процесса

Agent 2 (qwen-vl-72b) — multimodal ML-модель, которая принимает финальное решение о покупке товара с eBay. Анализирует фото, сравнивает с эталонами, учитывает экономику.

## Алгоритм

```gherkin
Feature: Финальный анализ (Agent 2)
  """
  Режим: PER-ARTICLE — один eBay item = один вызов модели.
  Timeout: 5 минут (300 секунд)
  """

  Background:
    Given eBay item прошёл все предварительные проверки
    And reference_photos получены от Agent 1
    And экономические данные предрассчитаны

  # ═══════════════════════════════════════════════════════════════
  # 1. ПОДГОТОВКА ДАННЫХ ДЛЯ МОДЕЛИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Формирование входных данных
    """
    Все данные передаются в одном prompt.
    Фото — Base64 inline.
    Tools НЕ используются.
    """
    Given eBay item данные:
      | ebay_item_id | '123456789012'           |
      | title        | 'DENSO Ignition Coil...' |
      | description  | 'Genuine DENSO OEM...'   |
      | condition    | 'New'                    |
      | seller_name  | 'japan_auto_parts'       |
      | ebay_price   | 50.00                    |
      | photos       | [bytes1, bytes2, ...]    |
    And reference_photos: [ref1, ref2, ref3]
    And экономика:
      | min_price_avito_usd | 120.00        |
      | max_buy_price       | 85.6          |
      | weight_kg           | 0.8           |
      | weight_source       | 'web_average' |
      | delivery_to_russia  | 14.4          |
      | min_price_usa       | 45.00         |

    When формируется prompt

    Then User message содержит:
      """
      1. Данные eBay объявления
      2. Item Specifics
      3. Предрассчитанная экономика
      4. Формула для пересчёта
      5. Фото eBay (Base64, помечены "eBay photos")
      6. Reference photos (Base64, помечены "Эталоны")
      """

  # ═══════════════════════════════════════════════════════════════
  # 2. ПОРЯДОК АНАЛИЗА (СТРОГО!)
  # ═══════════════════════════════════════════════════════════════

  Scenario: Шаг 1 — Оценка веса визуально
    """
    Agent 2 может переопределить weight из Web Search.
    НО: weight из Smart — НЕ переопределяется.
    """
    Given weight_kg = 0.8 (source: 'web_average')

    When модель оценивает визуально по фото eBay

    Then если согласен: used_kg = 0.8, override = false
    And если не согласен:
      | visual_estimate_kg | 1.2                    |
      | used_kg            | 1.2                    |
      | override           | true                   |
      | override_reason    | "Запчасть массивнее.." |

  Scenario: Шаг 1 — Weight из Smart НЕ переопределяется
    Given weight_kg = 0.8 (source: 'smart')

    When модель видит source = 'smart'

    Then Agent 2 доверяет Smart
    And override = false

  Scenario: Шаг 2 — Пересчёт экономики (если weight изменён)
    Given override = true
    And used_kg = 1.2 (было 0.8)

    When пересчитывается экономика:
      """
      new_delivery = 1.2 × 18 = 21.6 USD (было 14.4)
      new_max_buy_price = 120 - 21.6 - 20 = 78.4 USD (было 85.6)
      """

    Then economics_recalculated:
      | weight_changed        | true  |
      | new_delivery_to_russia| 21.6  |
      | new_max_buy_price     | 78.4  |
      | is_profitable         | true  |  (если ebay_price <= 78.4)

  Scenario: Шаг 3 — Проверка оригинальности
    """
    Сравнение фото eBay с эталонами.
    """
    Given фото eBay загружены
    And reference_photos загружены

    When модель сравнивает визуально:
      """
      Критерии OEM:
      - Упаковка/маркировка производителя
      - Соответствие эталонам
      - Качество печати, логотипы

      Критерии FAKE:
      - Маркетинговое фото (белый фон + текст)
      - Несоответствие эталонам
      - Aftermarket признаки
      - Дефекты качества
      """

    Then originality_assessment:
      | is_original        | true/false           |
      | confidence_factors | ["Упаковка Denso..."]|
      | suspicious_factors | []                   |

  Scenario: Шаг 4 — Проверка комплектности
    """
    Все ли детали комплекта видны на фото?
    """
    Given eBay title содержит "4 spark plugs"

    When модель проверяет фото

    Then completeness_check:
      | expected_items | 4    |
      | visible_items  | 4    |
      | is_complete    | true |

  Scenario: Шаг 5 — Принятие решения
    Given анализ завершён

    When модель формирует решение

    Then decision = 'buy' | 'reject' | 'clarify'

  # ═══════════════════════════════════════════════════════════════
  # 3. РЕШЕНИЕ BUY
  # ═══════════════════════════════════════════════════════════════

  Scenario: Решение BUY
    """
    Оригинал + экономика выгодна = покупаем.
    """
    Given is_original = true
    And is_profitable = true
    And is_complete = true

    When все условия выполнены

    Then decision = 'buy'
    And reject_type = null

  # ═══════════════════════════════════════════════════════════════
  # 4. РЕШЕНИЕ REJECT
  # ═══════════════════════════════════════════════════════════════

  Scenario: REJECT — подделка
    Given is_original = false
    And suspicious_factors = ["Aftermarket бренд", "Несоответствие эталону"]

    When модель определила подделку

    Then decision = 'reject'
    And reject_type = 'fake'

  Scenario: REJECT — невыгодно по цене
    Given ebay_price = 90.00
    And max_buy_price = 78.4 (после пересчёта)

    When ebay_price > max_buy_price

    Then decision = 'reject'
    And reject_type = 'price'

  Scenario: REJECT — качество
    Given на фото видны дефекты (трещины, повреждения)

    When модель видит дефекты

    Then decision = 'reject'
    And reject_type = 'quality'

  Scenario: REJECT — некомплект
    Given expected_items = 4
    And visible_items = 2

    When is_complete = false

    Then decision = 'reject'
    And reject_type = 'incomplete'

  Scenario: REJECT — дешевле в USA
    """
    Эта проверка обычно в Точке 3, но может быть и здесь.
    """
    Given ebay_price >= min_price_usa

    When модель подтверждает

    Then decision = 'reject'
    And reject_type = 'usa_cheaper'

  # ═══════════════════════════════════════════════════════════════
  # 5. РЕШЕНИЕ CLARIFY
  # ═══════════════════════════════════════════════════════════════

  Scenario: CLARIFY — нужно уточнение
    """
    Не хватает информации для решения.
    """
    Given фото размытые ИЛИ не видна маркировка

    When модель не уверена

    Then decision = 'clarify'
    And clarify_message генерируется на английском:
      """
      "Hello! I'm interested in this part. Could you please
      provide clearer photos showing the part number marking
      and the packaging label? Thank you!"
      """

  Scenario: CLARIFY — закрытая коробка
    Given на фото только закрытая коробка

    When непонятно содержимое

    Then decision = 'clarify'
    And clarify_message:
      """
      "Hi! Could you send photos of the actual item inside
      the box? I'd like to verify the part before purchasing.
      Thanks!"
      """

  Scenario: CLARIFY — сомнения в комплектности
    Given expected_items = 4
    And visible_items = 2

    When не уверен что это некомплект

    Then decision = 'clarify'
    And clarify_message:
      """
      "Hello! Before purchasing, could you confirm if this
      is a complete set of 4 spark plugs? The photos only
      show 2 pieces. Thanks!"
      """

  # ═══════════════════════════════════════════════════════════════
  # 6. eBay БЕЗ ФОТО
  # ═══════════════════════════════════════════════════════════════

  Scenario: eBay объявление без фото
    """
    Модель решает по описанию.
    """
    Given photos = [] (пустой список)

    When анализируется только текст

    Then если по описанию явно оригинал — может быть BUY
    And если сомнения — CLARIFY с запросом фото
    And если признаки подделки — REJECT

  # ═══════════════════════════════════════════════════════════════
  # 7. ФОРМАТ ОТВЕТА МОДЕЛИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Формат JSON ответа
    Given модель завершила анализ

    When формируется ответ

    Then JSON структура:
      """
      {
        "decision": "buy",
        "reject_type": null,
        "reasoning_full": "Полный chain-of-thought анализ...",

        "weight_assessment": {
          "provided_kg": 0.8,
          "provided_source": "web_average",
          "visual_estimate_kg": 0.9,
          "used_kg": 0.9,
          "override": true,
          "override_reason": "Запчасть выглядит массивнее"
        },

        "economics_recalculated": {
          "weight_changed": true,
          "new_delivery_to_russia": 16.2,
          "new_max_buy_price": 83.8,
          "is_profitable": true
        },

        "originality_assessment": {
          "is_original": true,
          "confidence_factors": ["Оригинальная упаковка Denso"],
          "suspicious_factors": []
        },

        "completeness_check": {
          "expected_items": 1,
          "visible_items": 1,
          "is_complete": true
        },

        "clarify_message": null
      }
      """

  # ═══════════════════════════════════════════════════════════════
  # 8. ОБРАБОТКА ОШИБОК
  # ═══════════════════════════════════════════════════════════════

  Scenario: STOP batch — невалидный JSON
    """
    Невалидный JSON = проблема с prompt.
    Требуется немедленная отладка.
    """
    Given модель вернула некорректный JSON

    When JSON не парсится

    Then ВЕСЬ batch ОСТАНАВЛИВАЕТСЯ
    And сырой ответ сохраняется для отладки
    And сессия: status = 'FAILED'

  Scenario: Продолжение при timeout
    Given timeout > 300 секунд

    When timeout превышен

    Then item пропускается
    And batch продолжает обработку
    And item: overall_status = 'ERROR', error_message = 'Timeout'

  Scenario: Продолжение при API ошибке
    Given сетевая ошибка или лимит API

    When retry исчерпаны

    Then item пропускается
    And batch продолжается
```

## reject_type — типы отказа

| reject_type | Описание |
|-------------|----------|
| `fake` | Подделка / не оригинал |
| `price` | Цена выше max_buy_price |
| `quality` | Плохое качество (повреждения) |
| `incomplete` | Некомплект |
| `usa_cheaper` | В США дешевле |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Data Collection](../web-search/data-collection.md) | Final Decision | [Save Decision](../results/save-decision.md) |
