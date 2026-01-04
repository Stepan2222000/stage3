# Спецификация: Pre-filtering с реальными ценами eBay

## Цель

Заменить константу `min_ebay_price = $40` на реальные цены из БД `ebay_the_newestt`.
Это позволит точнее фильтровать объявления Avito и не терять выгодные сделки.

---

## Бизнес-логика арбитража

### Модель:
```
Покупаем на eBay (дёшево) → Продаём на Avito (дорого) → Получаем прибыль
```

### Формула выгодности:
```
max_buy_price = avito_price_usd - margin

где:
  margin = MAX(avito_price_usd × 10%, $20)

Проверка:
  Если ebay_price <= max_buy_price → ВЫГОДНО (парсим)
  Если ebay_price > max_buy_price → НЕВЫГОДНО (пропускаем)
```

### Пример:
```
Avito цена: 9000 ₽ = $100
margin = MAX($100 × 10%, $20) = MAX($10, $20) = $20
max_buy_price = $100 - $20 = $80

Если ebay_price = $50 → $50 <= $80 → ВЫГОДНО ✅
Если ebay_price = $90 → $90 > $80 → НЕВЫГОДНО ❌
```

---

## Текущая проблема

### Сейчас:
- `min_ebay_price = $40` — константа из командной строки
- Одна цена для ВСЕХ артикулов
- Реальные цены из `ebay_the_newestt` НЕ загружаются

### Проблема:
```
Артикул 0004218700:
  Реальный минимум на eBay = $13.72
  Но используется константа $40

Объявление Avito за 5000₽ = $55:
  max_buy_price = $55 - $20 = $35

  Текущая проверка: $40 <= $35? → НЕТ → ОТФИЛЬТРОВАНО ❌
  Правильная проверка: $13.72 <= $35? → ДА → ВЫГОДНО ✅

Теряем выгодные сделки!
```

---

## Новая архитектура

### Три источника данных (параллельная загрузка):

| БД | Порт | Данные | Метод |
|----|------|--------|-------|
| `zamer_sys` | 5419 | Объявления Avito с ценами | `query_zamer_sys_batch_with_prices()` |
| `ebay_the_newestt` | 5431 | Цены eBay для артикулов | `get_ebay_prices_batch()` — **НОВЫЙ** |
| `validation_info` | 5401 | Кэш спарсенных данных | `get_cached_listings_batch()` |

### Структура таблицы `ebay_the_newestt.items`:
```sql
- id: INTEGER — первичный ключ
- ebay_item_id: VARCHAR(50) — ID товара на eBay (уникальный)
- title: TEXT — название товара
- price: NUMERIC(10,2) — цена товара
- shipping_price: NUMERIC(10,2) — стоимость доставки
- total_price: NUMERIC(10,2) — итого (price + shipping)
- articles: VARCHAR(500)[] — массив артикулов (GIN индекс)
- is_active: BOOLEAN — активен ли товар
- location: VARCHAR(500) — местоположение продавца
```

**Статистика БД:**
- 58886 активных товаров
- Цены: min $0.01, max $6482.70, median $58.31
- 0 товаров с NULL ценой

---

## Три стратегии расчёта цены eBay

Пользователь выбирает ОДНУ из трёх независимых стратегий:

### Стратегия 1: MIN (минимальная цена)

```
Цены на eBay: $0.99, $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 1: Убираем мусор (< $1.0)
  → $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 2: Берём минимум
  → ebay_price = $24.50
```

**Характеристика:** Консервативный подход — пропускаем больше объявлений на парсинг.

---

### Стратегия 2: AVG (средняя цена)

```
Цены на eBay: $0.99, $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 1: Убираем мусор (< $1.0)
  → $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 2: Берём среднее
  → ebay_price = $54.04
```

**Характеристика:** Средний подход.

---

### Стратегия 3: DYNAMIC (динамический порог)

```
Цены на eBay: $0.99, $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 1: Убираем мусор (< $1.0)
  → $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99

Шаг 2: Считаем среднее
  → AVG = $54.04

Шаг 3: Добавляем процент сверху (например 20%)
  → ebay_price = $54.04 × 1.20 = $64.85
```

**Характеристика:** Агрессивный подход — считаем что реально купить будет дороже средней, фильтруем строже.

---

### Сравнение стратегий на примере

**Артикул:** `84176631`
**Объявление Avito:** 5000 ₽ = $55
**max_buy_price:** $55 - $20 = $35

| Стратегия | ebay_price | Проверка | Результат |
|-----------|------------|----------|-----------|
| MIN | $24.50 | $24.50 ≤ $35? | ✅ ПАРСИМ |
| AVG | $54.04 | $54.04 ≤ $35? | ❌ ПРОПУСКАЕМ |
| DYNAMIC (20%) | $64.85 | $64.85 ≤ $35? | ❌ ПРОПУСКАЕМ |

---

## Единственный фильтр мусора

**Абсолютный минимум $1.0** — применяется ко ВСЕМ стратегиям перед расчётом.

Цены меньше $1.0 — это явный мусор: ошибки, заглушки, неполные данные.

---

## Параметры конфига

Добавить в `src/config.py`:

```python
# ============================================================================
# eBay Price Strategy (pre-filtering)
# ============================================================================

# Стратегия расчёта цены: "min" | "avg" | "dynamic"
# min — минимальная цена (консервативно, больше объявлений пройдёт)
# avg — средняя цена (средний подход)
# dynamic — средняя + процент сверху (агрессивно, строже фильтрация)
EBAY_PRICE_STRATEGY = "min"

# Абсолютный минимум цены (убираем мусор < этого значения)
# Применяется ко всем стратегиям
EBAY_MIN_VALID_PRICE = 1.0

# Процент для стратегии dynamic: AVG × (1 + X/100)
# Например: 20 означает AVG × 1.20
# Игнорируется для стратегий min и avg
EBAY_DYNAMIC_THRESHOLD_PERCENT = 20

# Что делать если нет товаров на eBay для артикула: "skip"
# skip — пропустить артикул (не парсить объявления Avito)
EBAY_NO_ITEMS_ACTION = "skip"
```

---

## Алгоритм работы

### Шаг 1: Параллельная загрузка из 3 БД

```python
# Получаем курс USD один раз в начале
rate = await get_usd_rate()

# Параллельная загрузка
zamer_data, ebay_prices_raw, cached_data = await asyncio.gather(
    self.query_zamer_sys_batch_with_prices(articles),  # zamer_sys
    self.get_ebay_prices_batch(articles),               # ebay_the_newestt (НОВОЕ)
    Database.get_cached_listings_batch(articles),       # validation_info
)
```

### Шаг 2: Расчёт цены eBay для каждого артикула

```python
def calculate_ebay_price(
    prices: List[float],
    strategy: str,
    dynamic_threshold_pct: float,
    min_valid_price: float
) -> Optional[float]:
    """
    Рассчитать цену eBay для артикула.

    Args:
        prices: Список total_price всех товаров eBay для артикула
        strategy: "min", "avg" или "dynamic"
        dynamic_threshold_pct: Процент для стратегии dynamic (например 20)
        min_valid_price: Абсолютный минимум (убираем мусор)

    Returns:
        Рассчитанная цена или None если нет валидных товаров
    """
    if not prices:
        return None

    # Убираем мусор (< абсолютного минимума)
    valid_prices = [p for p in prices if p >= min_valid_price]
    if not valid_prices:
        return None

    # Применяем стратегию
    if strategy == "min":
        return min(valid_prices)

    elif strategy == "avg":
        return sum(valid_prices) / len(valid_prices)

    elif strategy == "dynamic":
        avg = sum(valid_prices) / len(valid_prices)
        return avg * (1 + dynamic_threshold_pct / 100)

    else:
        raise ValueError(f"Unknown strategy: {strategy}")
```

### Шаг 3: Фильтрация объявлений Avito

```python
for articulum in articles:
    # Цена eBay для этого артикула
    ebay_price = ebay_prices.get(articulum)

    if ebay_price is None:
        # Нет данных eBay → пропускаем артикул
        continue

    # Объявления Avito для этого артикула
    avito_items = zamer_data.get(articulum, [])

    for item in avito_items:
        avito_price_rub = item["price"]
        if avito_price_rub is None:
            continue

        # Конвертация RUB → USD
        avito_price_usd = rub_to_usd(avito_price_rub, rate)

        # Расчёт max_buy_price
        margin = max(avito_price_usd * MARGIN_PERCENT, MARGIN_MIN_USD)
        max_buy_price = avito_price_usd - margin

        # Проверка выгодности
        if ebay_price <= max_buy_price:
            passed_ids.append(item["avito_item_id"])
        else:
            filtered_count += 1
```

---

## SQL запросы

### Загрузка цен eBay для списка артикулов:

```sql
-- Получить все цены eBay для списка артикулов
SELECT
    unnest(articles) as article,
    total_price
FROM items
WHERE is_active = true
  AND articles && $1::varchar[]  -- $1 = массив артикулов
  AND total_price IS NOT NULL
ORDER BY article, total_price
```

**Пример вызова:**
```python
rows = await pool.fetch(query, ['0004218700', '84176631', '84307-48100'])
```

**Результат:**
```
article     | total_price
------------+------------
0004218700  | 13.72
0004218700  | 40.71
84176631    | 0.99
84176631    | 24.50
84176631    | 44.98
84307-48100 | 16.85
84307-48100 | 17.30
...
```

### Агрегация в Python (не в SQL):

Агрегацию делаем в Python, потому что:
1. Логика зависит от выбранной стратегии
2. Нужно применять фильтр мусора
3. Проще тестировать и отлаживать

---

## Изменения в файлах

### 1. `src/config.py`
Добавить параметры:
- `EBAY_PRICE_STRATEGY`
- `EBAY_MIN_VALID_PRICE`
- `EBAY_DYNAMIC_THRESHOLD_PERCENT`
- `EBAY_NO_ITEMS_ACTION`

### 2. `src/stages/avito_data_scrape/local/controller.py`

**Добавить:**
- `_ebay_pool` — пул соединений к ebay_the_newestt
- `_get_ebay_pool()` — ленивая инициализация пула (по аналогии с `_get_zamer_pool()`)
- `get_ebay_prices_batch(articles)` — загрузка цен из eBay
- `_calculate_ebay_price(prices, strategy, threshold, min_price)` — расчёт цены

**Изменить:**
- `process_articles_with_cache()` — добавить загрузку из eBay, убрать параметр `min_ebay_price`
- `_filter_listings_by_price()` — использовать Dict[articulum→price] вместо одной константы

### 3. `run_avito_parser.py` (если есть)

**Убрать:**
- Параметр `--min-ebay-price`

**Добавить (опционально):**
- `--ebay-strategy` (min/avg/dynamic)
- `--ebay-threshold` (процент для dynamic)

---

## Оптимизация производительности

### Параллельная загрузка из 3 БД

```python
# ✅ Правильно: все 3 запроса параллельно
zamer_data, ebay_prices, cached_data = await asyncio.gather(
    self.query_zamer_sys_batch_with_prices(articles),
    self.get_ebay_prices_batch(articles),
    Database.get_cached_listings_batch(articles),
)

# ❌ Неправильно: последовательно
zamer_data = await self.query_zamer_sys_batch_with_prices(articles)
ebay_prices = await self.get_ebay_prices_batch(articles)
cached_data = await Database.get_cached_listings_batch(articles)
```

### Индексы в БД

Таблица `items` уже имеет GIN индекс на `articles`:
```sql
"idx_items_articles" gin (articles)
```

Это обеспечивает быстрый поиск по `articles && $1::varchar[]`.

---

## Тестирование

### Проверить на реальных данных:

```bash
# Запуск с выводом статистики
python run_avito_parser.py --all --limit 50

# Ожидаемый вывод:
# [eBay PRICES] Loaded prices for 48/50 articles
# [eBay PRICES] Strategy: min
# [PRE-FILTER] 0004218700: ebay=$13.72, passed=3, filtered=2
# [PRE-FILTER] Summary: 120 passed, 45 filtered, 5 no_ebay
```

### Сравнить с текущим подходом:

```
Текущий (константа $40):
  Passed: 80
  Filtered: 85

Новый (реальные цены, стратегия MIN):
  Passed: 120
  Filtered: 45

Разница: +40 выгодных сделок найдено!
```

---

## Граничные случаи

1. **Нет товаров на eBay для артикула**
   - Действие: SKIP — пропускаем артикул целиком

2. **Все товары eBay дешевле $1**
   - Действие: возвращаем None → пропускаем артикул

3. **Только 1 товар на eBay**
   - Действие: используем его цену (MIN = AVG = этот товар)

4. **Цена Avito = NULL**
   - Действие: пропускаем объявление

5. **Ошибка конвертации валюты**
   - Действие: пропускаем объявление (консервативно)

---

## Итоговый workflow

```
1. [INIT]
   └── get_usd_rate() → кэш курса

2. [PARALLEL] asyncio.gather:
   ├── zamer_sys → объявления Avito с ценами RUB
   ├── ebay_the_newestt → все цены eBay по артикулам
   └── validation_info → кэш спарсенных данных

3. [CALCULATE] Для каждого артикула:
   ├── Загрузить все цены eBay
   ├── Убрать мусор (< $1.0)
   ├── Применить стратегию (MIN / AVG / DYNAMIC)
   └── Получить одну цену ebay_price

   Если нет данных → пропустить артикул

4. [FILTER] Для каждого объявления Avito:
   ├── Конвертировать RUB → USD
   ├── Посчитать max_buy_price = avito_usd - margin
   ├── Сравнить: ebay_price ≤ max_buy_price?
   ├── ДА → добавить в список на парсинг
   └── НЕТ → пропустить (не выгодно)

5. [PARSE] Парсить только выгодные объявления
```

---

## Примеры расчётов

### Пример 1: Артикул 0004218700

**Данные eBay:**
```
Цены: $13.72, $40.71
```

**Расчёт по стратегиям:**
| Стратегия | Расчёт | ebay_price |
|-----------|--------|------------|
| MIN | min(13.72, 40.71) | $13.72 |
| AVG | (13.72 + 40.71) / 2 | $27.22 |
| DYNAMIC (20%) | 27.22 × 1.20 | $32.66 |

---

### Пример 2: Артикул 84176631

**Данные eBay:**
```
Цены: $0.99, $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99
После фильтра мусора: $24.50, $44.98, $49.99, $50.00, $60.83, $67.99, $79.99
```

**Расчёт по стратегиям:**
| Стратегия | Расчёт | ebay_price |
|-----------|--------|------------|
| MIN | min(valid_prices) | $24.50 |
| AVG | sum / count | $54.04 |
| DYNAMIC (20%) | 54.04 × 1.20 | $64.85 |

---

### Пример 3: Артикул 84307-48100

**Данные eBay:**
```
Цены: $16.85, $17.30, $17.55, $17.58, $18.19, $18.35, $18.78, $18.99, $18.99, $18.99
(все > $1.0, ничего не отсекается)
```

**Расчёт по стратегиям:**
| Стратегия | Расчёт | ebay_price |
|-----------|--------|------------|
| MIN | min(prices) | $16.85 |
| AVG | sum / count | $18.16 |
| DYNAMIC (20%) | 18.16 × 1.20 | $21.79 |
