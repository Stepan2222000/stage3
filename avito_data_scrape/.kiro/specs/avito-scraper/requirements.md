# Документ требований: Avito Image Scraper

**Дата создания:** 2025-12-11
**Версия:** 1.0
**Статус:** Draft

---

## 📎 Связанные документы

| Файл | Роль | Когда обращаться |
|------|------|------------------|
| [design.md](./design.md) | КАК реализовать | При вопросах об архитектуре, компонентах, интерфейсах |
| [tasks.md](./tasks.md) | В КАКОМ ПОРЯДКЕ | При планировании работы, выборе итераций |

> ⚠️ **ИСТОЧНИК ИСТИНЫ**: Этот файл определяет ЧТО делать.
> Любая реализация ДОЛЖНА соответствовать требованиям отсюда.

---

## Введение

### Обзор системы

**Avito Image Scraper** — распределённая система сбора изображений и данных объявлений с Avito для товаров, прошедших валидацию в системе `zamer_sys`.

Система состоит из двух частей:
1. **Локальная программа** (`local_validator`) — управление процессом, деплой, мониторинг
2. **Удалённые контейнеры** (1+ серверов) — воркеры для скрапинга

### Ключевые особенности

- **Распределённая обработка:** воркеры на нескольких серверах работают с общей PostgreSQL БД
- **Атомарная координация:** `FOR UPDATE SKIP LOCKED` предотвращает конфликты между воркерами
- **Интеграция с avito-library:** готовые детекторы состояния страниц и парсинг карточек
- **Умное управление прокси:** блокировка при 403/407, освобождение при неудачной капче
- **Heartbeat мониторинг:** автоматическое восстановление зависших задач

### Текущая область (Scope)

**В рамках проекта:**
- Сбор данных с Avito для объявлений из `zamer_sys` с `final_passed=true`
- Парсинг: title, price, description, seller_name, characteristics, images
- Хранение изображений в PostgreSQL (BYTEA) с SHA256 дедупликацией
- Деплой на удалённые серверы по SSH (логин/пароль)
- Мониторинг прогресса через поллинг БД (tqdm)
- Обработка 9 детекторов из avito-library (капча, блокировки, удалённые объявления)

**За пределами проекта (Out of Scope):**
- Валидация объявлений (делается в `zamer_sys`)
- Парсинг каталогов Avito (только карточки товаров)
- Парсинг профилей продавцов
- Аналитика и ML обработка собранных данных
- Интеграция с eBay или другими площадками

### Отложенные элементы (Future Enhancements)

- Кэширование изображений на диске (сейчас только PostgreSQL)
- Webhook уведомления о завершении задач
- Web UI для мониторинга
- Distributed tracing (OpenTelemetry)

---

## 👥 Stakeholders (PMBOK Stakeholder Management)

| Роль | Ответственность | Коммуникация | Интересы |
|------|-----------------|--------------|----------|
| Developer | Реализация, тестирование, деплой | Daily standup | Чистая архитектура, тестируемость |
| DevOps | Инфраструктура серверов, PostgreSQL | Deploy readiness | Стабильность, observability |
| Data Analyst | Использование собранных данных | Weekly sync | Полнота данных, качество изображений |
| Product Owner | Приоритизация требований | Sprint planning | ROI, time-to-market |

### RACI Matrix

| Активность | Developer | DevOps | Data Analyst | Product Owner |
|------------|-----------|--------|--------------|---------------|
| Requirements approval | C | I | C | **A/R** |
| Design decisions | **A/R** | C | I | C |
| Implementation | **A/R** | I | I | I |
| Infrastructure setup | C | **A/R** | I | I |
| Testing (pytest-bdd) | **A/R** | C | I | I |
| Deployment | **R** | **A** | I | I |
| Data quality validation | C | I | **A/R** | C |
| Production support | **R** | **A** | C | I |

**Легенда:** R=Responsible (исполнитель), A=Accountable (ответственный), C=Consulted (консультируется), I=Informed (информируется)

---

## Архитектура системы

```
┌────────────────────────────────────────────────────────────────────┐
│  ЛОКАЛЬНАЯ ПРОГРАММА (local_validator)                             │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  1. Controller: управление процессом                         │  │
│  │     - Загрузка артикулов из входных данных                   │  │
│  │     - Запрос zamer_sys → фильтр final_passed=true            │  │
│  │     - Формирование задач в image_scraper.tasks               │  │
│  │  2. Deployer: деплой на серверы                              │  │
│  │     - SSH подключение (логин/пароль)                         │  │
│  │     - Копирование контейнера                                 │  │
│  │     - docker-compose build && up                             │  │
│  │  3. Progress Monitor: поллинг БД (tqdm)                      │  │
│  │     - Проверка статусов задач каждые 10 сек                  │  │
│  │     - Подхват готовых результатов                            │  │
│  └──────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
                                │
                                │ SSH Deploy (login/password)
                                │ Формирование задач в БД
                                ▼
┌────────────────────────────────────────────────────────────────────┐
│  УДАЛЁННЫЕ СЕРВЕРЫ (1+)                                            │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Docker Container (15 воркеров по умолчанию)                 │  │
│  │  ┌────────────────────────────────────────────────────────┐  │  │
│  │  │  Worker 1 (asyncio subprocess) │ Xvfb :1               │  │  │
│  │  │  - Захват прокси (FOR UPDATE SKIP LOCKED)              │  │  │
│  │  │  - Playwright + Chromium                               │  │  │
│  │  │  - avito-library: detect_page_state()                  │  │  │
│  │  │  - avito-library: resolve_captcha_flow()               │  │  │
│  │  │  - avito-library: parse_card()                         │  │  │
│  │  └────────────────────────────────────────────────────────┘  │  │
│  │  ┌────────────────────────────────────────────────────────┐  │  │
│  │  │  Worker 2 (asyncio subprocess) │ Xvfb :2               │  │  │
│  │  │  ... (изолированный процесс)                           │  │  │
│  │  └────────────────────────────────────────────────────────┘  │  │
│  │  ...                                                          │  │
│  │  ┌────────────────────────────────────────────────────────┐  │  │
│  │  │  Worker N (asyncio subprocess) │ Xvfb :N               │  │  │
│  │  └────────────────────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
                                │
                                │ Атомарный захват задач/прокси
                                │ FOR UPDATE SKIP LOCKED
                                ▼
┌────────────────────────────────────────────────────────────────────┐
│  PostgreSQL (81.30.105.134:5401 / ebay_validation_info)           │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Schema: image_scraper                                       │  │
│  │  ┌────────────────┐  ┌────────────────┐  ┌───────────────┐  │  │
│  │  │  tasks         │  │  listings      │  │  images       │  │  │
│  │  │  - id          │  │  - id          │  │  - id         │  │  │
│  │  │  - articulum   │  │  - task_id (FK)│  │  - listing_id │  │  │
│  │  │  - avito_id    │  │  - title       │  │  - image_data │  │  │
│  │  │  - status      │  │  - price       │  │  - image_hash │  │  │
│  │  │  - attempts    │  │  - description │  │  - file_size  │  │  │
│  │  │  - worker_id   │  │  - seller_name │  │  - image_order│  │  │
│  │  │  - heartbeat_at│  │  - characters  │  └───────────────┘  │  │
│  │  └────────────────┘  └────────────────┘                      │  │
│  │  ┌────────────────┐                                          │  │
│  │  │  proxies       │                                          │  │
│  │  │  - id          │                                          │  │
│  │  │  - proxy_addr  │                                          │  │
│  │  │  - is_blocked  │                                          │  │
│  │  │  - is_in_use   │                                          │  │
│  │  │  - worker_id   │                                          │  │
│  │  └────────────────┘                                          │  │
│  └──────────────────────────────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────────────┐  │
│  │  Database: admin (5419) - Источник данных                    │  │
│  │  ┌────────────────────────────────────────────────────────┐  │  │
│  │  │  analytics_articulum_report                            │  │  │
│  │  │  - avito_item_id                                       │  │  │
│  │  │  - articulum                                           │  │  │
│  │  │  - final_passed (boolean)                              │  │  │
│  │  └────────────────────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
```

---

## Глоссарий

### Основные термины

| Термин | Определение |
|--------|-------------|
| **Артикул (Articulum)** | Уникальный идентификатор товара (например, OEM номер запчасти) |
| **avito_item_id** | Идентификатор объявления на Avito (часть URL: `https://www.avito.ru/{avito_item_id}`) |
| **zamer_sys** | Система валидации объявлений (PostgreSQL БД на 81.30.105.134:5419) |
| **final_passed** | Флаг в zamer_sys: `true` = объявление прошло валидацию, можно скрапить |
| **avito-library** | Внешняя Python библиотека (https://github.com/Stepan2222000/avito-library) для работы с Avito |
| **Detector** | Функция из avito-library для определения состояния страницы (капча, блокировка, карточка товара) |
| **Worker** | Изолированный asyncio subprocess для обработки задач |
| **Xvfb** | Virtual framebuffer X server для запуска Chromium в headless режиме |
| **Heartbeat** | Периодическое обновление `heartbeat_at` для детекции зависших задач |
| **FOR UPDATE SKIP LOCKED** | PostgreSQL механизм для атомарного захвата строк без блокировок |

### Детекторы avito-library

| DETECTOR_ID | HTTP код | Назначение |
|-------------|----------|------------|
| `proxy_block_403_detector` | 403 | IP прокси заблокирован на Avito |
| `proxy_auth_407_detector` | 407 | Неверные credentials прокси |
| `proxy_block_429_detector` | 429 | Rate limit (требуется решение капчи) |
| `captcha_geetest_detector` | — | Geetest капча (слайдер) |
| `continue_button_detector` | — | Кнопка "Продолжить" (anti-bot) |
| `removed_or_not_found_detector` | 404/410 | Объявление удалено/не найдено |
| `card_found_detector` | 200 | Карточка товара успешно загружена |
| `not_detected` | — | Ни один детектор не сработал |

### Статусы задач

| Статус | Описание |
|--------|----------|
| `pending` | Задача в очереди, ожидает обработки |
| `processing` | Задача обрабатывается воркером (worker_id назначен) |
| `completed` | Данные успешно собраны и сохранены в БД |
| `failed` | Превышен лимит попыток (5), задача неудачна |
| `removed` | Объявление удалено/не найдено на Avito |

### Тестовая инфраструктура

**Статус:** ⏳ Будет создана в рамках проекта

Планируемые компоненты:
- **pytest-bdd** для BDD сценариев
- **testcontainers-python** для PostgreSQL в тестах
- **pytest-playwright** для E2E тестов браузера
- **pytest-asyncio** для async fixtures

---

## 📦 Существующая реализация

**Статус:** ❌ Проект создаётся с нуля

Avito Image Scraper — **новый независимый проект**. Нет существующих компонентов для переиспользования.

**Внешние зависимости:**
- **avito-library** (готовая библиотека) — детекторы, парсинг, решение капчи
- **PostgreSQL** (существующие БД) — `zamer_sys` (источник), `image_scraper` (целевая схема)

---

## Требования

### Требование REQ-INF-001: Деплой на удалённые серверы {#req-inf-001}

**User Story:**
Как **оператор системы**, я хочу **развернуть контейнеры со скрапером на нескольких серверах по SSH**, чтобы **распределить нагрузку и увеличить throughput**.

**Бизнес-ценность:** Горизонтальное масштабирование для обработки тысяч объявлений.

#### Acceptance Criteria {#req-inf-001-ac}

1. WHEN конфигурация содержит список серверов с `host`, `user`, `password`, `workers_count`, THE система SHALL подключиться к каждому серверу по SSH используя логин/пароль (НЕ SSH ключи) {#req-inf-001-1}

2. WHEN подключение установлено, THE система SHALL скопировать Docker контейнер на сервер через SSH {#req-inf-001-2}

3. WHEN контейнер скопирован, THE система SHALL выполнить `docker-compose build && docker-compose up -d` на удалённом сервере {#req-inf-001-3}

4. WHEN деплой завершён, THE система SHALL логировать успешный старт с указанием количества воркеров {#req-inf-001-4}

5. WHEN деплой на любом сервере провалился, THE система SHALL логировать ошибку и продолжить деплой на остальных серверах {#req-inf-001-5}

6. WHEN все задачи обработаны (`pending=0 AND processing=0`), THE контейнеры SHALL автоматически завершиться (graceful shutdown) {#req-inf-001-6}

**🔗 Реализация:** [Task 1.1](./tasks.md#task-11), [Task 1.2](./tasks.md#task-12), [Task 1.3](./tasks.md#task-13)
**🏗️ Архитектура:** [Deployer](./design.md#2-deployer), [Worker Pool](./design.md#3-worker-pool)
**🧪 Тесты:** `deployment.feature:Scenario "Deploy to multiple servers"`

---

### Требование REQ-INF-002: Изоляция воркеров {#req-inf-002}

**User Story:**
Как **оператор системы**, я хочу **чтобы воркеры были полностью изолированы друг от друга**, чтобы **падение одного воркера не влияло на остальных**.

**Бизнес-ценность:** Надёжность системы, fault tolerance.

#### Acceptance Criteria {#req-inf-002-ac}

1. WHEN контейнер запущен, THE система SHALL создать N воркеров как независимые asyncio subprocesses (N из конфигурации) {#req-inf-002-1}

2. WHEN воркер создан, THE система SHALL назначить ему уникальный Xvfb дисплей (`:1`, `:2`, ..., `:N`) {#req-inf-002-2}

3. WHEN воркер падает, THE система SHALL автоматически перезапустить его без влияния на другие воркеры {#req-inf-002-3}

4. WHEN контейнер завершается, THE система SHALL удалить все Xvfb дисплеи для предотвращения утечки ресурсов {#req-inf-002-4}

**🔗 Реализация:** [Task 2.1](./tasks.md#task-21), [Task 2.2](./tasks.md#task-22)
**🏗️ Архитектура:** [Worker Pool](./design.md#3-worker-pool), [Worker](./design.md#4-worker)
**🧪 Тесты:** `worker_isolation.feature:Scenario "Worker crash recovery"`

---

### Требование REQ-DB-001: Загрузка задач из zamer_sys {#req-db-001}

**User Story:**
Как **локальная программа**, я хочу **загрузить объявления из zamer_sys по списку артикулов**, чтобы **сформировать задачи для скрапинга**.

**Бизнес-ценность:** Источник данных для обработки.

#### Acceptance Criteria {#req-db-001-ac}

1. WHEN входные данные содержат список артикулов, THE система SHALL подключиться к PostgreSQL БД `admin` (81.30.105.134:5419) {#req-db-001-1}

2. WHEN подключение установлено, THE система SHALL выполнить SQL запрос к таблице `analytics_articulum_report` с фильтром `articulum IN (...) AND final_passed = true` {#req-db-001-2}

3. WHEN записи найдены, THE система SHALL извлечь `avito_item_id` и `articulum` для каждой записи {#req-db-001-3}

4. WHEN данные извлечены, THE система SHALL создать задачи в таблице `image_scraper.tasks` с полями `articulum`, `avito_item_id`, `status='pending'` {#req-db-001-4}

5. WHEN задача с таким же `avito_item_id` уже существует, THE система SHALL пропустить дубликат (ON CONFLICT DO NOTHING) {#req-db-001-5}

**🔗 Реализация:** [Task 3.1](./tasks.md#task-31), [Task 3.2](./tasks.md#task-32)
**🏗️ Архитектура:** [Controller](./design.md#1-controller), [Database Module](./design.md#5-database-module)
**🧪 Тесты:** `task_loading.feature:Scenario "Load tasks from zamer_sys"`

---

### Требование REQ-DB-002: Атомарный захват задач {#req-db-002}

**User Story:**
Как **воркер**, я хочу **атомарно захватывать задачи из очереди**, чтобы **избежать конфликтов с воркерами на других серверах**.

**Бизнес-ценность:** Корректная координация распределённых воркеров.

#### Acceptance Criteria {#req-db-002-ac}

1. WHEN воркер готов обработать задачу, THE система SHALL выполнить SQL запрос `SELECT * FROM tasks WHERE status='pending' LIMIT 1 FOR UPDATE SKIP LOCKED` {#req-db-002-1}

2. WHEN запись захвачена, THE система SHALL обновить `status='processing'`, `worker_id={current_worker_id}`, `heartbeat_at=NOW()` в той же транзакции {#req-db-002-2}

3. WHEN другой воркер пытается захватить ту же задачу, THE PostgreSQL SHALL пропустить заблокированную строку (SKIP LOCKED) {#req-db-002-3}

4. WHEN задача обработана, THE система SHALL обновить `status='completed'` или `status='failed'` или `status='removed'` {#req-db-002-4}

**🔗 Реализация:** [Task 4.1](./tasks.md#task-41), [Task 4.2](./tasks.md#task-42)
**🏗️ Архитектура:** [Worker](./design.md#4-worker), [Database Module](./design.md#5-database-module)
**🧪 Тесты:** `task_locking.feature:Scenario "Concurrent task acquisition"`

---

### Требование REQ-DB-003: Атомарный захват прокси {#req-db-003}

**User Story:**
Как **воркер**, я хочу **атомарно захватывать свободные прокси**, чтобы **избежать конфликтов при использовании одного прокси несколькими воркерами**.

**Бизнес-ценность:** Эффективное использование прокси пула.

#### Acceptance Criteria {#req-db-003-ac}

1. WHEN воркер стартует, THE система SHALL выполнить SQL запрос `SELECT * FROM proxies WHERE is_blocked=false AND is_in_use=false LIMIT 1 FOR UPDATE SKIP LOCKED` {#req-db-003-1}

2. WHEN прокси захвачен, THE система SHALL обновить `is_in_use=true`, `worker_id={current_worker_id}` в той же транзакции {#req-db-003-2}

3. WHEN воркер получил 403 или 407 детектор, THE система SHALL обновить `is_blocked=true` для навсегда блокировки прокси {#req-db-003-3}

4. WHEN воркер завершается или меняет прокси (без блокировки), THE система SHALL обновить `is_in_use=false`, `worker_id=NULL` {#req-db-003-4}

5. WHEN нет доступных прокси (`is_blocked=false AND is_in_use=false`), THE воркер SHALL ждать 10 секунд и повторить попытку {#req-db-003-5}

**🔗 Реализация:** [Task 5.1](./tasks.md#task-51), [Task 5.2](./tasks.md#task-52)
**🏗️ Архитектура:** [Proxy Manager](./design.md#6-proxy-manager), [Database Module](./design.md#5-database-module)
**🧪 Тесты:** `proxy_locking.feature:Scenario "Concurrent proxy acquisition"`

---

### Требование REQ-DB-004: Heartbeat и восстановление зависших задач {#req-db-004}

**User Story:**
Как **воркер**, я хочу **автоматически восстанавливать зависшие задачи**, чтобы **гарантировать обработку всех задач даже при сбоях**.

**Бизнес-ценность:** Надёжность обработки, отказоустойчивость.

#### Acceptance Criteria {#req-db-004-ac}

1. WHEN воркер обрабатывает задачу, THE система SHALL обновлять `heartbeat_at=NOW()` каждые 30 секунд {#req-db-004-1}

2. WHEN воркер проверяет зависшие задачи, THE система SHALL выполнить SQL запрос `SELECT * FROM tasks WHERE status='processing' AND heartbeat_at < NOW() - INTERVAL '5 minutes'` {#req-db-004-2}

3. WHEN зависшая задача найдена, THE система SHALL обновить `status='pending'`, `worker_id=NULL` для возврата в очередь {#req-db-004-3}

4. WHEN проверка зависших задач выполняется, THE система SHALL делать это каждые 60 секунд {#req-db-004-4}

**🔗 Реализация:** [Task 6.1](./tasks.md#task-61), [Task 6.2](./tasks.md#task-62)
**🏗️ Архитектура:** [Worker](./design.md#4-worker), [Heartbeat Monitor](./design.md#7-heartbeat-monitor)
**🧪 Тесты:** `heartbeat.feature:Scenario "Recover stuck task"`

---

### Требование REQ-PAR-001: Интеграция с avito-library (детекция состояния) {#req-par-001}

**User Story:**
Как **воркер**, я хочу **использовать avito-library для детекции состояния страницы**, чтобы **корректно обрабатывать капчу, блокировки и удалённые объявления**.

**Бизнес-ценность:** Надёжный парсинг без изобретения велосипеда.

#### Acceptance Criteria {#req-par-001-ac}

1. WHEN воркер перешёл на страницу объявления, THE система SHALL вызвать `await detect_page_state(page, last_response=response)` из avito-library {#req-par-001-1}

2. WHEN `detect_page_state()` вернул `proxy_block_403_detector` или `proxy_auth_407_detector`, THE система SHALL заблокировать прокси навсегда (`is_blocked=true`) и вернуть задачу в очередь {#req-par-001-2}

3. WHEN `detect_page_state()` вернул `captcha_geetest_detector`, `proxy_block_429_detector` или `continue_button_detector`, THE система SHALL вызвать `await resolve_captcha_flow(page, max_attempts=3)` {#req-par-001-3}

4. WHEN капча решена (`success=true`), THE система SHALL повторно вызвать `detect_page_state()` и обработать новое состояние {#req-par-001-4}

5. WHEN капча НЕ решена (`success=false`), THE система SHALL освободить прокси (`is_in_use=false`) и вернуть задачу в очередь БЕЗ увеличения `attempts` {#req-par-001-5}

6. WHEN `detect_page_state()` вернул `removed_or_not_found_detector`, THE система SHALL обновить задачу `status='removed'` БЕЗ сохранения данных {#req-par-001-6}

7. WHEN `detect_page_state()` вернул `card_found_detector`, THE система SHALL перейти к парсингу карточки (REQ-PAR-002) {#req-par-001-7}

8. WHEN `detect_page_state()` вернул `not_detected`, THE система SHALL увеличить `attempts += 1`, и если `attempts >= 5`, обновить `status='failed'` {#req-par-001-8}

**🔗 Реализация:** [Task 7.1](./tasks.md#task-71), [Task 7.2](./tasks.md#task-72), [Task 7.3](./tasks.md#task-73)
**🏗️ Архитектура:** [Detector Handler](./design.md#8-detector-handler), [Worker](./design.md#4-worker)
**🧪 Тесты:** `detectors.feature:Scenario "Handle proxy block 403"`, `detectors.feature:Scenario "Solve captcha"`

---

### Требование REQ-PAR-002: Парсинг карточки товара {#req-par-002}

**User Story:**
Как **воркер**, я хочу **парсить данные объявления через avito-library**, чтобы **извлечь title, price, description, seller, characteristics, images**.

**Бизнес-ценность:** Полнота собранных данных для аналитики.

#### Acceptance Criteria {#req-par-002-ac}

1. WHEN детектор вернул `card_found_detector`, THE система SHALL получить HTML страницы через `html = await page.content()` {#req-par-002-1}

2. WHEN HTML получен, THE система SHALL вызвать `await parse_card(html, fields=['title', 'price', 'description', 'seller', 'characteristics', 'images'])` из avito-library {#req-par-002-2}

3. WHEN парсинг завершён, THE система SHALL сохранить запись в таблице `listings` с полями `task_id`, `avito_item_id`, `articulum`, `title`, `price`, `description`, `seller_name`, `characteristics` (JSONB) {#req-par-002-3}

4. WHEN изображения извлечены, THE система SHALL сохранить каждое изображение в таблицу `images` с полями `listing_id`, `image_order`, `image_data` (BYTEA), `image_hash` (SHA256), `file_size` {#req-par-002-4}

5. WHEN изображение с таким же `image_hash` уже существует, THE система SHALL пропустить дубликат {#req-par-002-5}

6. WHEN данные сохранены, THE система SHALL обновить задачу `status='completed'` {#req-par-002-6}

7. WHEN парсинг частично провалился (например, images не скачались), THE система SHALL сохранить полученные данные, залогировать ошибку и обновить `status='completed'` {#req-par-002-7}

**🔗 Реализация:** [Task 8.1](./tasks.md#task-81), [Task 8.2](./tasks.md#task-82), [Task 8.3](./tasks.md#task-83)
**🏗️ Архитектура:** [Parser](./design.md#9-parser), [Database Module](./design.md#5-database-module)
**🧪 Тесты:** `parsing.feature:Scenario "Parse full card with images"`, `parsing.feature:Scenario "Partial parsing"`

---

### Требование REQ-PAR-003: Управление браузером {#req-par-003}

**User Story:**
Как **воркер**, я хочу **держать браузер открытым максимально долго**, чтобы **минимизировать overhead на создание новых контекстов**.

**Бизнес-ценность:** Производительность, снижение времени обработки задачи.

#### Acceptance Criteria {#req-par-003-ac}

1. WHEN воркер стартует, THE система SHALL создать Playwright браузер с прокси (`playwright.chromium.launch(headless=False, proxy={...})`) для работы с Xvfb {#req-par-003-1}

2. WHEN браузер создан, THE система SHALL использовать его для обработки всех задач до необходимости замены прокси {#req-par-003-2}

3. WHEN детектор вернул `proxy_block_403_detector` или `proxy_auth_407_detector`, THE система SHALL закрыть браузер и создать новый с новым прокси {#req-par-003-3}

4. WHEN воркер завершается, THE система SHALL закрыть браузер и освободить ресурсы {#req-par-003-4}

**🔗 Реализация:** [Task 9.1](./tasks.md#task-91), [Task 9.2](./tasks.md#task-92)
**🏗️ Архитектура:** [Worker](./design.md#4-worker), [Browser Manager](./design.md#10-browser-manager)
**🧪 Тесты:** `browser.feature:Scenario "Browser reuse"`

---

### Требование REQ-INF-003: Мониторинг прогресса {#req-inf-003}

**User Story:**
Как **оператор системы**, я хочу **видеть прогресс обработки задач в реальном времени**, чтобы **оценивать ETA и выявлять проблемы**.

**Бизнес-ценность:** Observability, управление ожиданиями.

#### Acceptance Criteria {#req-inf-003-ac}

1. WHEN скрапинг запущен, THE локальная программа SHALL выполнять SQL запрос `SELECT status, COUNT(*) FROM tasks GROUP BY status` каждые 10 секунд {#req-inf-003-1}

2. WHEN результаты получены, THE система SHALL отображать прогресс через tqdm progress bar с метриками: `pending`, `processing`, `completed`, `failed`, `removed` {#req-inf-003-2}

3. WHEN все задачи обработаны (`pending=0 AND processing=0`), THE система SHALL вывести финальный отчёт с количеством успешных/неудачных задач {#req-inf-003-3}

4. WHEN задача переходит в `completed`, THE локальная программа SHALL подхватить результат для дальнейшей обработки {#req-inf-003-4}

**🔗 Реализация:** [Task 10.1](./tasks.md#task-101), [Task 10.2](./tasks.md#task-102)
**🏗️ Архитектура:** [Progress Monitor](./design.md#11-progress-monitor), [Controller](./design.md#1-controller)
**🧪 Тесты:** `monitoring.feature:Scenario "Track scraping progress"`

---

### Требование REQ-INF-004: Конфигурация через YAML и .env {#req-inf-004}

**User Story:**
Как **оператор системы**, я хочу **управлять конфигурацией через файлы**, чтобы **не хардкодить параметры в коде**.

**Бизнес-ценность:** Гибкость, переносимость между окружениями.

#### Acceptance Criteria {#req-inf-004-ac}

1. WHEN система стартует, THE локальная программа SHALL загрузить конфигурацию серверов из `servers.yaml` с полями `host`, `user`, `password`, `workers_count` для каждого сервера {#req-inf-004-1}

2. WHEN система стартует, THE контейнер SHALL загрузить конфигурацию из `.env` с параметрами: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `WORKERS_COUNT`, `HEARTBEAT_TIMEOUT_MINUTES`, `MAX_TASK_ATTEMPTS` {#req-inf-004-2}

3. WHEN параметр отсутствует в `.env`, THE система SHALL использовать значение по умолчанию {#req-inf-004-3}

4. WHEN конфигурация невалидна (например, отсутствует обязательный параметр), THE система SHALL вывести ошибку и завершиться {#req-inf-004-4}

**🔗 Реализация:** [Task 11.1](./tasks.md#task-111), [Task 11.2](./tasks.md#task-112)
**🏗️ Архитектура:** [Config Module](./design.md#12-config-module)
**🧪 Тесты:** `config.feature:Scenario "Load valid configuration"`

---

### Требование REQ-DB-005: Загрузка прокси в БД {#req-db-005}

**User Story:**
Как **локальная программа**, я хочу **загрузить список прокси из файла в PostgreSQL**, чтобы **воркеры могли их использовать**.

**Бизнес-ценность:** Централизованное управление прокси.

#### Acceptance Criteria {#req-db-005-ac}

1. WHEN система стартует, THE локальная программа SHALL прочитать файл `proxies.txt` с форматом `ip:port:user:password` (по строке на прокси) {#req-db-005-1}

2. WHEN файл прочитан, THE система SHALL удалить все старые записи из таблицы `proxies` (`DELETE FROM proxies`) {#req-db-005-2}

3. WHEN старые прокси удалены, THE система SHALL вставить новые прокси через `INSERT INTO proxies (proxy_address, is_blocked, is_in_use) VALUES (..., false, false)` {#req-db-005-3}

4. WHEN прокси загружены, THE система SHALL вывести количество загруженных прокси в лог {#req-db-005-4}

**🔗 Реализация:** [Task 12.1](./tasks.md#task-121), [Task 12.2](./tasks.md#task-122)
**🏗️ Архитектура:** [Controller](./design.md#1-controller), [Database Module](./design.md#5-database-module)
**🧪 Тесты:** `proxy_loading.feature:Scenario "Load proxies from file"`

---

### Требование REQ-PAR-004: Retry логика {#req-par-004}

**User Story:**
Как **воркер**, я хочу **различать проблемы с прокси и проблемы с задачей**, чтобы **корректно применять retry стратегию**.

**Бизнес-ценность:** Эффективное использование ресурсов, минимизация false negatives.

#### Acceptance Criteria {#req-par-004-ac}

1. WHEN проблема вызвана прокси (детекторы 403, 407, нерешённая капча), THE система SHALL вернуть задачу в очередь БЕЗ увеличения `attempts` {#req-par-004-1}

2. WHEN проблема вызвана задачей (детектор `not_detected`, ошибка парсинга), THE система SHALL увеличить `attempts += 1` {#req-par-004-2}

3. WHEN `attempts >= 5`, THE система SHALL обновить `status='failed'` и залогировать детали (task_id, articulum, avito_item_id, last_error) {#req-par-004-3}

4. WHEN задача провалена, THE система SHALL сохранить `last_error` с информацией о последней попытке {#req-par-004-4}

**🔗 Реализация:** [Task 7.3](./tasks.md#task-73), [Task 8.3](./tasks.md#task-83)
**🏗️ Архитектура:** [Detector Handler](./design.md#8-detector-handler), [Worker](./design.md#4-worker)
**🧪 Тесты:** `retry.feature:Scenario "Retry on proxy failure"`, `retry.feature:Scenario "Fail after max attempts"`

---

## 🏋️ Non-Functional Requirements (NFR)

### NFR-001: Performance {#nfr-001}

**Метрики:**
- Обработка одной задачи (happy path): **< 15 секунд** (p95)
- Throughput на воркер: **≥ 4 задачи/минуту** (240 задач/час)
- Overhead создания браузера: **< 5 секунд**
- Overhead решения капчи (через avito-library): **< 60 секунд**

**Обоснование:** 15 воркеров на сервере = ~60 задач/мин = 3600 задач/час. Для 10,000 объявлений на 2 серверах = ~1.5 часа.

**Валидация:**
- [ ] Performance тесты с locust/k6 для измерения p95 latency
- [ ] Мониторинг через логи (время обработки задачи)

---

### NFR-002: Reliability {#nfr-002}

**Метрики:**
- **Availability:** ≥ 99% (исключая downtime целевого сайта Avito)
- **Graceful degradation:** При блокировке прокси воркер продолжает работу с новым прокси
- **Zero data loss:** Все успешно спарсенные данные ДОЛЖНЫ быть сохранены в БД
- **Fault tolerance:** Падение воркера НЕ должно блокировать другие воркеры
- **Idempotency:** Повторная обработка задачи НЕ должна создавать дубликаты (ON CONFLICT в БД)

**Валидация:**
- [ ] Chaos testing: kill random worker, verify recovery
- [ ] Проверка heartbeat восстановления зависших задач
- [ ] Проверка ON CONFLICT для дубликатов

---

### NFR-003: Scalability {#nfr-003}

**Метрики:**
- **Horizontal scaling:** Добавление нового сервера в `servers.yaml` увеличивает throughput пропорционально
- **Stateless workers:** Воркеры не хранят состояние, вся координация через PostgreSQL
- **PostgreSQL connection pooling:** Использование asyncpg с пулом соединений

**Ограничения:**
- Максимум **100 одновременных воркеров** (ограничение PostgreSQL connection pool)
- Максимум **10,000 задач** в очереди (оценка, не hard limit)

**Валидация:**
- [ ] Deploy на 1, 2, 5 серверов, измерение throughput
- [ ] Проверка линейности масштабирования

---

### NFR-004: Maintainability {#nfr-004}

**Требования:**
- **Логирование:** Все ошибки логируются с контекстом (task_id, worker_id, proxy_id, detector state)
- **Structured logging:** JSON формат для парсинга логов
- **Code coverage:** ≥ 80% для критических компонентов (Worker, Detector Handler, Database Module)
- **Type hints:** Python type hints для всех публичных функций

**Валидация:**
- [ ] pytest coverage report
- [ ] mypy type checking без ошибок

---

### NFR-005: Security {#nfr-005}

**Требования:**
- **Credentials:** Пароли БД и SSH в `.env` (НЕ хардкодить в коде)
- **Proxy credentials:** Хранение в БД, передача через HTTPS
- **PostgreSQL:** Использование prepared statements для защиты от SQL injection

**Валидация:**
- [ ] Код-ревью на отсутствие хардкод паролей
- [ ] Проверка использования параметризованных запросов

---

## 📊 Requirements Traceability Matrix (RTM)

| REQ ID | Описание | Design Component | Task(s) | Test Scenario | NFR | Статус |
|--------|----------|------------------|---------|---------------|-----|--------|
| REQ-INF-001 | Деплой на серверы | [Deployer](./design.md#2-deployer) | [1.1](./tasks.md#task-11), [1.2](./tasks.md#task-12) | deployment.feature:10 | NFR-004 | ⏳ |
| REQ-INF-002 | Изоляция воркеров | [Worker Pool](./design.md#3-worker-pool) | [2.1](./tasks.md#task-21), [2.2](./tasks.md#task-22) | worker_isolation.feature:8 | NFR-002 | ⏳ |
| REQ-DB-001 | Загрузка задач | [Controller](./design.md#1-controller) | [3.1](./tasks.md#task-31), [3.2](./tasks.md#task-32) | task_loading.feature:5 | — | ⏳ |
| REQ-DB-002 | Атомарный захват задач | [Worker](./design.md#4-worker) | [4.1](./tasks.md#task-41), [4.2](./tasks.md#task-42) | task_locking.feature:12 | NFR-002 | ⏳ |
| REQ-DB-003 | Атомарный захват прокси | [Proxy Manager](./design.md#6-proxy-manager) | [5.1](./tasks.md#task-51), [5.2](./tasks.md#task-52) | proxy_locking.feature:15 | NFR-003 | ⏳ |
| REQ-DB-004 | Heartbeat мониторинг | [Heartbeat Monitor](./design.md#7-heartbeat-monitor) | [6.1](./tasks.md#task-61), [6.2](./tasks.md#task-62) | heartbeat.feature:20 | NFR-002 | ⏳ |
| REQ-PAR-001 | Детекция состояния | [Detector Handler](./design.md#8-detector-handler) | [7.1](./tasks.md#task-71), [7.2](./tasks.md#task-72) | detectors.feature:25 | NFR-001 | ⏳ |
| REQ-PAR-002 | Парсинг карточки | [Parser](./design.md#9-parser) | [8.1](./tasks.md#task-81), [8.2](./tasks.md#task-82) | parsing.feature:30 | NFR-001 | ⏳ |
| REQ-PAR-003 | Управление браузером | [Browser Manager](./design.md#10-browser-manager) | [9.1](./tasks.md#task-91), [9.2](./tasks.md#task-92) | browser.feature:18 | NFR-001 | ⏳ |
| REQ-INF-003 | Мониторинг прогресса | [Progress Monitor](./design.md#11-progress-monitor) | [10.1](./tasks.md#task-101) | monitoring.feature:22 | NFR-004 | ⏳ |
| REQ-INF-004 | Конфигурация | [Config Module](./design.md#12-config-module) | [11.1](./tasks.md#task-111) | config.feature:8 | NFR-004 | ⏳ |
| REQ-DB-005 | Загрузка прокси | [Controller](./design.md#1-controller) | [12.1](./tasks.md#task-121) | proxy_loading.feature:10 | — | ⏳ |
| REQ-PAR-004 | Retry логика | [Detector Handler](./design.md#8-detector-handler) | [7.3](./tasks.md#task-73) | retry.feature:28 | NFR-002 | ⏳ |

**Статусы:**
- ✅ Реализовано и протестировано
- 🔄 В процессе реализации
- ⏳ Ожидает начала работы
- ❌ Заблокировано

**Test Scenario Format:** `{feature_file}:{line_number}`

---

## Приоритеты реализации

### P0 (Critical) — MVP
- REQ-DB-001: Загрузка задач
- REQ-DB-002: Атомарный захват задач
- REQ-PAR-001: Детекция состояния (avito-library)
- REQ-PAR-002: Парсинг карточки
- REQ-INF-001: Деплой на серверы

### P1 (High) — Production Ready
- REQ-INF-002: Изоляция воркеров
- REQ-DB-003: Атомарный захват прокси
- REQ-DB-004: Heartbeat мониторинг
- REQ-PAR-004: Retry логика

### P2 (Medium) — Observability
- REQ-INF-003: Мониторинг прогресса
- REQ-INF-004: Конфигурация

### P3 (Low) — Nice to Have
- REQ-PAR-003: Оптимизация браузера
- REQ-DB-005: Управление прокси

---

**Создано:** 2025-12-11
**Автор:** Claude Sonnet 4.5 (KIRO Spec Generator)
**Версия спецификации:** 1.0
