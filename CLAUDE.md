Принцип минимальной достаточности
Вноси только те изменения, которые прямо запрошены или очевидно необходимы. Правильный уровень сложности — минимально необходимый для текущей задачи.

Исправление бага не требует попутной уборки окружающего кода
Простая фича не нуждается в дополнительной настраиваемости
Не добавляй функции, рефакторинг или «улучшения» сверх запрошенного

Валидация и обработка ошибок
Проверяй данные только на границах системы: пользовательский ввод и внешние API. Доверяй внутреннему коду и гарантиям фреймворка. Не добавляй обработку ошибок и валидацию для сценариев, которые не могут произойти.

Чего НЕ делать
Создавать новые модули ради маленьких фич
Создавать хелперы и абстракции для одноразовых операций
Добавлять шимы обратной совместимости, если можно просто изменить код
Валидировать входные параметры внутренних функций
Проектировать под гипотетические будущие требования
Рефакторить окружающий код при исправлении багов
Добавлять типизацию сложнее базовых типов


# CLAUDE

`.claude/our/algorithms.yaml` и CLAUDE.md обновляются по мере реализации. Фиксировать: структуру проекта, изменения алгоритмов, новые зависимости, архитектурные решения.

**Правила:** при изменении кода → обновить YAML → запустить `python .claude/our/generate_flowchart.py` → использовать маркеры `@alg:` в коде.

---

# Архитектурные принципы

## Изоляция модулей

- **Модуль** (capability-волна) — изолированная единица, выполняет одну задачу
- Модуль **не знает** откуда пришли данные и куда уйдёт результат
- **Координатор** связывает модули, передаёт данные между ними
- Модули **не зависят** друг от друга — нет прямых импортов/вызовов

## Почему Координатор реализуется последним

Координатор зависит от интерфейсов модулей. Модули не зависят от Координатора. Поэтому: сначала модули (capability-волны) → потом интеграция (orchestration-волна).

## Глоссарий

| Термин | Значение |
|--------|----------|
| **Модуль** | Capability-волна. Изолированная единица с одной задачей |
| **Координатор** | Orchestration-волна. Связывает модули, управляет потоком |
| **Волна (Wave)** | Проверяемая способность системы. Номер X в `task: "X.Y"` |
| **Task** | Атомарная единица спецификации. Формат `"X.Y"` |
| **PACK** | Группа task'ов для реализации вместе |

## Общая схема workflow

```
/detail → /yaml-build → /task-context → /implement → /validate
    ↓          ↓             ↓              ↓            ↓
 вопросы    YAML          план           код        проверка
```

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

**Правило 4:** Структура: `ORCHESTRATOR → [KB-CHECK/AVITO-PARSER/AGENT-1/AGENT-2] → exit → ORCHESTRATOR → RESULTS-STORAGE → finalize → [ФИНАЛЬНЫЙ EXIT]`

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
`python .claude/our/generate_flowchart.py` (файл УЖЕ существует, не создавать новый!). Проверить: нет ошибок, .claude/our/FLOWCHART.md обновился, Mermaid рендерится.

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

## Структура .claude/our/algorithms.yaml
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

**Волна** — проверяемая способность (capability), которую можно запустить отдельно. После волны: система работает, можно тестировать. Выполняются последовательно: W1→W2→W3...

**Принципы:** capability (видимый результат), pipeline+зависимости, закрытость (exit в той же волне где проверка).

**Закрытость:** exit-узел в той же волне, где логика к нему приводит. Пример: проверка цены в W1 → exit_skipped = 1.x

**Типы волн** (примеры): инициализация(🔵), ресурсы(🟢), обработка(🟠), доп.данные(🟡), анализ(🔴), устойчивость(⚪)

## Поле task
Формат `"X.Y"`: X=волна, Y=номер по зависимостям. **Номер = порядок реализации** (2.3 значит 1.1-2.2 готовы).

Правила: зависимая задача > исходной, инфраструктура первой, несколько шагов могут иметь один task, один алгоритм может содержать шаги разных волн. Маркер `🟢 2.1 |` генерируется автоматически.

## Поле pack (PACK)
**PACK** — операционная единица реализации. Группа task'ов с одной целью и одним видимым результатом.

```yaml
step-name:
  task: "3.2"
  pack: "pack-avito-fetch"  # ← группировка в PACK
  title: "..."
```

**Связь Wave-Task-PACK:**
- Wave = capability (что система умеет)
- Task = атомарная единица спецификации
- PACK = группа task'ов для реализации вместе
- PACK **не пересекает** границы Wave

---

## Правила RFC-002/RFC-004

### Orchestrator Rule
Шаги `orchestrator/*` реализуются **ТОЛЬКО** когда:
1. ВСЕ capability-волны имеют `impl_status: full` у всех task'ов
2. Router-волна имеет `impl_status: full` у всех task'ов
3. Есть работающие runner'ы для каждого модуля

**Claude сам проверяет эти условия** перед началом implement orchestrator.

### Волны при генерации YAML (yaml-build)
- **Capability-волна** = ТОЛЬКО шаги одного модуля (`parser/*`, `analyzer/*`...)
- **Router** (`router/*`) и **Orchestrator** (`process-stage-*`, `collect-*`) — **отдельные финальные волны**
- Шаги `orchestrator/process-stage-*` НИКОГДА не в capability-волнах!

### Runner
Runner создаётся Claude Code и хранится в `.claude/runners/`:
- **На волну** (по умолчанию): `wave-N-название.py`
- **На PACK** (редко): `pack-название.py`

В большинстве случаев достаточно runner'а на волну.

### Разделение сессий
task-context и implement — **РАЗНЫЕ сессии**:
1. `/task-context` → создаёт ГОТОВЫЙ план в `.claude/context/`
2. (новая сессия) `/implement` → читает план НАПРЯМУЮ из `.claude/context/`

### Trace и логирование
- **БД** — основное хранилище (timestamp, step_id, input, result/error)
- **Консоль** — только краткий прогресс для мониторинга

---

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

Стили в `.claude/our/generate_flowchart.py` (DEFAULT_STYLES).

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

**.claude/our/algorithms.yaml — СПЕЦИФИКАЦИЯ БИЗНЕС-ЛОГИКИ.** Проверка: "Поймёт ли бизнес-аналитик?"

| ❌ Запрещено | ✅ Разрешено |
|-------------|-------------|
| Структуры данных (`Dict`, `KBData`) | Названия сервисов (Scrapfly, Qwen VL) |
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
| `/implement` | `.claude/context/task-3.2.md` | **Главный.** План → код + @alg: → runner → субагенты code-validator → YAML |
| `/validate` | ``, `agent-1`, `agent-1 3.2` | Ручная валидация: 2-4 субагента проверяют код↔YAML |
| `/spec-to-yaml` | спецификация | Создаёт description, task, title, type, flow, docs. НЕ создаёт impl |
| `/task-context` | `3.2`, `W3` | Готовый план реализации (implement читает напрямую) |
| `/sync` | шаг | Синхронизация кода с YAML |

## Субагенты (вызываются Claude Code)

| Субагент | Файл | Модель | Назначение |
|----------|------|--------|------------|
| `task-context` | `.claude/agents/task-context.md` | Opus | Создаёт готовый план реализации из YAML (не просто контекст!) |
| `code-validator` | `.claude/agents/code-validator.md` | Opus | Анализ код↔YAML: привязки, соответствие description, ошибки с цитатами |

## Workflow реализации

```
/task-context 3.2                      → готовый план в .claude/context/
/implement .claude/context/task-3.2.md → читает план → код + @alg:
                                       → runner (практическая проверка)
                                       → 2-4 субагента code-validator
                                       → YAML (impl_status: full)
```

**Архитектура:**
- `/task-context` создаёт ГОТОВЫЙ план (не просто контекст)
- `/implement` читает план НАПРЯМУЮ (без промежуточных субагентов для планирования)
- `/implement` САМА вызывает субагентов code-validator после runner'а
- YAML обновляется ТОЛЬКО после успешной валидации
- Если в плане есть "Неясности" — implement спрашивает пользователя

**Принципы:** Claude Code — координатор, субагенты — ресерчеры (параллельно), пользователь — арбитр.

Как только я прошу тебя использовать скилл implement - сразу используй его

---

# Структура проекта

## Дерево файлов

```
src/
├── config.py                    # Централизованная конфигурация
├── db/
│   ├── __init__.py              # Документирующая заглушка
│   ├── queries.py               # SQL CTE-конструкции
│   └── migrations/
│       ├── apply.py             # Скрипт применения миграций
│       └── 002_agent1_error_... # SQL миграции
├── models/
│   ├── __init__.py              # Экспорт моделей
│   ├── agent1.py                # Pydantic модели Agent1
│   └── base.py                  # Базовые dataclass модели
└── stages/
    ├── agent1/                  # AI-классификация (Qwen VL)
    │   ├── __init__.py          # Публичный API модуля
    │   ├── api_client.py        # HTTP клиент к VLM API
    │   ├── classifier.py        # Точка входа pipeline
    │   ├── deduplication.py     # Дедупликация (хеш + продавец)
    │   ├── keyword_filter.py    # Фильтрация по ключевым словам
    │   ├── parser.py            # Парсинг JSON ответа модели
    │   ├── prepare.py           # Подготовка/сжатие изображений
    │   ├── processor.py         # Обработка результатов (Union-Find)
    │   ├── prompt.py            # Формирование промптов VLM
    │   └── storage.py           # Сохранение в БД
    └── avito_data_scrape/
        ├── proxies.txt          # Список прокси-серверов
        ├── servers.yaml         # Конфигурация серверов
        ├── container/           # Docker-контейнер (на серверах)
        │   ├── Dockerfile
        │   ├── docker-compose.yaml
        │   ├── requirements.txt
        │   └── app/
        │       ├── browser_manager.py   # Управление Playwright
        │       ├── database.py          # asyncpg singleton
        │       ├── heartbeat_monitor.py # Мониторинг зависших задач
        │       ├── logging_config.py    # Структурированное логирование
        │       ├── main.py              # Точка входа (WorkerPool)
        │       ├── models.py            # Dataclass модели
        │       ├── parser.py            # Сохранение данных в БД
        │       └── worker.py            # Цикл обработки задач
        └── local/               # Локальные инструменты (деплой)
            ├── __init__.py
            ├── config_loader.py         # Загрузка YAML конфигурации
            ├── controller.py            # Управление парсингом
            ├── deployer.py              # SSH + rsync + Docker Compose
            ├── deployment_controller.py # Оркестратор workflow
            ├── log_streamer.py          # SSH streaming логов
            └── progress_monitor.py      # tqdm progress bar
```

---

## Описания файлов

### Инфраструктура (`src/`)

| Файл | Назначение |
|------|------------|
| `config.py` | Централизованное хранилище: 4 БД (VALIDATION_INFO, ZAMER_SYS, PARTS_INFO, EBAY_THE_NEWESTT), API ключи, параметры Agent1, OEM_BRANDS |
| `db/queries.py` | SQL CTE-конструкции: PASSED_LISTINGS_CTE, PASSED_ARTICULS_CTE (приоритет AI над механической валидацией) |
| `db/migrations/apply.py` | Применение SQL-миграций с поддержкой --check, --verify, dry-run |
| `models/agent1.py` | Pydantic модели: ModelResponse, ModelListingResult, ClassifiedListing, DeduplicationMap, Agent1Result |
| `models/base.py` | Базовые dataclass: ValidationStatus (enum), Image (с SHA256 хешем), Listing, ArticleResult |

### Agent1 — AI-классификация (`src/stages/agent1/`)

| Файл | Назначение | Ключевые сущности |
|------|------------|-------------------|
| `classifier.py` | Точка входа — оркестрирует полный pipeline классификации | `classify_article()`, `classify_batch()` |
| `api_client.py` | HTTP клиент к Qwen2.5-VL-72B через OpenRouter с retry | `call_qwen_model()`, `APIFatalError`, семафор |
| `prepare.py` | Подготовка изображений: сжатие (600px JPEG 85%), base64 | `prepare_images()`, `NoPhotosExit` |
| `keyword_filter.py` | Предварительная фильтрация по "б/у", "реплика", "china" с учётом отрицаний | `filter_by_keywords()`, NEGATION_PREFIXES |
| `deduplication.py` | Дедупликация: по SHA256 хешу первого фото + по продавцу (мин. цена) | `deduplicate_by_hash()`, `deduplicate_by_seller()` |
| `parser.py` | Парсинг JSON с валидацией и фильтром галлюцинаций (несуществующих ID) | `parse_model_response()`, `EmptyResponseExit`, `ModelErrorExit` |
| `processor.py` | Обработка результатов: Union-Find для объединения дубликатов, выбор эталонных фото | `UnionFind`, `detect_visual_duplicates()`, `select_reference_photos()` |
| `prompt.py` | Формирование промптов: критерии OEM/подделка, новый/б/у, JSON схема | `build_system_prompt()`, `build_user_prompt()`, OEM_BRANDS |
| `storage.py` | Сохранение в БД с retry и конвертацией RUB→USD | `save_results()`, `save_reject()`, `DBErrorExit` |

### Avito Scraper — контейнер (`src/stages/avito_data_scrape/container/`)

| Файл | Назначение | Ключевые сущности |
|------|------------|-------------------|
| `main.py` | Точка входа: пул воркеров с Xvfb дисплеями, graceful shutdown | `WorkerPool`, `start_workers()`, `graceful_shutdown()` |
| `worker.py` | Цикл обработки: захват задачи → браузер → parse_card → сохранение | `Worker`, `_main_loop()`, `_process_page()` |
| `database.py` | asyncpg singleton: атомарный захват задач/прокси (FOR UPDATE SKIP LOCKED) | `Database`, `acquire_task()`, `acquire_proxy()` |
| `browser_manager.py` | Playwright с прокси (headless=False для Xvfb), пересоздание при блокировке | `BrowserManager`, `create_browser()`, `recreate_browser()` |
| `parser.py` | Сохранение спарсенных данных: листинги + изображения с SHA256 дедупликацией | `Parser`, `save_card_data()` |
| `heartbeat_monitor.py` | Мониторинг зависших задач (каждые 60 сек), обновление heartbeat (каждые 30 сек) | `HeartbeatMonitor`, `HeartbeatUpdater` |
| `models.py` | Dataclass модели: Task, Listing, Image, Proxy, TaskStatus | `Task`, `Listing`, `Image`, `Proxy` |
| `logging_config.py` | Структурированное логирование с ISO 8601 и worker_id | `WorkerFormatter`, `configure_logging()` |

### Avito Scraper — локальные инструменты (`src/stages/avito_data_scrape/local/`)

| Файл | Назначение | Ключевые сущности |
|------|------------|-------------------|
| `deployment_controller.py` | Оркестратор: конфигурация → деплой → мониторинг → остановка | `DeploymentController`, `run_full_workflow()` |
| `deployer.py` | Деплой через SSH + rsync + Docker Compose с retry | `Deployer`, `deploy_from_config()`, `check_sshpass()` |
| `controller.py` | Управление парсингом: загрузка из БД, фильтрация по ценам eBay, создание задач | `Controller`, `create_tasks()`, `wait_for_tasks_completion()` |
| `config_loader.py` | Загрузка servers.yaml + Pydantic валидация, генерация .env | `ConfigLoader`, `ServerConfig`, `DatabaseConfig` |
| `log_streamer.py` | SSH streaming логов Docker контейнеров, фильтрация ключевых событий | `LogStreamer`, `MultiServerLogStreamer` |
| `progress_monitor.py` | tqdm progress bar, опрос БД каждые 10 сек | `ProgressMonitor`, `TaskStats` |

---

