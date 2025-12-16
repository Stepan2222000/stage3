# Design Document: Avito Image Scraper

**Дата создания:** 2025-12-11
**Версия:** 1.0
**Статус:** Draft

---

## 📎 Связанные документы

| Файл | Роль | Когда обращаться |
|------|------|------------------|
| [requirements.md](./requirements.md) | ЧТО реализовать | При проверке соответствия требованиям, валидации AC |
| [tasks.md](./tasks.md) | В КАКОМ ПОРЯДКЕ | При планировании работы, выборе следующей задачи |

> ⚠️ **АРХИТЕКТУРНЫЕ ОГРАНИЧЕНИЯ**: Компоненты и интерфейсы из этого файла ФИКСИРОВАНЫ.
> Изменения архитектуры требуют согласования с командой и обновления requirements.md.

---

## Обзор

### Технический подход

Avito Image Scraper построен на **асинхронной распределённой архитектуре** с координацией через PostgreSQL.

**Ключевые принципы:**

1. **Separation of Concerns:**
   - **Локальная программа** — управление, деплой, мониторинг
   - **Удалённые контейнеры** — исполнение задач скрапинга

2. **Fault Tolerance:**
   - Worker изоляция через asyncio subprocesses
   - Heartbeat мониторинг для восстановления зависших задач
   - Graceful shutdown при завершении работы

3. **Distributed Coordination:**
   - `FOR UPDATE SKIP LOCKED` для атомарного захвата задач и прокси
   - PostgreSQL как единый источник истины
   - Stateless workers для горизонтального масштабирования

4. **Library Integration:**
   - avito-library для детекции состояния страниц, решения капчи, парсинга
   - Playwright для управления браузером
   - asyncpg для асинхронной работы с PostgreSQL

5. **Performance Optimization:**
   - Долгоживущие браузеры (не пересоздаём без необходимости)
   - Connection pooling для PostgreSQL
   - Параллельная обработка задач (15+ воркеров на сервер)

---

## 📋 Business Context (BABOK Strategy Analysis)

```gherkin
Feature: Avito Image Scraper - Автоматизация сбора данных с Avito

  Business Context:
  Система должна собирать изображения и данные объявлений с Avito
  для товаров, прошедших валидацию в zamer_sys. Данные используются
  для ML моделей классификации (OEM/Fake), мониторинга рынка
  автозапчастей и аналитики ценообразования.

  Business Value:
  - Автоматизация сбора данных (вместо ручной работы)
  - Полнота данных: изображения (BYTEA) + метаданные + характеристики
  - Масштабируемость: обработка тысяч объявлений за часы, а не дни
  - Надёжность: fault tolerance, heartbeat recovery, zero data loss

  Stakeholders:
  - Data Analyst (основной пользователь) — аналитика собранных данных
  - ML Engineer (вторичный) — обучение моделей на изображениях
  - Developer (реализатор) — разработка и поддержка
  - DevOps (инфраструктура) — развёртывание на серверах

  Как оператор системы
  Я хочу запустить скрапинг для списка артикулов
  Чтобы получить полные данные объявлений из zamer_sys

  Acceptance Criteria Owner: Product Team
  Last Updated: 2025-12-11
  Related Requirements: REQ-INF-001 through REQ-PAR-004 (13 requirements)

  Background:
    Given PostgreSQL БД "admin" доступна на 81.30.105.134:5419
    And PostgreSQL БД "ebay_validation_info" доступна на 81.30.105.134:5401
    And схема "image_scraper" содержит таблицы tasks, listings, images, proxies
    And avito-library установлена и доступна
    And файл proxies.txt содержит валидные прокси

  Scenario: Успешный скрапинг объявления (Happy Path)
    Given список артикулов ["ABC123", "DEF456"]
    And zamer_sys содержит объявления с final_passed=true
    When локальная программа формирует задачи в image_scraper.tasks
    And деплоит контейнеры на удалённые серверы
    And воркер захватывает задачу через FOR UPDATE SKIP LOCKED
    And воркер переходит на https://www.avito.ru/{avito_item_id}
    And детектор возвращает "card_found_detector"
    And парсер извлекает title, price, description, seller, characteristics, images
    Then данные сохранены в listings и images
    And задача обновлена в status='completed'
    And локальная программа отображает прогресс в tqdm

  Scenario: Блокировка прокси (Error Case)
    Given воркер обрабатывает задачу с прокси
    When детектор возвращает "proxy_block_403_detector"
    Then прокси обновлён в is_blocked=true
    And задача возвращена в очередь БЕЗ увеличения attempts
    And воркер захватывает новый прокси
    And браузер пересоздаётся с новым прокси
    And задача обрабатывается повторно

  Scenario: Решение капчи (Edge Case)
    Given воркер обрабатывает задачу
    When детектор возвращает "captcha_geetest_detector"
    And resolve_captcha_flow возвращает success=true
    Then детектор вызывается повторно
    And новое состояние обрабатывается

  Scenario: Восстановление зависшей задачи (Fault Tolerance)
    Given задача в статусе processing с heartbeat_at старше 5 минут
    When heartbeat monitor проверяет зависшие задачи
    Then задача обновлена в status='pending', worker_id=NULL
    And другой воркер захватывает задачу
```

---

## Архитектура

### Component Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│  LOCAL MACHINE (local_validator)                                        │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  1. Controller {#1-controller}                                    │  │
│  │     - load_articles(file_path: str) -> List[str]                  │  │
│  │     - query_zamer_sys(articles: List[str]) -> List[TaskData]      │  │
│  │     - create_tasks(tasks: List[TaskData]) -> int                  │  │
│  │     - load_proxies(file_path: str) -> int                         │  │
│  │     - start_scraping(articles: List[str]) -> None                 │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  2. Deployer {#2-deployer}                                        │  │
│  │     - deploy_to_servers(config: ServersConfig) -> List[Result]   │  │
│  │     - ssh_connect(server: ServerConfig) -> SSHClient             │  │
│  │     - copy_container(client: SSHClient, path: str) -> None       │  │
│  │     - docker_compose_up(client: SSHClient) -> None               │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  11. Progress Monitor {#11-progress-monitor}                      │  │
│  │     - poll_database(interval: int = 10) -> TaskStats             │  │
│  │     - display_progress(stats: TaskStats) -> None                 │  │
│  │     - collect_results() -> List[ListingData]                     │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
                                  │
                                  │ SSH (login/password)
                                  │ Deploy container
                                  │ Poll database
                                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  REMOTE SERVERS (1+)                                                    │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  Docker Container                                                 │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  3. Worker Pool {#3-worker-pool}                            │  │  │
│  │  │     - start_workers(count: int) -> None                     │  │  │
│  │  │     - create_worker(worker_id: int) -> asyncio.Process      │  │  │
│  │  │     - monitor_workers() -> None                             │  │  │
│  │  │     - graceful_shutdown() -> None                           │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  4. Worker {#4-worker}                                      │  │  │
│  │  │     - run() -> None                                         │  │  │
│  │  │     - acquire_task() -> Optional[Task]                      │  │  │
│  │  │     - process_task(task: Task) -> TaskResult                │  │  │
│  │  │     - update_heartbeat(task_id: int) -> None                │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  10. Browser Manager {#10-browser-manager}                  │  │  │
│  │  │     - create_browser(proxy: ProxyConfig) -> Browser         │  │  │
│  │  │     - recreate_browser(reason: str) -> Browser              │  │  │
│  │  │     - close_browser() -> None                               │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  8. Detector Handler {#8-detector-handler}                  │  │  │
│  │  │     - detect_state(page: Page, response: Response) -> str   │  │  │
│  │  │     - handle_detector(state: str, task: Task) -> Action     │  │  │
│  │  │     - handle_proxy_block() -> Action                        │  │  │
│  │  │     - handle_captcha() -> Action                            │  │  │
│  │  │     - handle_card_found() -> Action                         │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  9. Parser {#9-parser}                                      │  │  │
│  │  │     - parse_card(html: str) -> CardData                     │  │  │
│  │  │     - save_listing(card: CardData, task: Task) -> int       │  │  │
│  │  │     - save_images(images: List[bytes], listing_id) -> int   │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  6. Proxy Manager {#6-proxy-manager}                        │  │  │
│  │  │     - acquire_proxy(worker_id: str) -> Optional[Proxy]      │  │  │
│  │  │     - block_proxy(proxy_id: int) -> None                    │  │  │
│  │  │     - release_proxy(proxy_id: int) -> None                  │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  7. Heartbeat Monitor {#7-heartbeat-monitor}                │  │  │
│  │  │     - check_stuck_tasks(timeout_minutes: int) -> List[int]  │  │  │
│  │  │     - reset_stuck_tasks(task_ids: List[int]) -> None        │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
                                  │
                                  │ asyncpg (connection pool)
                                  │ FOR UPDATE SKIP LOCKED
                                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  PostgreSQL (81.30.105.134:5401)                                        │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  5. Database Module {#5-database-module}                         │  │
│  │     - get_pool() -> asyncpg.Pool                                 │  │
│  │     - acquire_task(worker_id: str) -> Optional[Task]             │  │
│  │     - update_task_status(task_id: int, status: str) -> None      │  │
│  │     - acquire_proxy(worker_id: str) -> Optional[Proxy]           │  │
│  │     - block_proxy(proxy_id: int) -> None                         │  │
│  │     - save_listing(data: ListingData) -> int                     │  │
│  │     - save_images(listing_id: int, images: List[bytes]) -> int   │  │
│  │     - check_stuck_tasks(timeout_minutes: int) -> List[int]       │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  Schema: image_scraper                                           │  │
│  │  - tasks (9 fields)                                              │  │
│  │  - listings (8 fields)                                           │  │
│  │  - images (6 fields)                                             │  │
│  │  - proxies (6 fields)                                            │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
                                  │
                                  │ SQL Query
                                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  PostgreSQL (81.30.105.134:5419) - zamer_sys                            │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  Database: admin                                                 │  │
│  │  - analytics_articulum_report (avito_item_id, articulum, ...)   │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│  EXTERNAL LIBRARY                                                       │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  avito-library (GitHub: Stepan2222000/avito-library)             │  │
│  │     - detect_page_state(page, last_response) -> str              │  │
│  │     - resolve_captcha_flow(page, max_attempts) -> (str, bool)    │  │
│  │     - parse_card(html, fields) -> CardData                       │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────────────┐
│  12. Config Module {#12-config-module}                                  │
│     - load_servers_config(path: str) -> ServersConfig                   │
│     - load_env_config() -> EnvConfig                                    │
│     - validate_config(config: Config) -> bool                           │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 🔑 ГЛАВНЫЕ АЛГОРИТМЫ

### Алгоритм 1: Обработка задачи воркером (Core Worker Loop) {#algorithm-worker-loop}

**Validates:** [REQ-PAR-001](./requirements.md#req-par-001), [REQ-DB-002](./requirements.md#req-db-002), [REQ-PAR-004](./requirements.md#req-par-004)

**Описание:** Основной цикл воркера для обработки задач из PostgreSQL очереди.

**Шаги:**

```
1. ИНИЦИАЛИЗАЦИЯ ВОРКЕРА:
   1.1. Запуск Xvfb с уникальным номером дисплея (display_num = worker_id)
        $ Xvfb :${worker_id} -screen 0 1920x1080x24 &

   1.2. Захват прокси из БД (атомарно):
        BEGIN TRANSACTION
        proxy = SELECT * FROM proxies
                WHERE is_blocked=false AND is_in_use=false
                LIMIT 1 FOR UPDATE SKIP LOCKED
        IF proxy IS NULL:
            WAIT 10 секунд, повторить 1.2
        UPDATE proxies SET is_in_use=true, worker_id=self.id WHERE id=proxy.id
        COMMIT

   1.3. Создание браузера с прокси:
        browser = await playwright.chromium.launch(
            headless=False,  # Для работы с Xvfb
            proxy={
                "server": f"http://{proxy.ip}:{proxy.port}",
                "username": proxy.user,
                "password": proxy.password
            }
        )
        context = await browser.new_context()
        page = await context.new_page()

2. ОСНОВНОЙ ЦИКЛ (WHILE есть задачи):

   2.1. Захват задачи из очереди (атомарно):
        BEGIN TRANSACTION
        task = SELECT * FROM tasks
               WHERE status='pending'
               LIMIT 1 FOR UPDATE SKIP LOCKED
        IF task IS NULL:
            COMMIT
            BREAK  # Нет задач, завершаем воркер
        UPDATE tasks SET
            status='processing',
            worker_id=self.id,
            heartbeat_at=NOW()
        WHERE id=task.id
        COMMIT

   2.2. Переход на страницу объявления:
        url = f"https://www.avito.ru/{task.avito_item_id}"
        TRY:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        EXCEPT TimeoutError:
            attempts += 1
            IF attempts >= 5:
                UPDATE tasks SET status='failed', last_error='Timeout' WHERE id=task.id
                CONTINUE  # Следующая задача
            ELSE:
                UPDATE tasks SET status='pending' WHERE id=task.id
                CONTINUE

   2.3. Обновление heartbeat (каждые 30 секунд в фоне):
        asyncio.create_task(heartbeat_updater(task.id))

   2.4. Детекция состояния страницы:
        state = await detect_page_state(page, last_response=response)
        # Вызов avito-library функции

   2.5. Обработка состояния (см. Алгоритм 2):
        action = await handle_detector(state, task, page)

   2.6. Выполнение действия:
        IF action.type == "RETRY_WITH_NEW_PROXY":
            # Блокировка старого прокси
            UPDATE proxies SET is_blocked=true WHERE id=proxy.id
            # Возврат задачи в очередь БЕЗ увеличения attempts
            UPDATE tasks SET status='pending' WHERE id=task.id
            # Закрытие браузера
            await browser.close()
            # GOTO 1.2 (захват нового прокси, новый браузер)

        ELIF action.type == "RETRY_TASK":
            # Освобождение прокси
            UPDATE proxies SET is_in_use=false, worker_id=NULL WHERE id=proxy.id
            # Возврат задачи в очередь БЕЗ увеличения attempts
            UPDATE tasks SET status='pending' WHERE id=task.id
            # CONTINUE (следующая задача)

        ELIF action.type == "MARK_REMOVED":
            UPDATE tasks SET status='removed' WHERE id=task.id
            # CONTINUE

        ELIF action.type == "SAVE_DATA":
            # Парсинг карточки (см. Алгоритм 3)
            card_data = await parse_card_and_save(page, task)
            UPDATE tasks SET status='completed' WHERE id=task.id
            # CONTINUE

        ELIF action.type == "MARK_FAILED":
            attempts += 1
            IF attempts >= 5:
                UPDATE tasks SET status='failed', attempts=5, last_error=action.error WHERE id=task.id
            ELSE:
                UPDATE tasks SET status='pending', attempts=attempts WHERE id=task.id
            # CONTINUE

3. ЗАВЕРШЕНИЕ ВОРКЕРА:
   3.1. Освобождение прокси:
        UPDATE proxies SET is_in_use=false, worker_id=NULL WHERE id=proxy.id

   3.2. Закрытие браузера:
        await browser.close()

   3.3. Остановка Xvfb:
        $ kill $(pgrep -f "Xvfb :${worker_id}")
```

**Детали реализации:**

- **Heartbeat updater** запускается как фоновая asyncio задача:
  ```python
  async def heartbeat_updater(task_id: int):
      while True:
          await asyncio.sleep(30)
          await db.execute("UPDATE tasks SET heartbeat_at=NOW() WHERE id=$1", task_id)
  ```

- **FOR UPDATE SKIP LOCKED** гарантирует атомарность:
  - Если два воркера на разных серверах пытаются захватить задачу одновременно, только один успешно заблокирует строку
  - Второй пропустит заблокированную строку и возьмёт следующую

---

### Алгоритм 2: Обработка детекторов (Detector Handling) {#algorithm-detector-handling}

**Validates:** [REQ-PAR-001](./requirements.md#req-par-001)

**Описание:** Приоритетная обработка 9 детекторов из avito-library.

**Шаги:**

```
INPUT: state (string) — результат detect_page_state()
       task (Task) — текущая задача
       page (Page) — Playwright page object

OUTPUT: action (Action) — действие для воркера

1. IF state == "proxy_block_403_detector" OR state == "proxy_auth_407_detector":
   # Прокси заблокирован навсегда
   RETURN Action(
       type="RETRY_WITH_NEW_PROXY",
       reason="Proxy blocked (403 or 407)"
   )

2. ELIF state == "captcha_geetest_detector" OR
        state == "proxy_block_429_detector" OR
        state == "continue_button_detector":
   # Капча или Rate Limit

   2.1. Попытка решения капчи:
        html, success = await resolve_captcha_flow(page, max_attempts=3)
        # Вызов avito-library функции

   2.2. IF success == true:
        # Капча решена, повторная детекция
        new_state = await detect_page_state(page, last_response=None)
        # Рекурсивный вызов для нового состояния
        RETURN await handle_detector(new_state, task, page)

   2.3. ELSE:
        # Капча НЕ решена, прокси рабочий (просто не повезло)
        RETURN Action(
            type="RETRY_TASK",
            reason="Captcha not solved after 3 attempts"
        )

3. ELIF state == "removed_or_not_found_detector":
   # Объявление удалено/не найдено
   RETURN Action(
       type="MARK_REMOVED",
       reason="Listing removed or not found (404/410)"
   )

4. ELIF state == "card_found_detector":
   # Карточка товара найдена, переход к парсингу
   RETURN Action(
       type="SAVE_DATA",
       reason="Card found, proceed to parsing"
   )

5. ELIF state == "not_detected":
   # Ни один детектор не сработал (проблема с задачей или новый edge case)
   RETURN Action(
       type="MARK_FAILED",
       reason="No detector matched, unknown page state",
       error=f"Unknown state for task {task.id}, avito_item_id {task.avito_item_id}"
   )

6. ELSE:
   # Неизвестный детектор (не должно произойти)
   LOG ERROR: f"Unknown detector state: {state}"
   RETURN Action(
       type="MARK_FAILED",
       reason="Unknown detector state",
       error=f"Detector returned unexpected state: {state}"
   )
```

**Порядок приоритетов детекторов (важно!):**

1. **Proxy blocks (403, 407)** — высший приоритет, влияют на все последующие запросы
2. **Captcha/Rate Limit (429, captcha, continue)** — попытка решения
3. **Removed (404/410)** — финальный статус для задачи
4. **Card found (200)** — успешный путь
5. **Not detected** — fallback для неопределённых ситуаций

---

### Алгоритм 3: Парсинг карточки и сохранение (Parse and Save) {#algorithm-parse-save}

**Validates:** [REQ-PAR-002](./requirements.md#req-par-002)

**Описание:** Извлечение данных объявления через avito-library и сохранение в PostgreSQL.

**Шаги:**

```
INPUT: page (Page) — Playwright page object
       task (Task) — текущая задача

OUTPUT: listing_id (int) — ID сохранённого листинга

1. ПОЛУЧЕНИЕ HTML:
   html = await page.content()
   # Полный HTML страницы

2. ПАРСИНГ ЧЕРЕЗ avito-library:
   TRY:
       card_data = await parse_card(
           html,
           fields=[
               'title',           # Заголовок объявления
               'price',           # Цена (целое число)
               'description',     # Описание (текст)
               'seller',          # {name: str, profile_url: str}
               'characteristics', # dict key-value (бренд, модель, OEM, ...)
               'images'           # List[bytes] — скачиваются автоматически!
           ]
       )
   EXCEPT Exception as e:
       # Частичный парсинг провалился
       LOG ERROR: f"Parse failed for task {task.id}: {e}"
       RETURN Action(type="MARK_FAILED", error=str(e))

3. СОХРАНЕНИЕ ЛИСТИНГА В БД:
   BEGIN TRANSACTION

   listing_id = INSERT INTO listings (
       task_id,
       avito_item_id,
       articulum,
       title,
       price,
       description,
       seller_name,
       characteristics  -- JSONB
   ) VALUES (
       task.id,
       task.avito_item_id,
       task.articulum,
       card_data.title,
       card_data.price,
       card_data.description,
       card_data.seller['name'] IF card_data.seller ELSE NULL,
       card_data.characteristics  -- dict → JSONB
   ) RETURNING id

4. СОХРАНЕНИЕ ИЗОБРАЖЕНИЙ:
   FOR i, image_bytes IN enumerate(card_data.images):
       # Вычисление SHA256 для дедупликации
       image_hash = hashlib.sha256(image_bytes).hexdigest()

       # Проверка дубликата
       exists = SELECT COUNT(*) FROM images WHERE image_hash = image_hash
       IF exists > 0:
           LOG INFO: f"Image {i+1} already exists (hash: {image_hash[:16]}...)"
           CONTINUE

       # Сохранение нового изображения
       INSERT INTO images (
           listing_id,
           image_order,
           image_data,   -- BYTEA
           image_hash,
           file_size,
           created_at
       ) VALUES (
           listing_id,
           i + 1,
           image_bytes,
           image_hash,
           len(image_bytes),
           NOW()
       )

   COMMIT

5. ЧАСТИЧНЫЙ ПАРСИНГ (если images не скачались):
   IF len(card_data.images) == 0 AND card_data.images_errors:
       # Изображения не скачались, но остальные данные есть
       LOG WARNING: f"Images failed for task {task.id}: {card_data.images_errors}"
       # Сохраняем листинг без изображений (шаги 3-4 без цикла)
       # Задача всё равно помечается 'completed' — данные есть!

6. ВОЗВРАТ:
   RETURN listing_id
```

**Детали avito-library.parse_card():**

- **Автоматическое скачивание изображений:**
  - Макс размер: 10MB на изображение
  - Retry: 1s, 2s, 4s (exponential backoff)
  - Параллельно до 10 изображений
  - Валидация magic bytes (JPEG, PNG, WebP, GIF)

- **Формат characteristics (JSONB):**
  ```json
  {
    "Бренд": "Toyota",
    "Модель": "Camry",
    "OEM номер": "90919-02248",
    "Состояние": "Новое"
  }
  ```

---

### Алгоритм 4: Heartbeat мониторинг (Stuck Task Recovery) {#algorithm-heartbeat-monitor}

**Validates:** [REQ-DB-004](./requirements.md#req-db-004)

**Описание:** Периодическая проверка и восстановление зависших задач.

**Шаги:**

```
ЗАПУСКАЕТСЯ: каждые 60 секунд (фоновая asyncio задача)

1. ПОИСК ЗАВИСШИХ ЗАДАЧ:
   stuck_tasks = SELECT id, worker_id, heartbeat_at, avito_item_id
                 FROM tasks
                 WHERE status = 'processing'
                 AND heartbeat_at < NOW() - INTERVAL '5 minutes'

2. ЕСЛИ ЗАВИСШИЕ ЗАДАЧИ НАЙДЕНЫ:
   FOR task IN stuck_tasks:
       LOG WARNING: f"Stuck task detected: id={task.id}, worker={task.worker_id}, " \
                    f"last_heartbeat={task.heartbeat_at}, avito_id={task.avito_item_id}"

       BEGIN TRANSACTION
       UPDATE tasks
       SET status = 'pending',
           worker_id = NULL
       WHERE id = task.id
       COMMIT

3. ЛОГИРОВАНИЕ СТАТИСТИКИ:
   IF len(stuck_tasks) > 0:
       LOG INFO: f"Recovered {len(stuck_tasks)} stuck tasks"

4. SLEEP 60 секунд, GOTO 1
```

**Критические параметры:**

- **Timeout:** 5 минут — баланс между false positives (долгие задачи) и recovery time
- **Проверка:** каждые 60 секунд — не слишком частая, не слишком редкая
- **Действие:** возврат в `pending` — задача будет захвачена другим воркером

---

### Алгоритм 5: Деплой на удалённые серверы (SSH Deployment) {#algorithm-deploy}

**Validates:** [REQ-INF-001](./requirements.md#req-inf-001)

**Описание:** Развёртывание Docker контейнеров на серверах по SSH (логин/пароль).

**Шаги:**

```
INPUT: servers_config (List[ServerConfig]) — список серверов из servers.yaml

OUTPUT: results (List[DeployResult]) — статусы деплоя

1. ПАРАЛЛЕЛЬНЫЙ ДЕПЛОЙ:
   FOR server IN servers_config (параллельно через asyncio.gather):

       1.1. SSH ПОДКЛЮЧЕНИЕ:
            TRY:
                ssh_client = paramiko.SSHClient()
                ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                ssh_client.connect(
                    hostname=server.host,
                    username=server.user,
                    password=server.password,  # НЕ SSH ключи!
                    timeout=30
                )
            EXCEPT Exception as e:
                LOG ERROR: f"SSH connect failed for {server.host}: {e}"
                results.append(DeployResult(server=server.host, success=False, error=str(e)))
                CONTINUE  # Продолжаем с другими серверами

       1.2. КОПИРОВАНИЕ КОНТЕЙНЕРА:
            TRY:
                sftp = ssh_client.open_sftp()
                remote_path = f"/opt/avito-scraper-{server.host}"

                # Создание директории
                ssh_client.exec_command(f"mkdir -p {remote_path}")

                # Копирование файлов
                FOR local_file IN ["Dockerfile", "docker-compose.yml", "requirements.txt", "app/"]:
                    sftp.put(local_file, f"{remote_path}/{local_file}")

                sftp.close()
            EXCEPT Exception as e:
                LOG ERROR: f"File copy failed for {server.host}: {e}"
                results.append(DeployResult(server=server.host, success=False, error=str(e)))
                CONTINUE

       1.3. СОЗДАНИЕ .env НА СЕРВЕРЕ:
            env_content = f"""
DB_HOST=81.30.105.134
DB_PORT=5401
DB_NAME=ebay_validation_info
DB_USER=admin
DB_PASSWORD=Password123
WORKERS_COUNT={server.workers_count}
HEARTBEAT_TIMEOUT_MINUTES=5
MAX_TASK_ATTEMPTS=5
            """
            ssh_client.exec_command(f"echo '{env_content}' > {remote_path}/.env")

       1.4. DOCKER COMPOSE BUILD & UP:
            TRY:
                # Build
                stdin, stdout, stderr = ssh_client.exec_command(
                    f"cd {remote_path} && docker-compose build"
                )
                exit_code = stdout.channel.recv_exit_status()
                IF exit_code != 0:
                    error = stderr.read().decode()
                    LOG ERROR: f"Docker build failed for {server.host}: {error}"
                    results.append(DeployResult(server=server.host, success=False, error=error))
                    CONTINUE

                # Up (detached mode)
                stdin, stdout, stderr = ssh_client.exec_command(
                    f"cd {remote_path} && docker-compose up -d"
                )
                exit_code = stdout.channel.recv_exit_status()
                IF exit_code != 0:
                    error = stderr.read().decode()
                    LOG ERROR: f"Docker up failed for {server.host}: {error}"
                    results.append(DeployResult(server=server.host, success=False, error=error))
                    CONTINUE

                LOG INFO: f"Deploy successful for {server.host} with {server.workers_count} workers"
                results.append(DeployResult(server=server.host, success=True, workers=server.workers_count))

            EXCEPT Exception as e:
                LOG ERROR: f"Docker deploy failed for {server.host}: {e}"
                results.append(DeployResult(server=server.host, success=False, error=str(e)))

       1.5. ЗАКРЫТИЕ SSH:
            ssh_client.close()

2. АГРЕГАЦИЯ РЕЗУЛЬТАТОВ:
   successful = [r for r in results if r.success]
   failed = [r for r in results if not r.success]

   LOG INFO: f"Deploy completed: {len(successful)} success, {len(failed)} failed"
   IF len(failed) > 0:
       LOG WARNING: f"Failed servers: {[r.server for r in failed]}"

3. ВОЗВРАТ:
   RETURN results
```

**Важные детали:**

- **Параллельный деплой:** asyncio.gather для одновременного развёртывания на всех серверах
- **Изоляция ошибок:** провал на одном сервере НЕ блокирует остальные
- **Логин/пароль:** используется `paramiko.SSHClient.connect(password=...)`, НЕ SSH ключи
- **.env генерация:** параметры БД и воркеров передаются через .env файл

---

## Sequence Diagram: Happy Path (Успешная обработка задачи) {#sequence-happy-path}

**Validates:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-DB-002](./requirements.md#req-db-002), [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-002](./requirements.md#req-par-002)

```
Локальная      Deployer    PostgreSQL     Worker       Browser    avito-library   Avito
Программа                   (image_scraper)            (Playwright)
    │              │              │            │            │            │            │
    │ 1. Загрузка  │              │            │            │            │            │
    │ артикулов    │              │            │            │            │            │
    │──────────────┤              │            │            │            │            │
    │              │              │            │            │            │            │
    │ 2. Запрос zamer_sys         │            │            │            │            │
    │──────────────────────────►  │            │            │            │            │
    │ (final_passed=true)         │            │            │            │            │
    │                             │            │            │            │            │
    │ 3. Формирование задач       │            │            │            │            │
    │──────────────────────────►  │            │            │            │            │
    │ INSERT INTO tasks           │            │            │            │            │
    │◄──────────────────────────  │            │            │            │            │
    │ (100 tasks created)         │            │            │            │            │
    │              │              │            │            │            │            │
    │ 4. Деплой на серверы        │            │            │            │            │
    │──────────────►              │            │            │            │            │
    │              │ 5. SSH connect (login/password)       │            │            │
    │              │──────────────────────────►│            │            │            │
    │              │              │            │            │            │            │
    │              │ 6. Copy container + docker-compose up │            │            │
    │              │──────────────────────────►│            │            │            │
    │              │              │            │            │            │            │
    │              │              │ 7. Worker запущен      │            │            │
    │              │              │◄───────────┤            │            │            │
    │              │              │            │            │            │            │
    │              │              │ 8. Захват прокси (FOR UPDATE SKIP LOCKED)       │
    │              │              │◄───────────┤            │            │            │
    │              │              │            │            │            │            │
    │              │              │            │ 9. Создание браузера с прокси      │
    │              │              │            │────────────►            │            │
    │              │              │            │◄────────────            │            │
    │              │              │            │            │            │            │
    │              │              │ 10. Захват задачи (FOR UPDATE SKIP LOCKED)      │
    │              │              │◄───────────┤            │            │            │
    │              │              │ UPDATE status='processing'           │            │
    │              │              │            │            │            │            │
    │              │              │            │ 11. goto(avito_item_id)│            │
    │              │              │            │────────────►────────────────────────►│
    │              │              │            │◄────────────────────────────────────┤
    │              │              │            │ response (200 OK)      │            │
    │              │              │            │            │            │            │
    │              │              │            │ 12. detect_page_state(page, response)│
    │              │              │            │────────────────────────►            │
    │              │              │            │◄────────────────────────            │
    │              │              │            │ "card_found_detector"  │            │
    │              │              │            │            │            │            │
    │              │              │            │ 13. page.content()     │            │
    │              │              │            │────────────►            │            │
    │              │              │            │◄────────────            │            │
    │              │              │            │ html (full page HTML)  │            │
    │              │              │            │            │            │            │
    │              │              │            │ 14. parse_card(html, fields=[...])  │
    │              │              │            │────────────────────────►            │
    │              │              │            │◄────────────────────────            │
    │              │              │            │ CardData (title, price, images, ...) │
    │              │              │            │            │            │            │
    │              │              │ 15. INSERT INTO listings             │            │
    │              │              │◄───────────┤            │            │            │
    │              │              │ listing_id │            │            │            │
    │              │              │            │            │            │            │
    │              │              │ 16. INSERT INTO images (10 штук)    │            │
    │              │              │◄───────────┤            │            │            │
    │              │              │            │            │            │            │
    │              │              │ 17. UPDATE tasks status='completed'  │            │
    │              │              │◄───────────┤            │            │            │
    │              │              │            │            │            │            │
    │ 18. Поллинг БД (каждые 10 сек)          │            │            │            │
    │──────────────────────────►  │            │            │            │            │
    │◄──────────────────────────  │            │            │            │            │
    │ (completed=1, pending=99)   │            │            │            │            │
    │              │              │            │            │            │            │
    │ 19. tqdm обновление         │            │            │            │            │
    │ [#####-----] 1/100          │            │            │            │            │
    │              │              │            │            │            │            │
    │              │              │ 20. Worker продолжает обработку следующих задач │
    │              │              │◄───────────┤            │            │            │
```

**Пошаговое описание:**

1. **Загрузка артикулов:** Локальная программа читает входные данные (Excel, CSV, список)
2. **Запрос zamer_sys:** SQL запрос к БД `admin` на порту 5419, фильтр `final_passed=true`
3. **Формирование задач:** Массовый INSERT в таблицу `image_scraper.tasks`
4. **Деплой:** Локальная программа вызывает Deployer для развёртывания на серверах
5. **SSH connect:** Подключение по логину/паролю (не SSH ключи)
6. **Docker deploy:** Копирование файлов + `docker-compose build && up -d`
7. **Worker старт:** Воркер запускается как asyncio subprocess внутри контейнера
8. **Захват прокси:** Атомарный SELECT ... FOR UPDATE SKIP LOCKED из таблицы `proxies`
9. **Создание браузера:** Playwright запускает Chromium с прокси
10. **Захват задачи:** Атомарный SELECT ... FOR UPDATE SKIP LOCKED из таблицы `tasks`
11. **Переход на Avito:** `page.goto()` с получением HTTP response
12. **Детекция:** avito-library определяет состояние страницы (капча, блокировка, карточка)
13. **Получение HTML:** Полный HTML страницы для парсинга
14. **Парсинг:** avito-library извлекает данные и скачивает изображения
15. **Сохранение листинга:** INSERT в таблицу `listings`
16. **Сохранение изображений:** Массовый INSERT в таблицу `images` (BYTEA + SHA256)
17. **Обновление статуса:** Задача помечается `completed`
18. **Поллинг:** Локальная программа проверяет прогресс каждые 10 секунд
19. **tqdm:** Обновление progress bar
20. **Продолжение:** Воркер захватывает следующую задачу (GOTO шаг 10)

---

## Sequence Diagram: Error Case (Блокировка прокси) {#sequence-error-proxy-block}

**Validates:** [REQ-DB-003](./requirements.md#req-db-003), [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-004](./requirements.md#req-par-004)

```
Worker       PostgreSQL     Browser    avito-library   Avito
  │         (image_scraper)     │            │            │
  │              │              │            │            │
  │ 1. Захват задачи           │            │            │
  │◄─────────────┤              │            │            │
  │              │              │            │            │
  │ 2. goto(avito_item_id)      │            │            │
  │──────────────────────────────────────────────────────►│
  │◄──────────────────────────────────────────────────────┤
  │ response (403 Forbidden)    │            │            │
  │              │              │            │            │
  │ 3. detect_page_state(page, response)     │            │
  │──────────────────────────────────────────►            │
  │◄──────────────────────────────────────────            │
  │ "proxy_block_403_detector"  │            │            │
  │              │              │            │            │
  │ 4. handle_detector() → RETRY_WITH_NEW_PROXY          │
  │              │              │            │            │
  │ 5. UPDATE proxies is_blocked=true        │            │
  │──────────────►              │            │            │
  │              │              │            │            │
  │ 6. UPDATE tasks status='pending' (БЕЗ attempts++)    │
  │──────────────►              │            │            │
  │              │              │            │            │
  │ 7. browser.close()          │            │            │
  │──────────────────────────►  │            │            │
  │              │              │            │            │
  │ 8. Захват нового прокси (FOR UPDATE SKIP LOCKED)     │
  │◄─────────────┤              │            │            │
  │              │              │            │            │
  │ 9. Создание нового браузера с новым прокси           │
  │──────────────────────────►  │            │            │
  │◄──────────────────────────  │            │            │
  │              │              │            │            │
  │ 10. Задача снова в очереди, другой воркер захватывает│
  │              │◄─────────────┤            │            │
  │              │ (тот же или другой воркер)│            │
  │              │              │            │            │
  │ 11. Повторная обработка с новым прокси   │            │
  │──────────────────────────────────────────────────────►│
  │◄──────────────────────────────────────────────────────┤
  │ response (200 OK) — успех!  │            │            │
```

**Ключевые моменты:**

- **attempts НЕ увеличивается** — проблема в прокси, не в задаче
- **Прокси блокируется навсегда** — `is_blocked=true`, больше не используется
- **Браузер пересоздаётся** — старый контекст больше не валиден
- **Бесконечный retry** — задача будет обрабатываться пока не получится или не кончатся прокси

---

## Компоненты и интерфейсы

### 1. Controller {#1-controller}

**Validates:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-INF-001](./requirements.md#req-inf-001), [REQ-DB-005](./requirements.md#req-db-005)

**Location:** `local_validator/avito_scraper/controller.py`

**Purpose:** Управление процессом скрапинга: загрузка задач, деплой, мониторинг.

**Key Methods:**

```python
from typing import List
from dataclasses import dataclass
import asyncpg

@dataclass
class TaskData:
    articulum: str
    avito_item_id: str

class Controller:
    def __init__(self, config: Config):
        self.config = config
        self.db_pool: asyncpg.Pool = None

    async def load_articles(self, file_path: str) -> List[str]:
        """
        Загружает список артикулов из входного файла.

        Args:
            file_path: Путь к файлу (Excel, CSV, txt)

        Returns:
            Список артикулов
        """
        # Реализация зависит от формата входных данных
        pass

    async def query_zamer_sys(self, articles: List[str]) -> List[TaskData]:
        """
        Запрос к zamer_sys для получения объявлений с final_passed=true.

        Args:
            articles: Список артикулов для поиска

        Returns:
            Список TaskData с avito_item_id и articulum

        Validates: REQ-DB-001-2
        """
        # Подключение к zamer_sys (81.30.105.134:5419)
        conn = await asyncpg.connect(
            host='81.30.105.134',
            port=5419,
            database='admin',
            user='admin',
            password='Password123'
        )

        query = """
            SELECT avito_item_id, articulum
            FROM analytics_articulum_report
            WHERE articulum = ANY($1)
            AND final_passed = true
        """
        rows = await conn.fetch(query, articles)
        await conn.close()

        return [TaskData(articulum=r['articulum'], avito_item_id=r['avito_item_id'])
                for r in rows]

    async def create_tasks(self, tasks: List[TaskData]) -> int:
        """
        Создаёт задачи в image_scraper.tasks.

        Args:
            tasks: Список TaskData для создания

        Returns:
            Количество созданных задач

        Validates: REQ-DB-001-4, REQ-DB-001-5
        """
        async with self.db_pool.acquire() as conn:
            query = """
                INSERT INTO image_scraper.tasks
                    (articulum, avito_item_id, status)
                VALUES ($1, $2, 'pending')
                ON CONFLICT (avito_item_id) DO NOTHING
            """
            results = await conn.executemany(
                query,
                [(t.articulum, t.avito_item_id) for t in tasks]
            )
            return len(results)

    async def load_proxies(self, file_path: str) -> int:
        """
        Загружает прокси из файла в БД.

        Args:
            file_path: Путь к proxies.txt (формат: ip:port:user:password)

        Returns:
            Количество загруженных прокси

        Validates: REQ-DB-005-1, REQ-DB-005-2, REQ-DB-005-3
        """
        with open(file_path, 'r') as f:
            proxies = [line.strip() for line in f if line.strip() and not line.startswith('#')]

        async with self.db_pool.acquire() as conn:
            # Удаление старых прокси
            await conn.execute("DELETE FROM image_scraper.proxies")

            # Вставка новых
            query = """
                INSERT INTO image_scraper.proxies
                    (proxy_address, is_blocked, is_in_use)
                VALUES ($1, false, false)
            """
            await conn.executemany(query, [(p,) for p in proxies])

        return len(proxies)

    async def start_scraping(self, articles: List[str]) -> None:
        """
        Главная функция запуска скрапинга.

        Args:
            articles: Список артикулов для обработки

        Validates: REQ-INF-001
        """
        # 1. Инициализация connection pool
        self.db_pool = await asyncpg.create_pool(
            host=self.config.db_host,
            port=self.config.db_port,
            database=self.config.db_name,
            user=self.config.db_user,
            password=self.config.db_password
        )

        # 2. Загрузка задач из zamer_sys
        tasks = await self.query_zamer_sys(articles)
        print(f"Found {len(tasks)} listings in zamer_sys")

        # 3. Создание задач в БД
        created = await self.create_tasks(tasks)
        print(f"Created {created} tasks in image_scraper.tasks")

        # 4. Загрузка прокси
        proxies_count = await self.load_proxies(self.config.proxies_file)
        print(f"Loaded {proxies_count} proxies")

        # 5. Деплой на серверы
        from .deployer import Deployer
        deployer = Deployer(self.config.servers)
        results = await deployer.deploy_to_servers()

        # 6. Мониторинг прогресса
        from .progress_monitor import ProgressMonitor
        monitor = ProgressMonitor(self.db_pool)
        await monitor.poll_database()
```

**🔗 Реализация:** [Task 3.1](./tasks.md#task-31), [Task 3.2](./tasks.md#task-32), [Task 12.1](./tasks.md#task-121)

---

### 2. Deployer {#2-deployer}

**Validates:** [REQ-INF-001](./requirements.md#req-inf-001)

**Location:** `local_validator/avito_scraper/deployer.py`

**Purpose:** Развёртывание Docker контейнеров на удалённых серверах по SSH (логин/пароль).

**Key Methods:**

```python
from typing import List
from dataclasses import dataclass
import paramiko
import asyncio

@dataclass
class ServerConfig:
    host: str
    user: str
    password: str
    workers_count: int

@dataclass
class DeployResult:
    server: str
    success: bool
    workers: int = 0
    error: str = None

class Deployer:
    def __init__(self, servers: List[ServerConfig]):
        self.servers = servers

    async def deploy_to_servers(self) -> List[DeployResult]:
        """
        Параллельное развёртывание на всех серверах.

        Returns:
            Список DeployResult для каждого сервера

        Validates: REQ-INF-001-1, REQ-INF-001-5
        """
        tasks = [self._deploy_to_server(server) for server in self.servers]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Обработка исключений
        final_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                final_results.append(DeployResult(
                    server=self.servers[i].host,
                    success=False,
                    error=str(result)
                ))
            else:
                final_results.append(result)

        return final_results

    async def _deploy_to_server(self, server: ServerConfig) -> DeployResult:
        """
        Деплой на один сервер.

        Validates: REQ-INF-001-2, REQ-INF-001-3, REQ-INF-001-4
        """
        try:
            # SSH подключение (логин/пароль)
            ssh_client = await self._ssh_connect(server)

            # Копирование контейнера
            await self._copy_container(ssh_client, server)

            # Docker compose up
            await self._docker_compose_up(ssh_client, server)

            ssh_client.close()

            return DeployResult(
                server=server.host,
                success=True,
                workers=server.workers_count
            )

        except Exception as e:
            return DeployResult(
                server=server.host,
                success=False,
                error=str(e)
            )

    async def _ssh_connect(self, server: ServerConfig) -> paramiko.SSHClient:
        """
        SSH подключение по логину/паролю (НЕ ключи).

        Validates: REQ-INF-001-1
        """
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        # ВАЖНО: используем password, НЕ key_filename
        client.connect(
            hostname=server.host,
            username=server.user,
            password=server.password,
            timeout=30
        )

        return client

    async def _copy_container(self, client: paramiko.SSHClient, server: ServerConfig) -> None:
        """
        Копирование Docker контейнера на сервер.

        Validates: REQ-INF-001-2
        """
        sftp = client.open_sftp()
        remote_path = f"/opt/avito-scraper-{server.host}"

        # Создание директории
        client.exec_command(f"mkdir -p {remote_path}")

        # Копирование файлов
        files = [
            "Dockerfile",
            "docker-compose.yml",
            "requirements.txt",
            "app/main.py",
            "app/worker.py",
            "app/database.py",
            "app/config.py",
            # ... остальные файлы
        ]

        for local_file in files:
            remote_file = f"{remote_path}/{local_file}"
            sftp.put(local_file, remote_file)

        # Генерация .env
        env_content = f"""
DB_HOST=81.30.105.134
DB_PORT=5401
DB_NAME=ebay_validation_info
DB_USER=admin
DB_PASSWORD=Password123
WORKERS_COUNT={server.workers_count}
HEARTBEAT_TIMEOUT_MINUTES=5
MAX_TASK_ATTEMPTS=5
"""
        with sftp.open(f"{remote_path}/.env", 'w') as f:
            f.write(env_content)

        sftp.close()

    async def _docker_compose_up(self, client: paramiko.SSHClient, server: ServerConfig) -> None:
        """
        Запуск docker-compose build && up -d.

        Validates: REQ-INF-001-3, REQ-INF-001-4
        """
        remote_path = f"/opt/avito-scraper-{server.host}"

        # Build
        stdin, stdout, stderr = client.exec_command(
            f"cd {remote_path} && docker-compose build"
        )
        exit_code = stdout.channel.recv_exit_status()
        if exit_code != 0:
            raise Exception(f"Docker build failed: {stderr.read().decode()}")

        # Up (detached)
        stdin, stdout, stderr = client.exec_command(
            f"cd {remote_path} && docker-compose up -d"
        )
        exit_code = stdout.channel.recv_exit_status()
        if exit_code != 0:
            raise Exception(f"Docker up failed: {stderr.read().decode()}")
```

**🔗 Реализация:** [Task 1.1](./tasks.md#task-11), [Task 1.2](./tasks.md#task-12), [Task 1.3](./tasks.md#task-13)

---

### 3. Worker Pool {#3-worker-pool}

**Validates:** [REQ-INF-002](./requirements.md#req-inf-002)

**Location:** `container/app/main.py`

**Purpose:** Управление пулом воркеров (asyncio subprocesses) с изоляцией.

**Key Methods:**

```python
import asyncio
import signal
from typing import List

class WorkerPool:
    def __init__(self, workers_count: int):
        self.workers_count = workers_count
        self.worker_processes: List[asyncio.subprocess.Process] = []
        self.running = True

    async def start_workers(self) -> None:
        """
        Запуск N воркеров как независимые asyncio subprocesses.

        Validates: REQ-INF-002-1, REQ-INF-002-2
        """
        for worker_id in range(1, self.workers_count + 1):
            process = await self._create_worker(worker_id)
            self.worker_processes.append(process)

        print(f"Started {len(self.worker_processes)} workers")

        # Установка signal handlers для graceful shutdown
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)

        # Мониторинг воркеров
        await self._monitor_workers()

    async def _create_worker(self, worker_id: int) -> asyncio.subprocess.Process:
        """
        Создание одного воркера с уникальным Xvfb дисплеем.

        Validates: REQ-INF-002-2
        """
        # Запуск Xvfb для этого воркера
        display_num = worker_id
        xvfb_process = await asyncio.create_subprocess_exec(
            'Xvfb', f':{display_num}',
            '-screen', '0', '1920x1080x24',
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL
        )

        # Запуск воркера
        env = os.environ.copy()
        env['DISPLAY'] = f':{display_num}'
        env['WORKER_ID'] = str(worker_id)

        worker_process = await asyncio.create_subprocess_exec(
            'python', '-m', 'app.worker',
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        return worker_process

    async def _monitor_workers(self) -> None:
        """
        Мониторинг воркеров и автоматический перезапуск при падении.

        Validates: REQ-INF-002-3
        """
        while self.running:
            for i, process in enumerate(self.worker_processes):
                if process.returncode is not None:
                    # Воркер упал, перезапускаем
                    worker_id = i + 1
                    print(f"Worker {worker_id} crashed, restarting...")

                    new_process = await self._create_worker(worker_id)
                    self.worker_processes[i] = new_process

            await asyncio.sleep(5)

    async def graceful_shutdown(self) -> None:
        """
        Graceful shutdown всех воркеров.

        Validates: REQ-INF-001-6, REQ-INF-002-4
        """
        self.running = False
        print("Shutting down workers...")

        # Отправка SIGTERM всем воркерам
        for process in self.worker_processes:
            process.terminate()

        # Ожидание завершения (макс 30 секунд)
        await asyncio.wait_for(
            asyncio.gather(*[p.wait() for p in self.worker_processes]),
            timeout=30
        )

        # Удаление всех Xvfb дисплеев
        for worker_id in range(1, self.workers_count + 1):
            await asyncio.create_subprocess_exec(
                'pkill', '-f', f'Xvfb :{worker_id}'
            )

        print("All workers stopped")

    def _signal_handler(self, signum, frame):
        """Handler для SIGTERM/SIGINT."""
        asyncio.create_task(self.graceful_shutdown())
```

**🔗 Реализация:** [Task 2.1](./tasks.md#task-21), [Task 2.2](./tasks.md#task-22)

---

### 4. Worker {#4-worker}

**Validates:** [REQ-DB-002](./requirements.md#req-db-002), [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-003](./requirements.md#req-par-003)

**Location:** `container/app/worker.py`

**Purpose:** Обработка задач скрапинга (основной исполнитель).

**Key Methods:**

```python
from typing import Optional
from dataclasses import dataclass
import asyncio
from playwright.async_api import async_playwright, Page, Response

@dataclass
class Task:
    id: int
    articulum: str
    avito_item_id: str
    attempts: int

class Worker:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id
        self.browser = None
        self.proxy = None
        self.running = True

    async def run(self) -> None:
        """
        Главный цикл воркера (см. Алгоритм 1).

        Validates: REQ-DB-002, REQ-PAR-003
        """
        # Инициализация
        await self._initialize()

        # Основной цикл
        while self.running:
            task = await self.acquire_task()
            if task is None:
                break  # Нет задач, завершаемся

            await self.process_task(task)

        # Завершение
        await self._cleanup()

    async def _initialize(self) -> None:
        """Инициализация воркера (прокси, браузер)."""
        from .proxy_manager import ProxyManager
        from .browser_manager import BrowserManager

        # Захват прокси
        proxy_manager = ProxyManager()
        self.proxy = await proxy_manager.acquire_proxy(self.worker_id)

        if self.proxy is None:
            print(f"[Worker {self.worker_id}] No available proxies, waiting...")
            await asyncio.sleep(10)
            # Retry инициализации
            await self._initialize()
            return

        # Создание браузера
        browser_manager = BrowserManager(self.worker_id)
        self.browser = await browser_manager.create_browser(self.proxy)

    async def acquire_task(self) -> Optional[Task]:
        """
        Атомарный захват задачи из очереди.

        Returns:
            Task или None если нет задач

        Validates: REQ-DB-002-1, REQ-DB-002-2
        """
        from .database import Database
        db = Database()

        query = """
            SELECT id, articulum, avito_item_id, attempts
            FROM image_scraper.tasks
            WHERE status = 'pending'
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        """

        async with db.get_pool().acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(query)

                if row is None:
                    return None

                # Обновление статуса
                await conn.execute(
                    """UPDATE image_scraper.tasks
                       SET status = 'processing',
                           worker_id = $1,
                           heartbeat_at = NOW()
                       WHERE id = $2""",
                    self.worker_id, row['id']
                )

                return Task(
                    id=row['id'],
                    articulum=row['articulum'],
                    avito_item_id=row['avito_item_id'],
                    attempts=row['attempts']
                )

    async def process_task(self, task: Task) -> None:
        """
        Обработка одной задачи (см. Алгоритм 1).

        Validates: REQ-PAR-001, REQ-PAR-002
        """
        # Запуск heartbeat updater
        heartbeat_task = asyncio.create_task(
            self._heartbeat_updater(task.id)
        )

        try:
            # Переход на страницу
            url = f"https://www.avito.ru/{task.avito_item_id}"
            page = await self.browser.new_page()
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)

            # Детекция состояния
            from .detector_handler import DetectorHandler
            handler = DetectorHandler(self.worker_id, self.proxy)
            action = await handler.handle(page, response, task)

            # Выполнение действия
            await self._execute_action(action, task, page)

        except Exception as e:
            print(f"[Worker {self.worker_id}] Task {task.id} failed: {e}")
            # Обработка ошибки (REQ-PAR-004)
            await self._handle_task_error(task, str(e))

        finally:
            heartbeat_task.cancel()
            await page.close()

    async def _heartbeat_updater(self, task_id: int) -> None:
        """
        Обновление heartbeat каждые 30 секунд.

        Validates: REQ-DB-004-1
        """
        from .database import Database
        db = Database()

        while True:
            await asyncio.sleep(30)
            await db.execute(
                "UPDATE image_scraper.tasks SET heartbeat_at = NOW() WHERE id = $1",
                task_id
            )

    async def update_heartbeat(self, task_id: int) -> None:
        """
        Ручное обновление heartbeat.

        Validates: REQ-DB-004-1
        """
        from .database import Database
        db = Database()
        await db.execute(
            "UPDATE image_scraper.tasks SET heartbeat_at = NOW() WHERE id = $1",
            task_id
        )
```

**🔗 Реализация:** [Task 4.1](./tasks.md#task-41), [Task 4.2](./tasks.md#task-42), [Task 7.1](./tasks.md#task-71)

---

### 5. Database Module {#5-database-module}

**Validates:** [REQ-DB-002](./requirements.md#req-db-002), [REQ-DB-003](./requirements.md#req-db-003), [REQ-DB-004](./requirements.md#req-db-004)

**Location:** `container/app/database.py`

**Purpose:** Все операции с PostgreSQL (asyncpg connection pool).

**Key Methods:**

```python
import asyncpg
from typing import Optional, List
from dataclasses import dataclass

@dataclass
class ProxyData:
    id: int
    proxy_address: str
    is_blocked: bool
    is_in_use: bool

class Database:
    _pool: asyncpg.Pool = None

    @classmethod
    async def get_pool(cls) -> asyncpg.Pool:
        """
        Singleton connection pool.

        Returns:
            asyncpg.Pool instance
        """
        if cls._pool is None:
            cls._pool = await asyncpg.create_pool(
                host='81.30.105.134',
                port=5401,
                database='ebay_validation_info',
                user='admin',
                password='Password123',
                min_size=5,
                max_size=20
            )
        return cls._pool

    async def acquire_proxy(self, worker_id: str) -> Optional[ProxyData]:
        """
        Атомарный захват свободного прокси.

        Validates: REQ-DB-003-1, REQ-DB-003-2
        """
        pool = await self.get_pool()

        async with pool.acquire() as conn:
            async with conn.transaction():
                query = """
                    SELECT id, proxy_address, is_blocked, is_in_use
                    FROM image_scraper.proxies
                    WHERE is_blocked = false AND is_in_use = false
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                """
                row = await conn.fetchrow(query)

                if row is None:
                    return None

                # Обновление статуса
                await conn.execute(
                    """UPDATE image_scraper.proxies
                       SET is_in_use = true, worker_id = $1
                       WHERE id = $2""",
                    worker_id, row['id']
                )

                return ProxyData(
                    id=row['id'],
                    proxy_address=row['proxy_address'],
                    is_blocked=row['is_blocked'],
                    is_in_use=True
                )

    async def block_proxy(self, proxy_id: int) -> None:
        """
        Блокировка прокси навсегда.

        Validates: REQ-DB-003-3
        """
        pool = await self.get_pool()
        await pool.execute(
            "UPDATE image_scraper.proxies SET is_blocked = true WHERE id = $1",
            proxy_id
        )

    async def release_proxy(self, proxy_id: int) -> None:
        """
        Освобождение прокси (без блокировки).

        Validates: REQ-DB-003-4
        """
        pool = await self.get_pool()
        await pool.execute(
            """UPDATE image_scraper.proxies
               SET is_in_use = false, worker_id = NULL
               WHERE id = $1""",
            proxy_id
        )

    async def check_stuck_tasks(self, timeout_minutes: int = 5) -> List[int]:
        """
        Поиск зависших задач (heartbeat старше timeout_minutes).

        Validates: REQ-DB-004-2
        """
        pool = await self.get_pool()
        query = """
            SELECT id
            FROM image_scraper.tasks
            WHERE status = 'processing'
            AND heartbeat_at < NOW() - INTERVAL '{} minutes'
        """.format(timeout_minutes)

        rows = await pool.fetch(query)
        return [row['id'] for row in rows]

    async def reset_stuck_tasks(self, task_ids: List[int]) -> None:
        """
        Возврат зависших задач в очередь.

        Validates: REQ-DB-004-3
        """
        if not task_ids:
            return

        pool = await self.get_pool()
        await pool.execute(
            """UPDATE image_scraper.tasks
               SET status = 'pending', worker_id = NULL
               WHERE id = ANY($1)""",
            task_ids
        )
```

**🔗 Реализация:** [Task 4.2](./tasks.md#task-42), [Task 5.2](./tasks.md#task-52), [Task 6.2](./tasks.md#task-62)

---

### 8. Detector Handler {#8-detector-handler}

**Validates:** [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-004](./requirements.md#req-par-004)

**Location:** `container/app/detector_handler.py`

**Purpose:** Обработка 9 детекторов avito-library (см. Алгоритм 2).

**Key Methods:**

```python
from playwright.async_api import Page, Response
from typing import Tuple
from dataclasses import dataclass
from avito_library import detect_page_state, resolve_captcha_flow

@dataclass
class Action:
    type: str  # RETRY_WITH_NEW_PROXY, RETRY_TASK, MARK_REMOVED, SAVE_DATA, MARK_FAILED
    reason: str
    error: str = None

class DetectorHandler:
    def __init__(self, worker_id: str, proxy: ProxyData):
        self.worker_id = worker_id
        self.proxy = proxy

    async def handle(self, page: Page, response: Response, task: Task) -> Action:
        """
        Главная функция обработки детекторов (см. Алгоритм 2).

        Validates: REQ-PAR-001
        """
        # Детекция состояния
        state = await detect_page_state(page, last_response=response)

        # Обработка по приоритетам
        if state in ["proxy_block_403_detector", "proxy_auth_407_detector"]:
            return await self._handle_proxy_block(state)

        elif state in ["captcha_geetest_detector", "proxy_block_429_detector", "continue_button_detector"]:
            return await self._handle_captcha(page, state)

        elif state == "removed_or_not_found_detector":
            return self._handle_removed()

        elif state == "card_found_detector":
            return self._handle_card_found()

        elif state == "not_detected":
            return self._handle_not_detected(task)

        else:
            return Action(
                type="MARK_FAILED",
                reason="Unknown detector state",
                error=f"Unexpected state: {state}"
            )

    async def _handle_proxy_block(self, state: str) -> Action:
        """
        Обработка блокировки прокси (403, 407).

        Validates: REQ-PAR-001-2
        """
        from .database import Database
        db = Database()

        # Блокировка прокси навсегда
        await db.block_proxy(self.proxy.id)

        print(f"[Worker {self.worker_id}] Proxy blocked ({state}): {self.proxy.proxy_address[:30]}...")

        return Action(
            type="RETRY_WITH_NEW_PROXY",
            reason=f"Proxy blocked ({state})"
        )

    async def _handle_captcha(self, page: Page, state: str) -> Action:
        """
        Попытка решения капчи.

        Validates: REQ-PAR-001-3, REQ-PAR-001-4, REQ-PAR-001-5
        """
        print(f"[Worker {self.worker_id}] Captcha detected ({state}), attempting to solve...")

        # Решение капчи (макс 3 попытки)
        html, success = await resolve_captcha_flow(page, max_attempts=3)

        if success:
            print(f"[Worker {self.worker_id}] Captcha solved!")
            # Повторная детекция
            new_state = await detect_page_state(page, last_response=None)
            # Рекурсивный вызов
            return await self.handle(page, None, None)  # task не нужен для детекции

        else:
            print(f"[Worker {self.worker_id}] Captcha NOT solved after 3 attempts")
            # Освобождаем прокси (не блокируем!)
            from .database import Database
            db = Database()
            await db.release_proxy(self.proxy.id)

            return Action(
                type="RETRY_TASK",
                reason="Captcha not solved"
            )

    def _handle_removed(self) -> Action:
        """
        Объявление удалено/не найдено.

        Validates: REQ-PAR-001-6
        """
        return Action(
            type="MARK_REMOVED",
            reason="Listing removed or not found (404/410)"
        )

    def _handle_card_found(self) -> Action:
        """
        Карточка найдена, переход к парсингу.

        Validates: REQ-PAR-001-7
        """
        return Action(
            type="SAVE_DATA",
            reason="Card found, proceed to parsing"
        )

    def _handle_not_detected(self, task: Task) -> Action:
        """
        Ни один детектор не сработал.

        Validates: REQ-PAR-001-8, REQ-PAR-004-2
        """
        return Action(
            type="MARK_FAILED",
            reason="No detector matched",
            error=f"Unknown page state for task {task.id}, avito_item_id {task.avito_item_id}"
        )
```

**🔗 Реализация:** [Task 7.2](./tasks.md#task-72), [Task 7.3](./tasks.md#task-73)

---

### 9. Parser {#9-parser}

**Validates:** [REQ-PAR-002](./requirements.md#req-par-002)

**Location:** `container/app/parser.py`

**Purpose:** Парсинг карточки товара через avito-library и сохранение в БД.

**Key Methods:**

```python
from playwright.async_api import Page
from avito_library import parse_card
from typing import List
import hashlib

class Parser:
    def __init__(self, worker_id: str):
        self.worker_id = worker_id

    async def parse_and_save(self, page: Page, task: Task) -> int:
        """
        Парсинг карточки и сохранение в БД (см. Алгоритм 3).

        Returns:
            listing_id

        Validates: REQ-PAR-002
        """
        # Получение HTML
        html = await page.content()

        # Парсинг через avito-library
        card_data = await parse_card(
            html,
            fields=[
                'title',
                'price',
                'description',
                'seller',
                'characteristics',
                'images'
            ]
        )

        # Сохранение листинга
        listing_id = await self._save_listing(card_data, task)

        # Сохранение изображений
        images_saved = await self._save_images(card_data.images, listing_id)

        print(f"[Worker {self.worker_id}] Saved listing {listing_id} with {images_saved} images")

        return listing_id

    async def _save_listing(self, card_data, task: Task) -> int:
        """
        Сохранение листинга в БД.

        Validates: REQ-PAR-002-3
        """
        from .database import Database
        db = Database()

        pool = await db.get_pool()
        query = """
            INSERT INTO image_scraper.listings (
                task_id, avito_item_id, articulum,
                title, price, description,
                seller_name, characteristics
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id
        """

        seller_name = card_data.seller['name'] if card_data.seller else None

        row = await pool.fetchrow(
            query,
            task.id,
            task.avito_item_id,
            task.articulum,
            card_data.title,
            card_data.price,
            card_data.description,
            seller_name,
            card_data.characteristics  # dict → JSONB автоматически
        )

        return row['id']

    async def _save_images(self, images: List[bytes], listing_id: int) -> int:
        """
        Сохранение изображений в БД с дедупликацией.

        Validates: REQ-PAR-002-4, REQ-PAR-002-5
        """
        from .database import Database
        db = Database()

        pool = await db.get_pool()
        saved_count = 0

        for i, image_bytes in enumerate(images):
            # Вычисление SHA256 хэша
            image_hash = hashlib.sha256(image_bytes).hexdigest()

            # Проверка дубликата
            exists = await pool.fetchval(
                "SELECT COUNT(*) FROM image_scraper.images WHERE image_hash = $1",
                image_hash
            )

            if exists > 0:
                print(f"[Parser] Image {i+1} already exists (hash: {image_hash[:16]}...)")
                continue

            # Сохранение нового изображения
            await pool.execute(
                """INSERT INTO image_scraper.images (
                       listing_id, image_order, image_data,
                       image_hash, file_size, created_at
                   ) VALUES ($1, $2, $3, $4, $5, NOW())""",
                listing_id,
                i + 1,
                image_bytes,
                image_hash,
                len(image_bytes)
            )
            saved_count += 1

        return saved_count
```

**🔗 Реализация:** [Task 8.1](./tasks.md#task-81), [Task 8.2](./tasks.md#task-82)

---

## Data Models

### Task Model

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

@dataclass
class Task:
    """
    Модель задачи для скрапинга.

    Соответствует таблице: image_scraper.tasks
    """
    id: int
    articulum: str
    avito_item_id: str
    status: str  # pending, processing, completed, failed, removed
    attempts: int
    last_error: Optional[str]
    worker_id: Optional[str]
    heartbeat_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
```

### Listing Model

```python
from dataclasses import dataclass
from typing import Optional, Dict

@dataclass
class Listing:
    """
    Модель листинга объявления.

    Соответствует таблице: image_scraper.listings
    """
    id: int
    task_id: int
    avito_item_id: str
    articulum: str
    title: str
    price: int
    description: Optional[str]
    seller_name: Optional[str]
    characteristics: Dict[str, str]  # JSONB → dict
```

### Image Model

```python
from dataclasses import dataclass
from datetime import datetime

@dataclass
class Image:
    """
    Модель изображения.

    Соответствует таблице: image_scraper.images
    """
    id: int
    listing_id: int
    image_order: int
    image_data: bytes  # BYTEA
    image_hash: str  # SHA256
    file_size: int
    created_at: datetime
```

### Proxy Model

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

@dataclass
class Proxy:
    """
    Модель прокси.

    Соответствует таблице: image_scraper.proxies
    """
    id: int
    proxy_address: str  # ip:port:user:password
    is_blocked: bool
    is_in_use: bool
    worker_id: Optional[str]
    updated_at: datetime
```

---

## ⚠️ Risk Register (PMBOK Risk Management)

| ID | Риск | Вероятность | Влияние | Митигация | Тест-сценарий | Validates |
|----|------|-------------|---------|-----------|---------------|-----------|
| RISK-001 | Блокировка всех прокси | Средняя | Критическое | 1. Пул из 50+ прокси<br>2. Мониторинг заблокированных<br>3. Алерт при <10 свободных | @Risk Scenario: All proxies blocked | REQ-DB-003 |
| RISK-002 | PostgreSQL connection pool exhausted | Низкая | Высокое | 1. Пул 20 соединений<br>2. Timeout для acquire()<br>3. Graceful degradation | @Risk Scenario: Connection pool full | REQ-DB-002 |
| RISK-003 | Воркеры зависают (heartbeat fails) | Средняя | Среднее | 1. Heartbeat каждые 30 сек<br>2. Timeout 5 минут<br>3. Автовосстановление | @Risk Scenario: Worker hangs | REQ-DB-004 |
| RISK-004 | Изменение HTML структуры Avito | Средняя | Высокое | 1. avito-library обновления<br>2. Мониторинг `not_detected` детектора<br>3. Алерт при >10% not_detected | @Risk Scenario: HTML structure changed | REQ-PAR-001 |
| RISK-005 | Капча не решается (100% fail rate) | Низкая | Высокое | 1. Retry 3 попытки<br>2. Освобождение прокси<br>3. Бесконечный retry на другом прокси | @Risk Scenario: Captcha unsolvable | REQ-PAR-001 |
| RISK-006 | Дубликаты изображений (hash collision) | Очень низкая | Низкое | 1. SHA256 для дедупликации<br>2. ON CONFLICT в БД | @Risk Scenario: Image hash collision | REQ-PAR-002 |
| RISK-007 | SSH deploy fails (network issues) | Средняя | Среднее | 1. Изоляция ошибок (продолжение на других серверах)<br>2. Retry логика<br>3. Детальное логирование | @Risk Scenario: Deploy to server fails | REQ-INF-001 |
| RISK-008 | PostgreSQL БД недоступна | Низкая | Критическое | 1. Connection retry с backoff<br>2. Health checks<br>3. Graceful shutdown при недоступности | @Risk Scenario: Database unavailable | REQ-DB-001 |

---

## Обработка ошибок

### Retry стратегия

| Тип ошибки | Действие | Лимит |
|------------|----------|-------|
| **Proxy block (403, 407)** | Блокировка прокси, бесконечный retry с новым прокси | ∞ |
| **Captcha unsolvable** | Освобождение прокси, retry с другим прокси | ∞ |
| **Not detected state** | Увеличение attempts, retry | max 5 |
| **Parse error** | Увеличение attempts, retry | max 5 |
| **Timeout** | Увеличение attempts, retry | max 5 |

### Logging стратегия

**Structured logging (JSON):**

```json
{
  "timestamp": "2025-12-11T10:30:45Z",
  "level": "ERROR",
  "worker_id": "worker-1",
  "task_id": 12345,
  "avito_item_id": "abc123",
  "proxy_id": 67,
  "detector_state": "not_detected",
  "error": "Unknown page state",
  "html_snapshot": "<html>...</html>",
  "attempts": 3
}
```

**Log levels:**
- **ERROR:** Неожиданные ошибки, failed задачи
- **WARNING:** Зависшие задачи, заблокированные прокси, нерешённые капчи
- **INFO:** Успешные задачи, деплой, heartbeat recovery

---

## Стратегия тестирования

### Test Pyramid

```
         ▲
        / \
       /   \      E2E (10%)
      /_____\     - pytest-bdd .feature файлы
     /       \    - testcontainers PostgreSQL
    /         \   - Playwright для браузера
   /___________\  Integration (30%)
  /             \ - Тесты компонентов с реальной БД
 /               \- avito-library mock для детекторов
/_________________\ Unit (60%)
                   - Изолированные тесты функций
                   - Мокирование asyncpg, Playwright
```

### Приоритет сценариев

| Приоритет | Сценарий | Тип | Validates |
|-----------|----------|-----|-----------|
| **P0** | Happy path (card found) | E2E | REQ-PAR-001, REQ-PAR-002 |
| **P0** | Proxy block (403) | E2E | REQ-DB-003, REQ-PAR-001 |
| **P0** | Task locking (concurrent workers) | Integration | REQ-DB-002 |
| **P1** | Captcha solved | E2E | REQ-PAR-001 |
| **P1** | Heartbeat recovery | Integration | REQ-DB-004 |
| **P1** | Deploy to servers | Integration | REQ-INF-001 |
| **P2** | Partial parsing (images missing) | E2E | REQ-PAR-002 |
| **P2** | Image deduplication (hash collision) | Unit | REQ-PAR-002 |
| **P3** | Worker crash recovery | E2E | REQ-INF-002 |

---

## Свойства корректности (Correctness Properties)

### Testable Correctness Properties

1. **Atomicity:** Два воркера НИКОГДА не захватят одну задачу одновременно
   - **Test:** Запустить 10 воркеров параллельно, проверить что все задачи обработаны ровно 1 раз

2. **Idempotency:** Повторная обработка задачи НЕ создаёт дубликатов
   - **Test:** Обработать задачу 2 раза, проверить что в БД 1 листинг и N уникальных изображений

3. **Heartbeat Recovery:** Все зависшие задачи восстанавливаются за T минут (T=5)
   - **Test:** Убить воркер во время обработки, проверить что задача вернётся в pending за <5 минут

4. **Zero Data Loss:** Все успешно спарсенные данные сохранены в БД
   - **Test:** Обработать N задач, проверить что в БД ровно N листингов с изображениями

5. **Graceful Shutdown:** Все воркеры завершаются за T секунд (T=30)
   - **Test:** Отправить SIGTERM, проверить что через 30 сек все процессы остановлены

### Example-Based Test Cases

```gherkin
Scenario: Concurrent task acquisition (Property 1)
  Given 100 pending tasks in database
  And 10 workers running on 2 different servers
  When all workers start acquiring tasks simultaneously
  Then each task is acquired by exactly 1 worker
  And no task is processed twice

Scenario: Idempotent processing (Property 2)
  Given task with avito_item_id "abc123" processed and completed
  When task is reset to pending and processed again
  Then only 1 listing exists with avito_item_id "abc123"
  And image count is unchanged (no duplicates)

Scenario: Heartbeat recovery (Property 3)
  Given worker processing task and heartbeat updating every 30s
  When worker is killed (SIGKILL)
  Then heartbeat stops updating
  And after 5 minutes task status is 'pending'
  And another worker acquires and completes the task
```

---

## План реализации

### Фаза 1: MVP (Core Functionality)
1. Database Module (PostgreSQL connection, FOR UPDATE SKIP LOCKED)
2. Worker (основной цикл обработки)
3. Detector Handler (интеграция с avito-library)
4. Parser (parse_card + сохранение)
5. Controller (загрузка задач из zamer_sys)

### Фаза 2: Infrastructure
1. Worker Pool (изоляция через subprocesses, Xvfb)
2. Deployer (SSH деплой по логину/паролю)
3. Heartbeat Monitor (восстановление зависших задач)
4. Proxy Manager (атомарный захват, блокировка)

### Фаза 3: Observability
1. Progress Monitor (tqdm, поллинг БД)
2. Structured Logging (JSON формат)
3. Config Module (YAML + .env)

### Фаза 4: Testing & Refinement
1. pytest-bdd feature files (E2E)
2. Integration tests (testcontainers)
3. Unit tests (mocking)
4. Performance testing (locust/k6)

---

## Зависимости

### Внешние библиотеки

| Библиотека | Версия | Назначение |
|------------|--------|------------|
| **avito-library** | latest | Детекторы, парсинг, решение капчи |
| **playwright** | ≥1.40 | Управление браузером (Chromium) |
| **asyncpg** | ≥0.29 | Async PostgreSQL driver |
| **paramiko** | ≥3.4 | SSH подключение (логин/пароль) |
| **pytest-bdd** | ≥7.0 | BDD тестирование |
| **testcontainers** | ≥4.0 | PostgreSQL в тестах |
| **tqdm** | ≥4.66 | Progress bar |
| **pyyaml** | ≥6.0 | Парсинг servers.yaml |
| **python-dotenv** | ≥1.0 | Загрузка .env |

### Внешние системы

| Система | Назначение | Критичность |
|---------|------------|-------------|
| PostgreSQL (5419) zamer_sys | Источник задач | Критическая |
| PostgreSQL (5401) image_scraper | Хранение задач и результатов | Критическая |
| Avito.ru | Целевой сайт для скрапинга | Критическая |
| GitHub (avito-library) | Обновления библиотеки | Средняя |

---

## Критерии успеха

### Функциональные

- ✅ Обработка ≥1000 объявлений за 1 час (2 сервера, 30 воркеров)
- ✅ Успешный деплой на N серверов (N из конфигурации)
- ✅ Восстановление всех зависших задач (heartbeat timeout)
- ✅ Корректная обработка всех 9 детекторов avito-library
- ✅ Сохранение полных данных (title, price, description, images, characteristics)

### Нефункциональные

- ✅ Zero data loss (все успешные парсинги сохранены)
- ✅ p95 latency < 15 секунд (happy path)
- ✅ Graceful shutdown < 30 секунд
- ✅ Code coverage ≥ 80%
- ✅ Zero SQL injections (prepared statements)

### Бизнес-метрики

- ✅ Reduction of manual work: 90%+
- ✅ Data completeness: ≥95% (images + metadata)
- ✅ Time-to-market: <2 недели разработки

---

**Создано:** 2025-12-11
**Автор:** Claude Sonnet 4.5 (KIRO Spec Generator)
**Версия спецификации:** 1.0
