# Отчёт валидации Wave 3 (web-search)

**Дата проверки:** 2026-01-16
**Модуль:** `src/stages/web_search/`
**Task'и:** 3.1 — 3.22
**Метод:** 4 параллельных субагента code-validator + ручная верификация

---

## Сводка

| Критичность | Количество |
|-------------|:----------:|
| 🔴 Критические | 2 |
| 🟠 Высокие | 5 |
| 🟡 Средние | 5 |
| 🔵 Низкие | 2 |
| **Всего** | **14** |

---

## 🔴 КРИТИЧЕСКИЕ ПРОБЛЕМЫ

### Проблема 1: Нет защиты от параллельной обработки (Race Condition)

**Статус проверки:** ✅ подтверждено (в коде нет `status='processing'` и атомарного lock).

**Файл:** `src/stages/web_search/search.py`, строки 93-126

**Как сейчас работает:**

Когда вызывается функция `search_web()`, она проверяет только статус `done`:

```python
# search.py:110-126
existing = await get_web_search_result(smart_article)
if existing and existing.get("status") == "done":
    logger.info(f"ПРОПУСК {smart_article}: уже обработан")
    return WebSearchResult(...)
```

После этой проверки функция сразу начинает работу — вызывает Serper API, тратит деньги на запросы.

**Что происходит при параллельном запуске:**

1. Процесс A вызывает `search_web("ARTICLE-123")`
2. Процесс A проверяет статус → статус `null` (не "done")
3. Процесс A начинает работу (вызывает Serper)
4. Процесс B вызывает `search_web("ARTICLE-123")` В ЭТО ЖЕ ВРЕМЯ
5. Процесс B проверяет статус → статус ВСЁ ЕЩЁ `null` (A ещё не завершил)
6. Процесс B тоже начинает работу (вызывает Serper ПОВТОРНО)
7. Оба процесса делают одинаковую работу, тратят деньги дважды

**Как должно работать:**

Перед началом работы нужно АТОМАРНО:
1. Проверить, не обрабатывает ли кто-то этот артикул (`status='processing'`)
2. Если да — вернуть ошибку "already_processing"
3. Если нет — установить `status='processing'` и начать работу

Это можно сделать одним SQL запросом:
```sql
INSERT INTO web_search_results (smart_article, status)
VALUES ($1, 'processing')
ON CONFLICT (smart_article)
DO UPDATE SET status = 'processing'
WHERE web_search_results.status IS NULL OR web_search_results.status != 'processing'
RETURNING *;
```

Если запрос ничего не вернул — значит артикул уже обрабатывается.

**Последствия проблемы:**
- Двойной расход денег на Serper API ($0.001 за запрос)
- Двойной расход денег на Scrapfly API ($0.0005 за запрос)
- Возможная несогласованность данных в БД
- При большом количестве параллельных процессов — многократный перерасход

---

### Проблема 2: YAML содержит ложную информацию о реализации

**Статус проверки:** ✅ подтверждено (шаг помечен `full/verified`, но логики в коде нет).

**Файл:** `.claude/our/algorithms.yaml`, строки 2379-2394

**Как сейчас в YAML:**

```yaml
web-search-check-processing-status:
  task: '3.1'
  impl_status: full      # ← ЛОЖЬ!
  verified: true         # ← ЛОЖЬ!
  description: |
    Защита от race condition — два процесса на один артикул.
    Проверка: есть ли запись с status='processing'?
    - ДА → пропускаем
    - НЕТ → устанавливаем status='processing' и продолжаем
```

**Что в коде:**

Этот шаг **НЕ РЕАЛИЗОВАН**. В коде нет:
- Проверки `status='processing'`
- Установки `status='processing'`
- Exit `web-search-exit-already-processing`

**Почему это критично:**

YAML — это источник правды о состоянии системы. Если там написано `impl_status: full` и `verified: true`, разработчик считает что функционал работает. Но он не работает!

Это нарушает доверие к спецификации и может привести к тому, что баг не будет обнаружен.

**Как должно быть:**

```yaml
web-search-check-processing-status:
  impl_status: none      # или partial
  verified: false
```

---

## 🟠 ВЫСОКИЕ ПРОБЛЕМЫ

### Проблема 3: is_oem от AI игнорируется вопреки спецификации

**Статус проверки:** ✅ подтверждено (спецификация требует is_oem=true, код его игнорирует).

**Файл:** `src/stages/web_search/data_validator.py`, строки 246-257

**Что написано в YAML (спецификация):**

```yaml
# algorithms.yaml, строки 2904-2907
is_oem COERCION:
- is_oem = null/unknown/missing → coerce в false
- Логика: AI не уверен = не OEM = риск = не берём цену
- is_oem = false → цена невалидна
```

И далее:
```yaml
# строка 2967
Валидная цена: is_oem=true, brand в OEM_BRANDS, в границах
```

**Что в коде:**

```python
# data_validator.py:246-257
# REQ-4.2: brand в OEM_BRANDS (гибкое сравнение)
# Если бренд прошёл проверку — is_oem от AI игнорируется (AI может ошибаться)
if not is_brand_oem(result.brand):
    return ValidatedPrice(
        ...
        validation_reason="brand_not_oem",
    )
```

Комментарий прямо говорит: **"is_oem от AI игнорируется"**.

**Пример расхождения:**

AI анализирует страницу и возвращает:
```json
{
  "price": 150.00,
  "currency": "USD",
  "brand": "VAG",
  "is_oem": false  // AI считает что это НЕ оригинал!
}
```

По YAML: `is_oem=false → цена невалидна` — цену НЕ должны принять.

По коду: бренд "VAG" есть в OEM_BRANDS → цену ПРИНИМАЮТ как валидную!

**Последствия:**
- Принимаются цены товаров, которые AI определил как не-оригинальные
- Возможны ошибки в ценообразовании

**Решение:**

Нужно определиться:
1. Либо добавить проверку `is_oem` в код (как в спецификации)
2. Либо обновить YAML, убрав требование `is_oem=true`

---

### Проблема 4: API ключи хранятся в коде

**Статус проверки:** ✅ подтверждено (ключи присутствуют в `src/config.py`).

**Файл:** `src/config.py`, строки 207, 277, 1494

**Как сейчас:**

```python
# config.py:207
VLM_API_KEY: str = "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"

# config.py:277 (примерно)
SERPER_API_KEY: str = "8793c058bbb23f3d7083d4bb5a7b517daa7af812"

# config.py:1494 (примерно)
SCRAPFLY_API_KEY: str = "scp-live-85c9a80817ea44dab6f853aa2d9cdf86"
```

**Почему это плохо:**

1. Если код попадёт в публичный репозиторий — ключи утекут
2. Нельзя использовать разные ключи для dev/staging/prod
3. При смене ключа нужно менять код и деплоить
4. Ключи остаются в git history навсегда

**Как должно быть:**

```python
import os

VLM_API_KEY = os.environ.get("VLM_API_KEY")
SERPER_API_KEY = os.environ.get("SERPER_API_KEY")
SCRAPFLY_API_KEY = os.environ.get("SCRAPFLY_API_KEY")

if not VLM_API_KEY:
    raise ValueError("VLM_API_KEY environment variable is required")
```

---

### Проблема 5: Запрос в Serper формируется без кавычек

**Статус проверки:** ✅ подтверждено (в коде без кавычек, в спецификации/докстринге — с кавычками).

**Файл:** `src/stages/web_search/serper_client.py`, строки 56-66

**Что написано в документации (docstring):**

```python
async def search_price_serper(article: str) -> SerperSearchResult:
    """@alg: web-search/search-price-serper

    Поиск цены OEM через Serper.
    Запрос: '"{article}" OEM price buy in usa'  # ← С КАВЫЧКАМИ!
    """
```

**Что делает код:**

```python
normalized = re.sub(r"[^\w\s-]", " ", article)
normalized = re.sub(r"\s+", " ", normalized).strip()
query = f'{normalized} OEM price buy in usa'  # ← БЕЗ КАВЫЧЕК!
```

**Разница:**

| Артикул | С кавычками (по документации) | Без кавычек (реально) |
|---------|-------------------------------|----------------------|
| ABC-123 | `"ABC 123" OEM price buy in usa` | `ABC 123 OEM price buy in usa` |

**Почему это важно:**

В Google поиске кавычки означают **точное совпадение фразы**:
- `"ABC 123"` — ищет страницы где "ABC" и "123" идут рядом
- `ABC 123` — ищет страницы где есть "ABC" ИЛИ "123" где угодно

Без кавычек поиск находит больше "мусора" и меньше релевантных результатов.

**Решение:**

```python
query = f'"{normalized}" OEM price buy in usa'
```

---

### Проблема 6: Потеря данных при прерывании между Serper и Scrapfly

**Статус проверки:** ✅ подтверждено (snippet-weights сохраняются только в памяти; при recovery теряются).

**Файл:** `src/stages/web_search/search.py`, строки 550-605

**Как работает full_web_search:**

```python
async def full_web_search(...):
    # Шаг 1: Serper поиск → возвращает extracted_weights (веса из snippet'ов)
    result = await search_web(smart_article, search_price, search_weight)

    # extracted_weights хранятся ТОЛЬКО в памяти (в result)!

    # Если программа упадёт здесь — extracted_weights потеряны!

    # Шаг 2: Scrapfly скрейпинг
    final_result = await run_scrapfly_pipeline(
        ...,
        snippet_weights=result.extracted_weights,  # передаём из памяти
    )
```

**Сценарий потери данных:**

1. `search_web()` отработал успешно
2. Извлёк вес "2.5 kg" из snippet'а одного из результатов
3. Сохранил URL в `pending_urls` (в БД)
4. **Программа упала** (Ctrl+C, ошибка, OOM)
5. При следующем запуске:
   - Код видит `pending_urls` в БД → режим восстановления
   - Загружает URL из БД
   - Но `extracted_weights` **НЕ загружается** — он был только в памяти!
6. Веса потеряны, нужно заново скрейпить

**Почему это плохо:**

- `extracted_weights` — это веса извлечённые ИЗ SNIPPET'ов бесплатно (без Scrapfly)
- При потере придётся снова вызывать Scrapfly для получения веса
- Это дополнительные расходы и время

**Решение:**

Сохранять `extracted_weights` в БД вместе с `pending_urls` (например, в JSON поле или отдельной таблице).

---

### Проблема 7: Нет retry при ошибках БД

**Статус проверки:** ✅ подтверждено (retry нет; принцип error_persistence требует retry для ошибок БД).

**Файл:** `src/stages/web_search/results_storage.py`, строки 39-100

**Как сейчас:**

```python
async def save_scrapfly_result_atomic(smart_article: str, result: ScrapflyResult) -> None:
    pool = await _get_pool()

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(...)  # Если здесь ошибка — транзакция откатывается
            await conn.execute(...)  # и функция падает с исключением
```

**Какие ошибки возможны:**

- Временный сетевой сбой между приложением и PostgreSQL
- Deadlock (редко, но возможно при конкурентных UPDATE)
- Connection reset при долгой неактивности pool'а
- PostgreSQL перезапустился

**Что происходит при ошибке:**

1. Транзакция откатывается
2. Исключение пробрасывается вверх
3. Весь pipeline падает
4. URL остаётся в `pending_urls`
5. При следующем запуске — обработка с начала

**Как должно быть:**

```python
async def save_scrapfly_result_atomic(...) -> None:
    for attempt in range(3):
        try:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(...)
                    await conn.execute(...)
            return  # Успех — выходим
        except (asyncpg.ConnectionDoesNotExistError,
                asyncpg.InterfaceError,
                asyncpg.DeadlockDetectedError) as e:
            if attempt < 2:
                await asyncio.sleep(1 * (attempt + 1))
                continue
            raise
```

---

## 🟡 СРЕДНИЕ ПРОБЛЕМЫ

### Проблема 8: Три независимых connection pool к одной БД

**Статус проверки:** ✅ подтверждено (в `pending.py`, `results_storage.py`, `storage.py` разные pool).

**Файлы:**
- `src/stages/web_search/pending.py`, строка 16
- `src/stages/web_search/results_storage.py`, строка 28
- `src/stages/web_search/storage.py`, строка 16

**Как сейчас:**

Каждый из трёх файлов создаёт СВОЙ глобальный pool:

```python
# pending.py:16
_pool: Optional[asyncpg.Pool] = None

async def _get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(**VALIDATION_INFO.to_dict())
    return _pool
```

То же самое в `results_storage.py` и `storage.py`.

**Что получается:**

При работе модуля создаются ТРИ pool'а:
- `pending._pool` (min_size=2, max_size=5)
- `results_storage._pool` (min_size=2, max_size=5)
- `storage._pool` (min_size=2, max_size=5)

Итого: от 6 до 15 соединений к PostgreSQL вместо 2-5.

**Последствия:**
- Избыточное потребление ресурсов
- Возможное исчерпание лимита соединений PostgreSQL
- Медленный старт (нужно открыть много соединений)

**Решение:**

Создать единый модуль `db.py`:

```python
# src/stages/web_search/db.py
_pool: Optional[asyncpg.Pool] = None

async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(**VALIDATION_INFO.to_dict())
    return _pool

async def close_pool() -> None:
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
```

И импортировать во все файлы:
```python
from .db import get_pool
```

---

### Проблема 9: Глобальный семафор привязан к event loop

**Статус проверки:** ⚠️ условно (проявляется при нескольких event loop, в single-loop обычно нормально).

**Файлы:**
- `src/stages/web_search/serper_client.py`, строка 26
- `src/stages/web_search/scrapfly_client.py`, строка 36

**Как сейчас:**

```python
_semaphore: Optional[asyncio.Semaphore] = None

async def _search_serper(query: str, search_type: str) -> SerperSearchResult:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(SERPER_SEMAPHORE)  # Создаётся при первом вызове

    async with _semaphore:
        ...
```

**Проблема:**

`asyncio.Semaphore` привязывается к event loop, в котором был создан. Если код запускается в разных event loop'ах (например, в тестах с `pytest-asyncio` или при перезапуске приложения без перезагрузки модуля), возникнет ошибка:

```
RuntimeError: Semaphore object was created with a different event loop
```

**Когда проявляется:**
- При запуске тестов (каждый тест может иметь свой event loop)
- При использовании в разных процессах
- При hot-reload в dev режиме

**Решение:**

Создавать семафор с проверкой текущего event loop:

```python
_semaphore: Optional[asyncio.Semaphore] = None
_semaphore_loop: Optional[asyncio.AbstractEventLoop] = None

async def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore, _semaphore_loop
    loop = asyncio.get_running_loop()

    if _semaphore is None or _semaphore_loop != loop:
        _semaphore = asyncio.Semaphore(SERPER_SEMAPHORE)
        _semaphore_loop = loop

    return _semaphore
```

---

### Проблема 10: Отсутствует close_pool() в storage.py

**Статус проверки:** ✅ подтверждено (функции закрытия нет, в отличие от других модулей).

**Файл:** `src/stages/web_search/storage.py`

**Сравнение файлов:**

| Файл | Есть _get_pool() | Есть close_pool() |
|------|:----------------:|:-----------------:|
| pending.py | ✅ | ✅ |
| results_storage.py | ✅ | ✅ |
| storage.py | ✅ | ❌ |

**Что в storage.py:**

```python
_pool: Optional[asyncpg.Pool] = None

async def _get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(**VALIDATION_INFO.to_dict())
    return _pool

# НЕТ функции close_pool()!
```

**Последствия:**

При завершении программы pool из `storage.py` не закрывается корректно. Соединения остаются "висеть" пока PostgreSQL не закроет их по таймауту.

**Решение:**

Добавить функцию:
```python
async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
        logger.info("Connection pool закрыт (storage)")
```

---

### Проблема 11: Recovery mode не передаёт флаги search_price/search_weight

**Статус проверки:** ❌ не подтверждено как ошибка (флаги не используются далее; влияет только на наблюдаемость).

**Файл:** `src/stages/web_search/search.py`, строки 128-138

**Как сейчас:**

```python
# search.py:128-138
if await check_pending_urls(smart_article):
    urls = await load_pending_urls(smart_article)
    return WebSearchResult(
        smart_article=smart_article,
        pending_urls=urls,
        is_recovery_mode=True,
        # search_price=???  ← НЕ ПЕРЕДАЁТСЯ!
        # search_weight=??? ← НЕ ПЕРЕДАЁТСЯ!
    )
```

**Что теряется:**

Входные параметры `search_price` и `search_weight` определяют, что именно нужно искать. При восстановлении эта информация теряется.

Да, каждый URL в `pending_urls` имеет флаги `needs_price` и `needs_weight`, но глобальная информация о целях поиска — нет.

**Когда это важно:**

При логировании, отладке, аналитике — хочется знать, искали ли изначально цену, вес, или оба.

---

### Проблема 12: HTTP запрос внутри lock в currency.py

**Статус проверки:** ⚠️ условно (скорее оптимизация производительности, корректность не нарушена).

**Файл:** `src/stages/currency.py`, строки 55-93

**Как сейчас:**

```python
async def get_all_rates() -> dict[str, Decimal]:
    async with _rates_lock:  # ← Захватываем lock
        # Проверяем кэш
        if _rates_cache is not None and ...:
            return _rates_cache

        # HTTP запрос (может занять до 10 секунд!)
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=...) as response:
                ...
        # ← Lock держится всё это время!
```

**Проблема:**

Все корутины, которые хотят получить курсы валют, ждут пока завершится HTTP запрос. Если кэш протух и 10 корутин одновременно вызвали `get_all_rates()`:

1. Корутина 1 захватила lock, делает HTTP запрос (10 сек)
2. Корутины 2-10 ЖДУТ пока 1 освободит lock
3. После 10 сек корутина 1 отдаёт результат, освобождает lock
4. Корутины 2-10 по очереди получают результат из кэша

Это НЕ deadlock (всё работает), но это bottleneck — 10 корутин ждут 10 секунд.

**Решение:**

Использовать паттерн "double-checked locking":

```python
async def get_all_rates() -> dict[str, Decimal]:
    # Быстрая проверка без lock
    if _rates_cache is not None and (time.time() - _rates_cache_time) < EXCHANGE_CACHE_TTL:
        return _rates_cache

    async with _rates_lock:
        # Повторная проверка под lock (кто-то мог обновить пока ждали)
        if _rates_cache is not None and (time.time() - _rates_cache_time) < EXCHANGE_CACHE_TTL:
            return _rates_cache

        # HTTP запрос
        ...
```

---

## 🔵 НИЗКИЕ ПРОБЛЕМЫ

### Проблема 13: Дублирование маркеров @alg: в файлах

**Статус проверки:** ✅ подтверждено (нарушает правило CLAUDE: один маркер на метод/файл).

**Файлы:**
- `src/stages/web_search/scrapfly_client.py`, строки 3 и 214
- `src/stages/web_search/aggregator.py`, строки 3 и 48
- `src/stages/web_search/results_storage.py`, строки 3 и 119

**Как сейчас:**

```python
# scrapfly_client.py
"""HTTP клиент для Scrapfly API.

@alg: web-search/scrape-with-scrapfly  # ← Маркер 1 (на модуле)
"""

...

async def scrape_url(...):
    """@alg: web-search/scrape-with-scrapfly  # ← Маркер 2 (на функции)
    ...
    """
```

**Почему это неудобно:**

По правилам CLAUDE.md: "ОДИН маркер = ОДИН метод = ОДИН файл".

При поиске маркеров (`grep -r "@alg:" src/`) выдаёт дубликаты, что путает.

**Решение:**

Оставить маркер только на функции/методе, убрать из docstring модуля.

---

### Проблема 14: Нет нормализации weight_unit от AI

**Статус проверки:** ❌ не подтверждено как ошибка (спецификация хранит сырые данные; нормализация есть в validate).

**Файл:** `src/stages/web_search/scrapfly_client.py`, строка 305

**Как сейчас:**

```python
weight_unit=parsed.get("weight_unit") or parsed.get("unit"),
```

AI может вернуть разные варианты написания единиц:
- "kg", "KG", "Kg"
- "kilograms", "kilogram"
- "lb", "lbs", "pounds"

Все они принимаются как есть.

**Где это обрабатывается:**

В `data_validator.py` есть нормализация при валидации веса. Но сырые данные в `scrapfly_results` могут содержать разнобой.

**Влияние:**

Минимальное — валидация отсечёт невалидные единицы. Но для аналитики и отладки было бы удобнее иметь нормализованные значения.

---

## Приоритеты исправления

| # | Проблема | Срочность | Сложность | Рекомендация |
|---|----------|:---------:|:---------:|--------------|
| 1 | Race condition | 🔴 | Средняя | Исправить первым! |
| 2 | YAML impl_status | 🔴 | Простая | Исправить сразу |
| 3 | is_oem игнорируется | 🟠 | Требует решения | Обсудить логику |
| 4 | Hardcoded credentials | 🟠 | Простая | Перенести в env |
| 5 | Query без кавычек | 🟠 | Простая | Добавить кавычки |
| 6 | Потеря extracted_weights | 🟠 | Средняя | Сохранять в БД |
| 7 | Нет retry БД | 🟠 | Простая | Добавить retry |
| 8 | Множественные pools | 🟡 | Средняя | Создать db.py |
| 9 | Семафор event loop | 🟡 | Простая | Добавить проверку loop |
| 10 | Нет close_pool() | 🟡 | Простая | Добавить функцию |
| 11 | Recovery флаги | 🟡 | Простая | Передать флаги |
| 12 | Lock внутри HTTP | 🟡 | Простая | Double-check |
| 13 | Дубли @alg: | 🔵 | Простая | Убрать дубли |
| 14 | weight_unit | 🔵 | Простая | Нормализовать |

---

## Что реализовано корректно

Несмотря на найденные проблемы, большая часть модуля реализована хорошо:

- ✅ **Serper API клиент** — правильная retry логика, обработка fatal errors
- ✅ **Scrapfly AI extraction** — корректный парсинг JSON, обработка credits exhausted
- ✅ **Фильтрация aftermarket** — blocklist/allowlist работает правильно
- ✅ **Валидация цен** — проверка границ, конвертация валют
- ✅ **Агрегация результатов** — корректный выбор минимальной цены
- ✅ **Атомарные транзакции** — INSERT + DELETE в одной транзакции
- ✅ **Извлечение веса из snippets** — качественные regex паттерны
- ✅ **Привязки @alg:** — 90% шагов корректно привязаны к коду
