# Change: Implement Orchestrator

## Why

Orchestrator — центральный контроллер системы валидации eBay объявлений. Без него невозможно запустить batch-обработку и связать все 6 внешних алгоритмов (KB-Check, Avito Parser, Agent 1, Web Search, Agent 2, Results Storage) в единый pipeline.

Это первоочередная задача — все остальные алгоритмы уже описаны в `algorithms.yaml`, но нет точки входа для их вызова.

## What Changes

### Новые компоненты

1. **Инфраструктура проекта**
   - Структура папок `src/` с модулями
   - Конфигурация (лимиты, константы)
   - Dataclass-модели для передачи данных между этапами
   - Подключение к PostgreSQL через asyncpg

2. **База данных**
   - SQL-схема таблиц: `sessions`, `article_processing`, `validation_history`
   - Миграции в `migrations/`

3. **Orchestrator Core**
   - Точка входа: приём batch eBay listings
   - Создание сессии обработки
   - Дедупликация по `ebay_item_id`
   - Группировка items по `smart_article`
   - Главный цикл поэтапной обработки

4. **Decision Logic (24 шага orchestrator)**
   - 1 start-узел
   - 9 process-узлов (init, group, handle-decision, finalize + 5 вызовов внешних)
   - 7 decision-узлов с маршрутизацией:
     - `check-need-agent1` — нужен ли Agent 1?
     - `check-cache-valid` — валидность кэша
     - `check-original-count` — достаточно оригиналов?
     - `calc-point-2` — сравнение ebay_price с max_buy_price (от mock)
     - `check-web-search-data` — есть ли web данные?
     - `calc-point-3` — сравнение ebay_price с min_price_usa (от mock)
     - `check-batch-complete` — batch завершён?
   - 5 REJECT-узлов (error)
   - 2 exit-узла (completed/failed)

5. **Mock-классы**
   - Заглушки для всех 6 внешних алгоритмов
   - Изолированное тестирование Orchestrator

## Impact

- **Affected specs**: новая capability `orchestrator`
- **Affected code**: создание `src/orchestrator/`, `src/db/`, `src/models/`
- **Dependencies**: asyncpg, structlog

## Risks

1. **Сложность интеграции** — много связей с внешними алгоритмами
   - Mitigation: начинаем с mock-классов, постепенная интеграция

2. **Ошибки маршрутизации** — неправильные переходы между этапами
   - Mitigation: unit-тесты для каждого decision-узла

## Success Criteria

- [ ] Batch eBay listings принимается и создаётся сессия
- [ ] Группировка по smart_article работает корректно
- [ ] Все decision-узлы маршрутизируют правильно
- [ ] REJECT-узлы сохраняют причины в БД
- [ ] Mock-классы позволяют изолированное тестирование
- [ ] Главный цикл проходит весь batch до финализации
