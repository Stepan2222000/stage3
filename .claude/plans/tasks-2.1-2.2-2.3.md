# План реализации: Tasks 2.1, 2.2, 2.3

**PACK:** pack-agent1-classify
**Волна:** 2 (Agent 1 — Фильтрация объявлений)
**Дата создания плана:** 2026-01-08

---

## Обзор задач

| Task | Шаг | Название | Тип |
|------|-----|----------|-----|
| 2.1 | agent-1/start | Точка входа Agent 1 | start |
| 2.2 | agent-1/prepare-images | Подготовка изображений для модели | decision |
| 2.2 | agent-1/exit-no-photos | EXIT: Все объявления без фото | exit |
| 2.3 | agent-1/deduplicate-by-hash | Дедупликация по хешу изображения | process |

**Цель:** Подготовка данных (фото и метаданные) для отправки в модель Qwen. Дедупликация по хешу ДО модели для экономии токенов.

---

## Архитектура

### Структура файлов (создать)

```
src/stages/agent1/
├── __init__.py           # Экспорт публичного API
├── agent.py              # Главный класс Agent1 (точка входа)
├── image_preparer.py     # Подготовка изображений (2.2)
└── hash_deduplicator.py  # Дедупликация по хешу (2.3)
```

### Зависимости

- `src/models/base.py` — базовые модели (Listing, Image, ArticleResult)
- `src/models/agent1.py` — модели Agent 1 (ProcessedImage, PreparedListing, DeduplicationMap, PreparedData)
- `src/stages/currency.py` — конвертация валюты (для будущих шагов)
- `src/config.py` — конфигурация БД

---

## Task 2.1: Точка входа Agent 1

### Описание (из YAML)

```
Точка входа Agent 1.
Принимает Dict[smart_article] → ArticleResult.
Семафор: 3 артикула параллельно.
```

### Документация (docs)

- **agent1-input-format:** Входной формат Dict[smart_article] → ArticleResult
- **siliconflow-api:** API для Qwen2.5-VL-7B
- **agent1-config:** Конфигурация лимитов и параметров
- **agent1-architecture:** Структура кода и логирование

### Спецификация реализации

**Файл:** `src/stages/agent1/agent.py`

**Класс:** `Agent1`

**Сигнатура:**
```python
async def process_batch(
    self,
    data: Dict[str, ArticleResult]
) -> Dict[str, Agent1Result]:
    """@alg: agent-1/start

    Точка входа Agent 1.
    Обрабатывает пакет артикулов с ограничением параллелизма.

    Args:
        data: Dict[smart_article] → ArticleResult от Avito Parser

    Returns:
        Dict[smart_article] → Agent1Result (результат классификации)
    """
```

**Алгоритм:**

1. Инициализировать семафор (asyncio.Semaphore, размер из конфига AGENT1_SEMAPHORE=3)
2. Для каждого артикула создать корутину `_process_article()`
3. Запустить все корутины через `asyncio.gather()` с семафором
4. Собрать результаты в словарь
5. Вернуть Dict[smart_article] → Agent1Result

**Обработка ошибок:**

- Ошибка одного артикула НЕ останавливает остальные
- Ошибочные артикулы возвращают Agent1Result с status="error"
- Логирование в консоль + БД

### Конфигурация (добавить в config.py)

```python
# Agent 1 Configuration
AGENT1_SEMAPHORE = 3  # Глобальный семафор на весь процесс

# Лимиты
AGENT1_MAX_IMAGES_PER_CALL = 100
AGENT1_MAX_LISTINGS_PER_CALL = 200
AGENT1_MAX_IMAGES_PER_LISTING = 5

# Эталонные фото
AGENT1_MIN_REFERENCE_PHOTOS = 1
AGENT1_MAX_REFERENCE_PHOTOS = 10

# Пороги
MIN_ORIGINAL_COUNT = 5

# API
SILICONFLOW_API_KEY = "sk-..."  # Из env
SILICONFLOW_BASE_URL = "https://api.siliconflow.com/v1"
AGENT1_MODEL = "Qwen/Qwen2.5-VL-7B-Instruct"

# Retry
AGENT1_RETRY_COUNT = 3
AGENT1_RETRY_BASE_DELAY = 5
AGENT1_DB_RETRY_COUNT = 3
AGENT1_DB_RETRY_BASE_DELAY = 1

# Логирование
AGENT1_SAVE_RAW_RESPONSE = True
```

---

## Task 2.2: Подготовка изображений для модели

### Описание (из YAML)

```
Подготовка фото для отправки в модель.

Лимиты (в конфиге):
- MAX_IMAGES_PER_CALL: 100 фото за вызов
- MAX_LISTINGS_PER_CALL: 200 объявлений
- MAX_IMAGES_PER_LISTING: 5 фото на объявление

Алгоритм равномерной выборки:
1. Сортируем объявления: НОВЫЕ в приоритете (по дате размещения)
2. Берём по 1 фото (первое) от каждого объявления
3. Если осталось место — добиваем остальными

Уточнение по сортировке:
- "Новые" = недавно ДОБАВЛЕННЫЕ объявления (по дате размещения)
- is_new (б/у vs новое состояние) определяет модель позже
- Приоритет свежих объявлений — актуальнее данные

Объявления БЕЗ фото:
- Автоматически помечаются как подделка
- Причина: "невозможно проверить без фото"

Граничные случаи:
- ВСЕ объявления без фото → REJECT "no_photos" (нет смысла вызывать модель)
- Объявления с 1 фото → работаем с тем что есть (ограничение данных, не системы)

Загрузка:
- Из БД (бинарные данные) → Base64
- Фото хранятся in-memory для переиспользования в select-reference-photos (2.14)
```

### Документация (docs)

- **siliconflow-vision:** Формат изображений для API (Base64, detail="high")

### Спецификация реализации

**Файл:** `src/stages/agent1/image_preparer.py`

**Класс:** `ImagePreparer`

**Сигнатура:**
```python
def prepare_images(
    self,
    article_result: ArticleResult,
    max_images: int = 100,
    max_listings: int = 200,
    max_per_listing: int = 5
) -> Tuple[List[PreparedListing], List[str], Dict[str, bytes]]:
    """@alg: agent-1/prepare-images

    Подготовка фото для отправки в модель.

    Args:
        article_result: Данные артикула от Avito Parser
        max_images: MAX_IMAGES_PER_CALL (100)
        max_listings: MAX_LISTINGS_PER_CALL (200)
        max_per_listing: MAX_IMAGES_PER_LISTING (5)

    Returns:
        Tuple[
            prepared_listings: List[PreparedListing] — объявления с фото (Base64)
            no_photo_ids: List[str] — avito_item_id без фото (помечены как подделки)
            photo_cache: Dict[key, bytes] — кэш бинарных фото для select-reference-photos (2.14)
        ]

    Raises:
        NoPhotosError: Если ВСЕ объявления без фото (REJECT "no_photos")
    """
```

**Алгоритм:**

1. **Разделение объявлений:**
   - С фото → candidates_with_photos
   - Без фото → no_photo_ids (помечаем is_fake_no_photos=True)

2. **Проверка граничного случая:**
   - Если candidates_with_photos пустой → raise NoPhotosError("no_photos")

3. **Сортировка по свежести:**
   - Сортируем candidates_with_photos по дате размещения (самые свежие первыми)
   - Примечание: у объявлений нет поля created_at из Avito — сортировка по порядку в ArticleResult (первые = более новые по логике Avito Parser)

4. **Применение лимитов:**
   - Обрезаем до max_listings объявлений

5. **Равномерная выборка фото:**
   - Первый проход: по 1 первому фото от каждого объявления
   - Счётчик total_images
   - Если total_images < max_images:
     - Второй проход: добавляем оставшиеся фото (до max_per_listing)
     - Пока total_images < max_images

6. **Конвертация в Base64:**
   - Для каждого Image.image_data → base64.b64encode().decode('utf-8')
   - Создаём ProcessedImage с base64_data

7. **Кэширование для 2.14:**
   - Сохраняем бинарные данные в photo_cache
   - Ключ: "{avito_item_id}_{image_order}"
   - Значение: bytes (сырые данные)

8. **Создание PreparedListing:**
   - Для каждого объявления с фото создаём PreparedListing
   - Метод PreparedListing.from_listing()

9. **Возврат результата:**
   - (prepared_listings, no_photo_ids, photo_cache)

### Исключение NoPhotosError

**Файл:** `src/stages/agent1/__init__.py`

```python
class NoPhotosError(Exception):
    """@alg: agent-1/exit-no-photos

    REJECT артикула с причиной "no_photos".
    Все объявления без фото — невозможно классифицировать.
    """
    pass
```

### Формат Base64 для SiliconFlow

```python
def _encode_image(self, image_data: bytes) -> str:
    """Кодирование изображения в Base64 для SiliconFlow API."""
    import base64
    encoded = base64.b64encode(image_data).decode('utf-8')
    # Формат для API: "data:image/jpeg;base64,{base64_string}"
    return f"data:image/jpeg;base64,{encoded}"
```

---

## Task 2.2 (exit): EXIT — Все объявления без фото

### Описание (из YAML)

```
REJECT артикула с причиной "no_photos".

Нет смысла вызывать модель — невозможно классифицировать
без визуальных данных.

Это НЕ останавливает пакет — только текущий артикул.
```

### Спецификация реализации

Реализуется как исключение NoPhotosError (см. выше).

**Обработка в Agent1.process_batch():**

```python
try:
    prepared, no_photos, cache = self.image_preparer.prepare_images(article_result)
except NoPhotosError:
    # REJECT артикула
    return Agent1Result(
        smart_article=article_result.articulum,
        status="rejected",
        reject_reason="no_photos",
        message="Все объявления без фото — невозможно классифицировать"
    )
```

---

## Task 2.3: Дедупликация по хешу изображения

### Описание (из YAML)

```
Уровень 1 дедупликации: точные дубликаты по хешу.

Цель этапа:
- ФИЗИЧЕСКАЯ ФИЛЬТРАЦИЯ ДО модели
- Дубликаты НЕ отправляются в модель → экономия токенов
- Сохраняем связи для итогового подсчёта

Источник хеша:
- SHA256 хеш УЖЕ вычислен в Avito Parser
- Хранится в БД, НЕ вычисляем заново

Алгоритм:
1. Группируем объявления по хешам их фото
2. Если у двух объявлений одинаковый хеш — дубликаты
3. Из группы берём одно (с минимальной ценой)
4. Остальные НЕ отправляются в модель

Хранение связей дубликатов:
- dict в памяти (duplicate_id → original_id)
- Передаётся в detect-visual-duplicates (2.13) как параметр
- В БД сохраняем только итоговый результат (в 2.17)
- Промежуточные данные живут только во время обработки артикула

Преимущества:
- Выполняется ДО вызова модели (программно, быстро, бесплатно)
- Экономит токены модели
- Связи сохраняются для честной статистики
```

### Спецификация реализации

**Файл:** `src/stages/agent1/hash_deduplicator.py`

**Класс:** `HashDeduplicator`

**Сигнатура:**
```python
def deduplicate(
    self,
    listings: List[PreparedListing]
) -> DeduplicationMap:
    """@alg: agent-1/deduplicate-by-hash

    Уровень 1 дедупликации: точные дубликаты по хешу.

    Args:
        listings: Подготовленные объявления (после prepare-images)

    Returns:
        DeduplicationMap:
            - originals: List[PreparedListing] — уникальные для отправки в модель
            - duplicates: Dict[str, str] — duplicate_id → original_id
            - total_before: int — всего до дедупликации
            - total_after: int — осталось после дедупликации
    """
```

**Алгоритм:**

1. **Создание словаря хешей:**
   ```
   hash_groups: Dict[str, List[PreparedListing]] = defaultdict(list)
   ```

2. **Группировка по хешам:**
   - Для каждого listing:
     - Для каждого image в listing.images:
       - hash_groups[image.image_hash].append(listing)

3. **Дедупликация внутри групп:**
   - Для каждой группы с len > 1:
     - Сортируем по цене (min first)
     - Первый = оригинал (минимальная цена)
     - Остальные = дубликаты
     - Записываем в duplicates: duplicate_id → original_id

4. **Формирование списка уникальных:**
   - originals = все листинги, которые НЕ в duplicates.keys()

5. **Статистика:**
   - total_before = len(listings)
   - total_after = len(originals)

6. **Возврат DeduplicationMap**

### Важные уточнения

**Уровень дедупликации — по объявлениям, не по фото:**

- Если ЛЮБОЕ фото объявления A совпадает с ЛЮБЫМ фото объявления B по хешу → объявления дубликаты
- Оригинал = объявление с минимальной ценой в группе
- Все фото оригинала отправляются в модель

**Транзитивность дубликатов:**

- Если A дубликат B, и B дубликат C → A и C тоже дубликаты
- Строим граф связей и выбираем одного оригинала

**Пример:**

```
Объявление A: хеши [h1, h2], цена 5000
Объявление B: хеши [h1, h3], цена 4000  ← оригинал (min price)
Объявление C: хеши [h2, h4], цена 6000

Группа по h1: [A, B] → оригинал B (цена 4000)
Группа по h2: [A, C] → уже знаем A дубликат B
                       → C тоже связан с A → C дубликат B

Результат:
- originals: [B]
- duplicates: {A: B, C: B}
```

---

## Поток данных

```
ArticleResult (от Avito Parser)
     │
     ▼
┌─────────────────────────┐
│ agent-1/start (2.1)     │
│ - Создать семафор       │
│ - Запустить обработку   │
└──────────┬──────────────┘
           │
           ▼
┌─────────────────────────┐
│ agent-1/prepare-images  │
│ (2.2)                   │
│ - Разделить ±фото       │
│ - Сортировка по свежести│
│ - Лимиты                │
│ - Base64 encoding       │
│ - Кэш для 2.14          │
└──────────┬──────────────┘
           │
    ┌──────┴──────┐
    │             │
    ▼             ▼
┌───────┐    ┌────────────────────┐
│ exit- │    │ deduplicate-by-hash│
│ no-   │    │ (2.3)              │
│ photos│    │ - Группировка      │
│       │    │ - Выбор оригинала  │
│REJECT │    │ - Связи дубликатов │
└───────┘    └────────┬───────────┘
                      │
                      ▼
              PreparedData
              (для agent1-reasoning)
```

---

## Модели данных

### Используемые модели (уже существуют)

**src/models/base.py:**
- `Image` — изображение (image_order, image_data, image_hash)
- `Listing` — объявление Avito
- `ArticleResult` — результат от Avito Parser

**src/models/agent1.py:**
- `ProcessedImage` — изображение с Base64
- `PreparedListing` — объявление для модели
- `DeduplicationMap` — результат хеш-дедупликации
- `PreparedData` — данные готовые для agent1-reasoning

### Новые модели (создать)

**src/models/agent1.py** (дополнить):

```python
@dataclass
class Agent1Result:
    """Результат обработки артикула Agent 1."""
    smart_article: str
    status: str  # "success" | "rejected" | "error"
    reject_reason: Optional[str] = None  # "no_photos", "insufficient_originals", etc.
    message: Optional[str] = None

    # Статистика
    avito_count: int = 0           # Сколько объявлений получено
    processed_count: int = 0        # Сколько обработано моделью
    original_count: int = 0         # Уникальных оригиналов после дедупликации
    duplicate_groups: int = 0       # Количество групп дубликатов

    # Результаты (для успешных)
    min_price_rub: Optional[int] = None    # Минимальная цена Avito (RUB)
    min_price_usd: Optional[Decimal] = None  # После конвертации
    reference_photos: List[bytes] = field(default_factory=list)  # Эталонные фото

    # Детали (для отладки)
    raw_response: Optional[str] = None     # Сырой ответ модели
    incomplete_response: bool = False       # Частичный ответ модели
    processing_time_ms: int = 0
```

---

## Граничные случаи

| Случай | Действие | Где обрабатывается |
|--------|----------|-------------------|
| Все объявления без фото | REJECT "no_photos" | 2.2 prepare-images |
| Объявления с 1 фото | Работаем с тем что есть | 2.2 prepare-images |
| Все объявления = хеш-дубликаты одного | Один оригинал идёт в модель | 2.3 deduplicate-by-hash |
| Превышение лимита фото | Обрезаем до MAX_IMAGES_PER_CALL | 2.2 prepare-images |
| Превышение лимита объявлений | Обрезаем до MAX_LISTINGS_PER_CALL | 2.2 prepare-images |
| Пустой ArticleResult (нет listings) | REJECT "no_listings" | 2.1 start |

---

## Логирование

### Консоль (краткий прогресс)

```
[Agent1] Processing article=90919-01210, listings=15
[Agent1] prepare-images: with_photos=12, no_photos=3, total_images=48
[Agent1] deduplicate-by-hash: before=12, after=8, duplicates=4
[Agent1] REJECT article=90919-01210: no_photos
```

### БД (полная история)

Таблица: `agent1_log` (создать при необходимости)

| Поле | Тип | Описание |
|------|-----|----------|
| id | SERIAL | PK |
| session_id | INT | ID сессии |
| smart_article | VARCHAR | Артикул |
| step | VARCHAR | Шаг (start, prepare-images, deduplicate-by-hash) |
| status | VARCHAR | success/error/reject |
| details | JSONB | Детали шага |
| created_at | TIMESTAMP | Время |

---

## Порядок реализации

### Шаг 1: Конфигурация

1. Добавить в `src/config.py` константы Agent 1 (см. раздел Конфигурация)
2. Добавить env переменную SILICONFLOW_API_KEY

### Шаг 2: Модели

1. Дополнить `src/models/agent1.py`:
   - Добавить `Agent1Result`
   - Проверить что существующие модели актуальны

### Шаг 3: Исключения

1. Создать `src/stages/agent1/__init__.py`:
   - Определить `NoPhotosError`
   - Экспортировать публичный API

### Шаг 4: ImagePreparer (2.2)

1. Создать `src/stages/agent1/image_preparer.py`
2. Реализовать `ImagePreparer.prepare_images()`
3. Маркер: `@alg: agent-1/prepare-images`

### Шаг 5: HashDeduplicator (2.3)

1. Создать `src/stages/agent1/hash_deduplicator.py`
2. Реализовать `HashDeduplicator.deduplicate()`
3. Маркер: `@alg: agent-1/deduplicate-by-hash`

### Шаг 6: Agent1 (2.1)

1. Создать `src/stages/agent1/agent.py`
2. Реализовать `Agent1.process_batch()`
3. Интегрировать ImagePreparer и HashDeduplicator
4. Маркер: `@alg: agent-1/start`

### Шаг 7: Тестирование

1. Запустить через runner с тестовыми данными
2. Проверить все граничные случаи
3. Проверить логирование

---

## Зависимости от будущих задач

Tasks 2.1-2.3 готовят данные для:
- **2.4-2.8** (agent1-reasoning) — формирование промпта
- **2.9** (call-qwen-model) — вызов SiliconFlow API
- **2.14** (select-reference-photos) — использует photo_cache из 2.2

Поле `photo_cache` из 2.2 должно сохраняться до шага 2.14.

---

## Валидация Pydantic

Для будущих задач (2.10) понадобится валидация ответа модели:

```python
from pydantic import BaseModel, Field, Extra

class ListingClassification(BaseModel):
    avito_item_id: str
    is_original: bool
    is_new: bool
    reason: str
    duplicate_of: Optional[str] = None

    class Config:
        extra = Extra.forbid  # Лишние поля = WARNING

class Agent1ModelResponse(BaseModel):
    listings: List[ListingClassification]
    reference_photos: List[ReferencePhoto]
```

---

## Critical Files for Implementation

- `src/stages/agent1/agent.py` — Главный класс Agent1 с точкой входа (2.1)
- `src/stages/agent1/image_preparer.py` — Подготовка изображений (2.2)
- `src/stages/agent1/hash_deduplicator.py` — Хеш-дедупликация (2.3)
- `src/models/agent1.py` — Модели данных (дополнить Agent1Result)
- `src/config.py` — Конфигурация Agent 1 (добавить константы)
