# Agent1: Рефакторинг логики Reference Photos

> **Дата:** 2026-01-09
> **Статус:** Спецификация для реализации
> **Автор:** Claude + Stepan

---

## 1. Контекст и проблема

### 1.1 Что такое Reference Photos?

Reference photos — эталонные фотографии оригинальных запчастей, которые:
- Выбираются моделью Qwen из проанализированных объявлений
- Используются для сравнения с eBay в Agent 2
- Должны быть высокого качества (несжатые)
- Берутся ТОЛЬКО из оригинальных объявлений (is_original=true)

### 1.2 Текущая проблема

**Сейчас:**
- Модель выбирает reference_photos для ВСЕХ артикулов
- Даже для тех, у кого < 5 оригиналов (которые будут REJECT)
- Дедупликация по продавцу происходит ПОСЛЕ модели
- Тратятся токены на анализ дубликатов от одного продавца

**Должно быть:**
- Reference photos собираются ТОЛЬКО для артикулов с >= 5 оригиналами
- Дедупликация по продавцу происходит ДО модели (экономия токенов)
- Модель знает порог MIN_ORIGINAL_COUNT и сама решает нужны ли фото

---

## 2. Текущая логика (AS-IS)

### 2.1 Pipeline

```
1. prepare_images()         — загрузка фото
2. filter_by_keywords()     — убираем "б/у", "реплика"
3. deduplicate_by_hash()    — уровень 1 (хеш фото)
4. call_qwen_model()        ← много объявлений от одного продавца
5. process_classification():
   ├─ classify_listings()           — is_original для каждого
   ├─ detect_visual_duplicates()    — уровни 2,3,4 (включая по продавцу)
   ├─ select_reference_photos()     ← ВЫБОР ДО ПОДСЧЁТА
   ├─ calculate_min_price()
   └─ count_unique_originals()      ← ПОДСЧЁТ ПОСЛЕ ВЫБОРА
6. Проверка: insufficient_originals? → REJECT/SUCCESS
```

### 2.2 Проблемы текущей логики

| Проблема | Описание |
|----------|----------|
| Лишние токены | Модель анализирует дубликаты от одного продавца |
| Бесполезный выбор | Reference photos выбираются даже для REJECT |
| Неправильный порядок | Фото выбираются ДО подсчёта оригиналов |
| Fallback | Если модель вернула [], код всё равно найдёт фото |

---

## 3. Новая логика (TO-BE)

### 3.1 Новый Pipeline

```
1. prepare_images()           — загрузка фото
2. filter_by_keywords()       — убираем "б/у", "реплика"
3. deduplicate_by_hash()      — уровень 1 (хеш фото)
4. deduplicate_by_seller()    — НОВОЕ! ДО модели
   └─ seller_name + артикул → одно объявление (мин. цена)
5. call_qwen_model()          ← уже без дубликатов по продавцу
   └─ В промпте: MIN_ORIGINAL_COUNT=5
   └─ Модель САМА решает выбирать ли reference_photos
6. process_classification():
   ├─ classify_listings()
   ├─ detect_visual_duplicates()  — только уровни 2,4 (visual+text)
   ├─ count_unique_originals()    ← СНАЧАЛА
   ├─ calculate_min_price()
   └─ select_reference_photos()   ← ПОТОМ (если sufficient)
```

### 3.2 Логика выбора Reference Photos

```
┌─────────────────────────────────────────────────────────────────┐
│ МОДЕЛЬ ПОЛУЧАЕТ:                                                │
│ - Объявления (уже без дубликатов по продавцу)                  │
│ - MIN_ORIGINAL_COUNT = 5 в системном промпте                   │
│                                                                 │
│ МОДЕЛЬ ДЕЛАЕТ:                                                  │
│ 1. Классифицирует каждое: is_original, is_new, duplicate_of    │
│ 2. Считает уникальных оригиналов:                              │
│    (is_original=true AND duplicate_of=null)                    │
│ 3. Сравнивает с порогом:                                       │
│    ├─ >= 5 → выбирает 1-10 reference_photos из оригиналов     │
│    └─ < 5  → reference_photos = [] (пустой)                   │
│                                                                 │
│ POST-PROCESSING:                                                │
│ - Если insufficient_originals → НЕ используем reference_photos │
│ - Fallback отключён для insufficient случаев                   │
└─────────────────────────────────────────────────────────────────┘
```

---

## 4. Вопросы и ответы

### Q1: Что делать с объявлениями без seller_name?

**Ответ:** Считать каждое такое объявление уникальным (не группировать).

```python
key = listing.seller_name if listing.seller_name else listing.avito_item_id
```

### Q2: Нужно ли сохранять info о дубликатах по продавцу?

**Ответ:** Да, для аналитики добавить в `PreparedData`:
- `seller_duplicates: Dict[str, str]` — duplicate_id → original_id
- `seller_duplicates_count: int`

Также логировать количество отфильтрованных.

### Q3: Приоритет фильтров — правильный порядок?

**Ответ:** Да, текущий порядок правильный:
1. `filter_by_keywords` — сначала убираем явные подделки
2. `deduplicate_by_hash` — потом хеш-дубликаты
3. `deduplicate_by_seller` — потом по продавцу

Логика: сначала убираем "мусор", потом дедуплицируем "чистые" данные.

### Q4: Что если модель ошибётся в подсчёте?

**Ответ:** Это OK. Post-processing в classifier.py всё равно проверит и отклонит. Reference_photos просто не будут использованы. Небольшая потеря — модель потратила время на выбор фото, но это редкий случай.

### Q5: Почему дедупликация по продавцу ДО модели?

**Ответ:**
- Один продавец + один артикул = одна и та же запчасть
- Оставляем объявление с минимальной ценой (лучше для оценки рынка)
- Экономим токены модели — меньше объявлений в промпте
- Модель видит точное количество уникальных источников

---

## 5. Детальный план изменений

### 5.1 Файл: `src/stages/agent1/deduplication.py`

**Добавить новую функцию:**

```python
@dataclass
class SellerDeduplicationResult:
    """Результат дедупликации по продавцу."""
    originals: List[PreparedListing]      # Уникальные объявления
    duplicates: Dict[str, str]            # duplicate_id -> original_id
    duplicates_count: int                 # Количество отфильтрованных


def deduplicate_by_seller(
    listings: List[PreparedListing],
    smart_article: str,
) -> SellerDeduplicationResult:
    """@alg: agent-1/deduplicate-by-seller

    Дедупликация по продавцу ДО вызова модели.

    Логика:
    - Группируем по seller_name
    - Один продавец + один артикул = одна запчасть
    - Оставляем объявление с минимальной ценой
    - Остальные отбрасываем

    Объявления без seller_name считаются уникальными.

    Args:
        listings: Список объявлений после хеш-дедупликации
        smart_article: Артикул (для логирования)

    Returns:
        SellerDeduplicationResult с уникальными объявлениями
    """
    if not listings:
        return SellerDeduplicationResult([], {}, 0)

    # Группируем по продавцу
    seller_groups: Dict[str, List[PreparedListing]] = {}

    for listing in listings:
        # Без seller_name — каждое уникально
        key = listing.seller_name if listing.seller_name else f"__no_seller_{listing.avito_item_id}"
        seller_groups.setdefault(key, []).append(listing)

    originals: List[PreparedListing] = []
    duplicates: Dict[str, str] = {}

    for seller, group in seller_groups.items():
        if len(group) == 1:
            originals.append(group[0])
            continue

        # Сортируем по цене (минимальная первая)
        sorted_group = sorted(group, key=lambda x: (x.price, x.avito_item_id))

        # Первый — оригинал
        original = sorted_group[0]
        originals.append(original)

        # Остальные — дубликаты
        for dup in sorted_group[1:]:
            duplicates[dup.avito_item_id] = original.avito_item_id

    duplicates_count = len(duplicates)

    logger.info(
        f"Seller dedup {smart_article}: "
        f"{len(listings)} -> {len(originals)} объявлений, "
        f"{duplicates_count} дубликатов по продавцу"
    )

    return SellerDeduplicationResult(
        originals=originals,
        duplicates=duplicates,
        duplicates_count=duplicates_count,
    )
```

---

### 5.2 Файл: `src/stages/agent1/classifier.py`

**Изменения в функции `classify_article()`:**

```python
# После строки 147 (после deduplicate_by_hash):

# Шаг 2: Хеш-дедупликация (2.3)
dedup_result = deduplicate_by_hash(listings_for_dedup)

# Шаг 2.5: НОВОЕ! Дедупликация по продавцу (ДО модели)
from src.stages.agent1.deduplication import deduplicate_by_seller

seller_dedup_result = deduplicate_by_seller(
    listings=dedup_result.originals,
    smart_article=smart_article,
)

# Формируем PreparedData с учётом seller-дедупликации
prepared_data = PreparedData(
    smart_article=smart_article,
    listings_for_model=seller_dedup_result.originals,  # ИЗМЕНЕНО
    dedup_map=dedup_result,
    listings_no_photos=prepare_result.listings_no_photos,
    total_images=prepare_result.total_images,
    original_images=prepare_result.original_images,
    keyword_rejected=keyword_filter_result.reasons,
    keyword_rejected_listings=keyword_filter_result.rejected,
    seller_duplicates=seller_dedup_result.duplicates,           # НОВОЕ
    seller_duplicates_count=seller_dedup_result.duplicates_count,  # НОВОЕ
)
```

---

### 5.3 Файл: `src/models/agent1.py`

**Добавить поля в PreparedData:**

```python
@dataclass
class PreparedData:
    # ... существующие поля ...

    # НОВОЕ: Дедупликация по продавцу
    seller_duplicates: Dict[str, str] = field(default_factory=dict)
    seller_duplicates_count: int = 0
```

---

### 5.4 Файл: `src/stages/agent1/prompt.py`

**Изменить импорты:**

```python
from src.config import (
    AGENT1_MAX_REFERENCE_PHOTOS,
    AGENT1_MIN_REFERENCE_PHOTOS,
    AGENT1_MIN_ORIGINAL_COUNT,  # НОВОЕ
)
```

**Изменить функцию `_build_reference_photo_criteria()`:**

```python
def _build_reference_photo_criteria() -> str:
    """@alg: agent1-reasoning/reference-photo-criteria"""
    return f"""
## Эталонные фото

### ВАЖНО: Минимальный порог = {AGENT1_MIN_ORIGINAL_COUNT} уникальных оригиналов

После классификации ПОСЧИТАЙ уникальных оригиналов:
- is_original = true
- duplicate_of = null (не дубликат)

**Если уникальных оригиналов < {AGENT1_MIN_ORIGINAL_COUNT}:**
→ reference_photos = [] (пустой массив)
→ НЕ трать время на выбор фото
→ Артикул всё равно будет отклонён

**Если уникальных оригиналов >= {AGENT1_MIN_ORIGINAL_COUNT}:**
→ Выбери {AGENT1_MIN_REFERENCE_PHOTOS}-{AGENT1_MAX_REFERENCE_PHOTOS} лучших фото
→ ТОЛЬКО из оригиналов (is_original: true)

### Критерии качества фото:
1. Видно конструктив детали (не только коробка)
2. Резкость, хорошее освещение
3. Фото детали > фото коробки
4. Разные ракурсы

### Формат:
- {{"avito_item_id": "...", "image_order": N}}
- image_order начинается с 1
"""
```

---

### 5.5 Файл: `src/stages/agent1/processor.py`

**5.5.1 Убрать уровень 3 из `detect_visual_duplicates()`:**

Удалить строки 232-249 (блок с `seller_groups`):

```python
# УДАЛИТЬ ЭТОТ БЛОК:
# Уровень 3: Дубликаты по продавцу
# seller_groups: Dict[Tuple[str, str], List[str]] = defaultdict(list)
# for item_id, cl in classified.items():
#     ...
```

**5.5.2 Изменить порядок в `process_classification()`:**

```python
def process_classification(
    parse_result: ParseResult,
    prepared_data: PreparedData,
) -> ProcessingResult:
    """Полная обработка результатов классификации."""

    model_response = parse_result.model_response
    if model_response is None:
        raise ValueError("model_response is None")

    warnings = list(parse_result.warnings)

    # Шаг 1: Классификация
    classified = classify_listings(model_response, prepared_data)

    # Шаг 2: Визуальные дубликаты (уровни 2,4 — БЕЗ продавца)
    duplicate_groups, original_mapping = detect_visual_duplicates(
        classified, prepared_data, model_response
    )

    # Шаг 3: СНАЧАЛА подсчёт оригиналов
    avito_count, original_count, insufficient = count_unique_originals(
        classified, original_mapping
    )

    # Шаг 4: Минимальная цена
    min_price_rub = calculate_min_price(classified, original_mapping)

    # Шаг 5: ПОТОМ выбор фото (только если достаточно оригиналов)
    if not insufficient:
        reference_photos = select_reference_photos(
            model_response, prepared_data, classified
        )
    else:
        reference_photos = []
        logger.info(
            f"Skipping reference_photos: insufficient_originals "
            f"(count={original_count}, min={AGENT1_MIN_ORIGINAL_COUNT})"
        )

    # ... остальной код без изменений ...
```

**5.5.3 Отключить fallback в `select_reference_photos()`:**

```python
def select_reference_photos(...) -> List[bytes]:
    # ... существующий код выбора фото ...

    # ИЗМЕНИТЬ fallback:
    if not reference_photos:
        # НЕ делаем fallback — модель специально вернула пустой массив
        # (либо оригиналов < MIN_ORIGINAL_COUNT, либо нет валидных фото)
        logger.info(
            "No reference_photos from model "
            "(expected for insufficient_originals or no valid photos)"
        )
        # Убираем весь блок с fallback

    return reference_photos
```

---

## 6. Конфигурация

### Файл: `src/config.py`

Существующие параметры (без изменений):

```python
AGENT1_MIN_ORIGINAL_COUNT: int = 5   # Минимум оригиналов для успеха
AGENT1_MIN_REFERENCE_PHOTOS: int = 1  # Минимум фото в reference
AGENT1_MAX_REFERENCE_PHOTOS: int = 10 # Максимум фото в reference
```

---

## 7. Тестирование

### 7.1 Сценарии для проверки

| Сценарий | Ожидаемый результат |
|----------|---------------------|
| 10 объявлений от 10 продавцов, 6 оригиналов | SUCCESS, reference_photos выбраны |
| 10 объявлений от 2 продавцов (5+5), 6 оригиналов | После seller-dedup: 2 объявления → модель видит 2 → reference_photos = [] |
| 5 объявлений, 5 оригиналов | SUCCESS, reference_photos выбраны |
| 5 объявлений, 4 оригинала | REJECT, reference_photos = [] |
| 3 объявления от одного продавца | После seller-dedup: 1 объявление |
| Объявления без seller_name | Каждое считается уникальным |

### 7.2 Команды для тестирования

```bash
# Запуск на тестовых данных
python -m src.stages.agent1.runner --article "TEST123" --debug

# Проверка логов
grep "Seller dedup" logs/agent1.log
grep "Skipping reference_photos" logs/agent1.log
```

---

## 8. Миграция и обратная совместимость

### 8.1 Изменения в БД

Не требуются. Поля `seller_duplicates` хранятся только в памяти (PreparedData).

### 8.2 Обратная совместимость

- Новая логика активируется сразу после деплоя
- Старые результаты в БД остаются валидными
- Можно откатить через git revert

---

## 9. Чеклист реализации

- [ ] `deduplication.py` — добавить `deduplicate_by_seller()`
- [ ] `models/agent1.py` — добавить поля в `PreparedData`
- [ ] `classifier.py` — вызов `deduplicate_by_seller()` перед моделью
- [ ] `prompt.py` — добавить `MIN_ORIGINAL_COUNT` в промпт
- [ ] `processor.py` — изменить порядок (count → select)
- [ ] `processor.py` — убрать уровень 3 из `detect_visual_duplicates()`
- [ ] `processor.py` — отключить fallback в `select_reference_photos()`
- [ ] Тестирование на реальных данных
- [ ] Обновить `algorithms.yaml` (если нужно)

---

## 10. Связанные файлы

| Файл | Роль |
|------|------|
| `src/stages/agent1/classifier.py` | Точка входа Agent 1 |
| `src/stages/agent1/deduplication.py` | Хеш-дедупликация (+ новая seller-dedup) |
| `src/stages/agent1/prompt.py` | Формирование промпта для модели |
| `src/stages/agent1/processor.py` | Обработка результатов модели |
| `src/stages/agent1/storage.py` | Сохранение в БД |
| `src/models/agent1.py` | Dataclasses (PreparedData, etc.) |
| `src/config.py` | Конфигурация (MIN_ORIGINAL_COUNT) |
