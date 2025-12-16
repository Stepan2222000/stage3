# План реализации: Import Validation Pipeline

## Связанные документы

| Файл | Роль | Когда обращаться |
|------|------|------------------|
| [requirements.md](./requirements.md) | ЧТО реализовать | Читать ПЕРЕД каждой задачей |
| [design.md](./design.md) | КАК реализовать | Сверять архитектуру |

> **СТОП-ПРАВИЛО**: НЕ НАЧИНАЙ задачу, пока не прочитал:
> 1. Соответствующую User Story (US-X)
> 2. Связанный сценарий из `.kiro/scenarios/`

---

## Definition of Done

Задача считается **ВЫПОЛНЕННОЙ** когда:

**Код:**
- [ ] Реализация соответствует сценарию из scenarios/
- [ ] Код соответствует моделям данных из design.md
- [ ] Нет критических багов

**Трассировка (v4.0 Semantic ID):**
- [ ] Добавлена маркировка `# Реализует: @scenario:domain:name`
- [ ] Добавлена маркировка `# Validates: US-N`
- [ ] Запущен `scenario-sync` для проверки соответствия
- [ ] Обновлён `implemented_by` в frontmatter сценария

**Документация:**
- [ ] Backlinks в requirements.md актуальны
- [ ] Поле **💻 CODE** заполнено (путь к реализации)

---

## Этап 1: Инфраструктура и Orchestrator {#stage-1}

**Цель:** Создать базовую инфраструктуру БД и основу Orchestrator для batch-обработки.

**Связь:** [@scenario:infrastructure:database-schema](../../scenarios/infrastructure/database-schema.md), [@scenario:orchestration:session-management](../../scenarios/orchestration/session-management.md), [@scenario:orchestration:batch-processing](../../scenarios/orchestration/batch-processing.md) | [US-1](./requirements.md#us-1)

- [ ] 1.1 Создание схемы базы данных {#task-11}
  - **📋 REQ**: [US-1](./requirements.md#us-1), [US-8](./requirements.md#us-8)
  - **🏗️ SCENARIO**: [@scenario:infrastructure:database-schema](../../scenarios/infrastructure/database-schema.md)
  - **💻 CODE**: `src/db/schema.sql`
  - Создать таблицы: sessions, article_processing, stage_history
  - Создать таблицы: smart_article_status, reference_photos
  - Создать таблицы: web_search_data, validation_history
  - Создать индексы для производительности

- [ ] 1.2 Реализация управления сессиями {#task-12}
  - **📋 REQ**: [US-1](./requirements.md#us-1)
  - **🏗️ SCENARIO**: [@scenario:orchestration:session-management](../../scenarios/orchestration/session-management.md)
  - **💻 CODE**: `src/orchestrator/session.py::SessionManager`
  - Создание сессии с уникальным ID
  - Дедупликация eBay items по validation_history
  - Обновление статусов обработки
  - Восстановление после падения (продолжение с места остановки)

- [ ] 1.3 Парсинг входных данных eBay {#task-13}
  - **📋 REQ**: [US-1](./requirements.md#us-1)
  - **🏗️ SCENARIO**: [@scenario:orchestration:ebay-input-format](../../scenarios/orchestration/ebay-input-format.md)
  - **💻 CODE**: `src/orchestrator/ebay_input.py::EbayItemParser`
  - Валидация обязательных полей (number, price, articles)
  - Извлечение article_values из item_specifics
  - Конвертация photos из BYTEA в Base64

- [ ] 1.4 Основной Orchestrator batch-обработки {#task-14}
  - **📋 REQ**: [US-1](./requirements.md#us-1)
  - **🏗️ SCENARIO**: [@scenario:orchestration:batch-processing](../../scenarios/orchestration/batch-processing.md)
  - **💻 CODE**: `src/orchestrator/orchestrator.py::Orchestrator`
  - Группировка eBay items по smart_article
  - Поэтапная обработка: KB_CHECK -> AVITO_PARSER -> AGENT_1 -> WEB_SEARCH -> AGENT_2
  - Семафоры для AGENT_1 (3), WEB_SEARCH (5), AGENT_2 (2)
  - Обработка ошибок групп (return_exceptions=True)
  - STOP batch при невалидном JSON от Agent 2

---

## Этап 2: KB Check — быстрые проверки {#stage-2}

**Цель:** Реализовать быстрый отказ и early exit для экономии ресурсов.

**Связь:** [@scenario:kb-check:fast-reject](../../scenarios/kb-check/fast-reject.md), [@scenario:kb-check:early-exit](../../scenarios/kb-check/early-exit.md) | [US-2](./requirements.md#us-2)

- [ ] 2.1 Определение smart_article {#task-21}
  - **📋 REQ**: [US-2](./requirements.md#us-2)
  - **🏗️ SCENARIO**: [@scenario:kb-check:fast-reject](../../scenarios/kb-check/fast-reject.md)
  - **💻 CODE**: `src/kb_check/smart_lookup.py::SmartArticleLookup`
  - Поиск в Smart таблице (81.30.105.134:5404/parts_info)
  - Логирование и пропуск items без smart_article

- [ ] 2.2 Быстрый отказ по истории цен {#task-22}
  - **📋 REQ**: [US-2](./requirements.md#us-2)
  - **🏗️ SCENARIO**: [@scenario:kb-check:fast-reject](../../scenarios/kb-check/fast-reject.md)
  - **💻 CODE**: `src/kb_check/fast_reject.py::FastRejectChecker`
  - Проверка min_rejected_price в smart_article_status
  - REJECT если ebay_price > min_rejected_price
  - Обновление min_rejected_price при новых reject по цене

- [ ] 2.3 Early Exit при наличии данных в KB {#task-23}
  - **📋 REQ**: [US-2](./requirements.md#us-2)
  - **🏗️ SCENARIO**: [@scenario:kb-check:early-exit](../../scenarios/kb-check/early-exit.md)
  - **💻 CODE**: `src/kb_check/early_exit.py::EarlyExitChecker`
  - Проверка условий: reference_photos + web_search_data + avito_status='ok'
  - Точка 1: полный расчёт экономики (USA + delivery)
  - REJECT или переход к Agent 2

---

## Этап 3: Avito Parser — получение данных {#stage-3}

**Цель:** Интегрировать существующий Avito Parser и реализовать валидацию кэша.

**Связь:** [@scenario:avito-parser:cached-parsing](../../scenarios/avito-parser/cached-parsing.md), [@scenario:orchestration:cache-validation](../../scenarios/orchestration/cache-validation.md) | [US-3](./requirements.md#us-3)

- [ ] 3.1 Интеграция Avito Parser {#task-31}
  - **📋 REQ**: [US-3](./requirements.md#us-3)
  - **🏗️ SCENARIO**: [@scenario:avito-parser:cached-parsing](../../scenarios/avito-parser/cached-parsing.md)
  - **💻 CODE**: `src/avito/avito_client.py::AvitoParserClient`
  - Вызов Controller.process_articles_with_cache()
  - Обработка ArticleResult (listings, from_cache, newly_parsed, failed)
  - Только PASSED объявления (final_passed=true)

- [ ] 3.2 Валидация кэша (D_CACHE_OK) {#task-32}
  - **📋 REQ**: [US-1](./requirements.md#us-1), [US-3](./requirements.md#us-3)
  - **🏗️ SCENARIO**: [@scenario:orchestration:cache-validation](../../scenarios/orchestration/cache-validation.md)
  - **💻 CODE**: `src/orchestrator/cache_validator.py::CacheValidator`
  - Если newly_parsed > 0: запуск Agent 1
  - Если newly_parsed = 0: проверка avito_status и original_count
  - REJECT при avito_status != 'ok' или original_count < 5

---

## Этап 4: Agent 1 — фильтрация оригиналов {#stage-4}

**Цель:** Реализовать Agent 1 для классификации и дедупликации объявлений Avito.

**Связь:** [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md) | [US-4](./requirements.md#us-4)

- [ ] 4.1 Подготовка данных для модели {#task-41}
  - **📋 REQ**: [US-4](./requirements.md#us-4)
  - **🏗️ SCENARIO**: [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md)
  - **💻 CODE**: `src/agent1/data_preparer.py::Agent1DataPreparer`
  - Конвертация photos в Base64
  - Лимиты: max_images_per_listing=5, max_images_total=100
  - Рандомизация порядка объявлений

- [ ] 4.2 Вызов модели qwen-vl-7b {#task-42}
  - **📋 REQ**: [US-4](./requirements.md#us-4)
  - **🏗️ SCENARIO**: [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md)
  - **💻 CODE**: `src/agent1/model_client.py::Agent1ModelClient`
  - Формирование prompt с критериями OEM/FAKE
  - Парсинг JSON ответа модели
  - Обработка невалидного JSON (статус model_error)

- [ ] 4.3 Многоуровневая дедупликация {#task-43}
  - **📋 REQ**: [US-4](./requirements.md#us-4)
  - **🏗️ SCENARIO**: [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md)
  - **💻 CODE**: `src/agent1/deduplicator.py::Deduplicator`
  - Уровень 1: по image_hash (SHA256)
  - Уровень 2: визуально (от модели)
  - Уровень 3: по продавцу (seller_name)
  - Уровень 4: по тексту (описание)

- [ ] 4.4 Выбор reference_photos и вычисление min_price {#task-44}
  - **📋 REQ**: [US-4](./requirements.md#us-4)
  - **🏗️ SCENARIO**: [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md)
  - **💻 CODE**: `src/agent1/reference_selector.py::ReferenceSelector`
  - Выбор 1-10 эталонных фото из оригиналов
  - Вычисление min_price_avito_rub
  - Сохранение в smart_article_status и reference_photos
  - STOP при original_count < 5 или 0 объявлений

---

## Этап 5: Economics Calculator {#stage-5}

**Цель:** Реализовать расчёт экономической целесообразности покупки.

**Связь:** [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md) | [US-5](./requirements.md#us-5)

- [ ] 5.1 Конвертация валют через Exchange API {#task-51}
  - **📋 REQ**: [US-5](./requirements.md#us-5)
  - **🏗️ SCENARIO**: [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md)
  - **💻 CODE**: `src/economics/exchange_rate.py::ExchangeRateClient`
  - Запрос к cdn.jsdelivr.net/npm/@fawazahmed0/currency-api
  - Fallback на currency-api.pages.dev
  - Кэширование курса на весь batch

- [ ] 5.2 Расчёт max_buy_price {#task-52}
  - **📋 REQ**: [US-5](./requirements.md#us-5)
  - **🏗️ SCENARIO**: [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md)
  - **💻 CODE**: `src/economics/calculator.py::EconomicsCalculator`
  - Формула: max_buy_price = min_avito - delivery - margin
  - delivery_to_russia = weight_kg * 18 USD
  - required_margin = MAX(min_avito * 10%, $20)

- [ ] 5.3 Точки проверки экономики {#task-53}
  - **📋 REQ**: [US-5](./requirements.md#us-5)
  - **🏗️ SCENARIO**: [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md)
  - **💻 CODE**: `src/economics/checkpoints.py::EconomicsCheckpoint`
  - Точка 1: Early Exit (полный расчёт)
  - Точка 2: После Agent 1 (без доставки)
  - Точка 3: После Web Search (USA дешевле?)
  - Точка 4: Данные для Agent 2

---

## Этап 6: Web Search {#stage-6}

**Цель:** Реализовать поиск данных в интернете (цена USA, вес, объём).

**Связь:** [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md) | [US-6](./requirements.md#us-6)

- [ ] 6.1 Интеграция Serper.dev {#task-61}
  - **📋 REQ**: [US-6](./requirements.md#us-6)
  - **🏗️ SCENARIO**: [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md)
  - **💻 CODE**: `src/web_search/serper_client.py::SerperClient`
  - Поиск URL по артикулу: цена OEM + вес
  - Retry до 3 раз при ошибках
  - Приоритизация сайтов (rockauto, amazon)

- [ ] 6.2 Scraping через Scrapfly {#task-62}
  - **📋 REQ**: [US-6](./requirements.md#us-6)
  - **🏗️ SCENARIO**: [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md)
  - **💻 CODE**: `src/web_search/scrapfly_client.py::ScrapflyClient`
  - AI extraction цены и веса
  - Обработка OUT_OF_CAPACITY (бесконечный retry с интервалом 10 сек)
  - Таймаут 180 сек на страницу

- [ ] 6.3 Валидация и агрегация данных {#task-63}
  - **📋 REQ**: [US-6](./requirements.md#us-6)
  - **🏗️ SCENARIO**: [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md)
  - **💻 CODE**: `src/web_search/aggregator.py::WebSearchAggregator`
  - Критерии OEM: is_oem=true, in_stock, condition='new'
  - Конвертация валют (EUR/GBP -> USD)
  - Приоритет веса: Smart > Web > Visual
  - Сохранение в web_search_data (даже если null)

---

## Этап 7: Agent 2 — финальный анализ {#stage-7}

**Цель:** Реализовать Agent 2 для принятия финального решения о покупке.

**Связь:** [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md) | [US-7](./requirements.md#us-7)

- [ ] 7.1 Подготовка данных для модели {#task-71}
  - **📋 REQ**: [US-7](./requirements.md#us-7)
  - **🏗️ SCENARIO**: [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md)
  - **💻 CODE**: `src/agent2/data_preparer.py::Agent2DataPreparer`
  - Формирование prompt с eBay данными
  - Добавление reference_photos (Base64)
  - Передача экономических данных и формулы

- [ ] 7.2 Вызов модели qwen-vl-72b {#task-72}
  - **📋 REQ**: [US-7](./requirements.md#us-7)
  - **🏗️ SCENARIO**: [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md)
  - **💻 CODE**: `src/agent2/model_client.py::Agent2ModelClient`
  - Timeout: 300 секунд
  - Парсинг JSON ответа
  - STOP batch при невалидном JSON
  - Продолжение при timeout/API ошибке

- [ ] 7.3 Логика принятия решений {#task-73}
  - **📋 REQ**: [US-7](./requirements.md#us-7)
  - **🏗️ SCENARIO**: [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md)
  - **💻 CODE**: `src/agent2/decision_maker.py::DecisionMaker`
  - Порядок: weight -> пересчёт экономики -> оригинальность -> комплектность
  - BUY: оригинал + выгодно + комплект
  - REJECT: fake, price, quality, incomplete, usa_cheaper
  - CLARIFY: сомнения + генерация сообщения на английском

---

## Этап 8: Results Storage {#stage-8}

**Цель:** Сохранение результатов в БД, экспорт в Excel, интеграция с Seller Reputation.

**Связь:** [@scenario:results:save-decision](../../scenarios/results/save-decision.md) | [US-8](./requirements.md#us-8)

- [ ] 8.1 Сохранение в validation_history {#task-81}
  - **📋 REQ**: [US-8](./requirements.md#us-8)
  - **🏗️ SCENARIO**: [@scenario:results:save-decision](../../scenarios/results/save-decision.md)
  - **💻 CODE**: `src/results/db_writer.py::ValidationHistoryWriter`
  - Сохранение всех полей: decision, reasoning_full, model_response_json
  - Обновление min_rejected_price при REJECT(price)
  - Обновление smart_article_status

- [ ] 8.2 Экспорт BUY в Excel {#task-82}
  - **📋 REQ**: [US-8](./requirements.md#us-8)
  - **🏗️ SCENARIO**: [@scenario:results:save-decision](../../scenarios/results/save-decision.md)
  - **💻 CODE**: `src/results/excel_exporter.py::ExcelExporter`
  - Только BUY решения
  - Колонки: Артикул, Ссылка eBay, Цена, Max Buy Price, Мин. Avito, Маржа
  - Файл: session_{id}.xlsx

- [ ] 8.3 Интеграция Seller Reputation API {#task-83}
  - **📋 REQ**: [US-8](./requirements.md#us-8)
  - **🏗️ SCENARIO**: [@scenario:results:save-decision](../../scenarios/results/save-decision.md)
  - **💻 CODE**: `src/results/seller_reputation.py::SellerReputationClient`
  - POST при REJECT(fake) или REJECT(quality)
  - НЕ отправлять при REJECT(price), REJECT(usa_cheaper), CLARIFY, BUY

- [ ] 8.4 Обновление статусов сессии {#task-84}
  - **📋 REQ**: [US-1](./requirements.md#us-1), [US-8](./requirements.md#us-8)
  - **🏗️ SCENARIO**: [@scenario:results:save-decision](../../scenarios/results/save-decision.md)
  - **💻 CODE**: `src/results/session_updater.py::SessionUpdater`
  - sessions.processed_items += 1
  - article_processing.overall_status = 'COMPLETED'
  - sessions.status = 'COMPLETED' при завершении batch

---

## Этап 9: Финализация {#stage-9}

**Цель:** Проверка, документация и валидация всей системы.

- [ ] 9.1 Проверить соответствие всем сценариям {#task-91}
  - **📋 REQ**: Все User Stories
  - **🏗️ DESIGN**: [Все компоненты](./design.md)
  - Пройтись по всем 14 сценариям в scenarios/
  - Убедиться что реализация соответствует Gherkin

- [ ] 9.2 Обновить статусы сценариев {#task-92}
  - **📋 REQ**: Все User Stories
  - **🏗️ DESIGN**: [Модели данных](./design.md)
  - Обновить `status: implemented` в frontmatter каждого сценария
  - Обновить `implemented_by` с путями к коду
  - Запустить `python .claude/scripts/validate_all.py`

- [ ] 9.3 End-to-end тестирование {#task-93}
  - **📋 REQ**: Все User Stories
  - **🏗️ DESIGN**: [Архитектура](./design.md)
  - Тест batch из 10 items (happy path)
  - Тест fast reject
  - Тест early exit
  - Тест CLARIFY
  - Тест восстановления после падения

- [ ] 9.4 Документация {#task-94}
  - **📋 REQ**: Все User Stories
  - README с инструкцией по запуску
  - Пример конфигурации (.env.example)
  - Описание API endpoints

---

## Легенда

| Тег | Значение |
|-----|----------|
| **📋 REQ** | Ссылка на User Story из requirements.md |
| **🏗️ SCENARIO** | Ссылка на сценарий `@scenario:domain:name` |
| **🏗️ DESIGN** | Ссылка на компонент из design.md |
| **💻 CODE** | Путь к реализации `{путь}::{Класс/Функция}` |
| `{#task-XY}` | Якорь для обратных ссылок |
| `{#stage-N}` | Якорь этапа |

---

## Порядок реализации

```mermaid
gantt
    title Roadmap реализации
    dateFormat  YYYY-MM-DD
    section Инфраструктура
    Этап 1: DB + Orchestrator       :a1, 2024-12-16, 3d
    section Быстрые проверки
    Этап 2: KB Check                :a2, after a1, 2d
    section Avito
    Этап 3: Avito Parser            :a3, after a2, 2d
    section Agent 1
    Этап 4: Agent 1                 :a4, after a3, 3d
    section Экономика
    Этап 5: Economics               :a5, after a4, 2d
    section Web Search
    Этап 6: Web Search              :a6, after a5, 3d
    section Agent 2
    Этап 7: Agent 2                 :a7, after a6, 3d
    section Результаты
    Этап 8: Results                 :a8, after a7, 2d
    section Финализация
    Этап 9: Финализация             :a9, after a8, 2d
```

---

## Проверка после реализации

После завершения реализации запустить проверку соответствия кода сценариям:

```bash
# Валидация спецификаций
python .claude/skills/kiro-spec-generator/scripts/validate_kiro_spec.py \
  .kiro/specs/import-validation-pipeline/ --format short

# Валидация сценариев
python .claude/scripts/validate_scenarios.py .kiro/scenarios/

# Полная валидация
python .claude/scripts/validate_all.py --verbose --code-dirs src/
```
