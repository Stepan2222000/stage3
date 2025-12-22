# Design: Agent 1 - Filter (Qwen2.5-VL-7B via SiliconFlow)

## Context

Agent 1 — четвёртый этап в pipeline валидации (после KB Check, Avito Parser). Получает объявления Avito с изображениями и классифицирует их на оригиналы и подделки.

**Stakeholders**:
- Orchestrator — вызывает Agent 1, передаёт ArticleGroup
- Agent 2 — получает эталонные фото от Agent 1
- smart_article_status — обновляется результатами Agent 1
- reference_photos_data — хранит эталонные фото

**Constraints**:
- SiliconFlow API — единственный провайдер для Agent 1
- Лимит 100 фото за вызов (ограничение API)
- JSON mode без json_schema (только json_object)
- Промпт на русском языке

---

## Goals / Non-Goals

### Goals
- Классификация объявлений Avito: оригинал (OEM) vs подделка (FAKE)
- Дедупликация на 4 уровнях (хеш, визуально, продавец, текст)
- Выбор эталонных фото для Agent 2
- Вычисление min_price_avito и original_count
- Retry при ошибках API (429, 503, 504)

### Non-Goals
- Реализация Agent 2 (остаётся mock)
- Batch processing внутри Agent 1 (один вызов = один артикул)
- Поддержка других VLM провайдеров

**Примечание**: Добавляем поля `incomplete_response`, `raw_response` в smart_article_status (требуется миграция).

---

## Decisions

### Decision 1: OpenAI SDK с custom base_url

**Что**: Использовать `openai.AsyncOpenAI` вместо прямых HTTP запросов.

**Почему**:
- SiliconFlow совместим с OpenAI API
- Встроенный retry, timeout, streaming
- Проще код, меньше ошибок

**Альтернатива**: `aiohttp` с ручной реализацией
- Отклонено: больше кода, нет преимуществ

```python
from openai import AsyncOpenAI

client = AsyncOpenAI(
    api_key=config.SILICONFLOW_API_KEY,
    base_url="https://api.siliconflow.com/v1"
)
```

### Decision 2: PER-ARTICLE режим (один вызов на артикул)

**Что**: Не батчим несколько артикулов в один вызов модели.

**Почему**:
- Проще промпт и структура ответа
- Изоляция ошибок (один артикул не влияет на другие)
- Семафор=3 даёт достаточную параллельность

**Альтернатива**: Batch несколько артикулов в один вызов
- Отклонено: сложнее промпт, риск смешения контекста

### Decision 3: Дедупликация до и после модели

**Что**: Уровень 1 (хеш) — ДО модели, уровни 2-4 — ПОСЛЕ модели.

**Почему**:
- Экономия токенов (не отправляем дубликаты)
- Модель видит только уникальные изображения
- Программная дедупликация быстрее

**Flow**:
```
Listings → deduplicate_by_hash() → call_model() →
         → classify_listings() → deduplicate_visual() →
         → deduplicate_by_seller() → count_originals()
```

### Decision 4: Pydantic для валидации JSON

**Что**: Строгая валидация ответа модели через Pydantic.

**Почему**:
- Типизация полей
- Автоматическое преобразование типов
- Понятные ошибки валидации

**Модели**:
```python
class ListingResult(BaseModel):
    avito_item_id: str
    is_original: bool
    is_new: bool
    reason: str
    duplicate_of: Optional[str] = None

class ReferencePhoto(BaseModel):
    avito_item_id: str  # модель возвращает avito_item_id, не database ID
    image_order: int

class Agent1Response(BaseModel):
    listings: List[ListingResult]
    reference_photos: List[ReferencePhoto]
    # min_price_rub вычисляется программно, НЕ модель
```

### Decision 5: Эталонные фото выбирает модель

**Что**: В промпте просим модель выбрать лучшие фото.

**Почему**:
- Модель видит качество фото
- Может выбрать разные ракурсы
- Не нужна отдельная логика выбора

**В промпте**:
```
Выбери 1-10 лучших фото оригиналов для эталона:
- Видно конструктив запчасти
- Хорошее качество съёмки
- Разные ракурсы предпочтительны
```

### Decision 6: ВСЕГДА заменять эталонные фото

**Что**: При каждом вызове Agent 1 удаляем старые эталоны.

**Почему**:
- Актуальные данные важнее истории
- Избегаем накопления устаревших фото
- Проще логика (DELETE + INSERT)

**Альтернатива**: Накапливать эталоны
- Отклонено: рост хранилища, устаревание данных

---

## Architecture

### Структура модуля

```
src/stages/agent_1/
├── __init__.py          # Agent1 класс, публичный интерфейс
│                        # @alg: agent-1/start
├── schema.py            # Pydantic модели
│                        # ListingResult, ReferencePhoto, Agent1Response
├── prompt.py            # Генерация промпта
│                        # build_prompt(listings, images) -> messages
├── model.py             # SiliconFlowClient
│                        # @alg: agent-1/call-model
├── dedup.py             # Дедупликация
│                        # @alg: agent-1/deduplicate-by-hash
│                        # @alg: agent-1/detect-duplicates-visual
└── utils.py             # Утилиты
                         # prepare_images(), encode_base64()
```

### Интерфейс Agent1

```python
class Agent1:
    """
    Agent 1 — фильтрация объявлений Avito.

    @alg: agent-1/start
    """

    def __init__(self, config: Config, db_pool: asyncpg.Pool):
        self.config = config
        self.db = db_pool
        self.client = SiliconFlowClient(config)

    async def filter_originals(self, group: ArticleGroup) -> Agent1Result:
        """
        Фильтрация оригиналов в группе.

        Args:
            group: ArticleGroup с объявлениями Avito

        Returns:
            Agent1Result с original_count, reference_photos, min_price_avito_rub
        """
```

### SiliconFlowClient

```python
class SiliconFlowClient:
    """
    Клиент для SiliconFlow API.

    @alg: agent-1/call-model
    """

    def __init__(self, config: Config):
        self.client = AsyncOpenAI(
            api_key=config.SILICONFLOW_API_KEY,
            base_url=config.SILICONFLOW_BASE_URL
        )
        self.model = config.AGENT1_MODEL
        self.timeout = config.AGENT1_MODEL_TIMEOUT

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential_jitter(initial=5, max=30),
        retry=retry_if_exception_type((RateLimitError, APIConnectionError))
    )
    async def classify(self, messages: list) -> str:
        """
        Вызов модели для классификации.

        Returns:
            JSON строка с ответом модели
        """
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            response_format={"type": "json_object"},
            temperature=self.config.AGENT1_TEMPERATURE,
            max_tokens=self.config.AGENT1_MAX_TOKENS,
            timeout=self.timeout
        )
        return response.choices[0].message.content
```

### Flow обработки

```
1. filter_originals(group)
   │
   ├── 2. prepare_images(listings)
   │       - Фильтрация объявлений без фото → FAKE
   │       - Равномерная выборка до 100 фото
   │       - Кодирование в Base64
   │
   ├── 3. deduplicate_by_hash(listings)
   │       - Группировка по SHA256 хешу
   │       - Выбор представителя с min ценой
   │
   ├── 4. build_prompt(listings, images)
   │       - Генерация system prompt (JSON mode)
   │       - Генерация user prompt с фото
   │
   ├── 5. client.classify(messages)
   │       - Вызов SiliconFlow API
   │       - Retry при ошибках
   │
   ├── 6. parse_response(json_str)
   │       - Валидация через Pydantic
   │       - Проверка avito_item_id
   │
   ├── 7. classify_listings(response)
   │       - Применение is_original, is_new
   │       - Сохранение reason
   │
   ├── 8. deduplicate_visual(listings, response)
   │       - Применение duplicate_of от модели
   │       - Дедупликация по продавцу
   │
   ├── 9. select_reference_photos(response)
   │       - Получение avito_item_id + image_order от модели
   │       - Извлечение бинарных данных из listings
   │
   ├── 10. calc_min_price(originals)
   │       - Минимальная цена из оригиналов (RUB)
   │
   ├── 11. count_originals(listings)
   │       - Подсчёт уникальных после дедупликации
   │
   └── 12. save_results(smart_article, results)
           - UPDATE smart_article_status
           - DELETE + INSERT reference_photos_data
           - Конвертация RUB → USD (Exchange API)
```

---

## Prompt Design

### System Prompt

```
Ты эксперт по автозапчастям. Анализируй фотографии объявлений с Avito и определяй оригинальность товара.

ВСЕГДА отвечай в JSON формате по указанной структуре. Не добавляй никакого текста вне JSON.
```

### User Prompt Structure

```
## Задача

Классифицируй каждое объявление:
- is_original: true (OEM оригинал) или false (подделка/aftermarket)
- is_new: true (новое) или false (б/у)
- reason: краткое обоснование (1-2 предложения)
- duplicate_of: ID оригинального объявления, если это дубликат (или null)

## Критерии OEM (оригинал)

- Фирменная упаковка производителя (Toyota, Denso, Bosch, BMW...)
- Видна маркировка OEM
- Новое состояние
- Качественное фото реального товара

## Критерии FAKE (подделка)

- Маркетинговое фото (белый фон, рекламные надписи)
- Refurbished / Used / Б/У
- Aftermarket бренд (Febest, Zekkert, CTR...)
- Безымянная упаковка
- Дефекты качества

## Эталонные фото

Выбери 1-10 лучших фото ОРИГИНАЛОВ для эталона:
- Видно конструктив запчасти
- Хорошее качество съёмки
- Разные ракурсы предпочтительны

## Объявления для анализа

[Список объявлений с фото в формате image_url]

## Формат ответа

{
  "listings": [
    {
      "avito_item_id": "...",
      "is_original": true/false,
      "is_new": true/false,
      "reason": "...",
      "duplicate_of": null или "avito_item_id"
    }
  ],
  "reference_photos": [
    {"avito_item_id": "...", "image_order": ...}
  ]
}

Примечание: min_price_rub вычисляется программно в Agent 1.
```

---

## Database Integration

### Чтение данных (от Avito Parser)

Объявления приходят через `ArticleGroup.items`:
```python
# Через AvitoParserResult.listings
listing.avito_item_id: str
listing.price: int  # рубли
listing.title: str
listing.seller_name: str
listing.images: List[Image]  # с image_data: bytes
```

### Запись результатов

**smart_article_status** (UPDATE):
```sql
UPDATE smart_article_status SET
    min_price_avito_usd = $2,
    original_count = $3,
    avito_status = $4,
    reference_photos_exist = true,
    incomplete_response = $5,
    raw_response = $6,
    updated_at = NOW()
WHERE smart_article = $1
```

**reference_photos_data** (DELETE + INSERT):
```sql
DELETE FROM reference_photos_data WHERE smart_article = $1;

INSERT INTO reference_photos_data
    (smart_article, photo_index, photo_data)
VALUES ($1, $2, $3);
```

---

## Error Handling

### API Errors

| Ошибка | Действие |
|--------|----------|
| 429 Rate Limit | Retry с backoff |
| 503 Service Unavailable | Retry с backoff |
| 504 Gateway Timeout | Retry с backoff |
| 400 Bad Request | Логировать, REJECT |
| Timeout (300s) | Retry с backoff |

### Validation Errors

| Ошибка | Действие |
|--------|----------|
| Невалидный JSON | REJECT артикула, сохранить raw_response |
| Pydantic ValidationError | REJECT артикула, логировать детали |
| Неизвестный avito_item_id | Игнорировать строку, продолжить |
| Частичный ответ | WARNING, продолжить с тем что есть |

### Business Errors

| Ошибка | Действие |
|--------|----------|
| Нет объявлений | REJECT (no_avito_data) |
| Все без фото | REJECT (no_photos) |
| 0 оригиналов | REJECT (no_originals) |
| < 5 оригиналов | REJECT (insufficient_originals) |

---

## Risks / Trade-offs

### Risk 1: Нестабильность SiliconFlow API

- **Вероятность**: Средняя
- **Impact**: Высокий (блокирует обработку)
- **Mitigation**: 3 retry, exponential backoff, timeout 300s

### Risk 2: Неточная классификация модели

- **Вероятность**: Средняя
- **Impact**: Средний (пропуск подделок или ложные отклонения)
- **Mitigation**: Детальный промпт, temperature=0.2, SAVE_RAW_RESPONSE для анализа

### Risk 3: Большой размер запроса

- **Вероятность**: Низкая
- **Impact**: Средний (timeout, rate limit)
- **Mitigation**: Лимит 100 фото, равномерная выборка

### Trade-off: Скорость vs Качество

- **Выбор**: Качество (detail="high", temperature=0.2)
- **Причина**: Точность классификации важнее скорости
- **Компенсация**: Семафор=3 для параллельности

---

## Open Questions

1. **Нужен ли fallback провайдер?**
   - Текущее решение: нет (только SiliconFlow)
   - Если нужно — реализовать в отдельном change

2. **Как обрабатывать очень большие артикулы (>200 объявлений)?**
   - Текущее решение: берём первые 200, остальные not_processed
   - Можно добавить пагинацию в будущем

3. **Сохранять ли промежуточные результаты в БД?**
   - Текущее решение: только финальные результаты
   - raw_response для отладки (если SAVE_RAW_RESPONSE=true)
