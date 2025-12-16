---
id: "@scenario:orchestration:session-management"
domain: orchestration
name: session-management
title: "Управление сессиями и состоянием обработки"
status: implemented
source: greenfield
validates:
  - US-1
implemented_by:
  # Scenario: Создание новой сессии
  - path: src/orchestrator/session.py
    method: create_session
    scenario: "#create-new-session"
  # Scenario: Инициализация article_processing для batch
  - path: src/orchestrator/session.py
    method: init_article_processing
    scenario: "#init-article-processing"
  # Scenario: Дедупликация - item уже обработан ранее
  # Scenario: Дедупликация - новый item
  - path: src/orchestrator/session.py
    method: deduplicate_items
    scenario: "#dedup-already-processed, #dedup-new-item"
  # Scenario: Переход артикула на следующий этап
  - path: src/orchestrator/session.py
    method: update_stage
    scenario: "#update-stage-next"
  # Scenario: Этап пропущен (SKIPPED)
  - path: src/orchestrator/session.py
    method: record_stage_history
    scenario: "#stage-skipped"
  # Scenario: Ошибка на этапе
  - path: src/orchestrator/session.py
    method: mark_error
    scenario: "#stage-error"
  # Scenario: Успешное завершение артикула
  # Scenario: Артикул отклонён (REJECT)
  - path: src/orchestrator/session.py
    method: mark_completed
    scenario: "#item-completed-success, #item-rejected"
  # Scenario: Продолжение с места остановки
  - path: src/orchestrator/session.py
    method: find_running_session
    scenario: "#resume-from-stop"
  # Scenario: Определение этапа для продолжения
  - path: src/orchestrator/session.py
    method: get_pending_items
    scenario: "#determine-resume-stage"
  # Scenario: Успешное завершение сессии
  # Scenario: Сессия завершена с ошибками
  - path: src/orchestrator/session.py
    method: complete_session
    scenario: "#session-completed-success, #session-completed-with-errors"
  # Scenario: Критическая ошибка - STOP batch
  - path: src/orchestrator/session.py
    method: fail_session
    scenario: "#critical-error-stop-batch"
navigation:
  previous: null
  next: "@scenario:orchestration:batch-processing"
---

# Управление сессиями и состоянием обработки

> **ID:** `@scenario:orchestration:session-management`
> **Status:** approved
> **Validates:** US-1

## Обзор процесса

Сессия = один запуск программы = один batch. Система отслеживает состояние каждого артикула через БД, что обеспечивает отказоустойчивость и возможность продолжения после падения.

## Алгоритм

```gherkin
Feature: Управление сессиями
  """
  Явный tracking статусов через БД.
  При ошибке - сохраняем прогресс.
  При повторном запуске - продолжаем с места остановки.
  """

  Background:
    Given PostgreSQL доступен
    And таблицы sessions, article_processing, stage_history существуют

  # ===================================================================
  # 1. СОЗДАНИЕ СЕССИИ
  # ===================================================================

  Scenario: Создание новой сессии
    """
    Сессия создаётся при запуске batch обработки.
    """
    Given batch из N eBay объявлений на входе

    When создаётся новая сессия:
      """sql
      INSERT INTO sessions (
        started_at, total_items, processed_items, status
      ) VALUES (
        NOW(), N, 0, 'RUNNING'
      ) RETURNING id;
      """

    Then сессия создана с уникальным session_id
    And status = 'RUNNING'
    And processed_items = 0

  Scenario: Инициализация article_processing для batch
    """
    Для каждого eBay item создаётся запись статуса.
    """
    Given сессия создана с session_id = 1
    And batch содержит items: [A, B, C, D]

    When инициализируются записи:
      """sql
      INSERT INTO article_processing (
        ebay_item_id, session_id, current_stage,
        overall_status, created_at, updated_at
      ) VALUES
        ('A', 1, 'KB_CHECK', 'PENDING', NOW(), NOW()),
        ('B', 1, 'KB_CHECK', 'PENDING', NOW(), NOW()),
        ('C', 1, 'KB_CHECK', 'PENDING', NOW(), NOW()),
        ('D', 1, 'KB_CHECK', 'PENDING', NOW(), NOW());
      """

    Then все items имеют current_stage = 'KB_CHECK'
    And все items имеют overall_status = 'PENDING'

  # ===================================================================
  # 2. ДЕДУПЛИКАЦИЯ eBay ITEMS
  # ===================================================================

  Scenario: Дедупликация - item уже обработан ранее
    """
    Нельзя обрабатывать один eBay item дважды.
    """
    Given batch содержит ebay_item_id = 'ITEM_123'
    And в validation_history уже есть запись:
      | ebay_item_id | 'ITEM_123' |
      | decision     | 'reject'   |

    When проверяется дедупликация

    Then 'ITEM_123' ПРОПУСКАЕТСЯ
    And логируется: "Item уже обработан, decision=reject"

  Scenario: Дедупликация - новый item
    """
    Item не найден в истории - обрабатываем.
    """
    Given batch содержит ebay_item_id = 'NEW_ITEM'
    And в validation_history записи для 'NEW_ITEM' НЕТ

    When проверяется дедупликация

    Then 'NEW_ITEM' добавляется в обработку

  # ===================================================================
  # 3. ОБНОВЛЕНИЕ СТАТУСОВ
  # ===================================================================

  Scenario: Переход артикула на следующий этап
    Given ebay_item_id = 'A' на этапе 'KB_CHECK'

    When этап KB_CHECK успешно завершён

    Then article_processing обновляется:
      | current_stage  | 'AVITO_PARSER' |
      | overall_status | 'IN_PROGRESS'  |
      | updated_at     | NOW()          |
    And в stage_history добавляется:
      | ebay_item_id | 'A'        |
      | stage        | 'KB_CHECK' |
      | status       | 'COMPLETED'|

  Scenario: Этап пропущен (SKIPPED)
    """
    Например, Web Search не нужен - данные в KB.
    """
    Given ebay_item_id = 'A' переходит с AGENT_1 к AGENT_2
    And web_search_data уже существует в KB

    When WEB_SEARCH пропускается

    Then в stage_history записывается:
      | ebay_item_id | 'A'          |
      | stage        | 'WEB_SEARCH' |
      | status       | 'SKIPPED'    |

  Scenario: Ошибка на этапе
    Given ebay_item_id = 'A' на этапе 'WEB_SEARCH'
    And Serper API вернул ошибку

    When ошибка обнаружена

    Then article_processing обновляется:
      | overall_status | 'ERROR'       |
      | error_stage    | 'WEB_SEARCH'  |
      | error_message  | 'Serper timeout' |
      | retry_count    | 1             |
    And в stage_history:
      | stage   | 'WEB_SEARCH' |
      | status  | 'ERROR'      |
      | error_message | 'Serper timeout' |

  # ===================================================================
  # 4. ЗАВЕРШЕНИЕ ОБРАБОТКИ АРТИКУЛА
  # ===================================================================

  Scenario: Успешное завершение артикула
    Given ebay_item_id = 'A' получил решение 'buy'

    When результат сохранён в validation_history

    Then article_processing обновляется:
      | current_stage  | 'DONE'       |
      | overall_status | 'COMPLETED'  |
    And sessions.processed_items += 1

  Scenario: Артикул отклонён (REJECT)
    Given ebay_item_id = 'A' отклонён по цене

    When REJECT сохранён в validation_history

    Then article_processing:
      | current_stage  | 'DONE'       |
      | overall_status | 'COMPLETED'  |
    And sessions.processed_items += 1

  # ===================================================================
  # 5. ВОССТАНОВЛЕНИЕ ПОСЛЕ ПАДЕНИЯ
  # ===================================================================

  Scenario: Продолжение с места остановки
    """
    При перезапуске Orchestrator находит незавершённую сессию.
    """
    Given сессия id=1 имеет status='RUNNING'
    And article_processing содержит:
      | ebay_item_id | current_stage | overall_status |
      | A            | DONE          | COMPLETED      |
      | B            | WEB_SEARCH    | ERROR          |
      | C            | KB_CHECK      | PENDING        |

    When Orchestrator запускается

    Then находит незавершённую сессию id=1
    And item A - пропускается (уже COMPLETED)
    And item B - начинается с WEB_SEARCH (продолжение)
    And item C - начинается с KB_CHECK

  Scenario: Определение этапа для продолжения
    Given ebay_item_id = 'B':
      | current_stage  | 'WEB_SEARCH' |
      | overall_status | 'ERROR'      |

    When определяется точка продолжения

    Then обработка начинается с 'WEB_SEARCH'
    And retry_count += 1

  # ===================================================================
  # 6. ЗАВЕРШЕНИЕ СЕССИИ
  # ===================================================================

  Scenario: Успешное завершение сессии
    Given все items обработаны
    And processed_items = total_items

    When последний item завершён

    Then sessions обновляется:
      | status       | 'COMPLETED' |
      | completed_at | NOW()       |
    And генерируется Excel с BUY решениями

  Scenario: Сессия завершена с ошибками
    """
    Часть items не обработана из-за ошибок.
    """
    Given total_items = 100
    And processed_items = 95
    And 5 items со статусом ERROR

    When обработка завершена

    Then sessions:
      | status       | 'COMPLETED' |
      | processed_items | 95       |
    And логируется: "5 items не обработаны"

  Scenario: Критическая ошибка - STOP batch
    """
    Невалидный JSON от Agent 2 останавливает batch.
    """
    Given Agent 2 вернул невалидный JSON

    When ошибка обнаружена

    Then sessions:
      | status | 'FAILED' |
    And сырой ответ сохраняется для отладки
    And batch ОСТАНАВЛИВАЕТСЯ полностью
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

## Статусы overall_status

| Статус | Описание |
|--------|----------|
| `PENDING` | Ожидает обработки |
| `IN_PROGRESS` | В процессе |
| `COMPLETED` | Завершено успешно |
| `ERROR` | Ошибка, можно retry |

## Навигация

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| -- | Session Management | [Batch Processing](batch-processing.md) |
