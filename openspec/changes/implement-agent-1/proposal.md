# Change: Implement Agent 1 - Filter (Qwen2.5-VL-7B via SiliconFlow)

## Why

Agent 1 — ключевой этап классификации объявлений Avito. Его задача — определить **оригинальность товара** (OEM vs подделка) и подготовить **эталонные фото** для Agent 2.

Сейчас Agent 1 — это **mock-заглушка**, возвращающая hardcoded значения (`original_count=6`). Нужна полная реализация:
- Вызов Qwen2.5-VL-7B через SiliconFlow API
- 4-уровневая дедупликация объявлений
- Выбор эталонных фото моделью
- Строгая валидация JSON ответа через Pydantic

**Стоимость**: ~$0.0004 на артикул (~$0.05 / 1M токенов)

## What Changes

### 1. Новый модуль `src/stages/agent_1/`

Структура:
```
src/stages/agent_1/
├── __init__.py          # Agent1 класс, точка входа
├── schema.py            # Pydantic модели для валидации JSON
├── prompt.py            # Генерация промпта (русский)
├── model.py             # SiliconFlowClient (OpenAI SDK)
├── dedup.py             # Дедупликация (4 уровня)
└── utils.py             # Вспомогательные функции
```

### 2. SiliconFlow API клиент

**SDK**: OpenAI (последняя версия) с кастомным `base_url`
```python
from openai import AsyncOpenAI
client = AsyncOpenAI(
    api_key=SILICONFLOW_API_KEY,
    base_url="https://api.siliconflow.com/v1"
)
```

**Модель**: `Qwen/Qwen2.5-VL-7B-Instruct`

**Параметры генерации**:
- `temperature`: 0.2 (низкая для детерминизма)
- `max_tokens`: 2048 (запас для JSON)
- `top_p`: 0.9
- `response_format`: `{"type": "json_object"}`

**Retry стратегия**:
- 3 попытки с exponential backoff (5, 10, 20 сек)
- Retry на: 429, 503, 504
- Таймаут: 300 сек

### 3. Подготовка изображений

**Алгоритм равномерной выборки**:
1. Сортировка: НОВЫЕ объявления в приоритете
2. По 1 фото (image_order=1) от каждого объявления
3. Добиваем до лимита 100 фото (image_order=2, 3...)

**Лимиты** (настраиваются в config):
- MAX_IMAGES_PER_CALL: 100
- MAX_LISTINGS_PER_CALL: 200
- MAX_IMAGES_PER_LISTING: 5

**Формат для API**: Base64, `detail: "high"`

**Объявления без фото**: автоматически FAKE

### 4. Дедупликация (4 уровня)

| Уровень | Когда | Что делает |
|---------|-------|-----------|
| 1. SHA256 хеш | ДО модели | Группируем по image_hash из БД, берём с min ценой |
| 2. Визуально | Модель | duplicate_of в ответе |
| 3. По продавцу | ПОСЛЕ модели | Один продавец = один оригинал (min цена) |
| 4. По тексту | Модель | Похожее описание (низкий приоритет) |

### 5. JSON Schema ответа модели

```json
{
  "listings": [
    {
      "avito_item_id": "123456789",
      "is_original": true,
      "is_new": true,
      "reason": "OEM упаковка, видна маркировка BMW",
      "duplicate_of": null
    }
  ],
  "reference_photos": [
    {"avito_item_id": "123456789", "image_order": 1}
  ]
}
```

**Примечание**: `min_price_rub` вычисляется программно в Agent 1 (НЕ модель).

**Валидация**: строгая через Pydantic
- Все поля обязательны
- avito_item_id должен существовать во входных данных
- is_original, is_new — только boolean

### 6. Выбор эталонных фото

- **Кто выбирает**: модель сама выбирает лучшие фото
- **Источник**: только из оригиналов (is_original=true)
- **Количество**: 1-10 (настраивается в config)
- **Критерии**: конструктив запчасти, качество съёмки, разные ракурсы
- **Политика**: ВСЕГДА заменять старые на новые

### 7. Обновление config.py

```python
# SiliconFlow API
SILICONFLOW_API_KEY: str
SILICONFLOW_BASE_URL: str = "https://api.siliconflow.com/v1"
AGENT1_MODEL: str = "Qwen/Qwen2.5-VL-7B-Instruct"

# Лимиты
AGENT1_MAX_IMAGES_PER_CALL: int = 100
AGENT1_MAX_LISTINGS_PER_CALL: int = 200
AGENT1_MAX_IMAGES_PER_LISTING: int = 5
AGENT1_MIN_REFERENCE_PHOTOS: int = 1
AGENT1_MAX_REFERENCE_PHOTOS: int = 10
AGENT1_MIN_ORIGINAL_COUNT: int = 5  # минимум уникальных оригиналов

# API параметры
AGENT1_MODEL_TIMEOUT: int = 300
AGENT1_RETRY_COUNT: int = 3
AGENT1_RETRY_BASE_DELAY: float = 5.0
AGENT1_TEMPERATURE: float = 0.2
AGENT1_MAX_TOKENS: int = 2048
AGENT1_TOP_P: float = 0.9

# Семафор
AGENT1_SEMAPHORE: int = 3  # параллельных вызовов

# Логирование
AGENT1_SAVE_RAW_RESPONSE: bool = True  # сохранять raw_response в БД
```

### 8. Сохранение результатов в БД

**Таблица smart_article_status** (обновление):
- `min_price_avito_usd` — конвертация RUB→USD (Exchange API)
- `original_count` — после всех уровней дедупликации
- `avito_status` — 'ok' / 'insufficient_originals'
- `incomplete_response` — BOOLEAN, true если модель вернула частичный ответ
- `raw_response` — TEXT, сырой JSON ответ модели (для отладки)

**Таблица reference_photos_data** (обновление):
- Удаляем старые эталоны (DELETE WHERE smart_article = ...)
- Сохраняем новые: smart_article, photo_index, photo_data (BYTEA)

### 9. Обработка ошибок

- **Невалидный JSON** → REJECT артикула (НЕ останавливает batch)
- **Частичный ответ** → продолжаем с тем что есть, логируем WARNING
- **Ошибка API** → retry 3 раза, затем REJECT
- **Без фото** → автоматически FAKE

## Impact

- **Affected specs**: новая capability `agent-1`
- **Affected code**:
  - `src/stages/agent_1/` — новый модуль (6 файлов)
  - `src/config.py` — новые параметры Agent 1
  - `src/stages/__init__.py` — экспорт Agent1
  - `src/orchestrator/orchestrator.py` — замена MockAgent1 на Agent1
- **Dependencies**:
  - `openai` — SDK для SiliconFlow API
  - `tenacity` — retry логика

## Risks

1. **Rate limits SiliconFlow API**
   - Mitigation: семафор 3, exponential backoff

2. **Невалидный JSON от модели**
   - Mitigation: строгая Pydantic валидация, сохранение raw_response для отладки

3. **Большой размер запроса (100 фото)**
   - Mitigation: лимиты настраиваются, равномерная выборка

4. **Неточная классификация**
   - Mitigation: temperature=0.2, детальный промпт с критериями OEM/FAKE

## Out of Scope

- Agent 2 — остаётся mock (возможно другой провайдер)
- Web Search — остаётся mock

**Примечание**: Добавляем поля `incomplete_response`, `raw_response` в smart_article_status (миграция).

## Success Criteria

- [ ] SiliconFlow API вызывается успешно
- [ ] JSON ответ валидируется через Pydantic
- [ ] 4 уровня дедупликации работают корректно
- [ ] Эталонные фото сохраняются в БД
- [ ] original_count считается после дедупликации
- [ ] Конвертация RUB→USD работает (Exchange API)
- [ ] MockAgent1 заменён на Agent1
- [ ] Retry логика работает при ошибках API
