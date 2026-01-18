# Основные формулы системы валидации

Документ содержит математические формулы и алгоритмы, используемые в ключевых модулях системы.

## 1. Agent 2: Экономические расчёты

**Файл**: `src/stages/agent2/price_calculator.py`  
**Функция**: `calculate_formula_max()`

### Формулы доставки и маржи

```
delivery = weight_kg × delivery_per_kg
```

```
margin = max(min_price_avito × margin_percent, margin_min_usd)
```

```
formula_max = min_price_avito - delivery - margin
```

### Параметры из конфигурации
- `delivery_per_kg` = 18.0 USD/кг (по умолчанию)
- `margin_percent` = 0.10 (10%)
- `margin_min_usd` = 20.0 USD

### Описание
- **delivery** — стоимость доставки на основе веса товара
- **margin** — маржа, не менее минимального значения в USD
- **formula_max** — максимальная цена покупки на eBay с учётом доставки и маржи

---

## 2. Agent 2: Динамический максимум по истории

**Файл**: `src/stages/agent2/price_calculator.py`  
**Функция**: `calculate_dynamic_max()`

### Расчёт медианы

Для отсортированного списка цен `prices_sorted`:

```
если n нечётное:
    median = prices_sorted[mid], где mid = n // 2

если n чётное:
    median = (prices_sorted[mid-1] + prices_sorted[mid]) / 2, где mid = n // 2
```

### Расчёт tolerance (адаптивный)

```
если n ≤ 2:
    tolerance = tolerance_max

если n ≥ 10:
    tolerance = tolerance_min

иначе (линейная интерполяция):
    factor = (n - 2) / 8
    tolerance = tolerance_max - (tolerance_max - tolerance_min) × factor
```

### Финальная формула

```
dynamic_max = median × (1 + tolerance)
```

### Параметры из конфигурации
- `tolerance_min` = 0.03 (3%)
- `tolerance_max` = 0.25 (25%)

### Описание
Чем больше записей в истории покупок, тем строже tolerance (меньше отклонение от медианы).

---


## 10. Avito Data Scrape: Pre-фильтрация по экономической выгодности

**Файл**: `src/stages/avito_data_scrape/local/controller.py`  
**Функции**: `_calculate_max_buy_price()`, `_filter_listings_by_price()`

### Расчёт максимальной цены покупки

```
margin_by_percent = avito_price_usd × margin_percent
margin = max(margin_by_percent, margin_min_usd)
max_buy_price = avito_price_usd - margin
```

### Условие фильтрации

```
объявление_проходит = ebay_price ≤ max_buy_price
```

### Параметры из конфигурации
- `MARGIN_PERCENT` = 0.10 (10%)
- `MARGIN_MIN_USD` = 20.0 USD

### Описание
Отфильтровывает объявления Avito, которые экономически невыгодны для арбитража:
- Если цена eBay больше максимально допустимой цены покупки — объявление отбрасывается
- Учитывается только маржа (без доставки, т.к. веса нет в zamer_sys)

### Пример расчёта
```
Цена Avito: 1000 USD
Маржа: max(1000 × 0.10, 20) = 100 USD
Максимальная цена покупки eBay: 1000 - 100 = 900 USD

Если цена eBay = 850 USD → проходит (850 ≤ 900)
Если цена eBay = 950 USD → отфильтровывается (950 > 900)
```

---

## Взаимосвязь формул

1. **Формулы 1-2** используются в Agent 2 для принятия финального решения о покупке
2. **Формула 6** применяется при валидации данных от Scrapfly
3. **Формулы 9-10** работают на этапе pre-фильтрации для отсева заведомо невыгодных объявлений

Все формулы настраиваются через параметры в `src/config.py`.