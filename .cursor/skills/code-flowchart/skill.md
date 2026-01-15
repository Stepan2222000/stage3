---
name: code-flowchart
description: "Генерация детальных flowchart-диаграмм из исходного кода. Zoom in в алгоритмы."
---

# Code Flowchart

Генерация flowchart-диаграмм на уровне **функций и классов** из исходного кода.

**Уровень абстракции:** ОДИН УЗЕЛ = ОДНА ФУНКЦИЯ/МЕТОД (не строка кода!)

---

## Синтаксис

```
/code-flowchart <путь к директории или файлу>
/code-flowchart src/agent1/
/code-flowchart src/parser.py
```

---

## Принцип: Карта модуля, не построчный анализ

### ПРАВИЛЬНО (уровень функций):
```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│ run_pipeline│ ──► │ classify_item│ ──► │ save_result │
└─────────────┘     └──────────────┘     └─────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │ call_vlm_api │
                    └──────────────┘
```

### НЕПРАВИЛЬНО (построчно):
```
check-json → exit-invalid → validate-pydantic → check-valid → ...
(100+ узлов на один файл = перегруз)
```

---

## Что становится узлом

| Элемент кода | Узел? | Описание |
|--------------|-------|----------|
| Функция/метод | ДА | Один узел на функцию |
| Класс | ДА (overview) | Обзорный узел класса |
| if/else внутри функции | НЕТ | В description функции |
| return | НЕТ | В description как "возвращает X" |
| Вызов другой функции | СВЯЗЬ | Стрелка между узлами |

---

## Workflow

### Шаг 1: Прочитать код

Прочитать все .py файлы в указанной директории/файле.

### Шаг 2: Построить карту

Для каждого файла определить:
- Классы и их методы
- Функции верхнего уровня
- Связи (кто кого вызывает)

### Шаг 3: Создать компактный YAML

```yaml
meta:
  type: module
  source: "src/agent1/"
  generated: YYYY-MM-DD
  files:
    - classifier.py
    - parser.py
    - processor.py

algorithms:
  agent1-module:
    title: "Agent 1 — Классификация товаров"
    overview: |
      Модуль классификации объявлений Avito.
      VLM модель анализирует фото, определяет оригинал/подделка.

    steps:
      # === ТОЧКА ВХОДА ===
      run-pipeline:
        title: "run_pipeline()"
        type: start
        file: processor.py
        description: |
          Главная функция модуля.
          Оркестрирует весь процесс классификации.

          Принимает: список URL объявлений
          Возвращает: результаты классификации
        flow:
          - fetch-listings
          - classify-batch

      # === ОСНОВНЫЕ ФУНКЦИИ ===
      fetch-listings:
        title: "fetch_listings()"
        type: process
        file: parser.py
        description: |
          Загрузка данных объявлений.
          Парсинг HTML, извлечение фото и описания.
        flow:
          - classify-batch

      classify-batch:
        title: "classify_batch()"
        type: process
        file: classifier.py
        description: |
          Пакетная классификация через VLM.
          Отправляет фото в Qwen2.5-VL, получает вердикт.
        flow:
          - call-vlm-api
          - save-results

      call-vlm-api:
        title: "call_vlm_api()"
        type: decision
        file: classifier.py
        description: |
          Вызов VLM API.

          Результаты:
          - original: товар оригинальный
          - fake: товар поддельный
          - unknown: не удалось определить
        flow:
          - save-results: "успех"
          - handle-error: "ошибка API"

      # === РЕЗУЛЬТАТЫ ===
      save-results:
        title: "save_results()"
        type: exit
        file: storage.py
        description: |
          Сохранение результатов в БД.

      handle-error:
        title: "handle_error()"
        type: error
        file: processor.py
        description: |
          Обработка ошибок API.
          Логирование, retry логика.
```

### Шаг 4: Рендеринг

```bash
python .claude/our/generate_flowchart.py --code-detail agent1.yaml
```

---

## Правила описаний

### Компактно, но информативно:
```yaml
description: |
  Классификация товара через VLM.
  Принимает: URL фото, описание
  Возвращает: original/fake/unknown
  При ошибке: retry 3 раза, потом skip
```

### НЕ расписывать каждый if:
```yaml
# ПЛОХО — слишком детально
description: |
  1. Проверяем что response не None
  2. Если None — возвращаем error
  3. Парсим JSON
  4. Если JSON невалидный — логируем
  5. Валидируем через Pydantic
  ...

# ХОРОШО — суть функции
description: |
  Парсинг ответа VLM API.
  Валидирует JSON, извлекает вердикт классификации.
  При ошибках парсинга — возвращает unknown.
```

---

## Типы узлов

| Тип | Когда |
|-----|-------|
| `start` | Точка входа (main, run_pipeline) |
| `process` | Обычная функция |
| `decision` | Функция с несколькими исходами |
| `exit` | Финальное сохранение/возврат |
| `error` | Обработка ошибок |

---

## Размер диаграммы

**Цель:** 10-30 узлов на модуль

| Модуль | Узлов | Статус |
|--------|-------|--------|
| 5-10 | Компактно | ✓ |
| 10-30 | Оптимально | ✓ |
| 30-50 | На грани | ⚠️ |
| 50+ | Разбить на части | ✗ |

Если больше 30 функций — разбить на несколько диаграмм по файлам/классам.

---

## Хранение

```
.claude/our/code_details/
├── agent1.yaml          # Структура модуля Agent 1
├── agent1.md            # Mermaid диаграмма
├── parser-module.yaml   # Структура парсера
├── parser-module.md
└── ...
```

---

## Отличия от основного FLOWCHART

| Аспект | algorithms.yaml | code_details/*.yaml |
|--------|-----------------|---------------------|
| Уровень | Бизнес-процесс | Функции модуля |
| Узлы | 1 шаг = 1 действие | 1 узел = 1 функция |
| Описания | Бизнес-язык | Что делает функция |
| Размер | Весь проект | Один модуль |
