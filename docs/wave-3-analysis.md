# Полный анализ Волны 3 (Avito Parser)

**Дата анализа:** 2025-12-27
**Статус:** Требуется обсуждение перед реализацией

---

## 1. ОБЗОР КОМПОНЕНТОВ

### 1.1 avito-library (GitHub)

**Репозиторий:** https://github.com/Stepan2222000/avito-library
**Статус:** Готовая библиотека, богатый API

#### Основные функции:

| Функция | Назначение | Входные параметры | Выход |
|---------|------------|-------------------|-------|
| `parse_card()` | Парсинг одной карточки Avito | page, response, fields, max_captcha_attempts | CardParseResult |
| `parse_catalog()` | Парсинг каталога с фильтрами | page, url, city, category, fields, max_pages | CatalogParseResult |
| `detect_page_state()` | Определение состояния страницы | page, skip, priority | str (ID детектора) |
| `resolve_captcha_flow()` | Автоматическое решение капчи | page, max_attempts | bool |
| `collect_seller_items()` | Сбор товаров продавца | page, min_price, condition_titles | SellerProfileParsingResult |

#### CardData (возвращаемые данные):

```python
@dataclass
class CardData:
    title: str | None                      # Название товара
    price: int | None                      # Цена в рублях
    item_id: int | None                    # ID товара на Avito
    seller: dict[str, str | None] | None   # {"name": "...", "profile_url": "..."}
    published_at: str | None               # Дата публикации
    description: str | None                # Описание товара
    location: dict[str, str | None] | None # {"city": "...", "area": "...", "address": "..."}
    characteristics: dict[str, str] | None # {"Цвет": "Чёрный", "Материал": "Кожа"}
    views_total: int | None                # Всего просмотров
    images: list[bytes] | None             # Бинарные данные изображений
    images_urls: list[str] | None          # URL изображений
    images_errors: list[str] | None        # Ошибки загрузки картинок
    raw_html: str | None                   # Исходный HTML страницы
```

#### CardParseStatus (статусы):

```
SUCCESS          — Успешно спарсено
CAPTCHA_FAILED   — Капча не решена за max_captcha_attempts
PROXY_BLOCKED    — HTTP 403/407 (прокси заблокирован)
NOT_FOUND        — Объявление удалено или не найдено
PAGE_NOT_DETECTED — Не смогли определить тип страницы
```

#### Зависимости библиотеки:

```
playwright          # Автоматизация браузера (Chromium)
asyncpg            # Асинхронный драйвер PostgreSQL
beautifulsoup4     # Парсинг HTML
lxml               # Обработка XML/HTML
numpy              # Численные вычисления
opencv-python      # Компьютерное зрение (решение капч)
httpx >= 0.25.0    # Асинхронный HTTP-клиент
```

#### Решение капчи:

1. Детектирует Geetest-капчу
2. Извлекает изображение слайдера
3. Ищет в кэше (JSON или PostgreSQL) по хешу
4. Если не найдено — OpenCV template matching
5. Drag & drop на вычисленную позицию
6. Проверка и повтор при неудаче (до 30 попыток)

---

### 1.2 avito_data_scrape/container/ (Docker на серверах)

**Расположение:** stage3/avito_data_scrape/container/
**Статус:** Код готов

#### Структура:

```
container/
├── Dockerfile                 # Базовый образ: playwright:v1.57.0
├── docker-compose.yml         # Запуск контейнера
├── requirements.txt           # asyncpg, playwright, avito-library
└── app/
    ├── __init__.py            # Lazy loading модулей
    ├── models.py              # Task, Listing, Image, Proxy, TaskData
    ├── database.py            # PostgreSQL connection pool (Singleton)
    ├── main.py                # WorkerPool — N воркеров + Xvfb
    ├── worker.py              # Worker — цикл обработки задач
    ├── parser.py              # Parser — сохранение в БД
    ├── browser_manager.py     # BrowserManager — Playwright браузер
    ├── heartbeat_monitor.py   # HeartbeatMonitor — восстановление зависших
    └── logging_config.py      # Structured JSON логирование
```

#### worker.py — ключевой файл:

```python
# Импорт avito-library с fallback на заглушку
try:
    from avito_library import parse_card, CardParseStatus
    AVITO_LIBRARY_AVAILABLE = True
except ImportError:
    AVITO_LIBRARY_AVAILABLE = False
    # Заглушка для тестов
```

**Цикл обработки:**
1. acquire_proxy() — захват прокси (FOR UPDATE SKIP LOCKED)
2. create_browser() — Playwright с прокси
3. Основной цикл:
   - acquire_task() — захват задачи
   - page.goto(avito_url)
   - parse_card() — вызов библиотеки
   - save_card_data() — сохранение в БД
   - heartbeat update

#### database.py — операции с БД:

| Метод | Назначение |
|-------|------------|
| `acquire_task()` | FOR UPDATE SKIP LOCKED захват задачи |
| `acquire_proxy()` | FOR UPDATE SKIP LOCKED захват прокси |
| `update_task_status()` | Обновление статуса задачи |
| `create_tasks_bulk()` | Bulk insert задач |
| `get_cached_listings_batch()` | Batch получение кэша |
| `get_listings_by_avito_ids()` | Получение спарсенных данных |

---

### 1.3 avito_data_scrape/local/ (Управление)

**Расположение:** stage3/avito_data_scrape/local/
**Статус:** Код есть, но СЛОМАН (см. критическую проблему)

#### Структура:

```
local/
├── __init__.py
├── config_loader.py           # Загрузка servers.yaml + .env
├── controller.py              # ГЛАВНЫЙ ФАЙЛ — точка входа
├── deployer.py                # SSH deploy на серверы
├── deployment_controller.py   # Оркестрация деплоя
├── progress_monitor.py        # tqdm прогресс-бар
└── log_streamer.py            # SSH streaming логов
```

#### controller.py — главный API:

```python
class Controller:
    # Конфигурация zamer_sys
    ZAMER_SYS_CONFIG = {
        "host": "81.30.105.134",
        "port": 5419,
        "database": "zamer_sys",
        "user": "admin",
        "password": "Password123",
    }

    async def query_zamer_sys(articles: List[str]) -> List[TaskData]
    async def query_zamer_sys_batch(articles: List[str]) -> Dict[str, ZamerSysItems]
    async def query_zamer_sys_batch_with_prices(articles: List[str]) -> Dict[str, List[Dict]]
    async def _filter_listings_by_price(...) -> tuple[List[str], int, int, int]
    async def create_tasks(tasks: List[TaskData]) -> int
    async def load_proxies(file_path: str) -> int
    async def process_articles_with_cache(
        articles: List[str],
        timeout_seconds: int = 300,
        poll_interval: int = 5,
        min_ebay_price: Optional[Decimal] = None,
        margin_percent: Optional[float] = None,
        margin_min: Optional[float] = None,
        enable_progress_bar: bool = False,
        log_callback: Optional[Any] = None,
    ) -> Dict[str, ArticleResult]
    async def wait_for_tasks_completion(...) -> Dict[str, str]
```

---

### 1.4 Миграции БД

**Расположение:** stage3/avito_data_scrape/migrations/

#### 001_init_schema.sql:

```sql
CREATE SCHEMA IF NOT EXISTS image_scraper;

CREATE TABLE image_scraper.tasks (
    id SERIAL PRIMARY KEY,
    articulum VARCHAR(100) NOT NULL,
    avito_item_id VARCHAR(50) NOT NULL UNIQUE,
    status VARCHAR(20) DEFAULT 'pending',
    attempts INT DEFAULT 0,
    worker_id VARCHAR(50),
    heartbeat_at TIMESTAMP,
    last_error TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE image_scraper.listings (...);
CREATE TABLE image_scraper.images (...);
CREATE TABLE image_scraper.proxies (...);
```

#### 002_add_validation_status.sql:

```sql
ALTER TABLE image_scraper.tasks
ADD COLUMN validation_status VARCHAR(20) DEFAULT 'passed';
-- Для кэширования passed/rejected объявлений
```

---

## 2. КРИТИЧЕСКИЕ ПРОБЛЕМЫ

### 2.1 PASSED_LISTINGS_CTE не существует

**Проблема:**

```python
# controller.py:22
from src.db.queries import PASSED_LISTINGS_CTE
```

**Файл `src/db/queries.py` НЕ СУЩЕСТВУЕТ!**

Используется в 4 местах:
- `query_zamer_sys()` — строка 119
- `query_zamer_sys_batch()` — строка 151
- `query_zamer_sys_batch_with_prices()` — строка 195

**Результат:** ImportError при импорте Controller.

**Что это должно быть:**

SQL CTE (Common Table Expression) для выборки "прошедших валидацию" объявлений из zamer_sys.
Логика: "AI приоритет над mechanical".

**Неизвестно:**
- Какие таблицы в zamer_sys? (validation_results, catalog_listings, articulums?)
- Какой SQL реализует "AI приоритет"?

---

### 2.2 Структура проекта — avito_data_scrape вне src/

**Текущая структура:**

```
stage3/
├── src/                      ← W1, W2 (внутри)
│   ├── orchestrator/
│   ├── kb_check/
│   ├── db/
│   └── currency/
│
└── avito_data_scrape/        ← W3 (снаружи!)
    ├── container/
    ├── local/
    └── migrations/
```

**Проблемы:**
1. avito_data_scrape импортирует из `src.db.queries` (которого нет)
2. Нарушена консистентность структуры (W1, W2 внутри src/, W3 снаружи)

**Варианты решения:**

| Вариант | Описание | Плюсы | Минусы |
|---------|----------|-------|--------|
| A | Перенести в `src/avito_parser/` | Единая структура | Менять все пути |
| B | Оставить снаружи, исправить импорты | Изоляция модуля | Кривые import path |
| C | Создать общий `shared/` | Чистые зависимости | Усложнение |

**Предварительное решение:** Вариант A — перенести в `src/avito_parser/`.

---

### 2.3 HeartbeatUpdater не определён

**worker.py:27:**
```python
from .heartbeat_monitor import HeartbeatUpdater
```

**Но в heartbeat_monitor.py только HeartbeatMonitor!**

Нужно проверить: либо HeartbeatUpdater не реализован, либо это async context manager.

---

## 3. БАЗЫ ДАННЫХ

### 3.1 Актуальная схема

| БД | Порт | Назначение | Схема |
|----|------|------------|-------|
| **parts_info** | 5404 | smart→артикулы | public.smart |
| **zamer_sys** | 5419 | Источник avito_item_id | validation_results, catalog_listings, articulums |
| **ebay_validation_info** | 5401 | Очередь задач, кэш | image_scraper.* |

### 3.2 parts_info (5404)

Используется для маппинга smart_article → артикулы:

```sql
SELECT артикул FROM public.smart WHERE smart = $1
-- Результат: массив артикулов ["90919-01253", "9091901253"]
```

### 3.3 zamer_sys (5419)

Источник прошедших валидацию объявлений:

```
validation_results  — результаты AI валидации
catalog_listings    — каталог объявлений с ценами
articulums          — связь articulum ↔ avito_item_id
```

**Логика "AI приоритет над mechanical":**
- Если AI validation = passed → берём
- Если AI не запускался, mechanical = passed → берём
- AI rejection > mechanical pass

### 3.4 ebay_validation_info (5401)

Схема `image_scraper`:

```
tasks     — очередь задач парсинга
listings  — кэш спарсенных данных
images    — изображения (SHA256 дедупликация)
proxies   — прокси для воркеров
```

---

## 4. РЕШЕНИЯ ИЗ detail-wave-3.md

Эти решения уже приняты и зафиксированы:

| # | Тема | Решение |
|---|------|---------|
| 1 | Интеграция с Orchestrator | Прямой import Controller |
| 2 | Источник артикулов | smart→артикулы через таблицу smart (5404) |
| 3 | Pre-filtering по цене | Да, по min_ebay_price |
| 4 | Таймаут парсинга | Убрать (ждём все задачи) |
| 5 | Partial success | Использовать что есть |
| 6 | Мониторинг | Существующий log_callback |
| 7 | Уровень логов | Средний (прогресс каждые 10 сек + ошибки) |
| 8 | Деплой воркеров | Автоматический при запуске парсинга |
| 9 | Конфигурация серверов | В avito_data_scrape/servers.yaml |

---

## 5. ОТКРЫТЫЕ ВОПРОСЫ

### Вопрос 1: PASSED_LISTINGS_CTE

**Нужно определить:**
- Какие таблицы в zamer_sys содержат информацию о валидации?
- Как именно реализуется "AI приоритет над mechanical"?
- Какой SQL запрос?

### Вопрос 2: Структура проекта

**Решение:** Переносим в src/avito_parser/?

### Вопрос 3: auto_deploy параметр

В detail-wave-3.md решено "автодеплой при запуске", но в controller.py параметра нет.
**Добавлять?**

### Вопрос 4: timeout_seconds

detail-wave-3.md: "Убрать таймаут"
Текущий код: `timeout_seconds=300` (5 минут)
**Изменить на None по дефолту?**

### Вопрос 5: HeartbeatUpdater

Импортируется, но не определён. **Нужно реализовать?**

---

## 6. ЗАВИСИМОСТИ МЕЖДУ КОМПОНЕНТАМИ

```
ORCHESTRATOR (src/orchestrator/)
     │
     │ import Controller
     ▼
CONTROLLER (avito_data_scrape/local/controller.py)
     │
     ├─── import PASSED_LISTINGS_CTE    ← НЕ СУЩЕСТВУЕТ
     │         from src.db.queries
     │
     ├─── import Database               ← container/app/database.py
     │
     └─── import TaskData, ZamerSysItems ← container/app/models.py
            │
            ▼
      WORKER (container/app/worker.py)
            │
            ├─── import parse_card      ← avito-library (GitHub)
            │
            └─── import Database, Parser, BrowserManager
```

---

## 7. FLOW ДАННЫХ

### 7.1 Orchestrator → Controller

```python
async def process_stage_avito_parser(kb_results: dict[NextStage, list[KBCheckResult]]):
    """@alg: orchestrator/process-stage-avito-parser"""

    results_for_parsing = kb_results[NextStage.AVITO_PARSER]

    controller = Controller()
    all_results = {}

    for result in results_for_parsing:
        smart = result.smart_article

        # 1. Получить артикулы из parts_info
        articles = await get_articles_from_smart_table(smart)

        # 2. Вызвать парсер
        parsed = await controller.process_articles_with_cache(
            articles=articles,
            timeout_seconds=None,       # без таймаута
            min_ebay_price=result.min_ebay_price,  # pre-filtering
            enable_progress_bar=True,
            auto_deploy=True,           # автодеплой
        )

        all_results[smart] = parsed

    await controller.close()
    return all_results
```

### 7.2 Controller → Worker (через БД)

```
Controller.process_articles_with_cache()
     │
     ├── query_zamer_sys_batch_with_prices()  ← zamer_sys (5419)
     │
     ├── _filter_listings_by_price()          ← pre-filtering
     │
     ├── Database.get_cached_listings_batch() ← ebay_validation_info (5401)
     │
     ├── Database.create_tasks_bulk()         ← INSERT в image_scraper.tasks
     │
     └── wait_for_tasks_completion()          ← polling статусов
            │
            ▼
      Workers (на серверах)
            │
            ├── acquire_task()    ← FOR UPDATE SKIP LOCKED
            ├── parse_card()      ← avito-library
            └── save_card_data()  ← INSERT в listings, images
```

### 7.3 Маршрутизация после парсинга

```python
for smart, result in all_results.items():
    if result.newly_parsed > 0:
        # Есть новые объявления → Agent 1
        route_to_agent1(smart, result)
    elif result.from_cache > 0:
        # Всё из кэша → проверка валидности
        route_to_cache_check(smart, result)
    else:
        # Нет данных → REJECT
        route_to_reject(smart, "no_avito_data")
```

---

## 8. YAML vs РЕАЛЬНОСТЬ

### 8.1 Противоречия в algorithms.yaml

| YAML | Реальность |
|------|------------|
| timeout: 300 сек | Решение: убрать таймаут |
| Два хранилища: 5400, 5401 | Три БД: 5404, 5419, 5401 |
| Абстрактное "Готовая библиотека" | Конкретный API avito-library |

### 8.2 Что нужно обновить в YAML

1. **task 3.1** — добавить описание вызова Controller
2. **task 3.6** — исправить порты БД
3. **task 3.7** — обновить структуру результата
4. Добавить реальную архитектуру container/local

---

## 9. ПЛАН ДЕЙСТВИЙ

После закрытия вопросов:

1. **Создать PASSED_LISTINGS_CTE** — файл src/db/queries.py с SQL
2. **Перенести в src/avito_parser/** — единая структура
3. **Добавить auto_deploy** — параметр в controller.py
4. **Изменить timeout_seconds** — None по дефолту
5. **Проверить HeartbeatUpdater** — реализовать если нет
6. **Создать process_stage_avito_parser()** — в orchestrator.py
7. **Обновить algorithms.yaml** — реальная архитектура

---

## 10. ПОЛЕЗНЫЕ КОМАНДЫ

```bash
# Установить avito-library
pip install git+https://github.com/Stepan2222000/avito-library.git@main

# Найти все маркеры @alg:
grep -r "@alg:" src/ --include="*.py"

# Проверить импорты controller.py
python -c "from avito_data_scrape.local.controller import Controller"

# Применить миграции
psql -h 81.30.105.134 -p 5401 -U admin -d ebay_validation_info -f migrations/001_init_schema.sql
```

---

## ИСТОРИЯ ИЗМЕНЕНИЙ

| Дата | Изменение |
|------|-----------|
| 2025-12-27 | Первичный анализ, сбор контекста |
