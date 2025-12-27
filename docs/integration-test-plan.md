# План реализации интеграционного теста

## Обзор

**Цель:** Создать скрипт который собирает данные из БД и передаёт их в pipeline (W1→W2→W3)

**Файл:** `scripts/test_integration.py`

**Режим:** Запуск pipeline без ожидания завершения SSH парсинга

---

## Саммари диалога

### Вопрос 1: Откуда брать данные eBay?
**Ответ:** Из реальной БД `ebay_the_newestt` (port 5431), таблица `items`

### Вопрос 2: Как найти пересечение с Avito?
**Ответ:** Артикулы из `items.articles[]` должны быть в `zamer_sys` с passed валидацией (AI приоритет)

### Вопрос 3: Логика валидации объявлений?
**Ответ:**
- AI passed → берём
- AI failed → НЕ берём (даже если mechanical passed)
- Только mechanical passed (нет AI) → берём

### Вопрос 4: SSH парсинг?
**Ответ:** НЕ пропускать — запускать полный pipeline

### Вопрос 5: Ждать завершения?
**Ответ:** НЕТ — тест только запускает pipeline, не ждёт

### Вопрос 6: Интерактивные параметры?
**Ответ:** Количество товаров (по умолчанию ALL)

### Вопрос 7: Расположение скрипта?
**Ответ:** `scripts/test_integration.py`

---

## Базы данных

| БД | Host | Port | User | Password | Назначение |
|----|------|------|------|----------|------------|
| ebay_the_newestt | 81.30.105.134 | 5431 | admin | Password123 | Объявления eBay |
| zamer_sys | 81.30.105.134 | 5419 | admin | Password123 | Объявления Avito (валидация) |
| parts_info | 81.30.105.134 | 5404 | admin | Password123 | Справочник smart_article |
| ebay_validation_info | 81.30.105.134 | 5401 | admin | Password123 | KB данные |

---

## Алгоритм теста

```
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 1: ПОДКЛЮЧЕНИЕ К БД                                         │
│ - ebay_the_newestt (5431) — eBay товары                        │
│ - zamer_sys (5419) — валидированные артикулы                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 2: ПОЛУЧИТЬ ВАЛИДНЫЕ АРТИКУЛЫ ИЗ zamer_sys                 │
│                                                                 │
│ WITH ai_passed AS (                                             │
│     SELECT DISTINCT a.articulum                                 │
│     FROM articulums a                                           │
│     JOIN catalog_listings cl ON cl.articulum_id = a.id          │
│     JOIN validation_results vr ON vr.avito_item_id = cl.avito_item_id │
│     WHERE vr.validation_type = 'ai' AND vr.passed = true        │
│ ),                                                              │
│ mech_only AS (                                                  │
│     SELECT DISTINCT a.articulum                                 │
│     FROM articulums a                                           │
│     JOIN catalog_listings cl ON cl.articulum_id = a.id          │
│     JOIN validation_results vr ON vr.avito_item_id = cl.avito_item_id │
│     WHERE vr.validation_type = 'mechanical' AND vr.passed = true│
│     AND NOT EXISTS (SELECT 1 FROM validation_results ai         │
│                     WHERE ai.avito_item_id = vr.avito_item_id   │
│                     AND ai.validation_type = 'ai')              │
│ )                                                               │
│ SELECT articulum FROM ai_passed                                 │
│ UNION                                                           │
│ SELECT articulum FROM mech_only;                                │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 3: НАЙТИ eBay ТОВАРЫ С ЭТИМИ АРТИКУЛАМИ                    │
│                                                                 │
│ SELECT i.id, i.ebay_item_id, i.title, i.price,                 │
│        i.shipping_price, i.total_price, i.articles,            │
│        i.condition, s.seller_name                               │
│ FROM items i                                                    │
│ LEFT JOIN sellers s ON i.seller_id = s.id                      │
│ WHERE i.is_active = true                                        │
│   AND i.articles && $1::varchar[]  -- пересечение массивов     │
│ LIMIT $2;                                                       │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 4: ПРЕОБРАЗОВАТЬ В EbayListing                             │
│                                                                 │
│ EbayListing(                                                    │
│     id = row['id'],                                             │
│     number = row['ebay_item_id'],                               │
│     title = row['title'],                                       │
│     price = Decimal(row['total_price']),                        │
│     price_without_delivery = Decimal(row['price']),             │
│     delivery_price = Decimal(row['shipping_price']),            │
│     article_values = row['articles'],  # массив артикулов      │
│     seller = row['seller_name'] or "",                          │
│     condition = row['condition'] or "",                         │
│     location = "USA",                                           │
│ )                                                               │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 5: ЗАПУСТИТЬ PIPELINE                                       │
│                                                                 │
│ from src.orchestrator.orchestrator import run_validation_batch  │
│                                                                 │
│ result = await run_validation_batch(ebay_listings)              │
│                                                                 │
│ # Pipeline выполнит:                                            │
│ # W1: init_session → group_by_smart_article                    │
│ # W2: process_stage_kb_check                                    │
│ # W3: process_stage_avito_parser (включая SSH)                 │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│ ШАГ 6: ВЫВЕСТИ РЕЗУЛЬТАТЫ                                       │
│                                                                 │
│ - Количество обработанных товаров                              │
│ - Количество групп                                              │
│ - Маршрутизация (REJECT, AVITO, WEB_SEARCH, AGENT2)            │
│ - Статистика парсинга (если дошли до W3)                       │
└─────────────────────────────────────────────────────────────────┘
```

---

## Структура файлов

```
scripts/
└── test_integration.py      # Главный скрипт теста

src/db/
└── connection.py            # ДОБАВИТЬ: get_ebay_db_pool()
```

---

## Изменения в connection.py

Добавить пул подключения к БД eBay:

```python
# === БД ebay_the_newestt (eBay товары, port 5431) ===

_ebay_pool: Optional[asyncpg.Pool] = None

async def get_ebay_db_pool() -> asyncpg.Pool:
    """Пул подключений к БД ebay_the_newestt."""
    global _ebay_pool

    if _ebay_pool is None:
        _ebay_pool = await asyncpg.create_pool(
            host="81.30.105.134",
            port=5431,
            user="admin",
            password="Password123",
            database="ebay_the_newestt",
            min_size=1,
            max_size=5,
            command_timeout=30,
        )
    return _ebay_pool

async def close_ebay_db_pool() -> None:
    global _ebay_pool
    if _ebay_pool:
        await _ebay_pool.close()
        _ebay_pool = None
```

---

## Интерактивный режим

```
═══════════════════════════════════════════════════════════
         INTEGRATION TEST — W1 + W2 + W3
═══════════════════════════════════════════════════════════

Количество товаров [по умолчанию: ALL, или число]: 100

Загрузка данных...

[1/4] Подключение к БД... ✓
[2/4] Получение валидных артикулов из zamer_sys... 8,234 артикулов
[3/4] Поиск eBay товаров с пересечением... 100 товаров найдено
[4/4] Преобразование в EbayListing... ✓

═══ ЗАПУСК PIPELINE ═══════════════════════════════════════

Передаю 100 товаров в run_validation_batch()...

Pipeline запущен!

═══════════════════════════════════════════════════════════
```

---

## Порядок реализации

| # | Задача | Файл |
|---|--------|------|
| 1 | Добавить пул eBay в connection.py | src/db/connection.py |
| 2 | Создать скрипт теста | scripts/test_integration.py |
| 3 | Реализовать получение валидных артикулов | test_integration.py |
| 4 | Реализовать поиск пересечения | test_integration.py |
| 5 | Реализовать преобразование в EbayListing | test_integration.py |
| 6 | Реализовать запуск pipeline | test_integration.py |
| 7 | Протестировать | терминал |

---

## Запуск

```bash
cd /Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3
python scripts/test_integration.py
```

---

## Зависимости

Уже установлены:
- asyncpg
- asyncio

---

## Ожидаемый результат

После запуска скрипт:
1. Подключится к 2 БД (eBay + zamer_sys)
2. Найдёт пересечение товаров
3. Передаст их в `run_validation_batch()`
4. Pipeline выполнится (W1→W2→W3 включая SSH)
5. Скрипт завершится (не ждёт SSH)
