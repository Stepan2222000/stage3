# Breakdown: Кэширование результатов парсинга avito_data_scrape

> **Version:** 1.0
> **Date:** 2024-12-15
> **Status:** Draft

---

## 1. Цель

Реализовать кэширование спарсенных объявлений по артикулу с инкрементальным парсингом новых объявлений.

### Требования

| # | Требование | Описание |
|---|------------|----------|
| R1 | Кэширование по артикулу | Если артикул уже обрабатывался — возвращать готовые результаты из БД, не парсить заново |
| R2 | Инкрементальный парсинг | Если у артикула изменилось количество объявлений — парсить только НОВЫЕ |
| R3 | Возврат всех данных | Возвращать ВСЕ объявления: старые из кэша + новые спарсенные |
| R4 | Поддержка rejected | Парсить и хранить объявления с `final_passed=false` (rejected) |
| R5 | Batch режим | Входные данные — файл с артикулами (как сейчас) |
| R6 | Полные данные | Возвращать полные данные listings (title, price, description, images...) |

---

## 2. Текущая архитектура

### 2.1 Источник данных: zamer_sys

```
База: zamer_sys (81.30.105.134:5419)
Таблица: analytics_articulum_report

Поля:
- articulum       — артикул товара (OEM номер)
- avito_item_id   — ID объявления на Avito
- final_passed    — статус валидации (true/false)
```

**Текущий запрос (только passed):**
```sql
SELECT DISTINCT avito_item_id, articulum
FROM analytics_articulum_report
WHERE articulum = ANY($1)
AND final_passed = true    -- ❌ rejected игнорируются
```

### 2.2 Хранение: image_scraper schema

```
База: ebay_validation_info (81.30.105.134:5401)
Schema: image_scraper

Таблицы:
├── tasks      — очередь задач на парсинг
├── listings   — спарсенные данные объявлений
├── images     — изображения (BYTEA, дедупликация по SHA256)
└── proxies    — пул прокси
```

**Структура tasks:**
```sql
CREATE TABLE image_scraper.tasks (
    id SERIAL PRIMARY KEY,
    articulum VARCHAR(100) NOT NULL,
    avito_item_id VARCHAR(100) NOT NULL UNIQUE,
    status VARCHAR(20) DEFAULT 'pending',  -- pending, processing, completed, failed, removed
    attempts INTEGER DEFAULT 0,
    last_error TEXT,
    worker_id VARCHAR(100),
    heartbeat_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

**Структура listings:**
```sql
CREATE TABLE image_scraper.listings (
    id SERIAL PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES image_scraper.tasks(id),
    avito_item_id VARCHAR(100) NOT NULL,
    articulum VARCHAR(100) NOT NULL,
    title VARCHAR(500),
    price INTEGER,
    description TEXT,
    seller_name VARCHAR(200),
    characteristics JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

### 2.3 Текущий workflow

```
1. Входные данные: articles.txt (список артикулов)
        ↓
2. Controller.query_zamer_sys(articles)
   → SELECT ... WHERE final_passed=true
   → List[TaskData(articulum, avito_item_id)]
        ↓
3. Database.create_tasks_bulk(tasks)
   → INSERT INTO tasks ... ON CONFLICT DO NOTHING
        ↓
4. Workers (в Docker контейнере)
   → acquire_task() → парсинг → save_listing()
        ↓
5. Результат: данные в image_scraper.listings
   ❌ НЕТ механизма возврата результатов
   ❌ НЕТ API endpoint
```

### 2.4 Текущие проблемы

| Проблема | Описание |
|----------|----------|
| Нет кэширования | При повторном запросе артикула — все объявления парсятся заново |
| Нет rejected | Объявления с `final_passed=false` игнорируются |
| Нет возврата данных | Результаты только в БД, нет функции получения |
| Нет инкрементальности | Нельзя парсить "только новые" объявления |

---

## 3. Целевая архитектура

### 3.1 Новый workflow

```
1. Входные данные: articles.txt
        ↓
2. ДЛЯ КАЖДОГО артикула:
   ┌─────────────────────────────────────────────────────────────┐
   │ a) Запрос к zamer_sys (passed + rejected)                   │
   │    → all_avito_ids = {passed: [...], rejected: [...]}      │
   │                                                             │
   │ b) Запрос к image_scraper.listings                         │
   │    → cached_avito_ids = SELECT avito_item_id WHERE articulum│
   │                                                             │
   │ c) Сравнение:                                               │
   │    new_ids = all_avito_ids - cached_avito_ids              │
   │                                                             │
   │ d) Если new_ids пустой:                                    │
   │    → Вернуть все из кэша (listings)                        │
   │                                                             │
   │ e) Если new_ids НЕ пустой:                                 │
   │    → Создать задачи только для new_ids                     │
   │    → Дождаться парсинга                                    │
   │    → Вернуть ВСЁ: кэш + новые                              │
   └─────────────────────────────────────────────────────────────┘
        ↓
3. Результат: List[ListingData] для всех артикулов
```

### 3.2 Схема данных (изменения)

**Новое поле в tasks:**
```sql
ALTER TABLE image_scraper.tasks
ADD COLUMN validation_status VARCHAR(20) DEFAULT 'passed';
-- 'passed' = final_passed=true
-- 'rejected' = final_passed=false
```

**Или новая таблица для кэша артикулов (опционально):**
```sql
CREATE TABLE image_scraper.article_cache (
    articulum VARCHAR(100) PRIMARY KEY,
    passed_count INTEGER DEFAULT 0,
    rejected_count INTEGER DEFAULT 0,
    last_sync_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    -- Список avito_item_id для быстрого сравнения
    cached_item_ids TEXT[]  -- или JSONB
);
```

### 3.3 Связь articulum ↔ avito_item_id

```
1 articulum → N avito_item_id

Пример:
articulum = "AR-12345"
    ├── avito_item_id = "111111111" (passed)
    ├── avito_item_id = "222222222" (passed)
    ├── avito_item_id = "333333333" (rejected)
    └── avito_item_id = "444444444" (rejected)
```

---

## 4. Алгоритм кэширования

### 4.1 Псевдокод основного алгоритма

```python
async def process_articles_with_cache(articles: List[str]) -> Dict[str, ArticleResult]:
    """
    Обработка списка артикулов с кэшированием.

    Returns:
        Dict[articulum] → ArticleResult(listings, from_cache, newly_parsed)
    """
    results = {}
    tasks_to_parse = []

    for articulum in articles:
        # 1. Получить ВСЕ объявления из zamer_sys (passed + rejected)
        zamer_items = await query_zamer_sys_all(articulum)
        # zamer_items = {
        #     "passed": ["111", "222"],
        #     "rejected": ["333", "444"]
        # }
        all_avito_ids = set(zamer_items["passed"] + zamer_items["rejected"])

        # 2. Получить уже спарсенные из listings
        cached_listings = await get_cached_listings(articulum)
        cached_avito_ids = {l.avito_item_id for l in cached_listings}

        # 3. Найти новые (которых нет в кэше)
        new_avito_ids = all_avito_ids - cached_avito_ids

        # 4. Определить что делать
        if not new_avito_ids:
            # Всё в кэше — вернуть сразу
            results[articulum] = ArticleResult(
                listings=cached_listings,
                from_cache=len(cached_listings),
                newly_parsed=0
            )
        else:
            # Нужно парсить новые
            for avito_id in new_avito_ids:
                validation_status = "passed" if avito_id in zamer_items["passed"] else "rejected"
                tasks_to_parse.append(TaskData(
                    articulum=articulum,
                    avito_item_id=avito_id,
                    validation_status=validation_status
                ))

            # Запомнить кэшированные для этого артикула
            results[articulum] = ArticleResult(
                cached_listings=cached_listings,
                pending_ids=new_avito_ids
            )

    # 5. Создать задачи для парсинга новых
    if tasks_to_parse:
        await create_tasks_bulk(tasks_to_parse)

        # 6. Дождаться завершения парсинга
        await wait_for_tasks_completion(tasks_to_parse)

        # 7. Получить новые спарсенные данные
        for articulum, result in results.items():
            if result.pending_ids:
                new_listings = await get_listings_by_ids(result.pending_ids)
                result.listings = result.cached_listings + new_listings
                result.from_cache = len(result.cached_listings)
                result.newly_parsed = len(new_listings)

    return results
```

### 4.2 Запрос к zamer_sys (новый)

```python
async def query_zamer_sys_all(articulum: str) -> Dict[str, List[str]]:
    """
    Получить ВСЕ avito_item_id для артикула (passed + rejected).
    """
    rows = await pool.fetch(
        """
        SELECT avito_item_id, final_passed
        FROM analytics_articulum_report
        WHERE articulum = $1
        """,
        articulum,
    )

    result = {"passed": [], "rejected": []}
    for row in rows:
        key = "passed" if row["final_passed"] else "rejected"
        result[key].append(row["avito_item_id"])

    return result
```

### 4.3 Получение кэшированных listings

```python
async def get_cached_listings(articulum: str) -> List[Listing]:
    """
    Получить все спарсенные объявления для артикула.
    """
    pool = await Database.get_pool()
    rows = await pool.fetch(
        """
        SELECT l.*,
               array_agg(i.image_hash ORDER BY i.image_order) as image_hashes
        FROM image_scraper.listings l
        LEFT JOIN image_scraper.images i ON l.id = i.listing_id
        WHERE l.articulum = $1
        GROUP BY l.id
        """,
        articulum,
    )
    return [Listing.from_row(dict(row)) for row in rows]
```

### 4.4 Ожидание завершения парсинга

```python
async def wait_for_tasks_completion(
    tasks: List[TaskData],
    timeout_seconds: int = 300,
    poll_interval: int = 5
) -> Dict[str, str]:
    """
    Ожидание завершения парсинга задач.

    Returns:
        Dict[avito_item_id] → status (completed, failed, removed, timeout)
    """
    avito_ids = [t.avito_item_id for t in tasks]
    start_time = time.time()

    while True:
        # Проверить статусы
        statuses = await get_task_statuses(avito_ids)

        # Все завершены?
        pending = [s for s in statuses.values() if s in ('pending', 'processing')]
        if not pending:
            return statuses

        # Таймаут?
        if time.time() - start_time > timeout_seconds:
            for avito_id, status in statuses.items():
                if status in ('pending', 'processing'):
                    statuses[avito_id] = 'timeout'
            return statuses

        await asyncio.sleep(poll_interval)
```

---

## 5. Изменения в коде

### 5.1 Файлы для изменения

| Файл | Изменения |
|------|-----------|
| `container/app/controller.py` | Новые методы: `query_zamer_sys_all()`, `process_articles_with_cache()` |
| `container/app/database.py` | Новые методы: `get_cached_listings()`, `get_listings_by_ids()`, `get_task_statuses()` |
| `container/app/models.py` | Новый dataclass: `ArticleResult` |
| `migrations/002_add_validation_status.sql` | ALTER TABLE tasks ADD validation_status |

### 5.2 Новые методы в Database

```python
# database.py

@classmethod
async def get_cached_listings(cls, articulum: str) -> List[Listing]:
    """Получить спарсенные объявления для артикула."""
    ...

@classmethod
async def get_listings_by_avito_ids(cls, avito_ids: List[str]) -> List[Listing]:
    """Получить объявления по списку avito_item_id."""
    ...

@classmethod
async def get_task_statuses(cls, avito_ids: List[str]) -> Dict[str, str]:
    """Получить статусы задач по avito_item_id."""
    ...

@classmethod
async def listing_exists_by_avito_id(cls, avito_item_id: str) -> bool:
    """Проверить существование листинга."""
    ...
```

### 5.3 Новые методы в Controller

```python
# controller.py

async def query_zamer_sys_all(self, articulum: str) -> Dict[str, List[str]]:
    """Получить все объявления (passed + rejected) для артикула."""
    ...

async def process_articles_with_cache(self, articles: List[str]) -> Dict[str, ArticleResult]:
    """Основной метод: обработка с кэшированием."""
    ...

async def get_article_results(self, articulum: str) -> ArticleResult:
    """Получить результаты для одного артикула."""
    ...
```

### 5.4 Новые модели

```python
# models.py

@dataclass
class ArticleResult:
    """Результат обработки артикула."""
    articulum: str
    listings: List[Listing]
    from_cache: int           # Сколько из кэша
    newly_parsed: int         # Сколько новых спарсено
    failed: int = 0           # Сколько не удалось спарсить

    def to_dict(self) -> Dict[str, Any]:
        return {
            "articulum": self.articulum,
            "total": len(self.listings),
            "from_cache": self.from_cache,
            "newly_parsed": self.newly_parsed,
            "failed": self.failed,
            "listings": [l.to_dict() for l in self.listings],
        }
```

---

## 6. Формат возврата данных

### 6.1 Структура результата

```python
{
    "articulum": "AR-12345",
    "total": 7,
    "from_cache": 5,
    "newly_parsed": 2,
    "failed": 0,
    "listings": [
        {
            "id": 1,
            "avito_item_id": "111111111",
            "articulum": "AR-12345",
            "title": "Запчасть для автомобиля",
            "price": 5000,
            "description": "Оригинальная запчасть...",
            "seller_name": "АвтоМагазин",
            "characteristics": {
                "Состояние": "Новое",
                "Производитель": "Toyota"
            },
            "validation_status": "passed",
            "images": [
                {"hash": "abc123...", "order": 0},
                {"hash": "def456...", "order": 1}
            ],
            "created_at": "2024-12-15T10:30:00Z"
        },
        // ... остальные listings
    ]
}
```

### 6.2 Batch результат (для файла артикулов)

```python
{
    "total_articles": 100,
    "processed": 100,
    "total_listings": 523,
    "from_cache": 412,
    "newly_parsed": 111,
    "failed": 5,
    "results": {
        "AR-12345": { ... },
        "AR-67890": { ... },
        // ...
    }
}
```

---

## 7. Диаграмма потока данных

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              ВХОДНЫЕ ДАННЫЕ                                 │
│                            articles.txt (batch)                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                     Controller.process_articles_with_cache()                │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  FOR EACH articulum:                                                        │
│  ┌────────────────────────────────────────────────────────────────────┐    │
│  │                                                                    │    │
│  │  ┌──────────────────────┐    ┌──────────────────────┐             │    │
│  │  │    zamer_sys         │    │   image_scraper      │             │    │
│  │  │                      │    │                      │             │    │
│  │  │  query_zamer_sys_all │    │  get_cached_listings │             │    │
│  │  │  (passed + rejected) │    │  (уже спарсенные)    │             │    │
│  │  └──────────┬───────────┘    └──────────┬───────────┘             │    │
│  │             │                           │                          │    │
│  │             ▼                           ▼                          │    │
│  │       all_avito_ids              cached_avito_ids                  │    │
│  │       {111, 222, 333}            {111, 222}                        │    │
│  │             │                           │                          │    │
│  │             └───────────┬───────────────┘                          │    │
│  │                         ▼                                          │    │
│  │                  new_ids = {333}                                   │    │
│  │                         │                                          │    │
│  │           ┌─────────────┴─────────────┐                            │    │
│  │           ▼                           ▼                            │    │
│  │     new_ids пусто?              new_ids есть?                      │    │
│  │           │                           │                            │    │
│  │           ▼                           ▼                            │    │
│  │   Вернуть из кэша           Создать задачи для new_ids            │    │
│  │                                       │                            │    │
│  │                                       ▼                            │    │
│  │                              Workers парсят                        │    │
│  │                                       │                            │    │
│  │                                       ▼                            │    │
│  │                              wait_for_completion                   │    │
│  │                                       │                            │    │
│  │                                       ▼                            │    │
│  │                           Объединить: кэш + новые                  │    │
│  │                                                                    │    │
│  └────────────────────────────────────────────────────────────────────┘    │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                              РЕЗУЛЬТАТ                                      │
│                                                                             │
│  Dict[articulum] → ArticleResult(listings, from_cache, newly_parsed)       │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 8. Сценарии использования

### Сценарий 1: Артикул полностью в кэше

```
Вход: articulum = "AR-001"
zamer_sys: passed=[111, 222], rejected=[333]
listings:  [111, 222, 333] (все спарсены)

Результат:
- new_ids = {} (пусто)
- Парсинг НЕ запускается
- Возврат: 3 listings из кэша
- from_cache=3, newly_parsed=0
```

### Сценарий 2: Артикул частично в кэше

```
Вход: articulum = "AR-001"
zamer_sys: passed=[111, 222, 444], rejected=[333, 555]
listings:  [111, 222, 333] (3 спарсены)

Результат:
- new_ids = {444, 555} (2 новых)
- Создаются 2 задачи
- Workers парсят 444, 555
- Возврат: 5 listings (3 кэш + 2 новых)
- from_cache=3, newly_parsed=2
```

### Сценарий 3: Артикул не в кэше

```
Вход: articulum = "AR-NEW"
zamer_sys: passed=[777, 888], rejected=[999]
listings:  [] (пусто)

Результат:
- new_ids = {777, 888, 999} (все новые)
- Создаются 3 задачи
- Workers парсят все
- Возврат: 3 listings (все новые)
- from_cache=0, newly_parsed=3
```

---

## 9. Миграция БД

### 002_add_validation_status.sql

```sql
-- Добавление поля validation_status в tasks
ALTER TABLE image_scraper.tasks
ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) DEFAULT 'passed';

-- Комментарий
COMMENT ON COLUMN image_scraper.tasks.validation_status IS
    'Статус валидации из zamer_sys: passed (final_passed=true) или rejected (final_passed=false)';

-- Индекс для фильтрации
CREATE INDEX IF NOT EXISTS idx_tasks_validation_status
ON image_scraper.tasks(validation_status);

-- Добавление поля в listings (опционально, для денормализации)
ALTER TABLE image_scraper.listings
ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) DEFAULT 'passed';
```

---

## 10. Открытые вопросы

| # | Вопрос | Варианты | Статус |
|---|--------|----------|--------|
| Q1 | Таймаут ожидания парсинга | 5 мин? 10 мин? Настраиваемый? | Не определён |
| Q2 | Что делать если парсинг failed | Возвращать partial? Retry? | Не определён |
| Q3 | Хранить ли rejected отдельно | В той же таблице listings? Отдельная? | Та же таблица |
| Q4 | Нужен ли API endpoint | Или только batch через файл? | Только batch |
| Q5 | Формат выходного файла | JSON? CSV? Оба? | Не определён |

---

## 11. Зависимости

### Существующие компоненты (не менять)

- `Worker` — парсинг остаётся без изменений
- `Parser` — сохранение listings без изменений
- `DetectorHandler` — детекция состояний без изменений
- `BrowserManager` — управление браузером без изменений

### Компоненты для изменения

- `Controller` — добавить логику кэширования
- `Database` — добавить методы чтения кэша
- `models.py` — добавить `ArticleResult`

### Новые компоненты

- Миграция БД (validation_status)
- Функция `wait_for_tasks_completion()`

---

## 12. Риски и митигация

| Риск | Вероятность | Влияние | Митигация |
|------|-------------|---------|-----------|
| Долгое ожидание парсинга | Высокая | Среднее | Таймаут + partial results |
| Race condition при параллельных запросах | Средняя | Высокое | Блокировка на уровне артикула |
| Рост размера БД (rejected) | Низкая | Низкое | Периодическая очистка старых |
| Несогласованность zamer_sys ↔ listings | Средняя | Среднее | Периодическая ресинхронизация |

---

## 13. Следующие шаги

1. [ ] Утвердить открытые вопросы (Q1-Q5)
2. [ ] Создать миграцию БД
3. [ ] Реализовать `Database.get_cached_listings()`
4. [ ] Реализовать `Controller.query_zamer_sys_all()`
5. [ ] Реализовать `Controller.process_articles_with_cache()`
6. [ ] Реализовать `wait_for_tasks_completion()`
7. [ ] Тестирование на dev окружении
8. [ ] Деплой на production

---

*Документ создан на основе анализа кодовой базы avito_data_scrape и обсуждения требований.*
