<!-- OPENSPEC:START -->
# OpenSpec Instructions

These instructions are for AI assistants working in this project.

Always open `@/openspec/AGENTS.md` when the request:
- Mentions planning or proposals (words like proposal, spec, change, plan)
- Introduces new capabilities, breaking changes, architecture shifts, or big performance/security work
- Sounds ambiguous and you need the authoritative spec before coding

Use `@/openspec/AGENTS.md` to learn:
- How to create and apply change proposals
- Spec format and conventions
- Project structure and guidelines

Keep this managed block so 'openspec update' can refresh the instructions.

<!-- OPENSPEC:END -->


---

# О проекте: Система валидации импорта автозапчастей с eBay

## Суть

**Цель**: Автоматическая проверка объявлений eBay на оригинальность автозапчасти и экономическую целесообразность покупки для перепродажи на Avito.

**Бизнес-логика**: Покупаем оригинальные запчасти на eBay (США) дешевле, чем минимальная цена оригинала на Avito в России, с учётом доставки и маржи.

## Архитектура (7 блоков)

```
eBay Batch → Orchestrator → KB Check → Avito Parser → Agent 1 → Web Search → Agent 2 → Results
```

| Блок | Назначение |
|------|------------|
| **Orchestrator** | Управление batch-обработкой, группировка по smart_article |
| **KB Check** | Быстрые проверки в Knowledge Base (fast reject, early exit) |
| **Avito Parser** | Парсинг объявлений Avito, получение эталонных данных |
| **Agent 1** | Классификация Avito: оригинал/подделка, выбор эталонных фото (Qwen) |
| **Web Search** | Поиск цен США и веса товара (Serper + Scrapfly) |
| **Agent 2** | Финальное решение: сравнение eBay с эталонами, экономика (Qwen) |
| **Results Storage** | Сохранение всех решений в PostgreSQL |

## Решения системы

- **BUY** — товар оригинальный, экономика выгодна
- **REJECT** — подделка ИЛИ невыгодно (с указанием причины: fake/price/quality/incomplete/usa_cheaper)
- **CLARIFY** — нужна дополнительная информация от продавца

## Экономическая формула

```
max_buy_price = min_price_avito - delivery - margin

где:
  delivery = weight_kg × $18
  margin = MAX(min_price_avito × 10%, $20)
```

## Технологии

- **Модель**: Qwen (VL для анализа фото)
- **БД**: PostgreSQL
- **API**: Serper.dev, Scrapfly, Exchange API

---

# Структура проекта

```
stage3/
├── src/                              # Исходный код системы валидации
│   ├── __init__.py
│   ├── config.py                     # Конфигурация и константы
│   ├── models.py                     # Базовые модели данных (Pydantic)
│   │
│   ├── orchestrator/                 # W1: Управление batch-обработкой
│   │   ├── __init__.py
│   │   ├── orchestrator.py           # run_validation_batch(), process_stage_*
│   │   └── stages/                   # Обработчики отдельных этапов
│   │       └── avito_parser.py       # W3: Этап парсинга Avito
│   │
│   ├── kb_check/                     # W2: Fast Reject — быстрые проверки
│   │   ├── __init__.py
│   │   ├── models.py                 # KBData, KBCheckResult, RejectReason
│   │   ├── calculations.py           # Формула маржи
│   │   ├── loader.py                 # Пакетная загрузка из БД
│   │   └── checker.py                # 5 проверок Fast Reject
│   │
│   ├── avito/                        # W3: Интеграция с Avito
│   │   ├── __init__.py
│   │   ├── servers.yaml              # Конфигурация серверов парсинга
│   │   ├── container/                # Docker-контейнер парсера
│   │   │   └── app/
│   │   │       ├── main.py           # Точка входа контейнера
│   │   │       ├── parser.py         # Логика парсинга страниц
│   │   │       ├── worker.py         # Worker для обработки задач
│   │   │       ├── database.py       # Работа с БД из контейнера
│   │   │       ├── models.py         # Модели данных парсера
│   │   │       ├── browser_manager.py# Управление браузером
│   │   │       ├── heartbeat_monitor.py # Мониторинг состояния
│   │   │       └── logging_config.py # Настройка логирования
│   │   └── local/                    # Локальное управление парсерами
│   │       ├── __init__.py
│   │       ├── controller.py         # Контроллер парсинга
│   │       ├── models.py             # Модели локального управления
│   │       └── ssh_deployer.py       # Деплой через SSH
│   │
│   ├── db/                           # Работа с базами данных
│   │   ├── __init__.py
│   │   ├── connection.py             # Пулы подключений (parts_info, validation)
│   │   ├── queries.py                # SQL-запросы
│   │   └── migrations/               # SQL миграции
│   │       ├── 001_kb_schema.sql     # Схема kb для Knowledge Base
│   │       └── 003_pre_filter_results.sql # Результаты pre-filter
│   │
│   └── currency/                     # Курсы валют
│       ├── __init__.py
│       └── exchange.py               # ExchangeRateClient (USD/RUB)
│
├── docs/                             # Документация
│   ├── wave-3-specification.md       # Спецификация Волны 3
│   └── detail-wave-3.md              # Детали реализации W3
│
├── .claude/                          # Конфигурация Claude Code
│   ├── agents/                       # Субагенты
│   │   ├── task-context.md           # Сбор контекста задачи
│   │   ├── code-validator.md         # Валидация код↔YAML
│   │   └── memory-validator.md       # Валидация памяти
│   ├── skills/                       # Скиллы (команды /)
│   │   ├── implement/                # /implement — реализация задач
│   │   ├── validate/                 # /validate — проверка кода
│   │   ├── detail/                   # /detail — детализация волн
│   │   ├── apply-detail/             # /apply-detail — применение детализации
│   │   └── task-context/             # /task-context — контекст задачи
│   └── context/                      # Контекстные файлы
│
├── algorithms.yaml                   # Спецификация алгоритмов (YAML)
├── FLOWCHART.md                      # Сгенерированная Mermaid-диаграмма
├── TASK_INDEX.md                     # Индекс задач по волнам
├── AGENTS.md                         # Документация по агентам
├── generate_flowchart.py             # Генератор диаграммы из YAML
├── generate_task_index.py            # Генератор индекса задач
└── CLAUDE.md                         # Этот файл (инструкции для AI)
```

## Модули и их назначение

### orchestrator/ (W1) — `orchestrator.py`
| Функция | Task | Назначение |
|---------|------|------------|
| `run_validation_batch()` | 1.1 | Точка входа, запуск пакета |
| `init_session()` | 1.2 | Создание сессии, дедупликация |
| `group_by_smart_article()` | 1.3 | Группировка по smart_article |
| `process_stage_kb_check()` | 2.1 | Запуск этапа KB Check |
| `process_stage_avito_parser()` | 3.1 | Запуск этапа Avito Parser |

**stages/** — отдельные обработчики этапов:
| Файл | Назначение |
|------|------------|
| `avito_parser.py` | W3: Логика этапа парсинга Avito (группировка, запросы, сохранение) |

### kb_check/ (W2) — Fast Reject
| Файл | Назначение |
|------|------------|
| `models.py` | `KBData`, `KBCheckResult`, `RejectReason`, `NextStage` |
| `calculations.py` | Формула: `max_buy = min_avito - delivery - margin` |
| `loader.py` | Пакетная загрузка из 2 БД параллельно |
| `checker.py` | 5 проверок: валидация, формула, лимиты, цена США |

Результаты: `REJECT` (невыгоден) / `AVITO_PARSER` (нужны данные) / `WEB_SEARCH` (нужна цена США) / `AGENT2` (early exit)

### avito/ (W3) — Интеграция с Avito

**container/app/** — Docker-контейнер парсера (работает на удалённых серверах):
| Файл | Назначение |
|------|------------|
| `main.py` | Точка входа, FastAPI-сервер |
| `parser.py` | Парсинг страниц Avito (playwright) |
| `worker.py` | Worker для обработки задач из очереди |
| `database.py` | Работа с PostgreSQL |
| `models.py` | Pydantic-модели парсера |
| `browser_manager.py` | Управление экземплярами браузера |
| `heartbeat_monitor.py` | Мониторинг состояния воркеров |

**local/** — локальное управление парсерами:
| Файл | Назначение |
|------|------------|
| `controller.py` | Контроллер: создание задач, опрос результатов |
| `models.py` | Модели: `ParseTask`, `ParseResult`, `ServerConfig` |
| `ssh_deployer.py` | Деплой контейнеров через SSH |

### db/ — Базы данных
`connection.py` — пулы asyncpg, `queries.py` — SQL-запросы, `migrations/` — SQL миграции

| БД | Хост | Схема | Данные |
|----|------|-------|--------|
| `parts_info` | 81.30.105.134:5401 | public | smart_article, вес, объём |
| `ebay_validation_info` | 81.30.105.134:5401 | kb | цены Avito, лимиты, фото, результаты |

### currency/ — `exchange.py`
`ExchangeRateClient` — получение USD/RUB с кэшированием

### models.py — Базовые модели
`EbayListing` (объявление eBay), `Session` (сессия пакета), `SmartArticleGroup` (группа по smart_article), `BatchResult` (результат), `SessionStatus`/`ItemStatus` (enum статусов)

### config.py — Константы
`DELIVERY_RATE_USD_PER_KG=18`, `MARGIN_PERCENT=0.10`, `MARGIN_MIN_USD=20`, `AGENT2_LIMIT_TTL_DAYS=60`, `MIN_ORIGINAL_COUNT=5`

## Волны реализации

| Волна | Модуль | Статус | Tasks |
|-------|--------|--------|-------|
| W1 | orchestrator | ✅ verified | 1.1-1.3 |
| W2 | kb_check | ✅ verified | 2.1-2.17 |
| W3 | avito (parser) | 🔄 in progress | 3.1-3.7 |
| W4 | agent_1 | 🔜 planned | 4.1-4.19 |
| W5 | web_search | 🔜 planned | 5.1-5.13 |
| W6 | agent_2 | 🔜 planned | 6.1-6.15 |
| W7 | results_storage | 🔜 planned | 7.1-7.8 |


---

# Динамическое обновление

`algorithms.yaml` и CLAUDE.md обновляются по мере реализации. Фиксировать: структуру проекта, изменения алгоритмов, новые зависимости, архитектурные решения.

**Правила:** при изменении кода → обновить YAML → запустить `python generate_flowchart.py` → использовать маркеры `@alg:` в коде.

---

# Правила Flowchart-системы

**ВСЕ алгоритмы ДОЛЖНЫ быть связаны в ОДНУ FLOWCHART ДИАГРАММУ.** Изолированные узлы = ОШИБКА!
**Правило 1:** Точка входа `orchestrator/start`, все алгоритмы достижимы через flow.

**Правило 2:** Exit-узлы ДОЛЖНЫ иметь flow (кроме финальных `exit-batch-success/failed`). REJECT → `results-storage/start`.
```yaml
# ❌ exit без flow    # ✅ exit с flow
exit-need-avito:      exit-need-avito:
  type: exit            type: exit
  # изоляция!           flow: [orchestrator/process-stage-avito-parser]
```

**Правило 3:** Чеклист — для каждого алгоритма: есть входящие ссылки? все exit имеют исходящие? нет висящих узлов?

**Правило 4:** Структура: `ORCHESTRATOR → [KB-CHECK/AVITO-PARSER/AGENT-1/WEB-SEARCH/AGENT-2] → exit → ORCHESTRATOR → RESULTS-STORAGE → finalize → [ФИНАЛЬНЫЙ EXIT]`

## Перед изменением YAML
1. Прочитать файл 
2. Понять полную картину связей
3. Найти все затронутые места
4. Проверить на противоречия

## При изменении
- Не дублировать (ссылаться на существующее)
- Удалять старое (не комментировать, история в git)
- Проверять flow-ссылки
- kebab-case для имён

## Маркировка намеренного сходства
Похожие описания иногда НЕ дублирование (разные источники/этапы). Использовать `not_duplicate`/`not_contradiction` с причиной. **Двусторонняя связь, только с разрешения пользователя!**

## Заметки (notes)
Комментарии для контекста, НЕ рендерятся. Формат: `notes: [{date: 2025-01-15, text: "..."}]`. Уровни: step, algorithm, meta.

## Документация (docs)
Справочники (📚 в диаграмме). В шаге: `docs: doc-id`. В секции docs: `title` + `content`. ID в kebab-case.

## После изменения YAML
`python generate_flowchart.py` (файл УЖЕ существует, не создавать новый!). Проверить: нет ошибок, FLOWCHART.md обновился, Mermaid рендерится.

## Маркеры в коде (@alg)
Формат: `@alg: algorithm-name/step-name`. **ОДИН маркер = ОДИН метод = ОДИН файл.** На реализации, не на обёртке.
```python
async def create_session(self, total_items: int) -> int:
    """@alg: orchestrator/init-session"""
```
Ошибки: маркер на модуле, в 3+ файлах, на dataclass, file с номером строки. Поиск: `grep -r "@alg:" src/`

## Трекинг реализации
`impl_status`: full(✅)/partial(🔶)/mock(⬜)/none(⬜). `verified`: true/false(❓). Опционально: `verified_date`, `impl_notes`.

**Скилл `/validate`:** 2-4 субагента параллельно проверяют привязки код↔YAML, соответствие description, формируют отчёт.

---

## Структура algorithms.yaml
```yaml
meta:
  project: название-проекта
  updated: YYYY-MM-DD
  notes: [{date: ..., text: "..."}]  # опц.
algorithms:
  algorithm-name:
    title: "Название"
    steps:
      step-name:
        title: "Заголовок"
        description: "Описание (бизнес-язык!)"
        file: src/path/file.py  # БЕЗ номера строки!
        type: start|process|decision|error|exit|warning
        impl_status: full|partial|mock|none
        verified: true|false
        flow: [next-step, other-step: "условие"]
        docs: [doc-id]  # опц.
docs:
  doc-id: {title: "...", content: "..."}
```
**Не использовать `on:`** — зарезервированное слово YAML.

---

## Волны (Waves)

**Волна** — группа задач с общей контрольной точкой. После волны: система работает, можно тестировать. Выполняются последовательно: W1→W2→W3...

**Принципы:** контрольные точки (тестируемый результат), pipeline+зависимости, закрытость (exit в той же волне где проверка).

**Закрытость:** exit-узел в той же волне, где логика к нему приводит. Пример: проверка цены в W1 → exit_skipped = 1.x

**Типы волн** (примеры): инициализация(🔵), ресурсы(🟢), обработка(🟠), доп.данные(🟡), анализ(🔴), устойчивость(⚪)

## Поле task
Формат `"X.Y"`: X=волна, Y=номер по зависимостям. **Номер = порядок реализации** (2.3 значит 1.1-2.2 готовы).

Правила: зависимая задача > исходной, инфраструктура первой, несколько шагов могут иметь один task, один алгоритм может содержать шаги разных волн. Маркер `🟢 2.1 |` генерируется автоматически.

## Поле impl
Техническая реализация, заполняется **перед реализацией**. `/spec-to-yaml` НЕ создаёт impl.

**При чтении YAML НЕ анализировать impl по умолчанию** — забивает контекст. Читать только по запросу.

| Этап | description | impl | impl_status |
|------|-------------|------|-------------|
| spec-to-yaml | ✅ | — | — |
| Перед реализацией | ✅ | ✅ | none |
| После реализации | ✅ | ✅ | full |

Формат impl: Функция, Класс, Файл, Сигнатура, Алгоритм (шаги), Подзадачи, docs.
```yaml
impl: |
  Функция: get_connection, Класс: ConnectionPool, Файл: src/pool/connections.py
  Сигнатура: async def get_connection(timeout: float = 30.0) -> Connection | None
  Алгоритм: 1) lock 2) найти свободное 3) ждать event 4) пометить BUSY 5) вернуть
  Подзадачи: [ ] ConnectionPool, [ ] get_connection, [ ] тесты
```

## Типы узлов (type)
| Type | Форма | Когда |
|------|-------|-------|
| `start` | stadium | точки входа |
| `process` | rectangle | обычные шаги |
| `decision` | diamond | условия |
| `error` | rectangle | ошибки |
| `exit` | rounded | выходы |
| `warning` | rectangle | ожидание |

Стили в `generate_flowchart.py` (DEFAULT_STYLES).

## Антипаттерны
- Изолированные алгоритмы (всё связано!)
- Exit без flow (кроме финальных)
- Код в descriptions (только бизнес-язык!)
- Маршрутизация текстом (через flow-стрелки!)
- Информация "на всякий случай"
- Комментирование вместо удаления
- Копирование описаний
- Игнорирование противоречий
- Забыть перегенерировать Mermaid
- camelCase/snake_case вместо kebab-case

---

## DDD-подход: Бизнес-язык в descriptions

**algorithms.yaml — СПЕЦИФИКАЦИЯ БИЗНЕС-ЛОГИКИ.** Проверка: "Поймёт ли бизнес-аналитик?"

| ❌ Запрещено | ✅ Разрешено |
|-------------|-------------|
| Структуры данных (`Dict`, `KBData`) | Названия сервисов (Scrapfly, Serper, Qwen VL) |
| Код Python (`asyncio.gather`, `await`) | Наши термины (smart_article, ebay_item_id) |
| Названия таблиц/полей SQL | Валюты/числа (USD, $18/кг, TTL 60 дней) |
| Enum значения (`'RUNNING'`) | |

**Обязательно:** граничные случаи (пусто/ошибка/None/таймаут), приоритеты ("из X, если нет — из Y"), зависимости ("данные УЖЕ загружены"), режимы (override, early exit).

**Терминология:** batch→пакет, item→товар, listing→объявление, early exit→ускоренный путь. Labels в flow — на русском.

**В docs:** техническое (API, формулы, структуры). В description — ссылка.

**Структура description:** 1) Что делает 2) Бизнес-правило 3) Параметры (в конфиге) 4) Граничные случаи 5) Приоритеты

**Пример:**
```yaml
# ❌ ПЛОХО: SELECT DISTINCT articulum FROM analytics_articulum_report
# ❌ ПЛОХО: Получаем данные из базы.
# ✅ ХОРОШО:
description: |
  Поиск ранее проверенных товаров с этим артикулом (smart_article).
  Если артикул уже одобрён — используем сохранённые данные.
  Граничные случаи: ничего не найдено, только отклонённые, фото не загрузились, таймаут API.
```

**Маршрутизация через flow:** Ветвления — flow-стрелки, НЕ текстом! Если "если"/"маршрутизация" → decision-узел с flow.

---

# Скиллы и субагенты

## Скиллы (вызываются пользователем)

| Скилл | Синтаксис | Назначение |
|-------|-----------|------------|
| `/implement` | `3.2`, `3.1 3.2 3.3`, `W3` | **Главный.** Контекст → код + @alg: → авто-validate |
| `/validate` | ``, `agent-1`, `agent-1 3.2` | 2-4 субагента проверяют код↔YAML, отчёт, исправления |
| `/spec-to-yaml` | спецификация | Создаёт description, task, title, type, flow, docs. НЕ создаёт impl |
| `/task-context` | `3.2`, `W3` | Контекст: полная инфо по задаче, сводка связанных |
| `/sync` | шаг | Синхронизация кода с YAML |

## Субагенты (вызываются Claude Code)

| Субагент | Файл | Модель | Назначение |
|----------|------|--------|------------|
| `task-context` | `.claude/agents/task-context.md` | Opus | Контекст: description, impl, docs, файлы, связанные задачи |
| `code-validator` | `.claude/agents/code-validator.md` | Opus | Анализ код↔YAML: привязки, соответствие description, ошибки с цитатами |

## Workflow реализации

`/implement 3.2` → task-context (контекст) → вопросы? → код + @alg: → /validate (авто) → 2-4 code-validator → отчёт → подтверждение → исправления

**Принципы:** Claude Code — координатор, субагенты — ресерчеры (параллельно), пользователь — арбитр.

