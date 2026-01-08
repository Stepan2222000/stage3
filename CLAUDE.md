# CLAUDE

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
1. `/task-context` → сохраняет контекст в `.claude/context/`
2. (новая сессия) `/implement` → читает из `.claude/context/`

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

Как только я прошу тебя использовать скилл implement - сразу используй его