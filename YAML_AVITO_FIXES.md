# YAML Avito Parser — Полное описание и инструкции по исправлению

## Обзор

Этот документ описывает **полную логику** реализации модуля Avito Parser и содержит инструкции по обновлению секции `avito-parser` в файле `algorithms.yaml`.

---

## 1. АРХИТЕКТУРА МОДУЛЯ

### Две части системы:

```
LOCAL (локальная машина)              CONTAINER (удалённые серверы)
├── controller.py (управление)        ├── worker.py (основной цикл)
├── deployer.py (SSH деплой)          ├── parser.py (сохранение в БД)
├── deployment_controller.py          ├── database.py (все DB операции)
├── progress_monitor.py               ├── browser_manager.py
├── log_streamer.py                   ├── heartbeat_monitor.py
└── config_loader.py                  └── models.py
```

### Три базы данных:

| БД | Порт | Назначение | Режим |
|----|------|------------|-------|
| `zamer_sys` | 5419 | Источник объявлений Avito (validation_results) | ТОЛЬКО ЧТЕНИЕ |
| `ebay_the_newestt` | 5404 | Цены eBay для pre-filtering | ТОЛЬКО ЧТЕНИЕ |
| `validation_info` | 5401 | Наша БД (tasks, listings, images, proxies) | ЧТЕНИЕ/ЗАПИСЬ |

---

## 2. ПОЛНЫЙ FLOW МОДУЛЯ

### 2.1 LOCAL: Управление pipeline (controller.py)

#### ШАГ 1: Точка входа
- **Метод:** `process_articles_with_cache()`
- **Вход:** Список артикулов от Orchestrator
- **Что делает:** Инициализирует весь pipeline

#### ШАГ 2: Автодеплой воркеров
- **Метод:** `_ensure_workers_deployed()`
- **Что делает:**
  - Читает конфигурацию из `servers.yaml`
  - SSH подключение к каждому серверу
  - rsync копирование `container/` → `/root/avito-scraper`
  - Генерация `.env` файла с креденшелами БД
  - `docker compose build` (установка зависимостей)
  - `docker compose up -d` (запуск воркеров)
- **Retry:** 3 попытки на сервер
- **Граничные случаи:**
  - Один сервер упал — продолжаем на остальных
  - ВСЕ серверы упали — критическая ошибка, STOP

#### ШАГ 3: Загрузка прокси
- **Метод:** `_reload_proxies()` → `load_proxies()`
- **Что делает:**
  - Читает `proxies.txt` (формат: `ip:port:user:password`)
  - Удаляет ВСЕ старые прокси из БД
  - Загружает новые прокси
- **Граничные случаи:**
  - Файл не найден — предупреждение
  - Невалидный формат строки — пропускаем, предупреждение

#### ШАГ 4: Параллельная загрузка данных из 3 БД
- **Метод:** `_load_all_data_batched()`
- **Что делает:** Одновременно (asyncio.gather) запрашивает:
  1. `query_zamer_sys_batch_with_prices()` — объявления + цены Avito (RUB)
  2. `get_ebay_prices_batch()` — все цены eBay для артикулов
  3. `Database.get_cached_listings_batch()` — уже спарсенные (кэш)
- **Оптимизация:**
  - Разбивает артикулы на chunks (по умолчанию 30)
  - Semaphore ограничивает параллельность (по умолчанию 5)

#### ШАГ 5: Расчёт цены eBay для каждого артикула
- **Метод:** `_calculate_ebay_price_for_article()`
- **Стратегии:**
  - `MIN` — минимальная цена (консервативно)
  - `AVG` — средняя цена
  - `DYNAMIC` — средняя × (1 + threshold%)
- **Параметры из конфига:** `EBAY_PRICE_STRATEGY`, `EBAY_MIN_VALID_PRICE`
- **Граничные случаи:**
  - Нет цен eBay для артикула → `None` → артикул пропускается

#### ШАГ 6: Pre-filtering по экономической выгодности
- **Метод:** `_filter_listings_by_price()`
- **Формула:**
  ```
  max_buy_price = avito_price_usd - margin
  margin = MAX(avito_price × 10%, $20)

  Если ebay_price <= max_buy_price → объявление ПРОХОДИТ
  Иначе → ФИЛЬТРУЕТСЯ (невыгодно)
  ```
- **ВАЖНО:** Доставка НЕ учитывается (вес недоступен на этом этапе)
- **Конвертация:** RUB → USD через Exchange API (курс кэшируется)
- **Граничные случаи:**
  - `price = NULL` в Avito → фильтруем
  - Ошибка конвертации валюты → фильтруем
  - Нет цены eBay → весь артикул пропускается

#### ШАГ 7: Сравнение с кэшем
- **Что делает:**
  - Для каждого артикула сравнивает `zamer_ids` с `cached_ids`
  - Находит НОВЫЕ объявления (`new_ids = zamer_ids - cached_ids`)
- **Лимит `max_per_articulum`:**
  - Если в кэше уже достаточно — новые не парсим
  - Если нужно ещё — случайная выборка до лимита

#### ШАГ 8: Создание задач в БД
- **Метод:** `Database.create_tasks_bulk()`
- **Что делает:**
  - `INSERT INTO image_scraper.tasks (articulum, avito_item_id, status='pending')`
  - `ON CONFLICT DO UPDATE SET status='pending'` (если была failed)
  - НЕ трогает `removed/completed` (удалённые не перепарсиваем)

#### ШАГ 9: Ожидание завершения парсинга
- **Метод:** `wait_for_tasks_completion()`
- **Что делает:**
  - Поллинг БД каждые N секунд
  - Проверяет статусы задач
  - Опциональный tqdm progress bar
- **Таймаут по неактивности:**
  - Если N секунд нет прогресса → выход
  - Оставшиеся задачи помечаются как `timeout`

#### ШАГ 10: Сбор результатов
- **Метод:** `Database.get_listings_by_avito_ids()`
- **Что делает:**
  - Загружает спарсенные listings из БД
  - Объединяет с кэшированными
  - Формирует `ArticleResult` для каждого артикула

#### ШАГ 11: Возврат результатов в Orchestrator
- **Выход:**
  - `Dict[articulum] → ArticleResult`
  - `PreFilterStats` — статистика фильтрации

---

### 2.2 CONTAINER: Логика воркера (worker.py)

#### ШАГ W1: Инициализация воркера
- **Метод:** `Worker.__init__()`, `_initialize()`
- **Что делает:**
  - Генерирует уникальный `worker_id`
  - Устанавливает signal handlers (SIGTERM, SIGINT)

#### ШАГ W2: Захват прокси
- **Метод:** `_acquire_proxy_with_wait()`
- **SQL:** `SELECT ... FOR UPDATE SKIP LOCKED` (атомарно)
- **Что делает:**
  - Захватывает свободный прокси из пула
  - Если нет свободных — ждёт 10 сек и повторяет
  - При shutdown — немедленный выход

#### ШАГ W3: Создание браузера
- **Метод:** `BrowserManager.create_browser()`
- **Что делает:**
  - Запускает Playwright Chromium
  - Настраивает прокси
  - Конфигурирует User-Agent, viewport

#### ШАГ W4: Основной цикл обработки
- **Метод:** `_main_loop()`
- **Условия выхода:**
  - Нет задач в очереди (`task IS NULL`)
  - Получен SIGTERM
  - Критическая ошибка

#### ШАГ W5: Захват задачи из очереди
- **Метод:** `Database.acquire_task()`
- **SQL:** `SELECT ... FOR UPDATE SKIP LOCKED ORDER BY created_at ASC`
- **Что делает:**
  - Атомарно захватывает задачу со статусом `pending`
  - Обновляет статус на `processing`
  - Устанавливает `worker_id` и `heartbeat_at`

#### ШАГ W6: Переход на страницу Avito
- **URL:** `https://www.avito.ru/items/{avito_item_id}`
- **Таймаут:** 60 секунд
- **Граничные случаи:**
  - Таймаут → retry
  - Нет response → ошибка

#### ШАГ W7: Парсинг через avito-library
- **Метод:** `parse_card()` (из avito-library)
- **Что делает внутри библиотеки:**
  - Определяет состояние страницы (карточка/капча/404/403)
  - Если капча — решает автоматически (до 30 попыток)
  - Если карточка — парсит данные
- **Поля:** title, price, description, seller, characteristics, images

#### ШАГ W8: Обработка результата парсинга
- **Статусы:**
  - `SUCCESS` → сохраняем данные
  - `PROXY_BLOCKED` (403/407) → блокируем прокси, берём новый
  - `NOT_FOUND` (404/410) → помечаем задачу как `removed`
  - `CAPTCHA_FAILED` → возвращаем в очередь БЕЗ увеличения attempts
  - `PAGE_NOT_DETECTED` → retry С увеличением attempts

#### ШАГ W9: Сохранение данных в БД
- **Метод:** `Parser.save_card_data()`
- **Что делает:**
  1. Сохраняет listing (title, price, description, seller_name, characteristics)
  2. Сохраняет images с SHA256 дедупликацией
- **Обновление статуса:** `completed` (или `completed` с warnings если часть фото не скачалась)

#### ШАГ W10: Обработка ошибок и retry
- **Метод:** `_handle_task_retry()`
- **Логика:**
  - `attempts < MAX_TASK_ATTEMPTS` → возврат в очередь (`pending`)
  - `attempts >= MAX_TASK_ATTEMPTS` → статус `failed`
- **MAX_TASK_ATTEMPTS:** 5

#### ШАГ W11: Обработка блокировки прокси
- **Метод:** `_handle_proxy_block()`
- **Что делает:**
  1. Блокирует текущий прокси в БД (`is_blocked = TRUE`)
  2. Возвращает задачу в очередь БЕЗ увеличения attempts
  3. Захватывает новый прокси
  4. Пересоздаёт браузер с новым прокси

#### ШАГ W12: Heartbeat обновление
- **Класс:** `HeartbeatUpdater` (context manager)
- **Что делает:** Каждые 30 сек обновляет `heartbeat_at` в БД
- **Зачем:** Позволяет HeartbeatMonitor определить зависшие задачи

#### ШАГ W13: Завершение воркера
- **Метод:** `_cleanup()`
- **Что делает:**
  - Закрывает браузер
  - Освобождает прокси (без блокировки)
  - Закрывает connection pool

---

### 2.3 CONTAINER: Восстановление зависших задач (heartbeat_monitor.py)

#### ШАГ H1: HeartbeatMonitor — фоновый процесс
- **Интервал проверки:** 60 секунд
- **Таймаут:** 5 минут

#### ШАГ H2: Поиск зависших задач
- **SQL:**
  ```sql
  SELECT id FROM tasks
  WHERE status = 'processing'
  AND heartbeat_at < NOW() - INTERVAL '5 minutes'
  ```

#### ШАГ H3: Возврат зависших задач в очередь
- **SQL:**
  ```sql
  UPDATE tasks SET status = 'pending', worker_id = NULL
  WHERE id = ANY($1) AND status = 'processing'
  AND heartbeat_at < NOW() - INTERVAL '5 minutes'
  ```
- **Защита от race condition:** Повторная проверка условия в UPDATE

---

## 3. МОДЕЛИ ДАННЫХ

### TaskStatus (состояния задачи):
```
pending → processing → completed
                    → failed (после 5 попыток)
                    → removed (404/410)
```

### ValidationStatus (статус листинга):
```
passed   — успешно спарсено
removed  — объявление удалено на Avito
failed   — ошибка парсинга
```

### Структура Listing:
```
- avito_item_id: str
- articulum: str
- title: str
- price: int (RUB)
- description: str
- seller_name: str
- characteristics: Dict
- images: List[bytes]
```

---

## 4. КОНФИГУРАЦИЯ

### Из src/config.py:
```python
MARGIN_PERCENT = 0.10       # 10% маржа
MARGIN_MIN_USD = 20.0       # Минимум $20
EBAY_PRICE_STRATEGY = MIN   # Стратегия расчёта цены eBay
EBAY_MIN_VALID_PRICE = 5.0  # Фильтр мусора < $5
DB_BATCH_SIZE = 30          # Размер batch для загрузки
DB_MAX_CONCURRENT_BATCHES = 5
```

### Из container (константы в коде):
```python
MAX_TASK_ATTEMPTS = 5       # Максимум попыток на задачу
HEARTBEAT_INTERVAL = 30     # Интервал heartbeat (сек)
HEARTBEAT_TIMEOUT = 5       # Таймаут heartbeat (мин)
PAGE_TIMEOUT = 60000        # Таймаут загрузки страницы (мс)
PROXY_WAIT_INTERVAL = 10    # Интервал ожидания прокси (сек)
```

---

## 5. ИНСТРУКЦИИ ПО ОБНОВЛЕНИЮ YAML

### 5.1 Что нужно сделать:

1. **Переписать секцию `avito-parser`** с учётом реальной логики
2. **Добавить секцию `avito-worker`** для логики воркера
3. **Добавить поля:** `file`, `impl_status: full`, `verified: true`
4. **Исправить description pre-filtering** — убрать упоминание доставки
5. **Добавить недостающие docs** если нужно

### 5.2 Предлагаемая структура шагов:

#### avito-parser (LOCAL):
```yaml
avito-parser:
  title: "Avito Parser — Управление pipeline"
  steps:
    start:                      # 1.1
    deploy-workers:             # 1.2
    load-proxies:               # 1.3
    load-data-from-databases:   # 1.4
    calculate-ebay-prices:      # 1.5
    pre-filter-by-price:        # 1.6
    compare-with-cache:         # 1.7
    create-tasks:               # 1.8
    wait-for-completion:        # 1.9
    collect-results:            # 1.10
    exit-results:               # 1.11
```

#### avito-worker (CONTAINER):
```yaml
avito-worker:
  title: "Avito Worker — Логика парсинга"
  steps:
    start:                      # 1.12
    acquire-proxy:              # 1.13
    create-browser:             # 1.14
    main-loop:                  # 1.15
    acquire-task:               # 1.16
    navigate-to-page:           # 1.17
    parse-card:                 # 1.18
    handle-parse-result:        # 1.19
    save-to-database:           # 1.20
    handle-errors:              # 1.21
    handle-proxy-block:         # 1.22
    cleanup:                    # 1.23
    exit-worker:                # 1.24
```

#### Немного инфраструктуры:
```yaml
avito-heartbeat:
  title: "Avito Heartbeat — Восстановление задач"
  steps:
    monitor-start:              # 1.25
    check-stuck-tasks:          # 1.26
    reset-stuck-tasks:          # 1.27
```

### 5.3 Пример полного описания шага:

```yaml
pre-filter-by-price:
  task: "1.6"
  pack: "pack-avito-parser"
  title: "Pre-filtering по экономической выгодности"
  type: process
  file: src/stages/avito_data_scrape/local/controller.py
  impl_status: full
  verified: true
  description: |
    Фильтрация объявлений Avito по экономической выгодности.

    Формула:
    max_buy_price = avito_price_usd - margin
    margin = MAX(avito_price × 10%, $20)

    Если ebay_price <= max_buy_price → объявление ПРОХОДИТ.
    Иначе → ФИЛЬТРУЕТСЯ (покупка на eBay невыгодна).

    ВАЖНО: Доставка НЕ учитывается на этом этапе (вес недоступен).

    Конвертация RUB → USD через Exchange API (курс кэшируется).

    Граничные случаи:
    - price = NULL на Avito → фильтруем
    - Ошибка конвертации валюты → фильтруем
    - Нет цены eBay → весь артикул пропускается
  flow:
    - compare-with-cache
```

### 5.4 Pack

Все шаги объединить в один pack:
```yaml
pack: "pack-avito-parser"
```

---

## 6. СВЯЗИ ФАЙЛОВ И ШАГОВ

| Шаг | Файл | Метод/Класс |
|-----|------|-------------|
| start | controller.py | `process_articles_with_cache()` |
| deploy-workers | controller.py | `_ensure_workers_deployed()` |
| load-proxies | controller.py | `_reload_proxies()` |
| load-data-from-databases | controller.py | `_load_all_data_batched()` |
| calculate-ebay-prices | controller.py | `_calculate_ebay_price_for_article()` |
| pre-filter-by-price | controller.py | `_filter_listings_by_price()` |
| compare-with-cache | controller.py | часть `process_articles_with_cache()` |
| create-tasks | database.py | `Database.create_tasks_bulk()` |
| wait-for-completion | controller.py | `wait_for_tasks_completion()` |
| collect-results | database.py | `Database.get_listings_by_avito_ids()` |
| --- | --- | --- |
| acquire-proxy | worker.py | `_acquire_proxy_with_wait()` |
| create-browser | browser_manager.py | `BrowserManager.create_browser()` |
| main-loop | worker.py | `_main_loop()` |
| acquire-task | database.py | `Database.acquire_task()` |
| navigate-to-page | worker.py | `page.goto()` |
| parse-card | worker.py | `parse_card()` (avito-library) |
| handle-parse-result | worker.py | `_process_page()` |
| save-to-database | parser.py | `Parser.save_card_data()` |
| handle-errors | worker.py | `_handle_task_retry()` |
| handle-proxy-block | worker.py | `_handle_proxy_block()` |
| cleanup | worker.py | `_cleanup()` |
| --- | --- | --- |
| check-stuck-tasks | heartbeat_monitor.py | `HeartbeatMonitor.check_stuck_tasks()` |
| reset-stuck-tasks | heartbeat_monitor.py | `HeartbeatMonitor.reset_stuck_tasks()` |

---

## 7. ЧЕГО НЕТ В ТЕКУЩЕМ YAML

1. **Шаги воркера** — отсутствуют полностью
2. **Heartbeat логика** — не описана
3. **Деплой воркеров** — упомянут поверхностно
4. **Загрузка прокси** — не описана
5. **Расчёт цены eBay** — не описан как отдельный шаг
6. **Сравнение с кэшем** — не описано детально
7. **Обработка ошибок парсинга** — не описана
8. **Блокировка прокси** — не описана

---

## 8. ИТОГОВЫЙ ЧЕКЛИСТ

- [ ] Переписать `avito-parser` с новой структурой шагов
- [ ] Добавить `avito-worker` для логики воркера
- [ ] Добавить `avito-heartbeat` для мониторинга (опционально)
- [ ] Добавить `file:` к каждому шагу
- [ ] Добавить `impl_status: full` к каждому шагу
- [ ] Добавить `verified: true` к каждому шагу
- [ ] Исправить description pre-filtering (убрать доставку)
- [ ] Проверить flow-связи между шагами
- [ ] Запустить `python generate_flowchart.py`
- [ ] Проверить что Mermaid рендерится корректно
