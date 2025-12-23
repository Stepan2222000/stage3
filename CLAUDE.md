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

# Динамическое обновление

**ВАЖНО**: Файл `algorithms.yaml` и этот CLAUDE.md должны **динамически обновляться** по мере реализации проекта.

## Что фиксировать

1. **Структура проекта** — директории, модули, их назначение
2. **Изменения в алгоритмах** — при изменении логики обновлять algorithms.yaml
3. **Новые зависимости** — библиотеки, API, внешние сервисы
4. **Решения по архитектуре** — почему выбран тот или иной подход

## Правила обновления

- При изменении кода — обновить соответствующий шаг в algorithms.yaml
- После изменения YAML — запустить `python generate_flowchart.py`
- Использовать маркеры `@alg: algorithm/step` в коде для связи с YAML

---

# Правила работы с Flowchart-системой

**Эти правила ОБЯЗАТЕЛЬНЫ при работе с `algorithms.yaml`.**

---

# КРИТИЧНО: ЕДИНАЯ СВЯЗНАЯ FLOWCHART ДИАГРАММА

**ВСЕ алгоритмы ДОЛЖНЫ быть связаны в ОДНУ СВЯЗНУЮ FLOWCHART ДИАГРАММУ.**

Если алгоритмы не связаны — Mermaid покажет отдельные изолированные группы узлов. Это ОШИБКА!

## Правило 1: Одна точка входа
- Вся flowchart диаграмма начинается с `orchestrator/start`
- ВСЕ остальные алгоритмы ДОСТИЖИМЫ из этой точки через flow

## Правило 2: Exit-узлы ДОЛЖНЫ вести дальше

```yaml
# ПЛОХО — создаёт изоляцию:
exit-need-avito:
  type: exit
  # НЕТ FLOW!

# ХОРОШО — связывает алгоритмы:
exit-need-avito:
  type: exit
  flow:
    - orchestrator/process-stage-avito-parser
```

**Исключения** (exit БЕЗ flow):
- Только финальные точки: `exit-batch-success`, `exit-batch-failed`
- REJECT узлы должны вести к `results-storage/start`

## Правило 3: Чеклист перед генерацией

```
Для КАЖДОГО алгоритма проверить:
1. Есть ли ВХОДЯЩИЕ ссылки из других алгоритмов?
2. ВСЕ exit-узлы имеют ИСХОДЯЩИЕ ссылки?
3. Нет ли "висящих" узлов?
```

## Правило 4: Структура связей

```
ORCHESTRATOR (start)
    │
    ├──→ KB-CHECK ──→ (exit-need-avito) ──→ ORCHESTRATOR
    │
    ├──→ AVITO-PARSER ──→ (exit-need-agent1) ──→ ORCHESTRATOR
    │
    ├──→ AGENT-1 ──→ (exit-success) ──→ ORCHESTRATOR
    │
    ├──→ WEB-SEARCH ──→ (exit-success) ──→ ORCHESTRATOR
    │
    ├──→ AGENT-2 ──→ (exit-success) ──→ ORCHESTRATOR
    │
    └──→ RESULTS-STORAGE ──→ (exit-saved) ──→ ORCHESTRATOR/finalize
                                              │
                                              ▼
                                        [ФИНАЛЬНЫЙ EXIT]
```

**ВСЕ стрелки = flow в YAML!**

---

## Перед любым изменением YAML

1. **ПРОЧИТАТЬ ВЕСЬ `algorithms.yaml`** — не части, весь файл
2. **Построить полную картину** — какие алгоритмы есть, как связаны
3. **Найти все затронутые места** — прямые и косвенные
4. **Проверить на противоречия** — новое не должно конфликтовать с существующим

---

## При изменении

- **НЕ ДУБЛИРОВАТЬ** — если шаг уже описан, ссылайся на него
- **УДАЛЯТЬ старое** — не комментировать, история в git
- **Проверять ссылки** — если flow ссылается на шаг, он должен существовать
- **kebab-case** — для всех имён алгоритмов и шагов

---

## Маркировка намеренного сходства

Похожие описания иногда — НЕ дублирование (разные источники, этапы pipeline).

```yaml
step-name:
  not_duplicate:
    - other-algorithm/step: "причина"
  not_contradiction:
    - other-algorithm/step: "причина"
```

**Правила:** двусторонняя связь (оба шага ссылаются), только с разрешения пользователя, краткая причина.

**КРИТИЧНО:** AI не решает сам — только после явного разрешения пользователя!

---

## Заметки (notes)

Комментарии для контекста. **НЕ рендерятся в диаграмму.** Claude читает и учитывает.

```yaml
step-name:
  notes:
    - date: 2025-01-15
      text: "TODO: добавить edge case"
    - text: "Заметка без даты"
```

Можно на уровне: step, algorithm, meta. Использовать для: TODO, объяснений, истории решений.

---

## Документация (docs)

Справочники для библиотек, паттернов, подходов. **Индикатор 📚 в диаграмме.**

```yaml
steps:
  navigate:
    docs: playwright-navigation  # или список: [doc1, doc2]

docs:
  playwright-navigation:
    title: "Навигация в Playwright"
    content: |
      Таймаут: 30 сек. При таймауте retry 3 раза.
```

Claude видит ссылку → находит секцию docs → читает и учитывает.
Правила: `title` и `content` обязательны, ID в kebab-case.

---

## После изменения YAML

**ВСЕГДА выполнить:**

```bash
python generate_flowchart.py
```

**ВАЖНО:** Файл `generate_flowchart.py` УЖЕ СУЩЕСТВУЕТ в корне проекта. НЕ создавать новый!

Проверить что:
- Скрипт завершился без ошибок
- `FLOWCHART.md` обновился
- Mermaid рендерится в Obsidian

---

## Маркеры в коде (@alg)

Формат: `@alg: algorithm-name/step-name`

**Принцип: ОДИН маркер = ОДИН метод = ОДИН файл.** Маркер на РЕАЛИЗАЦИИ логики, не на обёртке.

```python
async def create_session(self, total_items: int) -> int:
    """@alg: orchestrator/init-session"""
    # реальная логика здесь
```

| ❌ Ошибка | Почему |
|----------|--------|
| Маркер на модуле | Непонятно какой метод |
| Один @alg: в 3+ файлах | Какой открывать? |
| Маркер на обёртке/dataclass | Нет логики |
| `file: path.py:123` | Строки меняются |

**Чеклист:** маркер на методе, в одном файле, на реализации, file: без номера строки.

```bash
grep -r "@alg:" src/ --include="*.py"  # найти все маркеры
```

---

## Трекинг реализации

```yaml
step-name:
  impl_status: full|partial|mock|none
  verified: true|false
  verified_date: 2025-12-21  # опционально
  impl_notes: "что не реализовано"  # опционально
```

| Статус | Значение | Иконка |
|--------|----------|--------|
| `full` | Полная реализация | ✅ (+ verified) |
| `partial` | Часть логики | 🔶 |
| `mock` | Заглушка (hardcoded) | ⬜ |
| `none` | Не реализовано | ⬜ |
| не verified | | ❓ |

**Скилл `/validate`:** проверяет файлы, находит @alg: маркеры, анализирует соответствие кода и description, определяет impl_status, генерирует отчёт.

---

## Структура algorithms.yaml

```yaml
meta:
  project: название-проекта
  updated: YYYY-MM-DD
  notes: [{date: YYYY-MM-DD, text: "Заметка"}]  # опционально

algorithms:
  algorithm-name:
    title: "Название"
    docs: doc-id  # опционально
    notes: [{text: "Заметка"}]  # опционально
    steps:
      step-name:
        title: "Заголовок"
        description: |
          Описание (бизнес-язык!)
        file: src/path/file.py  # БЕЗ номера строки!
        type: start|process|decision|error|exit|warning
        impl_status: full|partial|mock|none
        verified: true|false
        flow:
          - next-step
          - other-step: "условие"
        docs: [doc-id]  # опционально
        notes: [{text: "..."}]  # опционально
        not_duplicate: [{other-alg/step: "причина"}]  # опционально

docs:
  doc-id:
    title: "Заголовок"
    content: |
      Содержимое
```

**ВАЖНО:** Не использовать `on:` — зарезервированное слово YAML.

---

## Типы узлов (type)

| Type | Форма | Когда использовать |
|------|-------|-------------------|
| `start` | stadium `[[" "]]` | точки входа, главные циклы |
| `process` | rectangle `[" "]` | обычные шаги |
| `decision` | diamond `{" "}` | условия, проверки |
| `error` | rectangle `[" "]` | обработка ошибок |
| `exit` | rounded `([" "])` | выходы, завершение |
| `warning` | rectangle `[" "]` | ожидание, задержки |

Цвета и стили задаются в `generate_flowchart.py` (DEFAULT_STYLES).

---

## Антипаттерны (НЕ делать)

- **Создавать изолированные алгоритмы** — ВСЕ должны быть связаны в одну flowchart!
- **Exit без flow** — каждый exit (кроме финальных) должен вести дальше
- **Писать код в descriptions** — ТОЛЬКО словесное описание логики!
- **Писать маршрутизацию текстом** — ветвления через flow-стрелки, НЕ в description!
- Добавлять информацию "на всякий случай"
- Комментировать старое вместо удаления
- Копировать описания между шагами
- Игнорировать противоречия
- Забывать перегенерировать Mermaid
- Использовать camelCase или snake_case вместо kebab-case

---

## DDD-подход: Бизнес-язык в descriptions (КРИТИЧЕСКИ ВАЖНО!)

**algorithms.yaml — СПЕЦИФИКАЦИЯ БИЗНЕС-ЛОГИКИ, не техдокументация.**

**Проверка:** "Поймёт ли бизнес-аналитик без знания кода?"

### ЗАПРЕЩЕНО в descriptions

| ❌ Убирать | Примеры |
|-----------|---------|
| Структуры данных | `Dict[smart] → List[items]`, `KBData` |
| Паттерны/код Python | `asyncio.gather`, `await`, `if/else` |
| Названия таблиц/полей | `analytics_articulum_report`, `min_price_avito` |
| SQL | `SELECT`, `INSERT`, `WHERE` |
| Enum значения | `'RUNNING'`, `status='ok'` |

### РАЗРЕШЕНО в descriptions

| ✅ Оставлять | Примеры |
|-------------|---------|
| Названия сервисов | Scrapfly, Serper, Qwen VL |
| Наши термины | smart_article, ebay_item_id |
| Валюты/числа | USD, RUB, $18 за кг, "TTL 60 дней (в конфиге)" |

### ОБЯЗАТЕЛЬНО описывать

1. **Граничные случаи:** пусто, ошибка, None, таймаут
2. **Приоритеты:** "из X, если нет — из Y"
3. **Зависимости:** "данные УЖЕ загружены"
4. **Режимы:** override, early exit

### Терминология (на русском)

batch→пакет, item→товар, group→группа, listing→объявление, early exit→ускоренный путь

### Labels в flow — на русском

`"early exit"` → `"ускоренный путь"`, `"newly_parsed > 0"` → `"есть новые объявления"`

### Что выносить в docs

Техническое: API endpoints, формулы, структуры данных. В description — ссылка: "см. docs margin-formula".

---

### Пример description (бизнес-язык)

```yaml
# ❌ ПЛОХО (технически): SELECT DISTINCT articulum FROM analytics_articulum_report
# ❌ ПЛОХО (абстрактно): Получаем данные из базы.

# ✅ ХОРОШО:
description: |
  Поиск ранее проверенных товаров с этим артикулом (smart_article).

  Бизнес-логика:
  Если артикул уже одобрён — используем сохранённые данные.

  Граничные случаи:
  - Ничего не найдено — проверяется впервые
  - Только отклонённые — нужна новая проверка
  - Фото не загрузились — товар откладывается
  - Таймаут API — повторная попытка (в конфиге)
```

---

### Структура description

1. **Что делает** (одно предложение, бизнес-смысл)
2. **Бизнес-правило / логика** (почему и как принимается решение)
3. **Параметры** (с пометкой "настраивается в конфиге" где применимо)
4. **Граничные случаи** (ОБЯЗАТЕЛЬНО!)
5. **Приоритеты** (если есть несколько источников данных)

---

## Маршрутизация через flow (КРИТИЧНО!)

**Ветвления — через flow-стрелки, НЕ текстом в description!**

```yaml
# ❌ ПЛОХО: description: "Маршрутизация: X→A, Y→B"  flow: [next-step]
# ✅ ХОРОШО: type: decision  flow: [step-a: "условие X", step-b: "условие Y"]
```

**Правило:** Если в description "если", "маршрутизация" → это decision-узел с flow-стрелками!

---

# WORKFLOW: Как работать с системой

## 1. Обсуждение задачи

Claude задаёт вопросы: Где именно? Какое поведение? Параметры? Новый шаг или изменение?

## 2. Анализ — чтение ВСЕГО algorithms.yaml

**ОБЯЗАТЕЛЬНО** прочитать весь файл (не части!). Зачем:
- Понять полную картину
- Найти ВСЕ места где упоминается шаг
- Проверить нет ли УЖЕ похожей логики

## 3. Проверка противоречий

- Нет ли УЖЕ такой обработки?
- Нет ли дублирования?
- Все ссылки в flow существуют?

## 4. Изменение

1. Описать план изменений
2. Использовать Edit tool (НЕ переписывать весь файл)
3. НЕ комментировать старое — удалять (история в git)

## 5. Генерация

```bash
python generate_flowchart.py
```
Проверить: нет ошибок, FLOWCHART.md обновился, Mermaid рендерится.

## 6. Синхронизация кода (опционально)

Добавить маркеры `@alg: algorithm/step` в docstring методов.

---

# Типичные сценарии работы

## Добавление алгоритма
1. Читаю YAML → 2. Проверяю нет ли похожего → 3. Создаю algorithm + steps → 4. Связываю с flow → 5. Перегенерирую → 6. Добавляю @alg: в код

## Изменение шага
1. Читаю YAML → 2. Нахожу шаг → 3. Проверяю противоречия → 4. Изменяю → 5. Перегенерирую

## Рефакторинг (дубли)
1. Ищу все места с похожей логикой → 2. Создаю shared step → 3. Заменяю дубли ссылками → 4. Перегенерирую


