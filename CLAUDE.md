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

Иногда похожие описания — это **НЕ дублирование**, а намеренное сходство (разные источники данных, разные этапы pipeline).

**Поля для маркировки:**
```yaml
step-name:
  not_duplicate:
    - other-algorithm/step: "Краткая причина"
  not_contradiction:
    - other-algorithm/step: "Краткая причина"
```

**Правила:**
1. **Двусторонняя связь** — оба шага ссылаются друг на друга
2. **Только с разрешения пользователя** — AI спрашивает, пользователь разрешает
3. **Краткая причина** — почему это не проблема

**КРИТИЧНО:** AI не может сам решить что это "намеренное сходство". Только после явного разрешения пользователя!

---

## Заметки (notes)

Система комментариев для пользователя. Claude видит эти заметки при чтении файла и учитывает их.

**НЕ рендерятся в диаграмму** — только для контекста при работе с файлом.

**Формат:**
```yaml
step-name:
  title: "..."
  notes:
    - date: 2025-01-15
      text: "Комментарий с датой"
    - text: "Комментарий без даты тоже можно"
```

**Можно использовать на уровне:**
- Шага (step)
- Алгоритма (algorithm)
- Meta (глобально)

```yaml
meta:
  notes:
    - date: 2025-01-15
      text: "Глобальная заметка о проекте"

algorithms:
  agent-1:
    title: "Agent 1"
    notes:
      - text: "Заметка ко всему алгоритму"
    steps:
      classify-listings:
        notes:
          - date: 2025-01-15
            text: "TODO: добавить обработку edge case"
          - text: "Решено: не дублирование с agent-2"
```

**Когда использовать:**
- TODO и напоминания
- Объяснения почему сделано именно так
- История решений
- Контекст для будущей работы

**Правила:**
- `date` опционален, но рекомендуется для отслеживания
- `text` обязателен
- Claude читает заметки и учитывает их при работе

---

## Документация (docs)

Справочники и гайды для работы с библиотеками, паттернами, подходами.

**Индикатор 📚 в диаграмме** — если у шага есть `docs`, в заголовке узла появится иконка 📚.

### Структура

**Ссылка из шага/алгоритма:**
```yaml
steps:
  navigate:
    title: "Переход на страницу"
    docs: playwright-navigation           # одна ссылка
    # или несколько:
    docs:
      - playwright-navigation
      - retry-pattern
```

**Секция docs в конце файла:**
```yaml
docs:
  playwright-navigation:
    title: "Навигация в Playwright"
    content: |
      Как использовать page.goto() в нашем проекте.

      Таймаут по умолчанию: 30 секунд.
      При таймауте — retry 3 раза с задержкой 10 сек.

      Пример:
        await page.goto(url, timeout=30000)

  retry-pattern:
    title: "Паттерн Retry"
    content: |
      Стандартный retry для всех операций:
      - Максимум попыток: 3
      - Задержка между попытками: 10 сек
      - Экспоненциальный backoff: нет
```

### Использование

1. **Claude** видит ссылку `docs: playwright-navigation` в шаге
2. **Claude** находит секцию `docs` внизу файла
3. **Claude** читает документацию и учитывает при работе
4. **Пользователь** может открыть YAML и посмотреть документацию напрямую

### Когда использовать

- Описание работы с библиотеками (Playwright, aiohttp, etc.)
- Паттерны и подходы (retry, error handling)
- Внутренние соглашения проекта
- Любая информация нужная для понимания шага

### Правила

- `title` — обязателен
- `content` — обязателен, многострочный текст
- ID документа — kebab-case
- Можно ссылаться из нескольких шагов на один документ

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

### Принцип

**ОДИН маркер = ОДИН метод = ОДИН файл**

Маркер указывает на **РЕАЛИЗАЦИЮ** логики, не на обёртку или структуру данных.

### ✅ Правильно

```python
# Маркер на методе с реальной логикой
async def create_session(self, total_items: int) -> int:
    """
    @alg: orchestrator/init-session

    Создание сессии в БД.
    """
    # SQL INSERT INTO sessions ...
```

### ❌ Ошибки привязки (НЕ делать!)

| Ошибка | Пример | Почему плохо |
|--------|--------|--------------|
| Маркер на модуле | `"""Module.\n\n@alg: step"""` в начале файла | Непонятно какой метод реализует |
| Дублирование | Один `@alg:` в 3+ файлах | Какой файл открывать? |
| Маркер на обёртке | На методе который просто вызывает другой | Обёртка не содержит логики |
| Маркер на dataclass | На классе который только хранит данные | Логика в методе, не в структуре |
| `file:` с номером строки | `file: path.py:123` | Номера строк меняются при редактировании |

### Чеклист привязки

```
□ Маркер на МЕТОДЕ (не на модуле/классе)
□ Маркер в ОДНОМ файле (нет дубликатов)
□ Маркер на РЕАЛИЗАЦИИ (не на обёртке)
□ file: в YAML указывает на ТОТ ЖЕ файл
□ file: БЕЗ номера строки
```

### Валидация

```bash
# Найти все маркеры
grep -r "@alg:" src/ --include="*.py"

# Найти дубликаты (один маркер в нескольких файлах)
grep -rh "@alg:" src/ --include="*.py" | grep -oE "@alg: [^ ]+" | sort | uniq -c | grep -v "^ *1 "
```

---

## Трекинг реализации

Система отслеживания статуса реализации каждого шага.

### Поля

```yaml
step-name:
  impl_status: full|partial|mock|none  # статус реализации
  verified: true|false                  # AI проверил соответствие
  verified_date: 2025-12-21            # дата проверки (опционально)
  impl_notes: "что не реализовано"     # заметки (опционально)
```

### Статусы (impl_status)

| Статус | Значение | Пример |
|--------|----------|--------|
| `full` | Полная реализация | SQL запросы, реальная бизнес-логика |
| `partial` | Частичная реализация | Часть логики работает, часть TODO |
| `mock` | Заглушка для тестов | MockKBCheck возвращает hardcoded |
| `none` | Не реализовано | Только description в YAML |

### Иконки в диаграмме

При генерации flowchart (`python generate_flowchart.py`) статусы отображаются иконками:

| Иконка | Условие |
|--------|---------|
| ✅ | `impl_status: full` + `verified: true` |
| 🔶 | `impl_status: partial` |
| ⬜ | `impl_status: mock` или `none` |
| ❓ | `verified: false` или отсутствует |

### Валидация (/validate)

Скилл `/validate` выполняет глубокую проверку:

1. Читает algorithms.yaml
2. Для каждого шага с `file:`:
   - Проверяет существование файла
   - Находит маркер `@alg:` в коде
   - AI анализирует логику кода vs description
3. Определяет правильный `impl_status`:
   - `mock` — если код возвращает hardcoded значения
   - `partial` — если часть логики не реализована
   - `full` — если всё соответствует description
4. Генерирует отчёт с предложениями

### Правила установки статусов

```
□ full   — код ПОЛНОСТЬЮ реализует description
□ partial — код работает, но НЕ ВСЁ из description реализовано
□ mock   — код возвращает HARDCODED значения для тестов
□ none   — кода НЕТ, только описание в YAML

□ verified: true — AI проверил соответствие кода и description
□ verified_date — автоматически при /validate
```

---

## Структура algorithms.yaml

```yaml
meta:
  project: название-проекта
  updated: YYYY-MM-DD
  notes:                                 # глобальные заметки (опционально)
    - date: YYYY-MM-DD
      text: "Заметка"

algorithms:
  algorithm-name:
    title: "Название алгоритма"
    notes:                               # заметки к алгоритму (опционально)
      - text: "Заметка"
    docs: doc-id                         # ссылка на документацию (опционально)

    steps:
      step-name:
        title: "Заголовок шага"
        description: |
          Описание что делает шаг.
          Может быть многострочным.
        file: src/path/filename.py      # БЕЗ номера строки! Строки меняются
        type: start|process|decision|error|exit|warning
        impl_status: full|partial|mock|none  # статус реализации
        verified: true|false            # AI проверил соответствие
        verified_date: YYYY-MM-DD       # дата проверки (опционально)
        impl_notes: "заметки"           # что не реализовано (опционально)
        flow:
          - next-step                    # простая связь
          - other-step: "label text"     # связь с подписью
        docs:                            # ссылки на документацию (опционально)
          - doc-id-1
          - doc-id-2
        notes:                           # заметки к шагу (опционально)
          - date: YYYY-MM-DD
            text: "Заметка с датой"
          - text: "Заметка без даты"
        not_duplicate:                   # маркер не-дублирования (опционально)
          - other-alg/step: "причина"
        not_contradiction:               # маркер не-противоречия (опционально)
          - other-alg/step: "причина"

docs:                                    # секция документации (в конце файла)
  doc-id:
    title: "Заголовок документа"
    content: |
      Содержимое документации.
      Многострочный текст.
```

**ВАЖНО:** Не использовать `on:` — это зарезервированное слово в YAML (парсится как boolean).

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

## Формат descriptions (КРИТИЧЕСКИ ВАЖНО!)

**Описывай алгоритмы СЛОВАМИ. Чётко, по делу, с деталями.**

### Принцип

- **Подробно** — все детали алгоритма
- **Чётко** — без воды и лишних слов
- **Понятно** — человек должен понять логику без кода

### ЗАПРЕЩЕНО

- SQL (`SELECT`, `INSERT`, `UPDATE`)
- Код (`page.goto()`, `await`, `async`)
- Синтаксис программирования

### Пример

```yaml
# ❌ ПЛОХО:
description: |
  SELECT DISTINCT articulum, avito_item_id
  FROM analytics_articulum_report
  WHERE final_passed = true

# ✅ ХОРОШО:
description: |
  Запрос к таблице analytics_articulum_report.

  Фильтр:
  - articulum = искомый артикул
  - final_passed = true

  Результат: уникальные пары (артикул, avito_item_id)

  Если пусто — нет валидных объявлений
```

### Структура

1. Что делает (кратко)
2. Источник/таблица (название)
3. Фильтры/условия (список)
4. Результат (что возвращает)
5. Граничные случаи (если есть)

---

## Маршрутизация через flow (КРИТИЧНО!)

**Любые ветвления — через flow-стрелки, НЕ текстом в description!**

```yaml
# ПЛОХО — маршрутизация текстом:
process-stage-kb-check:
  title: "Этап 1: KB CHECK"
  description: |
    Запуск этапа KB CHECK.

    Маршрутизация:
    - Группы с early exit — сразу в Agent 2
    - Остальные — в Avito Parser
  flow:
    - next-step  # ОШИБКА! Ветвления не видны в flowchart!

# ХОРОШО — маршрутизация через flow:
kb-check:
  steps:
    route-result:
      title: "Маршрутизация результата"
      type: decision
      flow:
        - orchestrator/process-stage-agent-2: "early exit"
        - orchestrator/process-stage-avito-parser: "нужен парсинг"
```

**Правило:** Если в description есть "если", "маршрутизация", "роутинг" — это ДОЛЖЕН быть decision-узел с flow-стрелками!

---

# WORKFLOW: Как работать с системой

## 1. НАЧАЛО: Обсуждение задачи

**Пользователь:** "Нужно добавить обработку таймаутов при парсинге"

**Claude задаёт вопросы:**
- Где именно? В каком алгоритме/шаге?
- Какое поведение при таймауте? (retry/fail/skip)
- Сколько попыток? Задержка между попытками?
- Новый шаг или изменение существующего?

**Пример диалога:**
```
Claude: "Где добавить обработку таймаута?
         В parse-catalog при page.goto() или где-то ещё?"

User: "В parse-catalog, когда page.goto() зависает"

Claude: "Какое поведение при таймауте?
         1) Retry N раз с задержкой
         2) Fail и остановить
         3) Пропустить и продолжить"

User: "Retry 3 раза с задержкой 10 сек"
```

---

## 2. АНАЛИЗ: Чтение всего algorithms.yaml

**ОБЯЗАТЕЛЬНО прочитать ВЕСЬ файл (не части!):**
```bash
Read algorithms.yaml  # полностью, от начала до конца
```

**Зачем:**
- Понять полную картину алгоритмов
- Найти ВСЕ места где упоминается нужный шаг
- Проверить нет ли УЖЕ похожей логики

**Построить ментальную карту:**
```
parse-catalog:
  steps:
    navigate:          # ← ЗДЕСЬ добавить timeout
      flow:
        - detect-state
    detect-state:
      flow:
        - resolve-captcha: "CAPTCHA"
        - parse-cards: "catalog"
```

**Найти затронутые места:**
- Где ещё используется `navigate`?
- Есть ли другие алгоритмы с похожей логикой?
- Есть ли уже шаг `handle-timeout`?

---

## 3. ПРОВЕРКА: Противоречия и дублирование

**Проверить:**
- Нет ли УЖЕ обработки таймаутов?
- Нет ли другого шага с похожей логикой?
- Не конфликтует ли новое с существующим?

**Пример противоречия:**
```yaml
# ПЛОХО - дублирование:
navigate:
  description: |
    page.goto() с timeout 30s
    При таймауте retry 3 раза

handle-timeout:  # ← ДУБЛИРОВАНИЕ!
  description: Retry 3 раза при таймауте
```

**Правильно:**
```yaml
# ХОРОШО - одно место:
navigate:
  description: |
    page.goto() с timeout 30s
    При таймауте retry 3 раза с задержкой 10s
```

**Проверить ссылки:**
```yaml
handle-timeout:
  flow:
    - log-error  # ← Существует ли log-error? ПРОВЕРИТЬ!
```

---

## 4. ИЗМЕНЕНИЕ: Редактирование YAML

**Сначала описать план:**
```
Claude: "Нашёл где добавить обработку таймаута.

         План изменений:
         1. В algorithms.parse-catalog.steps.navigate
         2. Добавлю в description строки про retry
         3. Добавлю новый шаг handle-timeout
         4. Обновлю flow: navigate → handle-timeout → detect-state

         Противоречий не найдено.
         Дублирования нет."
```

**Использовать Edit tool (НЕ переписывать весь файл):**
```yaml
# БЫЛО:
navigate:
  description: page.goto() с timeout 30s
  flow:
    - detect-state

# СТАЛО:
navigate:
  description: |
    page.goto() с timeout 30s
    При таймауте вызывается handle-timeout
  flow:
    - handle-timeout

handle-timeout:
  title: "Обработка таймаута"
  description: |
    Retry 3 раза с задержкой 10s
    После 3 неудач возврат status=TIMEOUT_FAILED
  type: warning
  flow:
    - detect-state: "retry успешен"
    - exit-timeout: "все попытки исчерпаны"
```

**НЕ комментировать старое:**
```yaml
# ПЛОХО:
# navigate:  # старая версия
#   flow: ...

navigate:  # новая
  flow: ...
```

```yaml
# ХОРОШО:
navigate:
  flow: ...
# История в git
```

---

## 5. ГЕНЕРАЦИЯ: Обновление диаграммы

**ВСЕГДА после изменения YAML:**
```bash
python generate_flowchart.py
```

**Проверить результат:**
- Нет ли синтаксических ошибок Mermaid?
- Все узлы корректно названы?
- Связи правильные?

**Сообщить пользователю:**
```
Claude: "Готово. Изменения внесены:

         1. Добавлен шаг handle-timeout в parse-catalog
         2. Обновлён flow: navigate → handle-timeout → detect-state
         3. Перегенерирован FLOWCHART.md

         Проверь диаграмму в Obsidian."
```

---

## 6. КОД: Синхронизация (опционально)

**Добавить маркеры в код:**
```python
# avito_library/parsers/catalog_parser/navigation.py

async def navigate_to_catalog(page, url):
    """
    @alg: parse-catalog/navigate

    Переход на страницу каталога с обработкой таймаутов
    """
    try:
        await page.goto(url, timeout=30000)
    except TimeoutError:
        return await handle_timeout(page, url)
```

```python
async def handle_timeout(page, url, retry=3):
    """
    @alg: parse-catalog/handle-timeout

    Retry логика при таймауте page.goto()
    """
    for attempt in range(retry):
        await asyncio.sleep(10)
        try:
            await page.goto(url, timeout=30000)
            return  # успех
        except TimeoutError:
            continue
    raise TimeoutError("Все попытки исчерпаны")
```

---

# АНТИПАТТЕРНЫ с примерами

## ❌ Изменять не прочитав весь файл

```
# ПЛОХО:
User: "Добавь retry в navigate"
Claude: [читает только navigate] → изменяет
# Пропустил что retry УЖЕ есть в handle-timeout!
```

```
# ХОРОШО:
User: "Добавь retry в navigate"
Claude: [читает ВЕСЬ algorithms.yaml]
Claude: "Нашёл что retry уже есть в handle-timeout.
         Используем его вместо дублирования."
```

---

## ❌ Копировать описания между шагами

```yaml
# ПЛОХО:
parse-catalog:
  steps:
    load-cards:
      description: Скроллинг и загрузка карточек

parse-seller-items:
  steps:
    load-cards:
      description: Скроллинг и загрузка карточек  # ← ДУБЛИРОВАНИЕ!
```

```yaml
# ХОРОШО - ссылка:
parse-catalog:
  steps:
    load-cards:
      description: Скроллинг и загрузка карточек

parse-seller-items:
  steps:
    load-cards:
      description: См. parse-catalog/load-cards
```

---

## ❌ Забыть перегенерировать

```
Claude: [изменил YAML] → не запустил generate_flowchart.py
User: "Диаграмма не изменилась!"
```

```
Claude: [изменил YAML] → python generate_flowchart.py
Claude: "Диаграмма обновлена"
```

---

# ПРИМЕРЫ: Типичные сценарии

## Пример 1: Добавление нового алгоритма

```
User: "Нужно добавить экспорт результатов в CSV"

Claude:
1. Читаю algorithms.yaml
2. Проверяю: есть ли уже export-to-csv?
3. Нет — создаю новый algorithm
4. Добавляю steps: prepare-data → write-csv → validate
5. Добавляю в существующий flow:
   parse-catalog → ... → export-results
6. Перегенерирую диаграмму
7. (Опционально) Добавляю @alg: в код
```

---

## Пример 2: Изменение существующего шага

```
User: "В detect-state нужно добавить новый детектор seller_items"

Claude:
1. Читаю algorithms.yaml
2. Нахожу detect-state
3. Проверяю: есть ли противоречия?
4. Добавляю в description:
   "10. seller_items_detector - страница товаров продавца"
5. Обновляю flow: добавляю ветвь seller_items
6. Перегенерирую
```

---

## Пример 3: Рефакторинг (удаление дублирования)

```
User: "Логика retry везде повторяется"

Claude:
1. Читаю algorithms.yaml
2. Ищу все места с retry логикой
3. Нахожу: navigate, solve-slider, detect-state
4. Создаю shared step: common/retry-with-backoff
5. Заменяю дублирующиеся описания ссылками
6. Обновляю flow во всех местах
7. Перегенерирую
```


/openspec:proposal