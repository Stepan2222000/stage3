---
id: "@scenario:orchestration:batch-processing"
domain: orchestration
name: batch-processing
title: "Оркестрация batch-обработки eBay объявлений"
status: implemented
source: greenfield
validates:
  - US-1
implemented_by:
  # Scenario: Создание сессии и инициализация batch
  - path: src/orchestrator/orchestrator.py
    method: run
    scenario: "#create-session-init-batch"
  # Scenario: Группировка eBay items по smart_article
  - path: src/orchestrator/orchestrator.py
    method: _group_by_smart_article
    scenario: "#group-by-smart-article"
  # Scenario: Поэтапная обработка всех групп
  - path: src/orchestrator/orchestrator.py
    method: _run_pipeline
    scenario: "#sequential-stage-processing"
  # Scenario: Обработка ошибки группы на этапах 1-4
  - path: src/orchestrator/orchestrator.py
    method: _run_pipeline
    scenario: "#group-error-handling"
  # Scenario: STOP batch при невалидном JSON от Agent 2
  - path: src/orchestrator/orchestrator.py
    method: run
    scenario: "#stop-batch-invalid-json"
  # Scenario: Продолжение при timeout/API ошибке Agent 2
  - path: src/orchestrator/orchestrator.py
    method: _run_stage_agent_2
    scenario: "#continue-on-timeout"
  # Scenario: Продолжение обработки после перезапуска
  - path: src/orchestrator/orchestrator.py
    method: resume
    scenario: "#resume-after-restart"
  # Scenario: Успешное завершение batch
  - path: src/orchestrator/orchestrator.py
    method: run
    scenario: "#batch-completed-success"
navigation:
  previous: "@scenario:orchestration:ebay-input-format"
  next: "@scenario:kb-check:fast-reject"
---

# Оркестрация batch-обработки eBay объявлений

> **ID:** `@scenario:orchestration:batch-processing`
> **Status:** approved
> **Validates:** US-1

## Обзор процесса

Orchestrator управляет поэтапной обработкой batch eBay объявлений с группировкой по smart_article, обеспечивая консистентность и отказоустойчивость.

## Алгоритм

```gherkin
Feature: Оркестрация batch-обработки
  """
  Orchestrator координирует весь пайплайн валидации.
  Batch обрабатывается ПОЭТАПНО: все артикулы проходят этап N,
  затем все переходят к этапу N+1.
  """

  Background:
    Given batch eBay объявлений получен на вход
    And настройки из конфига загружены

  # ═══════════════════════════════════════════════════════════════
  # 1. ИНИЦИАЛИЗАЦИЯ СЕССИИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Создание сессии и инициализация batch
    """
    Batch фиксируется в момент старта.
    Новые объявления, появившиеся во время обработки, игнорируются.
    """
    Given batch содержит N eBay объявлений

    When создаётся запись в таблице sessions:
      | поле            | значение      |
      | started_at      | NOW()         |
      | total_items     | N             |
      | processed_items | 0             |
      | status          | 'RUNNING'     |
    And для каждого eBay item создаётся запись в article_processing:
      | поле           | значение      |
      | current_stage  | 'KB_CHECK'    |
      | overall_status | 'PENDING'     |
    And выполняется дедупликация по ebay_item_id:
      """
      Если item уже есть в validation_history с decision — пропускаем.
      Это предотвращает повторную обработку при перезапуске.
      """

    Then сессия создана с уникальным ID
    And batch зафиксирован для обработки

  # ═══════════════════════════════════════════════════════════════
  # 2. ГРУППИРОВКА ПО SMART_ARTICLE
  # ═══════════════════════════════════════════════════════════════

  Scenario: Группировка eBay items по smart_article
    """
    Несколько eBay listings с одним smart_article
    обрабатываются оптимально: общие этапы — один раз,
    Agent 2 — для каждого item отдельно.
    """
    Given batch из 100 eBay items

    When для каждого item ищется smart_article в Smart таблице:
      """
      SELECT smart FROM parts_info.smart
      WHERE article_values && ARRAY[item.articles]
      LIMIT 1
      """
    And items группируются по найденному smart_article
    And items без smart_article логируются и пропускаются

    Then получаем Dict[smart_article] -> List[EbayItem]
    And каждая группа будет обработана как единица

  # ═══════════════════════════════════════════════════════════════
  # 3. ПОЭТАПНАЯ ОБРАБОТКА
  # ═══════════════════════════════════════════════════════════════
  Scenario: Поэтапная обработка всех групп
    """
    Все группы проходят этап 1, затем все — этап 2, и т.д.
    Семафор ТОЛЬКО на: AGENT_1, WEB_SEARCH, AGENT_2.
    KB_CHECK и AVITO_PARSER — без семафора (лёгкие операции).
    # Пользователь поправил kiro
    """
    Given группы по smart_article сформированы

    # ЭТАП 1: KB_CHECK — БЕЗ семафора (только запросы к БД)
    When выполняется ЭТАП 1 (KB_CHECK) для ВСЕХ групп параллельно:
      """
      # БЕЗ семафора — лёгкие запросы к PostgreSQL
      kb_results = await asyncio.gather(*[
          run_kb_check(smart_article)
          for smart_article in groups.keys()
      ], return_exceptions=True)
      """
    And фильтруются отклонённые группы (быстрый отказ)

    # ЭТАП 2: AVITO_PARSER — БЕЗ семафора (парсер сам управляет нагрузкой)
    And выполняется ЭТАП 2 (AVITO_PARSER) для активных групп:
      """
      # БЕЗ семафора — Avito Parser сам управляет параллелизмом
      avito_results = await asyncio.gather(*[
          run_avito_parser(smart_article)
          for smart_article in active_groups.keys()
      ], return_exceptions=True)
      """

    # ЭТАП 3: AGENT_1 — С СЕМАФОРОМ (тяжёлая ML модель)
    And выполняется ЭТАП 3 (AGENT_1) для групп с изменениями:
      """
      # С СЕМАФОРОМ — ML модель, ограничиваем параллелизм
      semaphore = Semaphore(config.agent1_semaphore)
      async def limited_agent1(sa):
          async with semaphore:
              return await run_agent_1(sa)
      agent1_results = await asyncio.gather(*[
          limited_agent1(sa) for sa in groups_with_changes
      ], return_exceptions=True)
      """

    # ЭТАП 4: WEB_SEARCH — С СЕМАФОРОМ (внешние API)
    And выполняется ЭТАП 4 (WEB_SEARCH) для групп без web_search_data:
      """
      # С СЕМАФОРОМ — Serper API + Scrapfly, ограничиваем параллелизм
      semaphore = Semaphore(config.websearch_semaphore)
      async def limited_websearch(sa):
          async with semaphore:
              return await run_web_search(sa)
      websearch_results = await asyncio.gather(*[
          limited_websearch(sa) for sa in groups_need_websearch
      ], return_exceptions=True)
      """

    # ЭТАП 5: AGENT_2 — С СЕМАФОРОМ (тяжёлая VL модель)
    And выполняется ЭТАП 5 (AGENT_2) для КАЖДОГО eBay item в группе:
      """
      # С СЕМАФОРОМ — VL модель (qwen-vl-72b), ограничиваем параллелизм
      semaphore = Semaphore(config.agent2_semaphore)
      async def limited_agent2(item, sa):
          async with semaphore:
              return await run_agent_2(item, sa)
      for smart_article, items in active_groups.items():
          agent2_results = await asyncio.gather(*[
              limited_agent2(item, smart_article)
              for item in items
          ], return_exceptions=True)
      """

    Then все items обработаны
    And результаты сохранены в БД

  # ═══════════════════════════════════════════════════════════════
  # 4. ОБРАБОТКА ОШИБОК
  # ═══════════════════════════════════════════════════════════════

  Scenario: Обработка ошибки группы на этапах 1-4
    """
    Ошибка одной группы НЕ останавливает остальные.
    """
    Given группа A выбрасывает исключение на этапе AVITO_PARSER

    When исключение перехвачено через return_exceptions=True

    Then группа A пропускается с логированием ошибки
    And группы B, C, D продолжают обработку
    And статус группы A: overall_status='ERROR', error_stage='AVITO_PARSER'

  Scenario: STOP batch при невалидном JSON от Agent 2
    """
    Невалидный JSON — сигнал о проблеме с prompt.
    Требуется немедленная отладка.
    """
    Given Agent 2 вернул невалидный JSON для item X

    When JSON не парсится

    Then ВЕСЬ batch ОСТАНАВЛИВАЕТСЯ
    And сырой ответ модели сохраняется в БД для отладки
    And сессия получает status='FAILED'
    And логируется критическая ошибка

  Scenario: Продолжение при timeout/API ошибке Agent 2
    """
    Timeout и сетевые ошибки — временные проблемы.
    Пропускаем item, продолжаем batch.
    """
    Given Agent 2 timeout для item X

    When timeout превышен (> 300 секунд)

    Then item X пропускается
    And статус item X: overall_status='ERROR', error_message='Timeout'
    And batch продолжает обработку остальных items

  # ═══════════════════════════════════════════════════════════════
  # 5. ВОССТАНОВЛЕНИЕ ПОСЛЕ ПАДЕНИЯ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Продолжение обработки после перезапуска
    """
    Состояние сохраняется в БД.
    При перезапуске (если есть такие же артиакулы) — продолжение с места остановки.
    """
    Given первый запуск упал на этапе WEB_SEARCH для артикула X
    And article_processing содержит:
      | ebay_item_id | current_stage | overall_status |
      | X            | WEB_SEARCH    | ERROR          |

    When Orchestrator запускается повторно

    Then Orchestrator находит незавершённую сессию
    And для item X: начинает с current_stage (WEB_SEARCH)
    And items со status='COMPLETED' пропускаются
    And обработка продолжается до завершения

  # ═══════════════════════════════════════════════════════════════
  # 6. ЗАВЕРШЕНИЕ СЕССИИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Успешное завершение batch
    Given все items обработаны

    When последний item получил решение

    Then sessions.status = 'COMPLETED'
    And sessions.completed_at = NOW()
    And sessions.processed_items = количество обработанных
    And генерируется Excel файл с BUY решениями
```

## Этапы обработки (current_stage enum)

| Этап | Описание |
|------|----------|
| `KB_CHECK` | Проверка в Knowledge Base |
| `AVITO_PARSER` | Парсинг Avito |
| `AGENT_1` | Фильтрация (Agent 1) |
| `WEB_SEARCH` | Поиск в интернете |
| `AGENT_2` | Финальный анализ (Agent 2) |
| `DECISION` | Принятие решения |
| `DONE` | Завершено |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [eBay Input Format](ebay-input-format.md) | Batch Processing | [Fast Reject](../kb-check/fast-reject.md) |
