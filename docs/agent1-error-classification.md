# Agent 1: Классификация ошибок и хранение результатов

## Обзор

Agent 1 — модуль классификации объявлений Avito. Определяет оригинальность товаров через VLM модель Qwen.

**Проблема:** Ранее сохранялись только успешные результаты. Ошибки и reject'ы терялись.

**Решение:** Единая таблица `agent1_results` с классификацией всех типов результатов.

---

## Типы результатов

### Статусы (status)

| Статус | Описание |
|--------|----------|
| `success` | Классификация прошла успешно |
| `rejected` | Артикул отклонён по бизнес-правилам |
| `error` | Техническая ошибка (API, парсинг, БД) |

### Категории ошибок (error_category)

| Категория | Описание | Примеры |
|-----------|----------|---------|
| `data_quality` | Проблемы с входными данными | Нет фото, все отфильтрованы |
| `model_error` | Ошибки VLM модели | Пустой ответ, невалидный JSON |
| `external_service` | Внешние сервисы недоступны | API timeout, rate limit |
| `business_rule` | Бизнес-правило не выполнено | Мало оригиналов |
| `infrastructure` | Инфраструктурные проблемы | Ошибка БД |

---

## Классификация ошибок (reject_reason)

### 1. data_quality: Проблемы с данными

#### `no_photos`
**Описание:** Все объявления артикула без фото.

**Когда возникает:** `prepare.py` → `NoPhotosExit`

**Почему reject:** Невозможно классифицировать товар без визуальных данных.

**Доступные данные:**
- `smart_article` — артикул
- `avito_count` — количество объявлений (все без фото)

**Пример записи:**
```
smart_article: "A2710501400"
status: "rejected"
error_category: "data_quality"
reject_reason: "no_photos"
error_message: "Все 5 объявлений без фото"
avito_count: 5
filtered_no_photo: 5
```

---

#### `all_filtered_out`
**Описание:** Все объявления отфильтрованы (keyword-фильтр + отсутствие фото).

**Когда возникает:** `classifier.py:159` — после keyword-фильтрации и дедупликации

**Почему reject:** Нет объявлений для отправки в модель.

**Причины фильтрации:**
- Ключевые слова: "б/у", "бу", "разбор", "реплика", "копия", "aftermarket"
- Отсутствие фото

**Доступные данные:**
- `smart_article` — артикул
- `avito_count` — исходное количество объявлений
- `filtered_no_photo` — отфильтровано без фото
- `filtered_keyword_bu` — отфильтровано по "б/у"
- `filtered_keyword_replica` — отфильтровано по "реплика/копия"

**Пример записи:**
```
smart_article: "A2710501400"
status: "rejected"
error_category: "data_quality"
reject_reason: "all_filtered_out"
error_message: "Все объявления отфильтрованы: 3 б/у, 2 без фото"
avito_count: 5
filtered_no_photo: 2
filtered_keyword_bu: 3
```

---

### 2. model_error: Ошибки VLM модели

#### `empty_model_response`
**Описание:** Модель вернула пустой массив listings.

**Когда возникает:** `parser.py` → `EmptyResponseExit`

**Почему reject:** Модель обязана вернуть классификацию для всех объявлений.

**Доступные данные:**
- Все данные подготовки (prepared_data)
- `raw_response` — сырой ответ API

**Пример записи:**
```
smart_article: "A2710501400"
status: "error"
error_category: "model_error"
reject_reason: "empty_model_response"
error_message: "Модель вернула пустой массив listings"
avito_count: 10
raw_response: {"choices": [{"message": {"content": "{\"listings\": []}"}}]}
```

---

#### `invalid_model_response`
**Описание:** Модель вернула невалидный JSON или не прошла Pydantic валидацию.

**Когда возникает:** `parser.py` → `ModelErrorExit`

**Типы ошибок:**
- `JSONDecodeError` — невалидный JSON
- `ValidationError` — не прошёл Pydantic схему

**Доступные данные:**
- Все данные подготовки (prepared_data)
- `raw_response` — сырой ответ API
- `error_type` — тип ошибки парсинга
- `error_message` — детали ошибки

**Пример записи:**
```
smart_article: "A2710501400"
status: "error"
error_category: "model_error"
reject_reason: "invalid_model_response"
error_message: "JSONDecodeError: Expecting ',' at position 1234"
error_type: "JSONDecodeError"
avito_count: 10
raw_response: {"choices": [{"message": {"content": "..."}}]}
```

---

### 3. external_service: Внешние сервисы

#### `api_error`
**Описание:** API VLM модели недоступен или вернул ошибку.

**Когда возникает:** `api_client.py` — после всех retry (3 попытки)

**error_type (сохраняется для диагностики):**
| error_type | HTTP | Retryable | Причина |
|------------|------|-----------|---------|
| `APITimeoutError` | — | Да | Timeout запроса |
| `APIConnectionError` | — | Да | Нет соединения |
| `RateLimitError` | 429 | Да | Превышен лимит |
| `APIError` | 400 | Нет | Невалидный запрос |
| `APIError` | 403 | Нет | Доступ запрещён |
| `APIError` | 5xx | Да | Ошибка сервера |

**Доступные данные:**
- `error_type` — класс исключения Python
- `http_status` — HTTP код (если есть)
- `retry_count` — количество попыток
- `error_message` — текст ошибки

**Пример записи:**
```
smart_article: "A2710501400"
status: "error"
error_category: "external_service"
reject_reason: "api_error"
error_message: "API timeout после 3 попыток"
error_type: "APITimeoutError"
http_status: null
retry_count: 3
avito_count: 10
```

---

### 4. business_rule: Бизнес-правила

#### `insufficient_originals`
**Описание:** Найдено меньше 5 оригиналов (порог AGENT1_MIN_ORIGINAL_COUNT).

**Когда возникает:** `classifier.py:245` — после обработки ответа модели

**Почему reject:** Недостаточная выборка для надёжного определения цены.

**Важно:** Этот reject УЖЕ сохраняется в БД (единственный из reject'ов).

**Доступные данные:**
- Полный `ProcessingResult`
- Все детали классификации

**Пример записи:**
```
smart_article: "A2710501400"
status: "rejected"
error_category: "business_rule"
reject_reason: "insufficient_originals"
error_message: "Найдено 3 оригинала, минимум 5"
avito_count: 10
original_count: 3
duplicate_groups_count: 2
min_price_rub: 15000
details: [...]  -- полная классификация
```

---

### 5. infrastructure: Инфраструктура

#### `db_error`
**Описание:** Ошибка записи в БД после всех retry.

**Когда возникает:** `storage.py` → `DBErrorExit`

**Особенность:** БД недоступна, поэтому записать туда нельзя.

**Решение:** Файловый fallback в `.cache/errors/db_errors.jsonl`

**Доступные данные:**
- `smart_article`
- `error_message` — текст ошибки БД
- `data_snapshot` — снимок данных для восстановления

**Пример записи (в файл):**
```json
{
  "timestamp": "2025-01-09T21:30:00Z",
  "smart_article": "A2710501400",
  "reject_reason": "db_error",
  "error_message": "connection refused",
  "data_snapshot": {"avito_count": 10, "original_count": 7}
}
```

---

## Схема таблицы agent1_results

```sql
CREATE TABLE agent1_results (
    id SERIAL PRIMARY KEY,
    smart_article VARCHAR(50) NOT NULL,

    -- СТАТУС И КЛАССИФИКАЦИЯ
    status VARCHAR(20) NOT NULL,           -- success, rejected, error
    error_category VARCHAR(30),            -- data_quality, external_service, model_error, business_rule
    reject_reason VARCHAR(50),             -- no_photos, api_error, insufficient_originals, etc.
    error_message TEXT,                    -- Человекочитаемое описание

    -- СТАТИСТИКА ОБЪЯВЛЕНИЙ
    avito_count INTEGER NOT NULL DEFAULT 0,
    original_count INTEGER NOT NULL DEFAULT 0,
    duplicate_groups_count INTEGER NOT NULL DEFAULT 0,

    -- ДЕТАЛИ ФИЛЬТРАЦИИ
    filtered_no_photo INTEGER DEFAULT 0,
    filtered_keyword_bu INTEGER DEFAULT 0,
    filtered_keyword_replica INTEGER DEFAULT 0,
    filtered_keyword_other INTEGER DEFAULT 0,
    filtered_hash_dedup INTEGER DEFAULT 0,

    -- ЦЕНЫ
    min_price_rub INTEGER,
    min_price_usd NUMERIC(10,2),

    -- ТЕХНИЧЕСКИЕ ДЕТАЛИ
    error_type VARCHAR(100),
    retry_count INTEGER DEFAULT 0,

    -- ДАННЫЕ КЛАССИФИКАЦИИ (JSONB — сложные структуры)
    details JSONB,
    duplicate_groups JSONB,
    raw_response JSONB,

    -- МЕТАДАННЫЕ
    processing_time_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_agent1_results_article UNIQUE (smart_article)
);

-- Индексы
CREATE INDEX idx_agent1_status ON agent1_results(status);
CREATE INDEX idx_agent1_reject_reason ON agent1_results(reject_reason) WHERE reject_reason IS NOT NULL;
CREATE INDEX idx_agent1_error_category ON agent1_results(error_category) WHERE error_category IS NOT NULL;
CREATE INDEX idx_agent1_created ON agent1_results(created_at DESC);
```

---

## SQL запросы для аналитики

### Общая статистика

```sql
-- Распределение по статусам
SELECT status, COUNT(*), ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER(), 1) as percent
FROM agent1_results
GROUP BY status;

-- Распределение reject'ов по причинам
SELECT reject_reason, COUNT(*) as count
FROM agent1_results
WHERE status IN ('rejected', 'error')
GROUP BY reject_reason
ORDER BY count DESC;
```

### Анализ качества данных

```sql
-- Артикулы с проблемами данных
SELECT smart_article, reject_reason, avito_count,
       filtered_no_photo, filtered_keyword_bu
FROM agent1_results
WHERE error_category = 'data_quality'
ORDER BY created_at DESC
LIMIT 100;

-- Статистика фильтрации
SELECT
    SUM(filtered_no_photo) as total_no_photo,
    SUM(filtered_keyword_bu) as total_bu,
    SUM(filtered_keyword_replica) as total_replica
FROM agent1_results
WHERE created_at > NOW() - INTERVAL '1 day';
```

### Анализ ошибок модели

```sql
-- Ошибки модели за последний час
SELECT smart_article, reject_reason, error_type, error_message, created_at
FROM agent1_results
WHERE error_category = 'model_error'
  AND created_at > NOW() - INTERVAL '1 hour'
ORDER BY created_at DESC;

-- Частота ошибок API по типам
SELECT error_type, COUNT(*), AVG(retry_count) as avg_retries
FROM agent1_results
WHERE error_category = 'external_service'
GROUP BY error_type;
```

### Мониторинг

```sql
-- Success rate за последние 24 часа
SELECT
    DATE_TRUNC('hour', created_at) as hour,
    COUNT(*) FILTER (WHERE status = 'success') as success,
    COUNT(*) FILTER (WHERE status != 'success') as failed,
    ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'success') / COUNT(*), 1) as success_rate
FROM agent1_results
WHERE created_at > NOW() - INTERVAL '24 hours'
GROUP BY hour
ORDER BY hour DESC;
```

---

## Поток данных

```
┌─────────────────┐
│  Avito Parser   │
│   (listings)    │
└────────┬────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│  prepare.py     │────▶│ no_photos → agent1_results      │
│  (подготовка)   │     └─────────────────────────────────┘
└────────┬────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│ keyword_filter  │────▶│ all_filtered_out → agent1_results│
│  (фильтрация)   │     └─────────────────────────────────┘
└────────┬────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│  api_client.py  │────▶│ api_error → agent1_results      │
│  (вызов модели) │     └─────────────────────────────────┘
└────────┬────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│   parser.py     │────▶│ empty/invalid_response →        │
│  (парсинг JSON) │     │ agent1_results                  │
└────────┬────────┘     └─────────────────────────────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│  processor.py   │────▶│ insufficient_originals →        │
│  (обработка)    │     │ agent1_results                  │
└────────┬────────┘     └─────────────────────────────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────────────────────┐
│   storage.py    │────▶│ SUCCESS → agent1_results        │
│  (сохранение)   │     │ db_error → файл (fallback)      │
└─────────────────┘     └─────────────────────────────────┘
```

---

## Файлы для изменения

1. **`src/stages/agent1/storage.py`**
   - Добавить `save_reject()` для сохранения reject'ов
   - Добавить файловый fallback для `db_error`

2. **`src/stages/agent1/classifier.py`**
   - Вызывать `save_reject()` во всех точках reject

3. **`src/db/migrations/002_agent1_results.sql`**
   - Создать таблицу с новой структурой

---

## Принципы

1. **Всё сохраняется** — нет потерянных данных
2. **Классификация** — легко понять что произошло
3. **Нормализация** — простые SQL запросы для аналитики
4. **JSONB минимум** — только для сложных вложенных структур
5. **Fallback** — при недоступности БД пишем в файл
