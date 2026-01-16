# Отчёт валидации волны 3 (Web Search)

**Дата проверки:** 2026-01-16
**Модуль:** `src/stages/web_search/`
**Проверено задач:** 3.1 — 3.22
**Метод:** 4 параллельных субагента, каждый проверял всю волну целиком

---

## Оглавление

- [Отчёт валидации волны 3 (Web Search)](#отчёт-валидации-волны-3-web-search)
  - [Оглавление](#оглавление)
  - [Сводка](#сводка)
  - [ВЫСОКИЕ проблемы](#высокие-проблемы)
    - [1. Recovery mode теряет веса из snippet](#1-recovery-mode-теряет-веса-из-snippet)
      - [Суть проблемы](#суть-проблемы)
      - [Как сейчас работает](#как-сейчас-работает)
      - [Привязка к коду](#привязка-к-коду)
      - [Как должно работать](#как-должно-работать)
      - [Как исправить](#как-исправить)
    - [2. Статус processing не сбрасывается](#2-статус-processing-не-сбрасывается)
      - [Суть проблемы](#суть-проблемы-1)
      - [Как сейчас работает](#как-сейчас-работает-1)
      - [Привязка к коду](#привязка-к-коду-1)
      - [Как должно работать](#как-должно-работать-1)
      - [Как исправить](#как-исправить-1)
    - [3. Exchange API без retry](#3-exchange-api-без-retry)
      - [Суть проблемы](#суть-проблемы-2)
      - [Как сейчас работает](#как-сейчас-работает-2)
      - [Привязка к коду](#привязка-к-коду-2)
      - [Как должно работать](#как-должно-работать-2)
      - [Как исправить](#как-исправить-2)
    - [4. Отфильтрованные URL не сохраняются](#4-отфильтрованные-url-не-сохраняются)
      - [Суть проблемы](#суть-проблемы-3)
      - [Как сейчас работает](#как-сейчас-работает-3)
      - [Привязка к коду](#привязка-к-коду-3)
      - [Как должно работать](#как-должно-работать-3)
      - [Как исправить](#как-исправить-3)
  - [СРЕДНИЕ проблемы](#средние-проблемы)
    - [5. Race condition при создании Lock](#5-race-condition-при-создании-lock)
      - [Суть проблемы](#суть-проблемы-4)
      - [Привязка к коду](#привязка-к-коду-4)
      - [Как исправить](#как-исправить-4)
    - [6. Пустой домен проходит blocklist](#6-пустой-домен-проходит-blocklist)
      - [Суть проблемы](#суть-проблемы-5)
      - [Привязка к коду](#привязка-к-коду-5)
      - [Как исправить](#как-исправить-5)
- [](#)
    - [11. Две точки входа с одним маркером](#11-две-точки-входа-с-одним-маркером)
      - [Суть проблемы](#суть-проблемы-6)
      - [Привязка к коду](#привязка-к-коду-6)

---

## Сводка

| Серьёзность | Количество |
|-------------|------------|
| КРИТИЧЕСКИЕ | 0 |
| ВЫСОКИЕ | 4 |
| СРЕДНИЕ | 8 |
| НИЗКИЕ | 4 |
| **ВСЕГО** | **16** |

---

## ВЫСОКИЕ проблемы

### 1. Recovery mode теряет веса из snippet

**Статус:** ПОДТВЕРЖДЕНО
**Тип:** Потеря данных

#### Суть проблемы

Когда система восстанавливается после сбоя (например, Scrapfly credits закончились), она загружает сохранённые URL из таблицы `pending_urls`. Но веса, которые были извлечены из snippet'ов ДО сбоя, теряются.

#### Как сейчас работает

1. Serper находит URL со snippet'ом "Weight: 4.5 kg"
2. Система извлекает вес из snippet (экономит Scrapfly credits)
3. Scrapfly падает (credits_exhausted)
4. При следующем запуске система видит что есть `pending_urls`
5. Загружает URL, но `extracted_weights` возвращается **ПУСТЫМ**
6. Финальный результат: `weight_kg=None` — вес потерян!

#### Привязка к коду

**Файл:** `src/stages/web_search/search.py`
**Строки:** 141-149

```python
# @alg: web-search/check-pending-urls
# Проверка: новый поиск или восстановление
if await check_pending_urls(smart_article):
    # Режим ВОССТАНОВЛЕНИЕ — загружаем pending, пропускаем Serper
    urls = await load_pending_urls(smart_article)
    logger.info(f"Режим ВОССТАНОВЛЕНИЕ: {len(urls)} pending URLs")
    return WebSearchResult(
        smart_article=smart_article,
        pending_urls=urls,
        is_recovery_mode=True,
        # ← extracted_weights НЕ загружается! По умолчанию = []
    )
```

**Файл:** `src/stages/web_search/search.py`
**Строки:** 609-614 (в full_web_search)

```python
final_result = await run_scrapfly_pipeline(
    smart_article=smart_article,
    pending_urls=result.pending_urls,
    snippet_weights=result.extracted_weights,  # ← ПУСТОЙ СПИСОК в recovery mode!
)
```

#### Как должно работать

При сохранении `pending_urls` нужно также сохранять `extracted_weights`. При восстановлении — загружать оба.

#### Как исправить

**Вариант A:** Сохранять extracted_weights в отдельную таблицу или JSON-поле в pending_urls

**Вариант B:** При восстановлении заново извлекать веса из сохранённых snippet'ов (они уже есть в pending_urls.snippet)

```python
if await check_pending_urls(smart_article):
    urls = await load_pending_urls(smart_article)
    # Восстанавливаем веса из сохранённых snippet'ов
    extracted_weights = try_extract_weight_from_snippets_from_pending(urls)
    return WebSearchResult(
        smart_article=smart_article,
        pending_urls=urls,
        extracted_weights=extracted_weights,  # ← Теперь с весами!
        is_recovery_mode=True,
    )
```

---

### 2. Статус processing не сбрасывается

**Статус:** ПОДТВЕРЖДЕНО
**Тип:** Утечка состояния / Deadlock

#### Суть проблемы

Когда артикул начинает обрабатываться, ему присваивается статус `processing`. Если обработка завершается досрочно (пустые результаты Serper, все URL отфильтрованы), статус **НЕ сбрасывается**. Артикул навсегда остаётся в состоянии "обрабатывается".

#### Как сейчас работает

1. `try_acquire_processing()` устанавливает `status='processing'`
2. Serper возвращает 0 результатов (сайт недоступен, запрос пустой)
3. Код выполняет `return WebSearchResult(...)` — досрочный выход
4. Статус остаётся `processing`
5. При следующем запуске `try_acquire_processing()` видит что статус = `processing`
6. Возвращает "уже обрабатывается" — артикул больше никогда не будет обработан!

#### Привязка к коду

**Файл:** `src/stages/web_search/search.py`
**Строки:** 188-191 (пустые результаты Serper)

```python
if not all_serper_results:
    logger.info(f"Нет результатов от Serper для {smart_article}")
    return WebSearchResult(smart_article=smart_article, debug_serper_results=debug_serper)
    # ← return БЕЗ изменения статуса! Артикул останется в 'processing'
```

**Файл:** `src/stages/web_search/search.py`
**Строки:** 211-217 (все URL отфильтрованы)

```python
passed = [f for f in filtered if f.passed]
if not passed:
    logger.info(f"Все URL отфильтрованы для {smart_article}")
    return WebSearchResult(
        smart_article=smart_article,
        debug_serper_results=debug_serper,
        debug_filtered_results=debug_filtered,
    )
    # ← return БЕЗ изменения статуса! Артикул останется в 'processing'
```

#### Как должно работать

При досрочном выходе нужно либо:
- Сбросить статус на NULL (позволит повторить позже)
- Установить статус `done` с пустым результатом (считать обработку завершённой)

#### Как исправить

```python
if not all_serper_results:
    logger.info(f"Нет результатов от Serper для {smart_article}")
    # Сохраняем пустой результат со статусом 'done'
    await save_web_search_result(
        smart_article,
        AggregatedResult(min_price_usa=None, weight_kg=None, ...),
        status="done",
    )
    return WebSearchResult(smart_article=smart_article, status="done", ...)
```

---

### 3. Exchange API без retry

**Статус:** ПОДТВЕРЖДЕНО
**Тип:** Отсутствие отказоустойчивости

#### Суть проблемы

В документации YAML написано "retry 3 раза" для Exchange API. В коде retry **не реализован**. Первая же ошибка (rate limit, network glitch, таймаут) приводит к падению всей операции.

#### Как сейчас работает

1. Scrapfly вернул цену в EUR
2. Код вызывает `convert_to_usd(100, "EUR")`
3. Exchange API временно недоступен (500 ошибка)
4. Код сразу выбрасывает `ExchangeAPIError`
5. Вся обработка артикула падает
6. Цена теряется, хотя при повторе через секунду API мог бы ответить

#### Привязка к коду

**Файл:** `src/stages/currency.py`
**Строки:** 65-95

```python
try:
    async with aiohttp.ClientSession() as session:
        async with session.get(
            url,
            timeout=aiohttp.ClientTimeout(total=EXCHANGE_API_TIMEOUT)
        ) as response:
            if response.status == 200:
                # OK - парсим данные
                ...
            else:
                # НЕТ RETRY! Сразу исключение
                raise ExchangeAPIError(
                    f"Exchange API HTTP error: status={response.status}"
                )
except aiohttp.ClientError as e:
    # НЕТ RETRY! Сразу исключение
    raise ExchangeAPIError(f"Exchange API network error: {e}") from e
except asyncio.TimeoutError as e:
    # НЕТ RETRY! Сразу исключение
    raise ExchangeAPIError("Exchange API timeout") from e
```

#### Как должно работать

При ошибке повторить запрос 3 раза с exponential backoff.

#### Как исправить

```python
MAX_RETRIES = 3
RETRY_DELAYS = [1, 2, 4]  # секунды

for attempt in range(MAX_RETRIES):
    try:
        async with session.get(url, timeout=...) as response:
            if response.status == 200:
                return parse_rates(await response.json())
            elif response.status in (429, 500, 502, 503, 504):
                # Transient error — retry
                if attempt < MAX_RETRIES - 1:
                    await asyncio.sleep(RETRY_DELAYS[attempt])
                    continue
            raise ExchangeAPIError(f"HTTP {response.status}")
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        if attempt < MAX_RETRIES - 1:
            await asyncio.sleep(RETRY_DELAYS[attempt])
            continue
        raise ExchangeAPIError(str(e)) from e
```

---

### 4. Отфильтрованные URL не сохраняются

**Статус:** ПОДТВЕРЖДЕНО
**Тип:** Нарушение flow / Потеря состояния

#### Суть проблемы

По YAML диаграмме, если все URL отфильтрованы, должен быть переход к `aggregate-results` → `save-results` → `exit-done`. В коде при этом условии просто возвращается результат **без сохранения в БД**.

#### Как сейчас работает

1. Serper нашёл 10 URL
2. Фильтрация отклонила все 10 (aftermarket, blocklist)
3. Код выполняет `return WebSearchResult(...)` без сохранения
4. В таблице `web_search_results` **нет записи** с `status='done'`
5. Артикул остаётся в "подвисшем" состоянии

#### Привязка к коду

**Файл:** `src/stages/web_search/search.py`
**Строки:** 209-217

```python
# @alg: web-search/check-filtered-urls
passed = [f for f in filtered if f.passed]
if not passed:
    logger.info(f"Все URL отфильтрованы для {smart_article}")
    return WebSearchResult(
        smart_article=smart_article,
        debug_serper_results=debug_serper,
        debug_filtered_results=debug_filtered,
    )
    # ← По YAML должен быть переход к aggregate-results!
    # ← Но здесь просто return без сохранения в БД
```

**Сравним с full_web_search (где это обработано правильно):**

```python
# search.py:593-607
if not result.pending_urls:
    # Нет URL для скрейпинга — сохраняем пустой результат
    aggregated = AggregatedResult(
        min_price_usa=None,
        ...
    )
    await save_web_search_result(smart_article, aggregated, status="done")
    result.aggregated = aggregated
    result.status = "done"
    return result
```

#### Как должно работать

При отсутствии URL после фильтрации — сохранить пустой результат со статусом `done`.

#### Как исправить

```python
if not passed:
    logger.info(f"Все URL отфильтрованы для {smart_article}")
    # Сохраняем пустой результат — поиск завершён, данных нет
    aggregated = AggregatedResult(
        min_price_usa=None,
        min_price_source_url=None,
        min_price_brand=None,
        weight_kg=None,
        weight_source=None,
        all_prices=[],
        search_stats={"filtered_all": True, "total_urls": len(filtered)},
    )
    await save_web_search_result(smart_article, aggregated, status="done")
    return WebSearchResult(
        smart_article=smart_article,
        status="done",
        aggregated=aggregated,
        ...
    )
```

---

## СРЕДНИЕ проблемы

### 5. Race condition при создании Lock

**Статус:** ПОДТВЕРЖДЕНО

#### Суть проблемы

При инициализации модуля два корутина могут одновременно создать разные объекты Lock. Это нарушает инвариант "один lock на модуль".

#### Привязка к коду

**Файл:** `src/stages/web_search/db.py`
**Строки:** 22-27

```python
def _get_lock() -> asyncio.Lock:
    """Получить lock (создаётся при первом вызове в текущем event loop)."""
    global _pool_lock
    if _pool_lock is None:  # ← Race condition: два корутина одновременно проверят
        _pool_lock = asyncio.Lock()  # ← Оба создадут Lock, последний перезапишет
    return _pool_lock
```

#### Как исправить

Создать Lock при импорте модуля (на уровне модуля) или использовать threading.Lock для защиты.

---

### 6. Пустой домен проходит blocklist

**Статус:** ПОДТВЕРЖДЕНО

#### Суть проблемы

Если URL имеет невалидный формат и домен не удаётся извлечь, `domain=""`. Пустая строка не находится в blocklist, и URL проходит фильтрацию.

#### Привязка к коду

**Файл:** `src/stages/web_search/filters.py`
**Строки:** 59-67

```python
try:
    parsed = urlparse(r.link)
    host = parsed.netloc.lower()
    parts = host.replace("www.", "").split(".")
    domain = parts[0] if parts else ""
except Exception:
    domain = ""  # ← Пустой домен при ошибке

# При DOMAIN_FILTER_USE_BLOCKLIST=True:
if domain in DOMAIN_BLOCKLIST:  # ← "" не в blocklist → проходит!
    ...
```

#### Как исправить

Добавить проверку: если `domain == ""`, отклонять URL.

---


 
#

### 11. Две точки входа с одним маркером

**Статус:** ПОДТВЕРЖДЕНО

#### Суть проблемы

Есть две функции с маркером `@alg: web-search/start`:
- `search_web()` — строка 99
- `full_web_search()` — строка 566 (с пометкой "full pipeline")

Это нарушает принцип "ОДИН маркер = ОДИН метод".

#### Привязка к коду

**Файл:** `src/stages/web_search/search.py`
**Строки:** 99 и 566

---

