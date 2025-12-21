# Tasks: Implement Orchestrator

## 1. Инфраструктура

- [x] 1.1 Создать структуру папок `src/`
  - `src/__init__.py`
  - `src/config.py`
  - `src/models.py`
  - `src/db/`
  - `src/orchestrator/`
  - `src/stages/`

- [x] 1.2 Реализовать конфигурацию в `config.py`
  - Лимиты (min_original_count=5)
  - Database connection string

- [x] 1.3 Создать dataclass-модели в `models.py`
  - `EbayListing` — полная структура из docs:ebay-listing-structure (20+ полей)
  - `ArticleGroup` — группа по smart с данными KB и mock-результатами
  - `StageResult`
  - `ValidationDecision`
  - `SessionStatus`

## 2. База данных

- [x] 2.1 Создать `src/db/schema.sql`
  - Таблица `sessions`
  - Таблица `article_processing`
  - Таблица `validation_history`
  - Индексы

- [x] 2.2 Реализовать `src/db/connection.py`
  - Database connection pool (asyncpg)
  - Минимальная обёртка (get_pool, close_pool, init_schema)

- [x] 2.3 Создать миграцию `migrations/001_init_orchestrator.sql`

## 3. Session Management

- [x] 3.1 Реализовать `src/orchestrator/session.py`
  - `SessionManager.create_session()`
  - `SessionManager.update_status()`
  - `SessionManager.increment_processed()`
  - `SessionManager.finalize_session()`

## 4. Input Processing

- [x] 4.1 Реализовать `src/orchestrator/ebay_input.py`
  - Парсинг входных данных
  - Дедупликация по `ebay_item_id`
  - Валидация обязательных полей

- [x] 4.2 Реализовать группировку по `smart_article`
  - Метод `group_by_smart_article()`
  - Сортировка групп для детерминированности

## 5. Mock-классы (заглушки)

- [x] 5.1 Создать `src/stages/kb_check.py`
  - Mock для KB Check
  - Возвращает: avito_status, original_count, min_price_avito, weight

- [x] 5.2 Создать `src/stages/avito_parser.py`
  - Mock для Avito Parser
  - Возвращает: newly_parsed, from_cache, listings

- [x] 5.3 Создать `src/stages/agent_1.py`
  - Mock для Agent 1
  - Возвращает: original_count, max_buy_price, reference_photos, min_price_avito_rub

- [x] 5.4 Создать `src/stages/web_search.py`
  - Mock для Web Search
  - Возвращает: min_price_usa, weight, volume

- [x] 5.5 Создать `src/stages/agent_2.py`
  - Mock для Agent 2
  - Возвращает: decision (buy/reject/clarify), reject_type, reasoning

- [x] 5.6 Создать `src/stages/results_storage.py`
  - Mock для Results Storage
  - Сохраняет решение в БД

## 6. Orchestrator Core

- [x] 6.1 Создать `src/orchestrator/orchestrator.py`
  - Класс `Orchestrator`
  - Инъекция зависимостей (stages, session_manager)

- [x] 6.2 Реализовать `process_batch()` — главная точка входа
  - Создание сессии
  - Группировка items
  - Поэтапная обработка всех групп

- [x] 6.3 Реализовать этапы обработки (ПОЭТАПНО для всех групп)
  - `_stage_kb_check()` — все группы параллельно
  - `_stage_avito_parser()` — все группы параллельно
  - `_stage_agent_1()` — все группы с семафором=3
  - `_stage_web_search()` — все группы с семафором=5
  - `_stage_agent_2()` — каждый item с семафором=2

## 7. Decision Logic (7 узлов)

- [x] 7.1 Реализовать маршрутизирующие decision-узлы
  - `_check_need_agent1()` — newly_parsed > 0? → agent1 / cache_valid
  - `_check_cache_valid()` — avito_status, original_count → continue / reject
  - `_check_original_count()` — >= 5? в stage_agent_1
  - `_check_web_search_data()` — в stage_web_search

- [x] 7.2 Реализовать сравнительные decision-узлы
  - `_calc_point_2()` — ebay_price <= max_buy_price → continue / reject
  - `_calc_point_3()` — ebay_price < min_price_usa → continue / reject

- [x] 7.3 check-batch-complete логика встроена в process_batch (поэтапная обработка)

## 8. REJECT Logic

- [x] 8.1 Реализовать REJECT через `_reject_group()` и `_reject_item()`
  - `RejectType.NO_AVITO_DATA`
  - `RejectType.CACHED_INSUFFICIENT`
  - `RejectType.INSUFFICIENT_ORIGINALS`
  - `RejectType.PRICE_TOO_HIGH`
  - `RejectType.USA_CHEAPER`

- [x] 8.2 Сохранение REJECT в validation_history через `results_storage.save_reject()`

## 9. Финализация

- [x] 9.1 Реализовать `_finalize_item()`
  - Увеличение sessions.processed_items += 1

- [x] 9.2 Реализовать `_exit_batch_completed()` / `_exit_batch_failed()`
  - Вызов session_manager.finalize_session()

## 10. Тестирование

- [x] 10.1 Тест happy path
  - Batch из 3 items → 2 группы → все этапы → 3 решения BUY

- [x] 10.2 Тест REJECT paths
  - price_too_high: item с ценой $100 > max_buy_price $71 → REJECT
  - Проверено: 1 REJECT + 1 BUY

- [x] 10.3 Тест decision nodes
  - Все decision-узлы работают корректно
  - Поэтапная batch-обработка подтверждена логами

---

## Итог

**Все задачи выполнены.** Orchestrator реализован с поэтапной batch-обработкой:

1. ВСЕ группы → KB Check (параллельно)
2. ВСЕ группы → Avito Parser (параллельно)
3. ВСЕ группы → Agent 1 (семафор=3)
4. ВСЕ группы → Web Search (семафор=5)
5. КАЖДЫЙ item → Agent 2 (семафор=2)

Структура проекта:
```
src/
├── __init__.py
├── config.py
├── models.py
├── db/
│   ├── __init__.py
│   ├── connection.py
│   └── schema.sql
├── orchestrator/
│   ├── __init__.py
│   ├── orchestrator.py
│   ├── session.py
│   └── ebay_input.py
└── stages/
    ├── __init__.py
    ├── kb_check.py
    ├── avito_parser.py
    ├── agent_1.py
    ├── web_search.py
    ├── agent_2.py
    └── results_storage.py

migrations/
└── 001_init_orchestrator.sql
```
