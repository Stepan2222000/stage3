# Проблемы валидации волны 3 (Web Search)

**Дата проверки:** 2026-01-16
**Проверено задач:** 3.1 — 3.22
**Модуль:** `src/stages/web_search/`

---

## Оглавление

1. [КРИТИЧЕСКАЯ: Колонка exception не существует](#1-критическая-колонка-exception-не-существует)
2. [ВЫСОКАЯ: is_oem fallback не работает](#2-высокая-is_oem-fallback-не-работает)
3. [ВЫСОКАЯ: Неправильный порядок шагов в YAML](#3-высокая-неправильный-порядок-шагов-в-yaml)
4. [ВЫСОКАЯ: title/snippet сохраняются вопреки документации](#4-высокая-titlesnippet-сохраняются-вопреки-документации)
5. [ВЫСОКАЯ: Объём и габариты не реализованы](#5-высокая-объём-и-габариты-не-реализованы)
6. [ВЫСОКАЯ: Race condition при инициализации](#6-высокая-race-condition-при-инициализации)
7. [СРЕДНЯЯ: Кавычки в запросе веса](#7-средняя-кавычки-в-запросе-веса)
8. [СРЕДНЯЯ: Неполный список приоритетных доменов](#8-средняя-неполный-список-приоритетных-доменов)
9. [СРЕДНЯЯ: Fallback для редких валют не работает](#9-средняя-fallback-для-редких-валют-не-работает)
10. [СРЕДНЯЯ: Сырой ответ AI не сохраняется](#10-средняя-сырой-ответ-ai-не-сохраняется)
11. [СРЕДНЯЯ: Независимость price/weight не реализована](#11-средняя-независимость-priceweight-не-реализована)
12. [СРЕДНЯЯ: Несовпадение имён полей](#12-средняя-несовпадение-имён-полей)
13. [СРЕДНЯЯ: Неполный список причин отклонения](#13-средняя-неполный-список-причин-отклонения)
14. [НИЗКАЯ: Маркер exit-done только в комментарии](#14-низкая-маркер-exit-done-только-в-комментарии)

---

## 1. КРИТИЧЕСКАЯ: Колонка exception не существует

### Суть проблемы

Код пытается сохранить данные в колонку `exception` таблицы `scrapfly_results`, но эта колонка не создана в миграции базы данных.

### Как сейчас работает

При попытке сохранить результат скрейпинга в базу данных, код выполняет SQL запрос с 12 колонками, включая `exception`. PostgreSQL не находит эту колонку и возвращает ошибку. Весь процесс Web Search падает.

### Как должно работать

Либо колонка `exception` должна существовать в таблице (для хранения текста исключения при ошибках), либо код не должен пытаться записывать в несуществующую колонку.

### Привязка к коду

**Где проблема:**
```
src/stages/web_search/results_storage.py:52
```

**Проблемный код:**
```python
INSERT INTO image_scraper.scrapfly_results (
    smart_article, url, price, currency, is_oem, brand,
    article_found, in_stock, weight, weight_unit, error, exception  # ← exception!
) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
```

**Миграция (колонки exception нет):**
```
src/db/migrations/004_scrapfly_results.sql
```

### Как исправить

**Вариант A:** Добавить колонку в миграцию
```sql
ALTER TABLE image_scraper.scrapfly_results ADD COLUMN exception TEXT;
```

**Вариант B:** Убрать exception из SQL запроса и использовать только колонку `error`

---

## 2. ВЫСОКАЯ: is_oem fallback не работает

### Суть проблемы

Когда AI не смог определить бренд товара, но уверен что это OEM (оригинал), код должен принять цену. Сейчас код отклоняет такие цены.

### Как сейчас работает

AI анализирует страницу и возвращает результат:
- `price: 150` — цена найдена
- `brand: null` — бренд не определён
- `is_oem: true` — AI считает что это оригинал

Код видит что `brand` пустой и сразу отклоняет цену с причиной `brand_null`. Флаг `is_oem` от AI полностью игнорируется.

### Как должно работать

Если бренд не определён (`brand: null`), но AI указал `is_oem: true`, цена должна приниматься как валидная. Это запасной вариант (fallback) на случай когда AI понял что товар оригинальный, но не смог распознать конкретный бренд.

### Привязка к коду

**Где проблема:**
```
src/stages/web_search/data_validator.py:235-244
```

**Текущий код:**
```python
if result.brand is None:
    return ValidatedPrice(
        url=url,
        price_usd=None,
        price_original=result.price,
        currency=result.currency,
        brand=None,
        is_valid=False,
        validation_reason="brand_null",  # ← Сразу отклоняем!
    )
```

### Как исправить

```python
if result.brand is None:
    # Fallback: если бренд не определён, но AI сказал что OEM — принимаем
    if result.is_oem is True:
        # Продолжить валидацию цены
        pass
    else:
        return ValidatedPrice(
            ...
            validation_reason="brand_null",
        )
```

**Спецификация:** `algorithms.yaml` task 3.20, строка:
> "Валидная цена: brand в OEM_BRANDS (или is_oem=true если brand нет)"

---

## 3. ВЫСОКАЯ: Неправильный порядок шагов в YAML

### Суть проблемы

Диаграмма flowchart показывает неправильный порядок выполнения шагов. Реальный код работает в другом порядке.

### Как сейчас работает (в коде)

1. Извлечь вес из snippets (task 3.11)
2. Объединить и приоритизировать URL (task 3.13)
3. Сохранить URL в pending (task 3.12)

Это логически правильно: сначала обрабатываем данные, потом сохраняем.

### Как написано в YAML (неправильно)

1. Извлечь вес из snippets (task 3.11)
2. Сохранить URL в pending (task 3.12)
3. Объединить и приоритизировать URL (task 3.13)

Диаграмма показывает что мы сначала сохраняем, потом объединяем — это не соответствует реальности.

### Привязка к коду

**Реальный порядок в коде:**
```
src/stages/web_search/search.py
  строка 219: # @alg: web-search/try-extract-weight-from-snippets
  строка 226: # @alg: web-search/merge-prioritize-urls
  строка 234: # @alg: web-search/save-pending-urls
```

**Неправильный flow в YAML:**
```
algorithms.yaml строки 2698-2699:
  flow:
  - web-search-save-pending-urls  # ← Должен быть merge-prioritize-urls!

algorithms.yaml строки 2782-2783:
  flow:
  - web-search-merge-prioritize-urls  # ← Должен быть scrape-with-scrapfly!
```

### Как исправить

В YAML изменить flow у шагов:
- `web-search-try-extract-weight-from-snippets` → flow: `[web-search-merge-prioritize-urls]`
- `web-search-merge-prioritize-urls` → flow: `[web-search-save-pending-urls]`
- `web-search-save-pending-urls` → flow: `[web-search-scrape-with-scrapfly]`

---

## 4. ВЫСОКАЯ: title/snippet сохраняются вопреки документации

### Суть проблемы

Документация утверждает что title и snippet НЕ сохраняются в pending_urls для экономии места. Но код их сохраняет.

### Как сейчас работает

При сохранении URL в таблицу `pending_urls` код записывает все поля включая title и snippet (обрезая до 500 символов):

```python
u.title[:500] if u.title else None,
u.snippet[:500] if u.snippet else None,
```

### Как написано в документации

**YAML (task 3.12):**
> "url (без title/snippet — уже не нужны!)"

**docs (pending-urls-storage):**
> "Title/snippet больше не нужны — экономим место"

### Привязка к коду

**Где сохраняются:**
```
src/stages/web_search/pending.py:108-109
```

**Где передаются:**
```
src/stages/web_search/search.py:373-378
```

```python
result.append(PendingURL(
    url=f.url,
    needs_price=needs_price,
    needs_weight=needs_weight,
    title=f.title,      # ← Передаётся
    snippet=f.snippet,  # ← Передаётся
))
```

### Как исправить

**Вариант A:** Убрать сохранение title/snippet из кода (если они действительно не нужны)

**Вариант B:** Обновить документацию — title/snippet нужны для дебага/аудита

---

## 5. ВЫСОКАЯ: Объём и габариты не реализованы

### Суть проблемы

Спецификация обещает что модуль будет извлекать и сохранять объём товара (volume_cm3) и габариты (длина, ширина, высота). Это не реализовано.

### Как сейчас работает

Модуль извлекает только цену и вес. Объём и габариты нигде не упоминаются в коде.

### Как должно работать

По спецификации (task 3.20):
- Извлекать габариты из страниц (три измерения)
- Вычислять объём в кубических сантиметрах
- Применять правило "все 3 измерения или ничего"
- Сохранять для расчёта стоимости доставки

### Привязка к коду

**Где должно быть реализовано:**
```
src/stages/web_search/aggregator.py
src/stages/web_search/data_validator.py
```

**Спецификация (YAML task 3.20):**
```yaml
Объём (volume_cm3):
- Может быть вычислен из габаритов

Габариты:
- Сохраняем если найдены (для расчёта доставки)
- Правило: все 3 измерения или ничего
```

### Как исправить

**Вариант A:** Реализовать извлечение габаритов из Scrapfly результатов

**Вариант B:** Удалить из спецификации если эта функциональность не нужна сейчас

---

## 6. ВЫСОКАЯ: Race condition при инициализации

### Суть проблемы

При параллельном запуске нескольких поисков может произойти двойная инициализация глобальных объектов (lock, semaphore), что приведёт к некорректной работе.

### Как сейчас работает

Код проверяет "если lock ещё не создан — создать". Но между проверкой и созданием может произойти переключение на другую корутину, которая тоже создаст lock. В итоге один lock перезапишет другой.

```python
def _get_lock() -> asyncio.Lock:
    global _pool_lock
    if _pool_lock is None:        # ← Корутина A проверила
        # Переключение на корутину B
        # Корутина B тоже проверила, тоже None
        # Корутина B создала Lock #1
        _pool_lock = asyncio.Lock()  # ← Корутина A создала Lock #2, перезаписала!
    return _pool_lock
```

### Как должно работать

Инициализация глобальных объектов должна быть атомарной — только один объект создаётся даже при параллельном доступе.

### Привязка к коду

**Проблема в db.py:**
```
src/stages/web_search/db.py:22-27
```

**Аналогичная проблема в serper_client.py:**
```
src/stages/web_search/serper_client.py:26-37
```

### Как исправить

Использовать паттерн "double-checked locking" или инициализировать объекты при импорте модуля:

```python
# Инициализация при импорте (безопасно)
_pool_lock = asyncio.Lock()

# Или проверка event loop при первом использовании
async def _get_lock() -> asyncio.Lock:
    global _pool_lock, _pool_lock_loop
    loop = asyncio.get_running_loop()
    if _pool_lock is None or _pool_lock_loop != loop:
        async with asyncio.Lock():  # Временный lock для инициализации
            if _pool_lock is None or _pool_lock_loop != loop:
                _pool_lock = asyncio.Lock()
                _pool_lock_loop = loop
    return _pool_lock
```

---

## 7. СРЕДНЯЯ: Кавычки в запросе веса

### Суть проблемы

Спецификация говорит что поисковый запрос для веса должен содержать артикул в кавычках для точного поиска. Код делает запрос без кавычек.

### Как сейчас работает

Запрос к Serper: `ABC123 weight`

Без кавычек Google ищет страницы где есть "ABC123" И "weight" по отдельности, не обязательно рядом.

### Как должно работать

Запрос к Serper: `"ABC123" weight`

С кавычками Google ищет точное вхождение артикула, что даёт более релевантные результаты.

### Привязка к коду

**Код:**
```
src/stages/web_search/serper_client.py:86-89
```

```python
query = f'{normalized} weight'  # ← Без кавычек
```

**Спецификация (YAML task 3.6):**
```yaml
Запрос: '"{article}" weight' (БЕЗ "kg"!)
```

### Как исправить

```python
query = f'"{normalized}" weight'
```

---

## 8. СРЕДНЯЯ: Неполный список приоритетных доменов

### Суть проблемы

Спецификация обещает что URL с определённых доменов (rockauto, amazon) будут обрабатываться первыми. Но в конфиге указаны только 2 домена из 4.

### Как сейчас работает

Приоритизируются только домены из списка в конфиге:
- partzilla
- boats

### Как должно работать

По спецификации должны приоритизироваться:
- rockauto.com (первый приоритет)
- amazon.com (второй приоритет)
- partzilla.com (третий)
- boats.net (четвёртый)

### Привязка к коду

**Конфиг:**
```
src/config.py (PRIORITY_DOMAINS)
```

```python
PRIORITY_DOMAINS: list[str] = [
    "partzilla",
    "boats",
]
```

**Спецификация (YAML task 3.13):**
```yaml
Приоритетные домены ПЕРВЫМИ (порядок по списку в конфиге):
- rockauto.com > amazon.com > partzilla.com > boats.net
```

### Как исправить

```python
PRIORITY_DOMAINS: list[str] = [
    "rockauto",
    "amazon",
    "partzilla",
    "boats",
]
```

---

## 9. СРЕДНЯЯ: Fallback для редких валют не работает

### Суть проблемы

Спецификация обещает что для редких валют (NZD, CHF, SEK) будет использоваться запасной API конвертации. Это не реализовано — цены в редких валютах просто пропускаются.

### Как сейчас работает

Если валюта не в списке поддерживаемых, код логирует предупреждение и возвращает `None`. Цена теряется.

```python
if currency not in SUPPORTED_CURRENCIES:
    logger.warning(f"Unknown currency: {currency}")
    return None
```

### Как должно работать

Для неизвестных валют должен вызываться Pair Conversion API:
```
GET /v6/{KEY}/pair/{FROM}/{TO}/{AMOUNT}
```

Это позволит конвертировать любую валюту в USD.

### Привязка к коду

**Где проблема:**
```
src/stages/currency.py:123-125
```

**Спецификация (YAML task 3.17):**
```yaml
Fallback: Pair Conversion API для редких валют
```

### Как исправить

```python
if currency not in SUPPORTED_CURRENCIES:
    # Fallback: Pair Conversion API
    try:
        return await convert_via_pair_api(amount, currency, "USD")
    except Exception as e:
        logger.warning(f"Pair conversion failed for {currency}: {e}")
        return None
```

---

## 10. СРЕДНЯЯ: Сырой ответ AI не сохраняется

### Суть проблемы

Спецификация говорит что при ошибках парсинга нужно сохранять сырой ответ AI для анализа. Это поле не существует в базе данных и не сохраняется.

### Как сейчас работает

При ошибке сохраняется только текст ошибки в поле `error`. Сам ответ AI теряется — невозможно понять почему парсинг не удался.

### Как должно работать

В таблице `scrapfly_results` должно быть поле `raw_response` где сохраняется полный ответ AI при ошибках. Это позволит:
- Анализировать почему AI не смог извлечь данные
- Улучшать промпты на основе реальных ошибок
- Дебажить проблемы с конкретными сайтами

### Привязка к коду

**INSERT без raw_response:**
```
src/stages/web_search/results_storage.py:47-79
```

**Спецификация (YAML task 3.14):**
```yaml
raw_response: сырой ответ AI (при ошибке — для анализа)
```

### Как исправить

1. Добавить колонку в миграцию:
```sql
ALTER TABLE image_scraper.scrapfly_results ADD COLUMN raw_response JSONB;
```

2. Сохранять при ошибках:
```python
raw_response=result.raw_response if result.error else None
```

---

## 11. СРЕДНЯЯ: Независимость price/weight не реализована

### Суть проблемы

Спецификация описывает гибкую обработку когда поиск цены и поиск веса работают независимо. В текущем коде эта логика упрощена.

### Как сейчас работает

Код просто проверяет "есть ли хоть какие-то URL после фильтрации". Если нет — сразу переходит к агрегации.

```python
passed = [f for f in filtered if f.passed]
if not passed:
    return WebSearchResult(...)
```

### Как должно работать

Раздельная обработка по типу:
- Нет URL для цены, но есть для веса → обрабатываем только вес
- Нет URL для веса, но есть для цены → обрабатываем только цену
- Нет ни для чего → к агрегации
- Есть для обоих → полная обработка

### Привязка к коду

**Текущая реализация:**
```
src/stages/web_search/search.py:209-217
```

**Спецификация (YAML task 3.10):**
```yaml
ГИБКАЯ ОБРАБОТКА (price и weight независимы):
- price URLs = 0, weight URLs > 0 → обрабатываем только weight
- weight URLs = 0, price URLs > 0 → обрабатываем только price
- оба = 0 → сразу к агрегации
- оба > 0 → полная обработка
```

### Как исправить

```python
price_urls = [f for f in filtered if f.passed and f.needs_price]
weight_urls = [f for f in filtered if f.passed and f.needs_weight]

if not price_urls and not weight_urls:
    # Нечего обрабатывать
    return WebSearchResult(...)

# Продолжить с теми URL которые есть
```

---

## 12. СРЕДНЯЯ: Несовпадение имён полей

### Суть проблемы

В спецификации поле называется `original_price`, в коде — `price_original`. Это создаёт путаницу при чтении документации и кода.

### Привязка к коду

**В YAML (task 3.21):**
```yaml
- original_price: исходная цена
```

**В коде:**
```
src/stages/web_search/data_validator.py
```

```python
price_original=result.price,
```

### Как исправить

Выбрать одно название и использовать везде. Рекомендация: `price_original` (соответствует Python naming convention).

---

## 13. СРЕДНЯЯ: Неполный список причин отклонения

### Суть проблемы

Спецификация перечисляет причины отклонения цены (validation_reason), но список неполный и не соответствует коду.

### Что в спецификации

- brand_null
- brand_not_oem
- is_oem_false ← НЕТ В КОДЕ
- price_out_of_range
- currency_unknown
- article_mismatch

### Что в коде (дополнительно)

- price_null
- article_not_found
- out_of_stock
- currency_conversion_failed

### Привязка к коду

**Причины в коде:**
```
src/stages/web_search/data_validator.py (весь файл)
```

**Спецификация:**
```
algorithms.yaml task 3.21
```

### Как исправить

Синхронизировать список в YAML со всеми реальными причинами из кода.

---

## 14. НИЗКАЯ: Маркер exit-done только в комментарии

### Суть проблемы

По правилам проекта маркер `@alg:` должен быть в docstring функции. Для шага `exit-done` маркер написан как обычный комментарий.

### Как сейчас

```python
# @alg: web-search/exit-done
await save_web_search_result(smart_article, aggregated, status="done")
```

### Как должно быть

Маркер в docstring отдельной функции:

```python
async def finalize_web_search(...):
    """@alg: web-search/exit-done

    Завершение Web Search с сохранением результатов.
    """
    await save_web_search_result(smart_article, aggregated, status="done")
```

### Привязка к коду

```
src/stages/web_search/search.py:540
```

---

## Сводная таблица

| # | Приоритет | Проблема | Файл | Строка |
|---|-----------|----------|------|--------|
| 1 | 🔴 КРИТ | Колонка exception | results_storage.py | 52 |
| 2 | 🟠 ВЫС | is_oem fallback | data_validator.py | 235-244 |
| 3 | 🟠 ВЫС | Порядок в YAML | algorithms.yaml | 2698-2783 |
| 4 | 🟠 ВЫС | title/snippet | pending.py | 108-109 |
| 5 | 🟠 ВЫС | Объём/габариты | aggregator.py | — |
| 6 | 🟠 ВЫС | Race condition | db.py | 22-27 |
| 7 | 🟡 СР | Кавычки weight | serper_client.py | 86-89 |
| 8 | 🟡 СР | PRIORITY_DOMAINS | config.py | — |
| 9 | 🟡 СР | Fallback валюты | currency.py | 123-125 |
| 10 | 🟡 СР | raw_response | results_storage.py | 47-79 |
| 11 | 🟡 СР | price/weight независ. | search.py | 209-217 |
| 12 | 🟡 СР | Имена полей | data_validator.py | — |
| 13 | 🟡 СР | validation_reason | YAML task 3.21 | — |
| 14 | 🔵 НИЗ | @alg комментарий | search.py | 540 |
