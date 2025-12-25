# Батчинг в Controller: Решение проблемы перегрузки БД

## Проблема

При запуске E2E теста с большим количеством артикулов (100+) возникают ошибки подключения к PostgreSQL:

```
asyncpg.exceptions.TooManyConnectionsError: sorry, too many clients already
ConnectionResetError: [Errno 54] Connection reset by peer
ConnectionError: Cannot connect to database: [Errno 22] Invalid argument
```

### Причина

В методе `process_articles_with_cache()` (controller.py:619) все артикулы передаются в БД одним запросом:

```python
# Сейчас — ВСЕ артикулы сразу
cached_data = await Database.get_cached_listings_batch(articles)  # 100 артикулов
zamer_data = await self.query_zamer_sys_batch(articles)           # 100 артикулов
```

Это создаёт пиковую нагрузку на PostgreSQL:
- Много параллельных соединений
- Тяжёлые запросы с большими массивами
- Превышение `max_connections` на сервере

### Место ошибки (traceback)

```
avito_parser.py:132 → controller.process_articles_with_cache()
    ↓
controller.py:619 → Database.get_cached_listings_batch(articles)
    ↓
database.py:801 → cls.get_pool()
    ↓
database.py:83 → ConnectionError
```

---

## Решение: Батчинг

Разбить список артикулов на батчи и обрабатывать порциями.

### Параметры

| Параметр | Значение | Примечание |
|----------|----------|------------|
| **Размер батча** | 30 | Hardcoded, не выносить в конфиг |
| **Параллелизм внутри батча** | Да | `asyncio.gather` для двух запросов |
| **Пауза между батчами** | Нет | Последовательная обработка достаточна |

### Алгоритм

```
100 артикулов → [30] → [30] → [30] → [10]
                 ↓       ↓       ↓       ↓
              Батч 1  Батч 2  Батч 3  Батч 4

Для каждого батча:
┌─────────────────────────────────────────────┐
│  asyncio.gather(                            │
│      query_zamer_sys_batch(batch),          │  ← параллельно
│      get_cached_listings_batch(batch)       │
│  )                                          │
└─────────────────────────────────────────────┘
              ↓
        Объединить результаты
              ↓
        Следующий батч
```

### Что батчим

1. **`query_zamer_sys_batch(articles)`** — запрос к zamer_sys (порт 5419)
2. **`get_cached_listings_batch(articles)`** — запрос к image_scraper кэшу (порт 5401)

Оба вызова находятся в методе `process_articles_with_cache()` в файле `controller.py`.

---

## Реализация

### Файл: `src/stages/avito_data_scrape/local/controller.py`

#### 1. Вспомогательная функция

```python
def _chunks(lst: list, size: int):
    """Разбить список на батчи заданного размера."""
    for i in range(0, len(lst), size):
        yield lst[i:i + size]
```

#### 2. Константа размера батча

```python
# Размер батча для запросов к БД (hardcoded)
DB_BATCH_SIZE = 30
```

#### 3. Изменение в `process_articles_with_cache()`

**Было:**
```python
# Все артикулы сразу
zamer_data = await self.query_zamer_sys_batch(articles)
cached_data = await Database.get_cached_listings_batch(articles)
```

**Стало:**
```python
# Батчинг с параллельными запросами внутри батча
zamer_data = {}
cached_data = {}

for batch in _chunks(articles, DB_BATCH_SIZE):
    # Два запроса параллельно для каждого батча
    batch_zamer, batch_cached = await asyncio.gather(
        self.query_zamer_sys_batch(batch),
        Database.get_cached_listings_batch(batch),
    )
    zamer_data.update(batch_zamer)
    cached_data.update(batch_cached)
```

---

## Ожидаемый результат

| До | После |
|----|-------|
| 100 артикулов → 1 тяжёлый запрос | 100 артикулов → 4 лёгких запроса |
| Пиковая нагрузка на БД | Равномерная нагрузка |
| `TooManyConnectionsError` | Стабильная работа |

---

## Почему не выносим в конфиг

- Размер батча (30) — техническая деталь реализации
- Не зависит от бизнес-логики
- Пользователю не нужно это настраивать
- Hardcoded значение проще поддерживать

---

## Связанные файлы

- `src/stages/avito_data_scrape/local/controller.py` — основной файл для изменений
- `src/stages/avito_data_scrape/container/app/database.py` — Database.get_cached_listings_batch()
- `src/stages/avito_parser.py` — вызывает controller.process_articles_with_cache()
