---
name: code-flowchart
description: "Генерация детальных flowchart-диаграмм из исходного кода. Zoom in в алгоритмы."
---

# Code Flowchart

Генерация **ДЕТАЛЬНЫХ** flowchart-диаграмм на уровне функций и классов из исходного кода.

**Уровень абстракции:** ОДИН УЗЕЛ = ОДНА ФУНКЦИЯ/МЕТОД (не строка кода!)

**Цель:** Полная карта модуля со всеми ветвлениями, exit-сценариями и алгоритмическими деталями.

---

## Синтаксис

```
/code-flowchart <путь к директории или файлу>
/code-flowchart src/agent1/
/code-flowchart src/parser.py
```

---

## Принцип: Детальная карта модуля

### ПРАВИЛЬНО (полная карта):
```
┌─────────────┐     ┌──────────────┐     ┌─────────────────┐
│ run_pipeline│ ──► │ prepare_data │ ──► │ filter_keywords │
└─────────────┘     └──────────────┘     └─────────────────┘
                           │                     │
                           ▼                     ├──► exit-all-filtered
                    ┌──────────────┐             │
                    │ compress_img │             ▼
                    └──────────────┘      ┌──────────────┐
                           │              │ deduplicate  │
                           ▼              └──────────────┘
                    exit-no-photos               │
                                                 ▼
                                          ┌──────────────┐
                                          │ call_vlm_api │
                                          └──────────────┘
                                                 │
                                    ┌────────────┼────────────┐
                                    ▼            ▼            ▼
                              exit-api-error  success   exit-fatal
```

### НЕПРАВИЛЬНО (слишком кратко):
```
run_pipeline → process → save_results
(пропущены все ветвления и exit'ы)
```

---

## Что становится узлом

| Элемент кода | Узел? | Описание |
|--------------|-------|----------|
| Функция/метод | ДА | Один узел на функцию |
| Класс | ДА (start) | Первый метод как start-узел |
| if/else внутри функции | В flow | Как ветви flow с условиями |
| return/raise | exit-узел | Каждый тип exit = отдельный узел |
| Вызов другой функции | СВЯЗЬ | Стрелка между узлами |
| Retry/fallback логика | В description | Описание алгоритма |

---

## Workflow

### Шаг 1: Глубокий анализ кода

Прочитать ВСЕ .py файлы в указанной директории. Для каждого файла определить:

- **Функции верхнего уровня** — их сигнатуры, docstrings
- **Классы и методы** — публичные и приватные
- **Константы и лимиты** — MAX_*, MIN_*, DEFAULT_*
- **Все точки выхода** — return, raise, exit-сценарии
- **Retry/error логика** — try/except, backoff, fallback
- **Связи между функциями** — кто кого вызывает

### Шаг 2: Выделить все exit-сценарии

Для каждой функции определить ВСЕ возможные исходы:
- Успех (что возвращает)
- Ошибки (какие exceptions)
- Граничные случаи (пустые данные, таймауты)
- Early exits (когда выходим раньше)

Каждый уникальный exit-сценарий = отдельный узел!

### Шаг 3: Создать детальный YAML

```yaml
meta:
  type: module
  source: "src/agent1/"
  generated: YYYY-MM-DD
  files:
    - classifier.py    # Точка входа
    - prepare.py       # Подготовка изображений
    - keyword_filter.py # Фильтрация по keywords
    - deduplication.py # Хеш и seller дедупликация
    - api_client.py    # Вызов VLM API
    - prompt.py        # Формирование промпта
    - parser.py        # Парсинг ответа модели
    - processor.py     # Обработка результатов
    - storage.py       # Сохранение в БД

# Agent 1 — Классификация объявлений Avito
steps:
  # === ТОЧКА ВХОДА ===
  agent1-classify-article:
    title: "classify_article()"
    type: start
    file: classifier.py
    description: |
      Главная функция модуля — полный pipeline классификации артикула.

      Принимает: smart_article, article_result (список объявлений)
      Возвращает: ClassificationResult

      Orchestrates: prepare → filter → dedup → API → parse → process → save
      Exit'ы: no_photos, all_filtered_out, API errors, insufficient_originals
    flow:
      - agent1-prepare-images
      - agent1-classify-batch: "пакетная обработка"

  # === ПОДГОТОВКА ===
  agent1-prepare-images:
    title: "prepare_images()"
    type: process
    file: prepare.py
    description: |
      Подготовка изображений для модели.

      Равномерная выборка фото по объявлениям.
      Лимиты: MAX_LISTINGS_PER_CALL, MAX_IMAGES_PER_CALL, MAX_IMAGES_PER_LISTING.
      Сжатие JPEG до MAX_SIZE с quality.

      Сохраняет оригинальные bytes для reference_photos.
    flow:
      - agent1-compress-images
      - agent1-filter-by-keywords: "успех"
      - agent1-exit-no-photos: "все без фото"

  agent1-exit-no-photos:
    title: "NoPhotosExit"
    type: exit
    file: prepare.py
    description: |
      REJECT: все объявления артикула без фото.
      Невозможно визуально проверить подлинность.
    flow:
      - agent1-save-reject

  # === VLM API ===
  agent1-call-qwen-model:
    title: "call_qwen_model()"
    type: decision
    file: api_client.py
    description: |
      Вызов VLM API (Qwen2.5-VL) с retry.

      Retry: connection, timeout, 429, 500, 503, 504.
      Exponential backoff + jitter.
      Семафор для параллельных вызовов.

      После всех retry — FATAL, останавливает обработку.
    flow:
      - agent1-build-prompt
      - agent1-parse-model-response: "успех"
      - agent1-exit-api-error: "non-retryable ошибка"
      - agent1-exit-api-fatal: "FATAL после retry"
      - agent1-exit-empty-content: "empty choices/content"

  # ... и т.д. для КАЖДОЙ функции
```

### Шаг 4: Рендеринг

```bash
python our/generate_flowchart.py --code-detail agent1.yaml
```

---

## Правила описаний (КРИТИЧЕСКИ ВАЖНО)

### Обязательные элементы в description:

1. **Что делает** — основная функция (1-2 предложения)
2. **Принимает/Возвращает** — типы и что это значит
3. **Константы/лимиты** — MAX_*, MIN_*, пороги
4. **Алгоритм** — если есть (Union-Find, SHA256, backoff)
5. **Retry/error логика** — какие ошибки, сколько попыток
6. **Exit-сценарии** — все варианты выхода

### Пример ХОРОШЕГО описания:

```yaml
description: |
  Вызов VLM API (Qwen2.5-VL) с retry.

  Retry: connection, timeout, 429, 500, 503, 504.
  Exponential backoff + jitter.
  Семафор для параллельных вызовов.

  После всех retry — FATAL, останавливает обработку.
```

### Пример ПЛОХОГО описания:

```yaml
# ПЛОХО — слишком кратко
description: |
  Вызов API модели.

# ПЛОХО — нет деталей алгоритма
description: |
  Отправляет запрос к VLM.
  Обрабатывает ответ.
```

### Шаблон описания:

```yaml
description: |
  [Что делает — 1-2 предложения]

  [Принимает: параметры и их смысл]
  [Возвращает: тип и что означает]

  [Алгоритм/лимиты/константы — если есть]
  [Retry логика — если есть]

  [Exit-сценарии — когда и почему выходим]
```

---

## Правила exit-узлов

### Каждый exit-сценарий = отдельный узел!

```yaml
# ✅ ПРАВИЛЬНО — отдельные exit'ы
exit-no-photos:
  title: "NoPhotosExit"
  type: exit
  description: |
    REJECT: все объявления без фото.

exit-all-filtered:
  title: "all_filtered_out"
  type: exit
  description: |
    REJECT: все отфильтрованы keywords.

exit-api-error:
  title: "API non-retryable"
  type: exit
  description: |
    REJECT: API вернул 400/403.

exit-insufficient:
  title: "insufficient_originals"
  type: exit
  description: |
    REJECT: найдено < 5 оригиналов.
```

```yaml
# ❌ НЕПРАВИЛЬНО — один общий exit
exit-error:
  title: "Ошибка"
  description: "Что-то пошло не так"
```

---

## Правила flow-связей

### Все ветвления = отдельные связи с условиями

```yaml
flow:
  - parse-model-response: "успех"
  - exit-api-error: "non-retryable ошибка"
  - exit-api-fatal: "FATAL после retry"
  - exit-empty-content: "empty choices/content"
```

### НЕ объединять в одну ветку:

```yaml
# ❌ НЕПРАВИЛЬНО
flow:
  - next-step: "успех"
  - exit-error: "ошибка"  # Какая именно ошибка?!
```

---

## Секции и комментарии

Используй комментарии для группировки:

```yaml
steps:
  # === ТОЧКА ВХОДА ===
  main-function:
    ...

  # === ПОДГОТОВКА ДАННЫХ ===
  prepare-step:
    ...

  # === ФИЛЬТРАЦИЯ ===
  filter-step:
    ...

  # === VLM API ===
  call-api:
    ...

  # === ОБРАБОТКА РЕЗУЛЬТАТОВ ===
  process-result:
    ...

  # === СОХРАНЕНИЕ ===
  save-result:
    ...
```

---

## Типы узлов

| Тип | Когда | Форма |
|-----|-------|-------|
| `start` | Точка входа (main, run_pipeline) | stadium |
| `process` | Обычная функция обработки | rectangle |
| `decision` | Функция с несколькими исходами (if/match) | diamond |
| `exit` | КАЖДЫЙ вариант выхода (success, reject, error) | rounded |
| `error` | FATAL ошибки (останавливают обработку) | rectangle |
| `warning` | Ожидание, partial result | rectangle |

---

## СВЯЗНОСТЬ ДИАГРАММЫ (КРИТИЧЕСКИ ВАЖНО)

Диаграмма — это **связный граф**. Все узлы должны быть **достижимы** от точки входа через flow-связи.

### Принцип достижимости

```
           ┌─────────┐
           │  start  │  ← Точка входа (type: start)
           └────┬────┘
                │
      ┌─────────┼─────────┐
      ▼         ▼         ▼
  ┌───────┐ ┌───────┐ ┌───────┐
  │ step1 │ │ step2 │ │ step3 │  ← Все достижимы от start
  └───┬───┘ └───┬───┘ └───┬───┘
      │         │         │
      ▼         ▼         ▼
  ┌───────┐ ┌───────┐ ┌───────┐
  │ exit1 │ │ exit2 │ │ final │  ← Все достижимы
  └───────┘ └───────┘ └───────┘
```

### Изолированный узел = ОШИБКА

```yaml
# ❌ ОШИБКА: exit-timeout никем не вызывается
exit-timeout:
  title: "TimeoutExit"
  type: exit
  # Никто не имеет flow: [exit-timeout]!

# ✅ ПРАВИЛЬНО: exit-timeout достижим
call-api:
  title: "call_api()"
  flow:
    - parse-response: "успех"
    - exit-timeout: "таймаут"    # ← Связь есть!
    - exit-api-error: "ошибка"
```

### Правило ОДНОЙ точки входа

В каждом алгоритме должен быть **ровно один** узел с `type: start`.

```yaml
# ❌ ОШИБКА: две точки входа
steps:
  main-function:
    type: start  # ← Первая
  alternative-entry:
    type: start  # ← Вторая — НЕЛЬЗЯ!

# ✅ ПРАВИЛЬНО: одна точка входа
steps:
  main-function:
    type: start  # ← Единственная
  helper-function:
    type: process  # ← Обычный шаг
```

**Почему важно:** Валидатор выбирает ПЕРВУЮ точку входа. Все узлы второй "ветки" становятся изолированными.

---

## Финальные exit-узлы

**Финальный exit** — узел без исходящих flow. Это конечная точка алгоритма.

```yaml
# ✅ ПРАВИЛЬНО: финальные exit'ы без flow
exit-success:
  title: "SuccessExit"
  type: exit
  description: |
    Успешное завершение обработки.
  # flow: НЕ НУЖЕН — это конец

exit-fatal-error:
  title: "FatalError"
  type: exit
  description: |
    Критическая ошибка, обработка невозможна.
  # flow: НЕ НУЖЕН — это конец
```

```yaml
# ⚠️ ПРОМЕЖУТОЧНЫЙ exit (редко, но бывает)
exit-need-retry:
  title: "NeedRetry"
  type: exit
  description: |
    Требуется повторная попытка.
  flow:
    - retry-handler  # ← Продолжение обработки
```

**Правило:** Если exit — конечная точка, flow НЕ нужен. Если ведёт к дальнейшей обработке — flow обязателен.

---

## Исправление изолированных узлов

Когда генератор показывает:
```
ИЗОЛИРОВАННЫЕ УЗЛЫ (11):
  • parse-serper-response
  • exit-api-error
  ...
```

### Алгоритм исправления

1. **Найти узел** в YAML
2. **Определить кто должен на него ссылаться** — какой шаг логически ведёт к этому узлу?
3. **Добавить flow** от родительского узла:
   ```yaml
   # ДО: parent-step не ссылается на isolated-step
   parent-step:
     flow:
       - other-step

   # ПОСЛЕ: добавили связь
   parent-step:
     flow:
       - other-step
       - isolated-step: "условие"  # ← ДОБАВИЛИ
   ```
4. **Или удалить** если узел лишний

### Частые причины изоляции

| Причина | Решение |
|---------|---------|
| Забыли добавить в flow | Добавить flow-связь |
| Две точки входа | Оставить одну `type: start` |
| Копипаста шага | Удалить дубликат |
| Переименовали узел | Обновить все flow-ссылки |

---

## Размер диаграммы

**Цель:** 25-50 узлов на модуль (подробная карта)

| Модуль | Узлов | Статус |
|--------|-------|--------|
| < 15 | Слишком кратко | ⚠️ Добавить exit'ы |
| 15-25 | Минимально | ✓ |
| 25-50 | Оптимально | ✓✓ |
| 50-70 | Детально | ✓ |
| 70+ | Разбить на части | ⚠️ |

Если больше 70 функций — разбить на несколько диаграмм по файлам/классам.

---

## Чеклист перед сохранением

### Структура
- [ ] Каждая функция = узел
- [ ] Каждый exit-сценарий = отдельный exit-узел
- [ ] 25-50 узлов на модуль

### Связность (КРИТИЧНО!)
- [ ] **Ровно одна** точка входа (`type: start`)
- [ ] **Все узлы достижимы** от точки входа через flow
- [ ] Финальные exit'ы — без flow (конец цепочки)
- [ ] Промежуточные exit'ы — с flow (продолжение)

### Качество
- [ ] Описания содержат: что делает, константы/лимиты, retry, exit'ы
- [ ] Flow содержат условия для каждой ветки
- [ ] Используются секции-комментарии

### Валидация
После сохранения YAML запустить:
```bash
python our/generate_flowchart.py --code-detail имя-файла.yaml
```

Если есть изолированные узлы — **исправить YAML** (см. секцию "Исправление изолированных узлов").

---

## Хранение

```
docs/code_details/
├── agent1.yaml          # Структура модуля Agent 1
├── agent1.md            # Mermaid диаграмма
├── parser-module.yaml   # Структура парсера
├── parser-module.md
└── ...
```

---

## Полный пример связной структуры

Минимальный пример модуля с 15 узлами — все связаны от точки входа до финальных exit'ов:

```yaml
meta:
  type: module
  source: "src/image_processor/"
  generated: 2025-01-11

# Image Processor — Обработка изображений
steps:
  # === ТОЧКА ВХОДА (одна!) ===
  imgproc-process-image:
    title: "process_image()"
    type: start
    file: processor.py
    description: |
      Главная функция — полный pipeline обработки.
      Принимает: путь к файлу
      Возвращает: ProcessResult
    flow:
      - imgproc-load-image

  # === ЗАГРУЗКА ===
  imgproc-load-image:
    title: "load_image()"
    type: process
    file: loader.py
    description: |
      Загрузка изображения с диска.
      Поддержка: JPEG, PNG, WebP.
      Лимит: MAX_FILE_SIZE = 10MB
    flow:
      - imgproc-validate-format: "успех"
      - imgproc-exit-file-not-found: "файл не найден"
      - imgproc-exit-file-too-large: "превышен лимит"

  imgproc-exit-file-not-found:
    title: "FileNotFound"
    type: exit
    description: |
      Файл не существует по указанному пути.
    # flow: НЕ НУЖЕН — финальный exit

  imgproc-exit-file-too-large:
    title: "FileTooLarge"
    type: exit
    description: |
      Файл превышает MAX_FILE_SIZE (10MB).
    # flow: НЕ НУЖЕН — финальный exit

  # === ВАЛИДАЦИЯ ===
  imgproc-validate-format:
    title: "validate_format()"
    type: decision
    file: validator.py
    description: |
      Проверка формата и целостности.
      Валидация: magic bytes, dimensions, color space.
    flow:
      - imgproc-compress-image: "валидный"
      - imgproc-exit-invalid-format: "невалидный формат"
      - imgproc-exit-corrupted: "повреждён"

  imgproc-exit-invalid-format:
    title: "InvalidFormat"
    type: exit
    description: |
      Неподдерживаемый формат изображения.
    # flow: НЕ НУЖЕН — финальный exit

  imgproc-exit-corrupted:
    title: "Corrupted"
    type: exit
    description: |
      Файл повреждён, невозможно декодировать.
    # flow: НЕ НУЖЕН — финальный exit

  # === СЖАТИЕ ===
  imgproc-compress-image:
    title: "compress_image()"
    type: process
    file: compressor.py
    description: |
      Сжатие изображения.
      Алгоритм: adaptive quality (85-95).
      Лимит: MAX_DIMENSION = 4096px
    flow:
      - imgproc-save-result: "успех"
      - imgproc-exit-compression-failed: "ошибка сжатия"

  imgproc-exit-compression-failed:
    title: "CompressionFailed"
    type: exit
    description: |
      Ошибка при сжатии (OOM, codec error).
    # flow: НЕ НУЖЕН — финальный exit

  # === СОХРАНЕНИЕ ===
  imgproc-save-result:
    title: "save_result()"
    type: process
    file: storage.py
    description: |
      Сохранение результата на диск.
      Формат: WebP для оптимального размера.
    flow:
      - imgproc-exit-success: "успех"
      - imgproc-exit-write-error: "ошибка записи"

  imgproc-exit-success:
    title: "Success"
    type: exit
    description: |
      Изображение успешно обработано и сохранено.
    # flow: НЕ НУЖЕН — финальный exit

  imgproc-exit-write-error:
    title: "WriteError"
    type: exit
    description: |
      Ошибка записи на диск (permissions, disk full).
    # flow: НЕ НУЖЕН — финальный exit
```

**Структура связей:**
```
imgproc-process-image (start)
    │
    ▼
imgproc-load-image ──────┬──► imgproc-exit-file-not-found
    │                    └──► imgproc-exit-file-too-large
    ▼
imgproc-validate-format ─┬──► imgproc-exit-invalid-format
    │                    └──► imgproc-exit-corrupted
    ▼
imgproc-compress-image ──────► imgproc-exit-compression-failed
    │
    ▼
imgproc-save-result ─────┬──► imgproc-exit-success
                         └──► imgproc-exit-write-error
```

Все 15 узлов достижимы от `imgproc-process-image`. Нет изолированных узлов.

---

## Отличия от основного FLOWCHART

| Аспект | algorithms.yaml | code_details/*.yaml |
|--------|-----------------|---------------------|
| Уровень | Бизнес-процесс | Функции модуля |
| Узлы | 1 шаг = 1 действие | 1 узел = 1 функция |
| Описания | Бизнес-язык | Технические детали |
| Exit'ы | Объединённые | Каждый отдельно |
| Размер | Весь проект | Один модуль (25-50 узлов) |
| Константы | НЕТ | ДА (MAX_*, лимиты) |
