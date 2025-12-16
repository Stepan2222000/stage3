---
id: "@scenario:results:save-decision"
domain: results
name: save-decision
title: "Сохранение результатов валидации"
status: implemented
source: greenfield
validates:
  - US-8
implemented_by:
  # Scenario: Сохранение решения BUY в validation_history
  - path: src/orchestrator/session.py
    method: save_validation_result
    scenario: "#save-buy-decision"
  # Scenario: Сохранение решения REJECT
  - path: src/orchestrator/session.py
    method: save_validation_result
    scenario: "#save-reject-decision"
  # Scenario: Сохранение решения CLARIFY
  - path: src/orchestrator/session.py
    method: save_validation_result
    scenario: "#save-clarify-decision"
  # Scenario: Обновление min_rejected_price при REJECT по цене
  - path: src/orchestrator/session.py
    method: save_validation_result
    scenario: "#update-min-rejected-price-on-reject"
  # Scenario: Обновление прогресса сессии
  - path: src/orchestrator/session.py
    method: mark_completed
    scenario: "#update-session-progress"
  # Scenario: Завершение сессии
  - path: src/orchestrator/session.py
    method: complete_session
    scenario: "#complete-session"
navigation:
  previous: "@scenario:agent2:final-decision"
  next: null
---

# Сохранение результатов валидации

> **ID:** `@scenario:results:save-decision`
> **Status:** approved
> **Validates:** US-8

## Обзор процесса

Results Storage сохраняет все результаты работы системы: решения в БД, BUY в Excel, отправка fake/quality в Seller Reputation API.

## Алгоритм

```gherkin
Feature: Сохранение результатов
  """
  Принцип: система принимает решения, но НЕ действует.
  Не покупает, не отправляет сообщения продавцам.
  """

  Background:
    Given Agent 2 вернул решение
    And все данные собраны

  # ═══════════════════════════════════════════════════════════════
  # 1. СОХРАНЕНИЕ В БД (PostgreSQL)
  # ═══════════════════════════════════════════════════════════════

  Scenario: Сохранение решения BUY в validation_history
    Given decision = 'buy'
    And Agent 2 response получен

    When создаётся запись в validation_history

    Then запись содержит:
      | поле                | значение                          |
      | ebay_item_id        | '123456789012'                    |
      | smart_article       | 'SMART_123'                       |
      | seller_id           | 567                               |
      | seller_name         | 'japan_auto_parts'                |
      | decision            | 'buy'                             |
      | reject_type         | NULL                              |
      | ebay_price          | 50.00                             |
      | max_buy_price       | 83.8 (пересчитанный)              |
      | min_price_avito     | 120.00                            |
      | min_price_usa       | 45.00                             |
      | weight_used         | 0.9 (финальный)                   |
      | weight_override     | true                              |
      | reasoning_full      | "Полный chain-of-thought..."      |
      | model_response_json | {весь JSON ответа}                |
      | clarify_message     | NULL                              |
      | processing_time_ms  | 15000                             |
      | created_at          | NOW()                             |

  Scenario: Сохранение решения REJECT
    Given decision = 'reject'
    And reject_type = 'fake'

    When создаётся запись

    Then запись содержит:
      | decision    | 'reject' |
      | reject_type | 'fake'   |
    And все остальные поля заполнены

  Scenario: Сохранение решения CLARIFY
    """
    При CLARIFY сохраняем ВСЮ экономику для возможного
    будущего использования.
    """
    Given decision = 'clarify'
    And clarify_message = "Hello! Could you please..."

    When создаётся запись

    Then запись содержит:
      | decision        | 'clarify'                    |
      | reject_type     | NULL                         |
      | max_buy_price   | 83.8 (рассчитанный)          |
      | clarify_message | "Hello! Could you please..." |
    And все экономические данные сохранены

  # ═══════════════════════════════════════════════════════════════
  # 2. ОБНОВЛЕНИЕ SMART_ARTICLE_STATUS
  # ═══════════════════════════════════════════════════════════════

  Scenario: Обновление min_rejected_price при REJECT по цене
    """
    Сохраняем для будущих быстрых отказов.
    """
    Given decision = 'reject'
    And reject_type = 'price'
    And ebay_price = 70.00
    And текущий min_rejected_price = 80.00

    When ebay_price < min_rejected_price

    Then min_rejected_price = 70.00 (обновлён)

  Scenario: НЕ обновлять min_rejected_price при reject NOT по цене
    """
    REJECT по fake/quality не влияет на min_rejected_price.
    """
    Given decision = 'reject'
    And reject_type = 'fake'

    When reject_type != 'price'

    Then min_rejected_price НЕ обновляется

  # ═══════════════════════════════════════════════════════════════
  # 3. ЭКСПОРТ В EXCEL
  # ═══════════════════════════════════════════════════════════════

  Scenario: Экспорт BUY решений в Excel
    """
    Только BUY попадает в Excel.
    REJECT и CLARIFY — только в БД.
    """
    Given сессия завершена
    And есть решения BUY

    When генерируется Excel файл

    Then файл: session_{id}.xlsx
    And колонки:
      | Артикул       | smart_article                    |
      | Ссылка eBay   | URL объявления                   |
      | Цена eBay     | ebay_price (USD)                 |
      | Max Buy Price | max_buy_price (USD)              |
      | Мин. Avito    | min_price_avito (USD)            |
      | Маржа         | min_price_avito - ebay_price - delivery |
    And REJECT и CLARIFY НЕ включены

  Scenario: Нет BUY решений в сессии
    Given сессия завершена
    And все решения = REJECT или CLARIFY

    When генерируется Excel

    Then файл создаётся пустой (только заголовки)
    And логируется: "Нет BUY решений в сессии {id}"

  # ═══════════════════════════════════════════════════════════════
  # 4. SELLER REPUTATION API
  # ═══════════════════════════════════════════════════════════════

  Scenario: Отправка в Seller Reputation при REJECT(fake)
    """
    Репортим продавцов с фейками.
    """
    Given decision = 'reject'
    And reject_type = 'fake'

    When условие: reject_type IN ('fake', 'quality')

    Then отправляем в Seller Reputation API:
      """
      POST http://81.30.105.134:8081/api/v1/report/invalid
      Body: {
        "validations": [{
          "ebay_number": "123456789012",
          "seller_name": "japan_auto_parts"
        }]
      }
      """

  Scenario: Отправка в Seller Reputation при REJECT(quality)
    Given decision = 'reject'
    And reject_type = 'quality'

    When условие выполнено

    Then отправляем в Seller Reputation API

  Scenario: НЕ отправлять при REJECT(price)
    """
    Товар ок, просто дорого — не репортим продавца.
    """
    Given decision = 'reject'
    And reject_type = 'price'

    When reject_type NOT IN ('fake', 'quality')

    Then Seller Reputation API НЕ вызывается

  Scenario: НЕ отправлять при REJECT(usa_cheaper)
    Given reject_type = 'usa_cheaper'

    When reject_type = 'usa_cheaper'

    Then Seller Reputation API НЕ вызывается

  Scenario: НЕ отправлять при CLARIFY
    """
    Ещё не знаем — может оригинал.
    """
    Given decision = 'clarify'

    When decision != 'reject'

    Then Seller Reputation API НЕ вызывается

  Scenario: НЕ отправлять при BUY
    Given decision = 'buy'

    When decision = 'buy'

    Then Seller Reputation API НЕ вызывается

  # ═══════════════════════════════════════════════════════════════
  # 5. CLARIFY WORKFLOW
  # ═══════════════════════════════════════════════════════════════

  Scenario: Сохранение CLARIFY для ручной обработки
    """
    CLARIFY не останавливает обработку.
    Человек сам решает что делать.
    """
    Given decision = 'clarify'
    And clarify_message сгенерирован

    When сохраняется результат

    Then в БД:
      | decision        | 'clarify'                  |
      | max_buy_price   | 83.8 (рассчитанный)        |
      | clarify_message | "Hello! Could you..."      |
      | reasoning_full  | "Модель не уверена т.к..." |
    And сообщение продавцу НЕ отправляется автоматически
    And человек копирует message вручную

  # ═══════════════════════════════════════════════════════════════
  # 6. ОБНОВЛЕНИЕ СТАТУСА СЕССИИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Обновление прогресса сессии
    Given item обработан (любое решение)

    When результат сохранён

    Then sessions.processed_items += 1
    And article_processing.overall_status = 'COMPLETED'
    And article_processing.current_stage = 'DONE'

  Scenario: Завершение сессии
    Given все items обработаны
    And processed_items = total_items

    When последний результат сохранён

    Then sessions.status = 'COMPLETED'
    And sessions.completed_at = NOW()
    And генерируется Excel с BUY

  # ═══════════════════════════════════════════════════════════════
  # 7. ОБРАБОТКА ОШИБОК
  # ═══════════════════════════════════════════════════════════════

  Scenario: Ошибка сохранения в БД
    Given PostgreSQL недоступен

    When попытка INSERT

    Then retry 3 раза с интервалом 5 сек
    And если не удалось — логируем критическую ошибку
    And batch продолжается (данные в памяти)

  Scenario: Ошибка Seller Reputation API
    Given API недоступен

    When POST запрос падает

    Then логируем ошибку
    And результат УЖЕ сохранён в БД
    And можно повторить отправку позже (вручную)

  Scenario: Ошибка генерации Excel
    Given ошибка при создании файла

    When Excel не создаётся

    Then логируем ошибку
    And данные в БД сохранены
    And можно перегенерировать Excel позже
```

## Что НЕ делает система

| Действие | Статус |
|----------|--------|
| Покупать товары на eBay | НЕ делаем |
| Отправлять сообщения продавцам | НЕ делаем |
| Обновлять данные после CLARIFY ответа | НЕ делаем |
| Проверять blacklist продавцов | НЕ делаем |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Final Decision](../agent2/final-decision.md) | Save Decision | — (конец пайплайна) |
