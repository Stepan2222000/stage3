# Логика работы с данными: eBay + Avito валидация

## Обзор

Система проверяет товары с eBay на оригинальность и экономическую выгодность для перепродажи на Avito.

---

## Базы данных

### 1. `ebay_the_newestt` (порт 5401) — eBay товары

| Таблица | Назначение |
|---------|-----------|
| `items` | Товары eBay: цена, название, артикулы (массив) |
| `sellers` | Информация о продавцах |

**Ключевые поля `items`:**
- `articles[]` — массив артикулов товара
- `price` / `total_price` — цена в USD
- `shipping_price` — стоимость доставки

---

### 2. `zamer_sys` (порт 5419) — Avito данные

| Таблица | Назначение | Записей |
|---------|-----------|---------|
| `articulums` | Список всех артикулов | 419,000+ |
| `validation_results` | Результаты валидации по этапам | 3.1M |
| `catalog_listings` | Объявления Avito с ценами | 4.4M |
| ~~`analytics_articulum_report`~~ | ~~УСТАРЕВШАЯ, НЕ ИСПОЛЬЗОВАТЬ~~ | ~~53k~~ |

#### Таблица `validation_results`

Хранит результаты валидации для каждого объявления по трём этапам:

| validation_type | Описание | Прошло (passed=true) |
|-----------------|----------|---------------------|
| `price_filter` | Фильтр по цене | 831,910 |
| `mechanical` | Механическая проверка | 296,779 |
| `ai` | AI-проверка | 174,443 |

**Структура:**
```sql
- articulum_id    -- FK → articulums.id
- avito_item_id   -- ID объявления на Avito
- validation_type -- 'price_filter' | 'mechanical' | 'ai'
- passed          -- true/false
- rejection_reason
```

#### Таблица `catalog_listings`

Хранит данные объявлений Avito (цена, название, продавец).

**Структура:**
```sql
- articulum_id  -- FK → articulums.id
- avito_item_id -- ID объявления
- price         -- цена в РУБЛЯХ
- title         -- название
- seller_name   -- продавец
```

**Связь с validation_results:** через `avito_item_id`

---

### 3. `ebay_validation_info` (порт 5401) — наш кэш и результаты

| Таблица | Назначение | Кто заполняет |
|---------|-----------|---------------|
| `smart_article_status` | Кэш: min_price_avito, original_count | Agent 1 |
| `validation_history` | Решения: BUY / REJECT / CLARIFY | Agent 2 |
| `reference_photos_data` | Эталонные фото оригиналов | Agent 1 |
| `validation_sessions` | Сессии тестов | Orchestrator |

---

## Логика выбора Avito объявлений

### Правило приоритета валидации

```
ЕСЛИ по объявлению есть AI валидация:
    → Берём только если ai.passed = true

ИНАЧЕ (только mechanical, AI не проводился):
    → Берём если mechanical.passed = true
```

### Результат по этой логике

| Категория | Объявлений | Артикулов |
|-----------|-----------|-----------|
| Прошедших AI | 174,436 | ~19,000 |
| Только mechanical (без AI) | 46,091 | ~18,000 |
| **ИТОГО прошедших** | **220,527** | **34,515** |

### SQL-запрос для получения прошедших

```sql
WITH ai_passed AS (
    -- Объявления прошедшие AI
    SELECT DISTINCT cl.avito_item_id, a.articulum, cl.price
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'ai' AND vr.passed = true
),
mech_only AS (
    -- Объявления прошедшие mechanical (если AI не было)
    SELECT DISTINCT cl.avito_item_id, a.articulum, cl.price
    FROM catalog_listings cl
    JOIN validation_results vr ON cl.avito_item_id = vr.avito_item_id
    JOIN articulums a ON cl.articulum_id = a.id
    WHERE vr.validation_type = 'mechanical'
      AND vr.passed = true
      AND cl.avito_item_id NOT IN (
          SELECT avito_item_id FROM validation_results WHERE validation_type = 'ai'
      )
)
SELECT * FROM ai_passed
UNION
SELECT * FROM mech_only;
```

---

## Поток данных E2E теста

```
┌─────────────────────────────────────────────────────────────────┐
│  1. ВЫБОР АРТИКУЛОВ                                             │
│                                                                 │
│  zamer_sys:                                                     │
│    validation_results (ai/mechanical passed=true)               │
│    + catalog_listings (для получения avito_item_id)             │
│    + articulums (для получения articulum)                       │
│                                                                 │
│  ebay_the_newestt:                                              │
│    items.articles                                               │
│                                                                 │
│  → Пересечение артикулов = артикулы для теста                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  2. ЗАГРУЗКА eBay ТОВАРОВ                                       │
│                                                                 │
│  load_ebay_items_per_article()                                  │
│  Источник: ebay_the_newestt.items                               │
│  Результат: список EbayListing с ценами в USD                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  3. AVITO PARSER                                                │
│                                                                 │
│  Получает список avito_item_id из:                              │
│    validation_results WHERE passed=true (по логике выше)        │
│                                                                 │
│  Парсит карточки через воркеров на сервере                      │
│  (повторный парсинг нужен для актуальных данных!)               │
│                                                                 │
│  Результат: спарсенные карточки Avito с фото                    │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  4. AGENT 1 (Qwen VL)                                           │
│                                                                 │
│  Входные данные: спарсенные карточки Avito                      │
│                                                                 │
│  Задачи:                                                        │
│    - Классификация: оригинал / подделка                         │
│    - Выбор эталонных фото оригиналов                            │
│    - Расчёт min_price_avito (минимум среди оригиналов)          │
│                                                                 │
│  Сохраняет в ebay_validation_info:                              │
│    - smart_article_status (min_price_avito_usd, original_count) │
│    - reference_photos_data (эталонные фото)                     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  5. ПРЕДФИЛЬТРАЦИЯ (--pre-filter, опционально)                  │
│                                                                 │
│  Использует кэш из smart_article_status                         │
│                                                                 │
│  Формула:                                                       │
│    max_buy_price = min_price_avito × 0.60 - $18                 │
│                                                                 │
│  Условие прохождения:                                           │
│    ebay_price <= max_buy_price                                  │
│                                                                 │
│  Параметры:                                                     │
│    - Маржа: 40% (коэффициент 0.60)                              │
│    - Доставка: $18 (1 кг × $18/кг)                              │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  6. AGENT 2 (Qwen VL)                                           │
│                                                                 │
│  Входные данные:                                                │
│    - eBay товар (фото, цена, описание)                          │
│    - Эталонные фото из Agent 1                                  │
│    - min_price_avito, max_buy_price                             │
│                                                                 │
│  Финальное решение:                                             │
│    - BUY: оригинал + экономически выгодно                       │
│    - REJECT: подделка ИЛИ невыгодно                             │
│    - CLARIFY: нужна дополнительная информация                   │
│                                                                 │
│  Сохраняет в: validation_history                                │
└─────────────────────────────────────────────────────────────────┘
```

---

## Курс валют (RUB → USD)

### В тесте (`run_e2e_test.py`)
- Источник: **конфиг** (фиксированный курс)
- Функция: `convert_price_rub_to_usd()`

### В реальной программе (orchestrator, production)
- Источник: **API** (динамический курс)
- Обновляется при каждом запуске

---

## Почему нужен повторный парсинг карточек?

1. **Данные в БД могут быть устаревшими** — цены и наличие меняются
2. **Возможны ошибки при прошлом парсинге** — неполные данные
3. **Нужны актуальные фото** — для Agent 1 и Agent 2
4. **Проверка доступности** — объявление могло быть удалено

---

## Что НЕ использовать

### Таблица `analytics_articulum_report`

**Причины:**
- Последнее обновление: 2025-11-10 (1.5 месяца назад)
- Содержит только 3,311 объявлений (vs 220k в validation_results)
- Данные устарели и неполные

**Вместо неё использовать:**
- `validation_results` + `catalog_listings` + `articulums`

---

## Ключевые изменения для исправления

### 1. Функция `get_available_articles()` в `ebay_connection.py`

**Было:**
```python
# Использовала articulums (все 419k артикулов)
SELECT DISTINCT articulum FROM articulums
```

**Нужно:**
```python
# Использовать validation_results (только прошедшие)
WITH passed AS (
    SELECT DISTINCT a.articulum
    FROM validation_results vr
    JOIN articulums a ON vr.articulum_id = a.id
    WHERE (vr.validation_type = 'ai' AND vr.passed = true)
       OR (vr.validation_type = 'mechanical' AND vr.passed = true
           AND vr.avito_item_id NOT IN (
               SELECT avito_item_id FROM validation_results WHERE validation_type = 'ai'
           ))
)
SELECT articulum FROM passed
```

### 2. Avito Parser — источник данных

**Было:**
```python
# Использовал analytics_articulum_report WHERE final_passed=true
```

**Нужно:**
```python
# Использовать validation_results по логике ai/mechanical
```

---

## Схема связей таблиц

```
┌─────────────────┐       ┌─────────────────┐
│   articulums    │       │ catalog_listings│
│                 │       │                 │
│ id ─────────────┼───────┤ articulum_id    │
│ articulum       │       │ avito_item_id ──┼──┐
└─────────────────┘       │ price           │  │
                          │ title           │  │
                          └─────────────────┘  │
                                               │
┌─────────────────┐       ┌─────────────────┐  │
│ validation_     │       │     (JOIN)      │  │
│ results         │       └─────────────────┘  │
│                 │                            │
│ articulum_id    │                            │
│ avito_item_id ──┼────────────────────────────┘
│ validation_type │
│ passed          │
└─────────────────┘
```

---

## Резюме

| Компонент | Источник данных | Таблица |
|-----------|----------------|---------|
| Список артикулов | zamer_sys | `validation_results` + `articulums` |
| Цены Avito | zamer_sys | `catalog_listings` |
| eBay товары | ebay_the_newestt | `items` |
| Кэш min_price | ebay_validation_info | `smart_article_status` |
| Результаты | ebay_validation_info | `validation_history` |
