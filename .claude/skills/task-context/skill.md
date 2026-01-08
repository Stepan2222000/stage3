---
name: task-context
description: "Генерирует OpenSpec Proposal для реализации task из algorithms.yaml"
invocation: user
arguments:
  - name: task
    description: "Номер task (2.3), волна (W2) или PACK (pack-avito-fetch)"
    required: true
---

# Skill: task-context

## КРИТИЧЕСКИ ВАЖНО

**Твоя задача — АНАЛИЗ и СИНТЕЗ, не копирование.**

```
ВХОД:  algorithms.yaml (description, flow, docs)
ВЫХОД: OpenSpec Proposal — структурированный файл для implement
```

**Результат:** Файл `.claude/context/task-X.Y.md` в формате Proposal.

**После создания вернуть ТОЛЬКО:**
```
Proposal сохранён: .claude/context/task-X.Y.md
```

---

## Критерий релевантности

**Главный вопрос:** "Без этого код задачи X.Y НЕ написать?"
- Если НЕТ или сомневаешься → НЕ включать

---

## Использование

```
/task-context 2.3                → .claude/context/task-2.3.md
/task-context 2.1 2.2 2.3        → .claude/context/tasks-2.1-2.2-2.3.md
/task-context W2                 → .claude/context/wave-2.md
/task-context pack-avito-fetch   → .claude/context/pack-avito-fetch.md
```

---

## Твой процесс: 6 шагов

### Шаг 0: Определи SCOPE (ПЕРВЫМ ДЕЛОМ!)

```
Запрос: /task-context 2.1 2.2 2.3

IN SCOPE: 2.1, 2.2, 2.3 — полная информация
OUT OF SCOPE: остальные задачи — только сводка "что дальше"
```

**Вся информация фильтруется по scope!**

### Шаг 1: Сбор сырых данных из YAML

```
Read algorithms.yaml
```

Найди ВСЕ шаги по запросу:
- `task: "2.3"` — шаги с этим номером
- `pack: "pack-X"` — шаги этого PACK
- `task: "2.*"` — все шаги волны 2

Для каждого шага собери:
- `task`, `pack`, `type`, `title`
- `description` (полный текст)
- `flow` (список переходов)
- Ссылки на docs в description (паттерн `docs/X` или `См. docs/X`)

### Шаг 2: Синтез Why

**Из первых 1-2 предложений description сформулируй:**
- Зачем нужна эта задача (бизнес-цель)
- Контекст: откуда данные, куда результат
- Почему это важно

**НЕ копируй** — переформулируй своими словами.

### Шаг 3: Работа с docs (КРИТИЧНО!)

**Алгоритм:**

1. **Прочитай description задач IN SCOPE** — пойми что код будет делать
2. **Определи что нужно знать** для написания кода:
   - Какие форматы данных?
   - Какие параметры/лимиты?
   - Какие правила валидации?
3. **Из каждого doc извлекай ТОЛЬКО то, что отвечает на эти вопросы**

**Пример:**
```
IN SCOPE: task "валидация входных данных"

Из description понял: проверить формат email, лимит длины имени

Doc user-validation содержит:
  ✓ Regex для email → ВЗЯТЬ
  ✓ MAX_NAME_LENGTH = 100 → ВЗЯТЬ
  ✗ Правила хеширования пароля → другая задача, НЕ БРАТЬ
  ✗ Формат JWT токена → другая задача, НЕ БРАТЬ
```

**НЕ копируй doc целиком — извлекай только нужное!**

### Шаг 4: Генерация Requirements (WHEN/THEN)

**Трансформируй description в требования:**

| Паттерн в description | Трансформация |
|----------------------|---------------|
| "Если X" | WHEN X |
| "Проверяется Y" | WHEN данные получены THEN проверить Y |
| "Граничные случаи: Z" | WHEN Z THEN [действие из description] |
| "REJECT" / "ошибка" | THEN отклонить/вернуть ошибку |
| flow условия | альтернативные THEN |

**Граничные случаи** — ОБЯЗАТЕЛЬНО извлечь в отдельную таблицу.

### Шаг 5: Анализ кодовой базы (если есть src/)

```bash
# Найти существующие маркеры:
Grep: pattern="@alg:" path="src/"

# Найти типы данных:
Grep: pattern="@dataclass|class.*:" path="src/"
```

**Собрать:**
- Входные типы (от предыдущего шага в flow)
- Выходные типы (для следующего шага)
- Существующие функции для переиспользования

---

## Формат выходного файла — OpenSpec Proposal

```markdown
# Proposal: Task X.Y — [Название из title]

**Scope:** task X.Y / wave X / pack-name
**Шаги:** N шагов в scope

---

## 0. Scope

**IN SCOPE:** task 2.1, 2.2, 2.3
**OUT OF SCOPE:** После наших задач → 2.9 (вызов API Qwen)

---

## 1. Why

[2-3 предложения зачем нужна задача]
[Контекст: что на входе, что на выходе]
[Почему важно для системы]

---

## 2. What Changes

### Шаги реализации

| # | Step ID | Тип | Что делает |
|---|---------|-----|------------|
| 1 | algorithm/step-name | process | [1 предложение] |
| 2 | algorithm/step-name | decision | [1 предложение] |

### Файлы

- `src/path/file.py` — [создать/изменить]

---

## 3. Requirements

### Функциональные требования

**REQ-1: [Название]**
- WHEN [условие/триггер]
- THEN [ожидаемое поведение]
- AND [дополнительное условие если есть]

**REQ-2: [Название]**
- WHEN [условие]
- THEN [результат]

### Граничные случаи

| Ситуация | Поведение | Источник |
|----------|-----------|----------|
| [описание] | [что делать] | step-name description |
| Пустой вход | REJECT / default | step-name |
| Ошибка внешнего сервиса | retry / fallback | step-name |

---

## 4. Design Decisions

### Формулы и расчёты (если есть в docs)

```
formula_name = param1 - param2 - param3

где:
  param1 = [источник]
  param2 = [формула]
```

### Параметры конфигурации

| Параметр | Значение | Источник |
|----------|----------|----------|
| PARAM_NAME | значение | docs/doc-name |

### Константы и коды (если есть)

| Код | Значение | Когда |
|-----|----------|-------|
| CODE_X | "описание" | условие |

---

## 5. Tasks

### Phase 1: Setup
- [ ] 1.1 Создать файл `src/path/file.py`
- [ ] 1.2 Добавить импорты

### Phase 2: Реализация
- [ ] 2.1 Реализовать функцию X с @alg: маркером
- [ ] 2.2 Обработать граничный случай Y
- [ ] 2.3 Добавить валидацию Z

### Phase 3: Интеграция
- [ ] 3.1 Подключить к pipeline
- [ ] 3.2 Проверить flow переходы

---

## 6. Code Context

### Входные данные (от предыдущего шага)

```python
# Тип данных на входе
@dataclass
class InputType:
    field1: str
    field2: Decimal
```

### Выходные данные (для следующего шага)

```python
# Тип данных на выходе
@dataclass
class OutputType:
    result: str
    status: Status
```

### Зависимости

- `algorithm/prev-step` → даёт InputType
- `algorithm/next-step` ← получает OutputType

### Существующий код (если есть)

```python
# src/path/file.py — что уже реализовано
# [код если есть, или "файл не существует"]
```
```

---

## Правила генерации

### Why
- **НЕ копируй** первое предложение description
- **Переформулируй** бизнес-цель своими словами
- Укажи контекст: что на входе → что на выходе

### Requirements
- Каждое требование = **один** WHEN/THEN
- Граничные случаи — **отдельная таблица**
- Flow условия = альтернативные THEN

### Design Decisions
- **Только из docs** которые упомянуты в description
- Формулы — с расшифровкой параметров
- Константы — с условиями применения

### Tasks
- **Конкретные файлы** (не "создать модуль")
- **Конкретные функции** (не "реализовать логику")
- **@alg: маркер** в каждой задаче реализации

### Code Context
- Типы из **реального кода** (Grep/Read)
- Если кода нет — **предложить структуру** на основе description

---

## Чеклист перед созданием файла

**Proposal:**
- [ ] Why — 2-3 предложения своими словами?
- [ ] What Changes — таблица шагов?
- [ ] Requirements — WHEN/THEN формат?
- [ ] Граничные случаи — таблица?
- [ ] Design Decisions — только релевантные docs?
- [ ] Tasks — конкретные файлы и функции?
- [ ] Code Context — типы данных определены?

**Фильтрация по SCOPE:**
- [ ] Вся информация только для IN SCOPE задач?
- [ ] OUT OF SCOPE — только сводка "что дальше"?
- [ ] Из docs взято только релевантное для IN SCOPE?

**Финал:**
- [ ] mkdir -p .claude/context
- [ ] Write tool → .claude/context/task-X.Y.md
- [ ] Вернуть только: "Proposal сохранён: путь"

---

## Пример трансформации

### Вход (из YAML)

```yaml
calc-max-buy:
  task: "1.12"
  pack: "pack-kb-check"
  title: "Расчёт max_buy_price"
  type: process
  description: |
    Расчёт максимальной цены покупки на eBay.

    Формула: max_buy_price = min_price_avito - delivery - margin

    Граничные случаи:
    - max_buy_price <= 0 — REJECT с причиной "negative_margin"
    - weight неизвестен — delivery = 0 (предварительный расчёт)

    См. docs/margin-formula для полного описания.
  flow:
    - decision-max-positive: "max > 0"
    - exit-reject: "max <= 0"
```

### Выход (Proposal)

```markdown
## 1. Why

Определить максимальную выгодную цену покупки товара на eBay,
при которой перепродажа на Avito будет прибыльной с учётом
доставки и требуемой маржи.

## 3. Requirements

**REQ-1: Расчёт max_buy_price**
- WHEN получены min_price_avito, delivery, margin
- THEN вычислить max_buy_price = min_price_avito - delivery - margin

**REQ-2: Отрицательный результат**
- WHEN max_buy_price <= 0
- THEN REJECT с причиной "negative_margin"

**REQ-3: Неизвестный вес**
- WHEN weight = None
- THEN delivery = 0 (предварительный расчёт)

### Граничные случаи

| Ситуация | Поведение | Источник |
|----------|-----------|----------|
| max <= 0 | REJECT "negative_margin" | description |
| weight = None | delivery = 0 | description |

## 4. Design Decisions

### Формула margin (из docs/margin-formula)
margin = MAX(min_price_avito * 10%, $20)

## 5. Tasks

- [ ] 1. Реализовать calc_max_buy_price() в src/kb_check/calculator.py
- [ ] 2. Добавить @alg: kb-check/calc-max-buy маркер
- [ ] 3. Обработать случай weight=None (delivery=0)
- [ ] 4. Добавить REJECT при max <= 0
```
