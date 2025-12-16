---
id: "@scenario:kb-check:fast-reject"
domain: kb-check
name: fast-reject
title: "Быстрый отказ по истории цен"
status: implemented
source: greenfield
validates:
  - US-2
implemented_by:
  # Scenario: Определение smart_article через Smart таблицу
  - path: src/orchestrator/orchestrator.py
    method: _lookup_smart_article
    scenario: "#lookup-smart-article"
  # Scenario: Артикул не найден в Smart таблице
  - path: src/orchestrator/orchestrator.py
    method: _group_by_smart_article
    scenario: "#smart-article-not-found"
  # Scenario: Быстрый отказ — цена выше предыдущего reject
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#fast-reject-price-higher"
  # Scenario: Нет быстрого отказа — цена ниже или равна
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#no-fast-reject-price-lower"
  # Scenario: Нет истории отказов
  - path: src/stages/kb_check.py
    method: KBCheckStub.check
    scenario: "#no-rejection-history"
  # Scenario: Обновление min_rejected_price при новом reject
  - path: src/orchestrator/session.py
    method: save_validation_result
    scenario: "#update-min-rejected-price"
navigation:
  previous: "@scenario:orchestration:batch-processing"
  next: "@scenario:kb-check:early-exit"
---

# Быстрый отказ по истории цен

> **ID:** `@scenario:kb-check:fast-reject`
> **Status:** approved
> **Validates:** US-2

## Обзор процесса

KB Check первым делом проверяет историю отказов по артикулу. Если ранее был reject по более низкой цене — новый артикул с более высокой ценой точно невыгоден.

## Алгоритм

```gherkin
Feature: Быстрый отказ по истории цен
  """
  Оптимизация: если артикул уже отклонялся по более низкой цене,
  нет смысла тратить ресурсы на повторный анализ.
  """

  Background:
    Given eBay item с ebay_price поступил на проверку
    And smart_article определён через Smart таблицу

  # ═══════════════════════════════════════════════════════════════
  # 1. ОПРЕДЕЛЕНИЕ SMART_ARTICLE
  # ═══════════════════════════════════════════════════════════════

  Scenario: Определение smart_article через Smart таблицу
    """
    Один eBay listing = один smart_article = один запуск пайплайна.
    """
    Given eBay item содержит артикулы: ['90919-02239', '9091902239']

    When выполняется поиск в Smart таблице:
      """
      SELECT smart FROM parts_info.smart
      WHERE articles && ARRAY['90919-02239', '9091902239']
      LIMIT 1
      """

    Then найден smart_article = 'SMART_123'
    And этот smart_article используется для всех операций

  Scenario: Артикул не найден в Smart таблице
    """
    Без smart_article невозможно связать данные между этапами.
    """
    Given eBay item содержит артикулы: ['UNKNOWN_ART']

    When поиск в Smart таблице не даёт результатов

    Then item ПРОПУСКАЕТСЯ (не обрабатывается)
    And логируется ошибка с деталями:
      | ebay_item_id | артикулы из listing |
    And обработка остального batch продолжается

  # ═══════════════════════════════════════════════════════════════
  # 2. ПРОВЕРКА ИСТОРИИ ОТКАЗОВ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Быстрый отказ — цена выше предыдущего reject
    """
    Если раньше отклонили по $50, а сейчас цена $60 —
    точно невыгодно.
    """
    Given smart_article = 'SMART_123'
    And в smart_article_status есть запись:
      | min_rejected_price | 50.00 |
    And текущий ebay_price = 60.00

    When ebay_price > min_rejected_price

    Then REJECT с причиной "Ранее отклонено по более низкой цене"
    And Avito Parser НЕ вызывается (экономия ресурсов)
    And результат сохраняется в validation_history

  Scenario: Нет быстрого отказа — цена ниже или равна
    """
    Цена ниже предыдущего reject — есть шанс на успех.
    """
    Given smart_article = 'SMART_123'
    And в smart_article_status:
      | min_rejected_price | 50.00 |
    And текущий ebay_price = 45.00

    When ebay_price <= min_rejected_price

    Then быстрый отказ НЕ применяется
    And продолжается проверка early exit

  Scenario: Нет истории отказов
    """
    Первый раз видим этот артикул — проверяем полностью.
    """
    Given smart_article = 'SMART_NEW'
    And записи в smart_article_status НЕТ

    When проверяется история

    Then быстрый отказ НЕ применяется
    And продолжается проверка early exit

  # ═══════════════════════════════════════════════════════════════
  # 3. ОБНОВЛЕНИЕ ИСТОРИИ ПРИ REJECT
  # ═══════════════════════════════════════════════════════════════

  Scenario: Обновление min_rejected_price при новом reject
    """
    Сохраняем минимальную цену отказа для будущих быстрых отказов.
    """
    Given smart_article = 'SMART_123'
    And текущий min_rejected_price = 50.00
    And новый reject по цене 45.00

    When решение = REJECT по цене

    Then min_rejected_price обновляется на 45.00
    And будущие проверки будут сравнивать с 45.00
```

## Логика min_rejected_price

| Текущий min_rejected | Новая цена reject | Действие |
|---------------------|-------------------|----------|
| NULL | $50 | Установить $50 |
| $50 | $45 | Обновить на $45 |
| $50 | $60 | Не обновлять (оставить $50) |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Batch Processing](../orchestration/batch-processing.md) | Fast Reject | [Early Exit](early-exit.md) |
