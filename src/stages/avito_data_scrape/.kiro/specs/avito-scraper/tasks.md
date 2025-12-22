# План реализации: Avito Image Scraper

**Дата создания:** 2025-12-11
**Версия:** 1.0
**Статус:** Draft

---

## 📎 Связанные документы

| Файл | Роль | ⚠️ ОБЯЗАТЕЛЬНО |
|------|------|----------------|
| [requirements.md](./requirements.md) | ЧТО реализовать | Читать ПЕРЕД каждой задачей (проверка REQ-ID) |
| [design.md](./design.md) | КАК реализовать | Сверять архитектуру при реализации (компоненты, интерфейсы) |

> 🛑 **СТОП-ПРАВИЛО**: НЕ НАЧИНАЙ задачу, пока не прочитал:
> 1. Соответствующие Requirements (📋 REQ-XXX-NNN ссылки в задаче)
> 2. Связанные компоненты в Design (🏗️ DESIGN ссылки в задаче)
> 3. Алгоритмы из design.md (особенно для Worker Loop, Detector Handling)

---

## ✅ Definition of Done (PMBOK Quality Management)

Задача считается **ВЫПОЛНЕННОЙ** только когда:

### Код:
- [ ] Все unit-тесты проходят (`pytest tests/unit/`)
- [ ] pytest-bdd сценарии проходят для связанных REQ (`pytest tests/features/ -m "REQ_XXX_NNN"`)
- [ ] Code review одобрен (или self-review для solo)
- [ ] Нет critical/high багов в коде
- [ ] Код соответствует design.md (интерфейсы, компоненты)
- [ ] Type hints добавлены для всех публичных функций

### Тесты:
- [ ] Gherkin сценарии написаны для всех AC из requirements.md
- [ ] Step definitions реализованы
- [ ] Fixtures настроены (testcontainers для PostgreSQL, mock для avito-library)
- [ ] Покрытие требований из RTM ≥ 90%
- [ ] NFR метрики в пределах нормы (если применимо)

### Документация:
- [ ] Docstrings добавлены для публичных функций
- [ ] Backlinks в requirements.md обновлены (секция "🔗 Реализация")
- [ ] Backlinks в design.md обновлены (секция "🔗 Реализация")
- [ ] CHANGELOG.md обновлён (если есть breaking changes)

### Деплой:
- [ ] Docker build проходит без ошибок
- [ ] docker-compose up успешно стартует контейнер
- [ ] Smoke tests пройдены (healthcheck endpoints)
- [ ] Structured logging работает корректно

---

## Методология: Red-Green-Refactor (TDD)

Каждая итерация следует циклу:

1. **🔴 RED (Test)** — пишем тест, который падает (функция ещё не реализована)
2. **🟢 GREEN (Implementation)** — пишем минимальный код для прохождения теста
3. **🔵 REFACTOR** — улучшаем код (clean code, DRY, SOLID), тесты продолжают проходить

**Правила:**
- ❌ НИКОГДА не пишем implementation до теста
- ❌ НИКОГДА не рефакторим при красном тесте
- ✅ ВСЕГДА коммитим после каждой зелёной фазы
- ✅ ВСЕГДА запускаем все тесты перед переходом к следующей задаче

---

## Итерация 1: Database & Models (Foundation)

**Цель:** Построить фундамент — PostgreSQL connection pool, модели данных, атомарный захват задач/прокси.

**Validates:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-DB-002](./requirements.md#req-db-002), [REQ-DB-003](./requirements.md#req-db-003), [REQ-DB-005](./requirements.md#req-db-005)

---

### 🔴 RED (Test)

- [ ] **1.1** Написать E2E тест для загрузки задач из zamer_sys {#task-11}
  - **📋 REQ:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-DB-001-1](./requirements.md#req-db-001-1), [REQ-DB-001-2](./requirements.md#req-db-001-2)
  - **🏗️ DESIGN:** [Controller](./design.md#1-controller), [Database Module](./design.md#5-database-module)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Использовать testcontainers-python для PostgreSQL
    - Mock подключение к zamer_sys (5419 порт)
    - Проверить SQL запрос с фильтром `final_passed=true`
  - **🏷️ TAGS:** `@DB @E2E @REQ-DB-001 @critical`
  - **📊 RTM:** Обновить после завершения
  - Создать файл `tests/features/task_loading.feature`:
    ```gherkin
    @DB @E2E @REQ-DB-001
    Feature: Загрузка задач из zamer_sys

      Background:
        Given PostgreSQL testcontainer запущен
        And схема image_scraper создана
        And таблица tasks пуста

      Scenario: Успешная загрузка задач для валидных артикулов
        Given zamer_sys содержит объявления:
          | articulum | avito_item_id | final_passed |
          | ABC123    | item001       | true         |
          | DEF456    | item002       | true         |
          | GHI789    | item003       | false        |
        When Controller загружает задачи для артикулов ["ABC123", "DEF456", "GHI789"]
        Then в таблице tasks создано 2 задачи (только final_passed=true)
        And задача с articulum "ABC123" имеет avito_item_id "item001"
        And задача с articulum "GHI789" НЕ создана
    ```
  - Создать step definitions `tests/step_defs/test_task_loading_steps.py`
  - Ожидаемый результат: тест КРАСНЫЙ (Controller.query_zamer_sys() не реализован)

- [ ] **1.2** Написать E2E тест для атомарного захвата задач {#task-12}
  - **📋 REQ:** [REQ-DB-002](./requirements.md#req-db-002), [REQ-DB-002-1](./requirements.md#req-db-002-1), [REQ-DB-002-2](./requirements.md#req-db-002-2), [REQ-DB-002-3](./requirements.md#req-db-002-3)
  - **🏗️ DESIGN:** [Worker](./design.md#4-worker), [Database Module](./design.md#5-database-module), [Algorithm 1](./design.md#algorithm-worker-loop)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - FOR UPDATE SKIP LOCKED обязателен
    - Тест должен проверить конкурентный захват (2+ воркера одновременно)
  - **🏷️ TAGS:** `@DB @integration @REQ-DB-002 @critical`
  - Создать файл `tests/features/task_locking.feature`:
    ```gherkin
    @DB @integration @REQ-DB-002
    Feature: Атомарный захват задач (FOR UPDATE SKIP LOCKED)

      Background:
        Given PostgreSQL testcontainer запущен
        And таблица tasks содержит 10 pending задач

      Scenario: Конкурентный захват задач двумя воркерами
        Given воркер "worker-1" готов захватить задачу
        And воркер "worker-2" готов захватить задачу
        When оба воркера захватывают задачи одновременно
        Then каждый воркер захватил ровно 1 задачу
        And ни одна задача не захвачена дважды
        And все захваченные задачи имеют status='processing'
    ```
  - Создать step definitions `tests/step_defs/test_task_locking_steps.py`
  - Использовать `asyncio.gather()` для параллельного вызова `Worker.acquire_task()`
  - Ожидаемый результат: тест КРАСНЫЙ (Worker.acquire_task() не реализован)

- [ ] **1.3** Написать E2E тест для атомарного захвата прокси {#task-13}
  - **📋 REQ:** [REQ-DB-003](./requirements.md#req-db-003), [REQ-DB-003-1](./requirements.md#req-db-003-1), [REQ-DB-003-2](./requirements.md#req-db-003-2)
  - **🏗️ DESIGN:** [Proxy Manager](./design.md#6-proxy-manager), [Database Module](./design.md#5-database-module)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - FOR UPDATE SKIP LOCKED для прокси
    - Проверить блокировку при 403/407
  - **🏷️ TAGS:** `@DB @integration @REQ-DB-003 @critical`
  - Создать файл `tests/features/proxy_locking.feature`:
    ```gherkin
    @DB @integration @REQ-DB-003
    Feature: Атомарный захват прокси

      Scenario: Конкурентный захват прокси
        Given таблица proxies содержит 5 свободных прокси
        When 3 воркера захватывают прокси одновременно
        Then каждый воркер захватил уникальный прокси
        And is_in_use=true для 3 прокси
        And 2 прокси остались свободными

      Scenario: Блокировка прокси при 403
        Given воркер использует прокси с id=1
        When детектор возвращает proxy_block_403_detector
        Then прокси с id=1 имеет is_blocked=true
        And прокси больше не доступен для захвата
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (ProxyManager.acquire_proxy() не реализован)

- [ ] **1.4** Написать unit тест для Data Models {#task-14}
  - **📋 REQ:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-PAR-002](./requirements.md#req-par-002)
  - **🏗️ DESIGN:** [Data Models](./design.md#data-models)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Использовать @dataclass для всех моделей
    - Type hints обязательны
  - **🏷️ TAGS:** `@unit @models`
  - Создать файл `tests/unit/test_models.py`:
    - Тест сериализации Task в dict
    - Тест десериализации dict в Task
    - Тест валидации полей (например, status должен быть из enum)
    - Аналогично для Listing, Image, Proxy
  - Ожидаемый результат: тест КРАСНЫЙ (модели не существуют)

---

### 🟢 GREEN (Implementation)

- [ ] **1.5** Реализовать Data Models (Task, Listing, Image, Proxy) {#task-15}
  - **📋 REQ:** [REQ-DB-001](./requirements.md#req-db-001), [REQ-PAR-002](./requirements.md#req-par-002)
  - **🏗️ DESIGN:** [Data Models](./design.md#data-models)
  - Создать файл `container/app/models.py`:
    ```python
    from dataclasses import dataclass
    from datetime import datetime
    from typing import Optional, Dict
    from enum import Enum

    class TaskStatus(str, Enum):
        PENDING = "pending"
        PROCESSING = "processing"
        COMPLETED = "completed"
        FAILED = "failed"
        REMOVED = "removed"

    @dataclass
    class Task:
        id: int
        articulum: str
        avito_item_id: str
        status: TaskStatus
        attempts: int
        last_error: Optional[str]
        worker_id: Optional[str]
        heartbeat_at: Optional[datetime]
        created_at: datetime
        updated_at: datetime

    @dataclass
    class Listing:
        id: int
        task_id: int
        avito_item_id: str
        articulum: str
        title: str
        price: int
        description: Optional[str]
        seller_name: Optional[str]
        characteristics: Dict[str, str]

    @dataclass
    class Image:
        id: int
        listing_id: int
        image_order: int
        image_data: bytes
        image_hash: str
        file_size: int
        created_at: datetime

    @dataclass
    class Proxy:
        id: int
        proxy_address: str
        is_blocked: bool
        is_in_use: bool
        worker_id: Optional[str]
        updated_at: datetime
    ```
  - Запустить `pytest tests/unit/test_models.py`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **1.6** Реализовать Database Module (connection pool, базовые операции) {#task-16}
  - **📋 REQ:** [REQ-DB-002](./requirements.md#req-db-002), [REQ-DB-003](./requirements.md#req-db-003)
  - **🏗️ DESIGN:** [Database Module](./design.md#5-database-module)
  - Создать файл `container/app/database.py`:
    - Singleton pattern для asyncpg.Pool
    - Методы: `get_pool()`, `acquire_task()`, `acquire_proxy()`, `update_task_status()`, `block_proxy()`, `release_proxy()`
    - Все SQL запросы через prepared statements (защита от SQL injection)
  - Использовать FOR UPDATE SKIP LOCKED для атомарности
  - Запустить `pytest tests/features/task_locking.feature tests/features/proxy_locking.feature`
  - Ожидаемый результат: тесты ЗЕЛЁНЫЕ

- [ ] **1.7** Реализовать Controller.query_zamer_sys() и create_tasks() {#task-17}
  - **📋 REQ:** [REQ-DB-001-2](./requirements.md#req-db-001-2), [REQ-DB-001-4](./requirements.md#req-db-001-4), [REQ-DB-001-5](./requirements.md#req-db-001-5)
  - **🏗️ DESIGN:** [Controller](./design.md#1-controller)
  - Создать файл `local_validator/avito_scraper/controller.py`:
    - Метод `query_zamer_sys(articles: List[str]) -> List[TaskData]`
    - Подключение к PostgreSQL (81.30.105.134:5419)
    - SQL запрос с `articulum = ANY($1) AND final_passed = true`
    - Метод `create_tasks(tasks: List[TaskData]) -> int`
    - Массовый INSERT с `ON CONFLICT (avito_item_id) DO NOTHING`
  - Запустить `pytest tests/features/task_loading.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **1.8** Реализовать Controller.load_proxies() {#task-18}
  - **📋 REQ:** [REQ-DB-005-1](./requirements.md#req-db-005-1), [REQ-DB-005-2](./requirements.md#req-db-005-2), [REQ-DB-005-3](./requirements.md#req-db-005-3)
  - **🏗️ DESIGN:** [Controller](./design.md#1-controller)
  - Добавить в `local_validator/avito_scraper/controller.py`:
    - Метод `load_proxies(file_path: str) -> int`
    - Чтение файла (формат: `ip:port:user:password`)
    - DELETE всех старых прокси
    - Массовый INSERT новых прокси
  - Создать тест `tests/features/proxy_loading.feature`
  - Запустить тест
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

---

### 🔵 REFACTOR

- [ ] **1.9** Рефакторинг Database Module: connection pooling оптимизация {#task-19}
  - **📋 REQ:** [REQ-DB-002](./requirements.md#req-db-002)
  - **🏗️ DESIGN:** [Database Module](./design.md#5-database-module)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Все тесты ДОЛЖНЫ оставаться зелёными
  - Оптимизация:
    - Настройка `min_size=5, max_size=20` для connection pool
    - Добавление `timeout=30` для `acquire()`
    - Логирование pool statistics (active connections, idle)
  - Запустить ВСЕ тесты итерации 1
  - Ожидаемый результат: все тесты ЗЕЛЁНЫЕ, pool работает эффективно

- [ ] **1.10** Рефакторинг: извлечение общего кода (DRY principle) {#task-110}
  - **📋 REQ:** —
  - **🏗️ DESIGN:** [Database Module](./design.md#5-database-module)
  - Извлечь общую логику FOR UPDATE SKIP LOCKED в helper функцию
  - Извлечь логику транзакций в context manager
  - Добавить type hints для всех функций
  - Запустить mypy для проверки типов
  - Ожидаемый результат: 0 mypy ошибок, все тесты ЗЕЛЁНЫЕ

---

## Итерация 2: Worker Infrastructure (Execution Layer)

**Цель:** Построить инфраструктуру воркеров — изоляция через asyncio subprocesses, Xvfb, heartbeat monitoring.

**Validates:** [REQ-INF-002](./requirements.md#req-inf-002), [REQ-DB-004](./requirements.md#req-db-004), [REQ-PAR-003](./requirements.md#req-par-003)

---

### 🔴 RED (Test)

- [ ] **2.1** Написать E2E тест для Worker Pool (изоляция воркеров) {#task-21}
  - **📋 REQ:** [REQ-INF-002-1](./requirements.md#req-inf-002-1), [REQ-INF-002-2](./requirements.md#req-inf-002-2), [REQ-INF-002-3](./requirements.md#req-inf-002-3)
  - **🏗️ DESIGN:** [Worker Pool](./design.md#3-worker-pool)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Каждый воркер должен быть независимым subprocess
    - Xvfb с уникальным display number
  - **🏷️ TAGS:** `@INF @E2E @REQ-INF-002 @critical`
  - Создать файл `tests/features/worker_isolation.feature`:
    ```gherkin
    @INF @E2E @REQ-INF-002
    Feature: Изоляция воркеров (asyncio subprocesses)

      Scenario: Запуск и изоляция воркеров
        Given WorkerPool настроен на 3 воркера
        When WorkerPool.start_workers() вызван
        Then 3 независимых subprocess запущены
        And каждый воркер имеет уникальный Xvfb дисплей (:1, :2, :3)

      Scenario: Автоматический перезапуск упавшего воркера
        Given 3 воркера запущены
        When воркер worker-2 падает (SIGKILL)
        Then Worker Pool детектирует падение за <5 секунд
        And worker-2 автоматически перезапускается
        And остальные воркеры продолжают работу без прерывания
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (WorkerPool не реализован)

- [ ] **2.2** Написать E2E тест для Heartbeat мониторинга {#task-22}
  - **📋 REQ:** [REQ-DB-004-1](./requirements.md#req-db-004-1), [REQ-DB-004-2](./requirements.md#req-db-004-2), [REQ-DB-004-3](./requirements.md#req-db-004-3)
  - **🏗️ DESIGN:** [Heartbeat Monitor](./design.md#7-heartbeat-monitor), [Algorithm 4](./design.md#algorithm-heartbeat-monitor)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Timeout 5 минут
    - Проверка каждые 60 секунд
  - **🏷️ TAGS:** `@DB @integration @REQ-DB-004 @critical`
  - Создать файл `tests/features/heartbeat.feature`:
    ```gherkin
    @DB @integration @REQ-DB-004
    Feature: Heartbeat мониторинг и восстановление зависших задач

      Scenario: Восстановление зависшей задачи
        Given задача с id=1 в статусе processing
        And heartbeat_at = NOW() - 6 минут (старше 5 минут)
        When Heartbeat Monitor проверяет зависшие задачи
        Then задача с id=1 обновлена в status='pending'
        And worker_id сброшен в NULL
        And задача доступна для захвата другим воркером

      Scenario: Heartbeat обновляется во время обработки
        Given воркер обрабатывает задачу с id=2
        When проходит 30 секунд
        Then heartbeat_at обновлён в NOW()
        And задача НЕ считается зависшей
    ```
  - Использовать `freezegun` для манипуляции временем в тестах
  - Ожидаемый результат: тест КРАСНЫЙ (HeartbeatMonitor не реализован)

- [ ] **2.3** Написать E2E тест для Browser Manager {#task-23}
  - **📋 REQ:** [REQ-PAR-003-1](./requirements.md#req-par-003-1), [REQ-PAR-003-2](./requirements.md#req-par-003-2), [REQ-PAR-003-3](./requirements.md#req-par-003-3)
  - **🏗️ DESIGN:** [Browser Manager](./design.md#10-browser-manager)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Playwright с Chromium
    - Прокси протокол HTTP
    - Долгоживущий браузер (не пересоздаём без необходимости)
  - **🏷️ TAGS:** `@PAR @integration @REQ-PAR-003`
  - Создать файл `tests/features/browser.feature`:
    ```gherkin
    @PAR @integration @REQ-PAR-003
    Feature: Управление браузером (Browser Manager)

      Scenario: Создание браузера с прокси
        Given прокси "1.2.3.4:8080:user:pass"
        When BrowserManager.create_browser(proxy) вызван
        Then Playwright browser создан с headless=False
        And прокси настроен как "http://1.2.3.4:8080"
        And browser.contexts содержит 1 контекст

      Scenario: Переиспользование браузера для нескольких задач
        Given браузер создан с прокси
        When воркер обрабатывает 5 задач подряд
        Then браузер НЕ пересоздаётся (тот же instance)
        And 5 задач обработаны успешно

      Scenario: Пересоздание браузера при блокировке прокси
        Given браузер создан с прокси proxy-1
        When детектор возвращает proxy_block_403_detector
        Then браузер закрывается
        And новый браузер создаётся с прокси proxy-2
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (BrowserManager не реализован)

---

### 🟢 GREEN (Implementation)

- [ ] **2.4** Реализовать Worker Pool (asyncio subprocesses + Xvfb) {#task-24}
  - **📋 REQ:** [REQ-INF-002-1](./requirements.md#req-inf-002-1), [REQ-INF-002-2](./requirements.md#req-inf-002-2)
  - **🏗️ DESIGN:** [Worker Pool](./design.md#3-worker-pool)
  - Создать файл `container/app/main.py`:
    - Класс `WorkerPool` с методами `start_workers()`, `_create_worker()`, `_monitor_workers()`
    - Запуск Xvfb для каждого воркера: `Xvfb :{worker_id} -screen 0 1920x1080x24`
    - Запуск воркера как subprocess: `python -m app.worker` с `env['DISPLAY']=:N`
    - Signal handlers (SIGTERM, SIGINT) для graceful shutdown
  - Запустить `pytest tests/features/worker_isolation.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **2.5** Реализовать Worker (основной цикл обработки) {#task-25}
  - **📋 REQ:** [REQ-DB-002](./requirements.md#req-db-002), [REQ-PAR-001](./requirements.md#req-par-001)
  - **🏗️ DESIGN:** [Worker](./design.md#4-worker), [Algorithm 1](./design.md#algorithm-worker-loop)
  - Создать файл `container/app/worker.py`:
    - Класс `Worker` с методами `run()`, `acquire_task()`, `process_task()`
    - Основной цикл: WHILE есть задачи → захват → обработка → LOOP
    - Graceful shutdown при SIGTERM
    - Heartbeat updater как фоновая asyncio задача
  - Интеграция с Database Module для `acquire_task()`
  - Запустить `pytest tests/features/task_locking.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **2.6** Реализовать Heartbeat Monitor {#task-26}
  - **📋 REQ:** [REQ-DB-004-2](./requirements.md#req-db-004-2), [REQ-DB-004-3](./requirements.md#req-db-004-3)
  - **🏗️ DESIGN:** [Heartbeat Monitor](./design.md#7-heartbeat-monitor), [Algorithm 4](./design.md#algorithm-heartbeat-monitor)
  - Создать файл `container/app/heartbeat_monitor.py`:
    - Класс `HeartbeatMonitor` с методами `check_stuck_tasks()`, `reset_stuck_tasks()`
    - Фоновая asyncio задача: проверка каждые 60 секунд
    - SQL запрос: `WHERE status='processing' AND heartbeat_at < NOW() - INTERVAL '5 minutes'`
    - Возврат зависших задач в pending
  - Запустить `pytest tests/features/heartbeat.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **2.7** Реализовать Browser Manager {#task-27}
  - **📋 REQ:** [REQ-PAR-003-1](./requirements.md#req-par-003-1), [REQ-PAR-003-3](./requirements.md#req-par-003-3)
  - **🏗️ DESIGN:** [Browser Manager](./design.md#10-browser-manager)
  - Создать файл `container/app/browser_manager.py`:
    - Класс `BrowserManager` с методами `create_browser()`, `recreate_browser()`, `close_browser()`
    - Playwright async API
    - Прокси конфигурация: `proxy={"server": "http://...", "username": ..., "password": ...}`
    - Хранение browser instance для переиспользования
  - Запустить `pytest tests/features/browser.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

---

### 🔵 REFACTOR

- [ ] **2.8** Рефакторинг Worker Pool: graceful shutdown оптимизация {#task-28}
  - **📋 REQ:** [REQ-INF-001-6](./requirements.md#req-inf-001-6), [REQ-INF-002-4](./requirements.md#req-inf-002-4)
  - **🏗️ DESIGN:** [Worker Pool](./design.md#3-worker-pool)
  - Улучшения:
    - Добавление timeout 30 секунд для graceful shutdown
    - SIGKILL для воркеров не завершившихся за 30 сек
    - Cleanup всех Xvfb дисплеев при завершении
    - Логирование shutdown статистики
  - Запустить все тесты итерации 2
  - Ожидаемый результат: все тесты ЗЕЛЁНЫЕ

- [ ] **2.9** Рефакторинг: structured logging (JSON format) {#task-29}
  - **📋 REQ:** NFR-004 (Maintainability)
  - **🏗️ DESIGN:** [Обработка ошибок](./design.md#обработка-ошибок)
  - Добавить structured logging во все компоненты:
    - Формат: JSON с полями `timestamp`, `level`, `worker_id`, `task_id`, `message`, `context`
    - Использовать `python-json-logger` или `structlog`
    - Настроить log levels (ERROR, WARNING, INFO)
  - Запустить все тесты
  - Ожидаемый результат: логи в JSON формате, все тесты ЗЕЛЁНЫЕ

---

## Итерация 3: Detection & Parsing (avito-library Integration)

**Цель:** Интеграция с avito-library — детекция состояния страниц, решение капчи, парсинг карточек.

**Validates:** [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-002](./requirements.md#req-par-002), [REQ-PAR-004](./requirements.md#req-par-004)

---

### 🔴 RED (Test)

- [ ] **3.1** Написать E2E тест для Detector Handler (proxy block 403) {#task-31}
  - **📋 REQ:** [REQ-PAR-001-2](./requirements.md#req-par-001-2)
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler), [Algorithm 2](./design.md#algorithm-detector-handling)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Mock avito-library.detect_page_state()
    - Проверить блокировку прокси и возврат задачи в очередь
  - **🏷️ TAGS:** `@PAR @integration @REQ-PAR-001 @critical`
  - Создать файл `tests/features/detectors.feature`:
    ```gherkin
    @PAR @integration @REQ-PAR-001
    Feature: Обработка детекторов (Detector Handler)

      Scenario: Блокировка прокси при детекторе 403
        Given воркер обрабатывает задачу с id=1
        And воркер использует прокси с id=10
        When detect_page_state() возвращает "proxy_block_403_detector"
        Then прокси с id=10 обновлён в is_blocked=true
        And задача с id=1 обновлена в status='pending' (БЕЗ увеличения attempts)
        And браузер закрыт
        And воркер захватывает новый прокси

      Scenario: Решение капчи успешно
        Given воркер обрабатывает задачу
        When detect_page_state() возвращает "captcha_geetest_detector"
        And resolve_captcha_flow() возвращает (html, success=True)
        Then detect_page_state() вызывается повторно
        And обрабатывается новое состояние

      Scenario: Капча НЕ решена
        Given воркер обрабатывает задачу с id=2
        And воркер использует прокси с id=11
        When detect_page_state() возвращает "captcha_geetest_detector"
        And resolve_captcha_flow() возвращает (html, success=False) после 3 попыток
        Then прокси с id=11 обновлён в is_in_use=false (освобождён, НЕ заблокирован)
        And задача с id=2 обновлена в status='pending' (БЕЗ увеличения attempts)

      Scenario: Объявление удалено (removed)
        Given воркер обрабатывает задачу с id=3
        When detect_page_state() возвращает "removed_or_not_found_detector"
        Then задача с id=3 обновлена в status='removed'
        And данные НЕ сохранены в таблицу listings

      Scenario: Карточка найдена (card found)
        Given воркер обрабатывает задачу
        When detect_page_state() возвращает "card_found_detector"
        Then начинается парсинг карточки (см. Parser)

      Scenario: Детектор не сработал (not detected)
        Given воркер обрабатывает задачу с id=4, attempts=4
        When detect_page_state() возвращает "not_detected"
        Then attempts увеличен до 5
        And задача с id=4 обновлена в status='failed'
        And last_error содержит "Unknown page state"
    ```
  - Mock `avito-library` функции через `pytest-mock`
  - Ожидаемый результат: тест КРАСНЫЙ (DetectorHandler не реализован)

- [ ] **3.2** Написать E2E тест для Parser (парсинг карточки) {#task-32}
  - **📋 REQ:** [REQ-PAR-002-1](./requirements.md#req-par-002-1), [REQ-PAR-002-2](./requirements.md#req-par-002-2), [REQ-PAR-002-3](./requirements.md#req-par-002-3), [REQ-PAR-002-4](./requirements.md#req-par-002-4)
  - **🏗️ DESIGN:** [Parser](./design.md#9-parser), [Algorithm 3](./design.md#algorithm-parse-save)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Mock avito-library.parse_card()
    - Проверить сохранение BYTEA изображений
    - Проверить SHA256 дедупликацию
  - **🏷️ TAGS:** `@PAR @integration @REQ-PAR-002 @critical`
  - Создать файл `tests/features/parsing.feature`:
    ```gherkin
    @PAR @integration @REQ-PAR-002
    Feature: Парсинг карточки товара (Parser)

      Scenario: Полный парсинг карточки с изображениями
        Given воркер получил HTML страницы объявления
        When parse_card() возвращает CardData:
          | title       | price | description    | seller_name | images_count |
          | Toyota part | 5000  | Original OEM   | John Doe    | 3            |
        And characteristics = {"Бренд": "Toyota", "OEM": "90919-02248"}
        Then в таблице listings создана запись с task_id
        And title = "Toyota part"
        And price = 5000
        And characteristics (JSONB) = {"Бренд": "Toyota", "OEM": "90919-02248"}
        And в таблице images создано 3 записи
        And каждое изображение имеет image_hash (SHA256)

      Scenario: Дедупликация изображений (hash collision)
        Given в таблице images существует изображение с hash="abc123..."
        When parse_card() возвращает CardData с изображением hash="abc123..."
        Then дубликат НЕ вставляется в таблицу images
        And количество images остаётся прежним

      Scenario: Частичный парсинг (images не скачались)
        Given воркер получил HTML страницы
        When parse_card() возвращает CardData с title и price, но images=[]
        And images_errors = ["Timeout downloading image 1"]
        Then в таблице listings создана запись (с title и price)
        And в таблице images 0 записей
        And задача обновлена в status='completed' (данные есть!)
        And last_error содержит "Images failed: Timeout downloading image 1"
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (Parser не реализован)

- [ ] **3.3** Написать E2E тест для Retry логики {#task-33}
  - **📋 REQ:** [REQ-PAR-004-1](./requirements.md#req-par-004-1), [REQ-PAR-004-2](./requirements.md#req-par-004-2), [REQ-PAR-004-3](./requirements.md#req-par-004-3)
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Различать проблемы прокси vs задачи
    - Max 5 попыток для проблем с задачей
  - **🏷️ TAGS:** `@PAR @integration @REQ-PAR-004 @critical`
  - Создать файл `tests/features/retry.feature`:
    ```gherkin
    @PAR @integration @REQ-PAR-004
    Feature: Retry логика (различение проблем прокси vs задачи)

      Scenario: Бесконечный retry при проблеме с прокси
        Given задача с id=1, attempts=0
        When детектор возвращает proxy_block_403_detector 3 раза подряд
        Then attempts остаётся 0 (НЕ увеличивается)
        And задача возвращается в pending после каждой попытки
        And меняется прокси после каждой попытки

      Scenario: Retry с лимитом при проблеме с задачей
        Given задача с id=2, attempts=0
        When детектор возвращает not_detected 5 раз подряд
        Then attempts увеличивается до 5
        And задача обновлена в status='failed'
        And last_error содержит детали последней попытки

      Scenario: Смешанные проблемы (прокси + задача)
        Given задача с id=3, attempts=2
        When детектор возвращает proxy_block_403_detector (проблема прокси)
        And затем детектор возвращает not_detected (проблема задачи)
        Then после прокси: attempts=2 (не увеличен)
        And после not_detected: attempts=3 (увеличен)
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (retry логика не реализована)

---

### 🟢 GREEN (Implementation)

- [ ] **3.4** Реализовать Detector Handler (обработка 9 детекторов) {#task-34}
  - **📋 REQ:** [REQ-PAR-001-2](./requirements.md#req-par-001-2) через [REQ-PAR-001-8](./requirements.md#req-par-001-8)
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler), [Algorithm 2](./design.md#algorithm-detector-handling)
  - Создать файл `container/app/detector_handler.py`:
    - Класс `DetectorHandler` с методом `handle(page, response, task) -> Action`
    - Приоритетная обработка детекторов (порядок важен!)
    - Методы: `_handle_proxy_block()`, `_handle_captcha()`, `_handle_removed()`, `_handle_card_found()`, `_handle_not_detected()`
    - Интеграция с `avito-library`:
      ```python
      from avito_library import detect_page_state, resolve_captcha_flow

      state = await detect_page_state(page, last_response=response)
      ```
  - Запустить `pytest tests/features/detectors.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **3.5** Реализовать Parser (parse_card + сохранение) {#task-35}
  - **📋 REQ:** [REQ-PAR-002-1](./requirements.md#req-par-002-1) через [REQ-PAR-002-7](./requirements.md#req-par-002-7)
  - **🏗️ DESIGN:** [Parser](./design.md#9-parser), [Algorithm 3](./design.md#algorithm-parse-save)
  - Создать файл `container/app/parser.py`:
    - Класс `Parser` с методами `parse_and_save()`, `_save_listing()`, `_save_images()`
    - Интеграция с `avito-library`:
      ```python
      from avito_library import parse_card

      card_data = await parse_card(
          html,
          fields=['title', 'price', 'description', 'seller', 'characteristics', 'images']
      )
      ```
    - SHA256 дедупликация:
      ```python
      import hashlib
      image_hash = hashlib.sha256(image_bytes).hexdigest()
      ```
    - Сохранение JSONB characteristics (dict → JSONB автоматически в asyncpg)
  - Запустить `pytest tests/features/parsing.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **3.6** Реализовать Retry логику в Detector Handler {#task-36}
  - **📋 REQ:** [REQ-PAR-004-1](./requirements.md#req-par-004-1), [REQ-PAR-004-2](./requirements.md#req-par-004-2)
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler)
  - Добавить в `detector_handler.py`:
    - Логика различения проблем: прокси (attempts НЕ увеличивается) vs задача (attempts += 1)
    - Возврат `Action` объекта с типом действия (RETRY_WITH_NEW_PROXY, RETRY_TASK, MARK_FAILED)
    - Обработка `Action` в `Worker.process_task()`
  - Запустить `pytest tests/features/retry.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **3.7** Интеграция Worker + DetectorHandler + Parser (полный цикл) {#task-37}
  - **📋 REQ:** [REQ-PAR-001](./requirements.md#req-par-001), [REQ-PAR-002](./requirements.md#req-par-002)
  - **🏗️ DESIGN:** [Worker](./design.md#4-worker), [Algorithm 1](./design.md#algorithm-worker-loop)
  - Обновить `container/app/worker.py`:
    - Метод `process_task()`:
      1. `response = await page.goto(url)`
      2. `action = await detector_handler.handle(page, response, task)`
      3. `await self._execute_action(action, task, page)`
    - Метод `_execute_action()`:
      - RETRY_WITH_NEW_PROXY → блокировка прокси, новый браузер
      - RETRY_TASK → освобождение прокси, return
      - MARK_REMOVED → update status='removed'
      - SAVE_DATA → вызов parser.parse_and_save()
      - MARK_FAILED → update status='failed'
  - Запустить интеграционный тест (комбинация detectors.feature + parsing.feature)
  - Ожидаемый результат: полный цикл работает, тесты ЗЕЛЁНЫЕ

---

### 🔵 REFACTOR

- [ ] **3.8** Рефакторинг Detector Handler: Strategy pattern {#task-38}
  - **📋 REQ:** —
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler)
  - Рефакторинг:
    - Извлечь каждый handler в отдельную Strategy класс
    - `ProxyBlockStrategy`, `CaptchaStrategy`, `RemovedStrategy`, `CardFoundStrategy`, `NotDetectedStrategy`
    - Использовать паттерн Strategy для выбора handler по detector state
  - Запустить все тесты итерации 3
  - Ожидаемый результат: код чище, все тесты ЗЕЛЁНЫЕ

- [ ] **3.9** Рефакторинг: error handling и logging {#task-39}
  - **📋 REQ:** NFR-004
  - **🏗️ DESIGN:** [Обработка ошибок](./design.md#обработка-ошибок)
  - Добавить comprehensive error handling:
    - Try-except блоки во всех критических местах
    - Structured logging для всех ошибок (JSON с контекстом)
    - Graceful degradation при partial parsing
  - Запустить все тесты
  - Ожидаемый результат: все edge cases обработаны, тесты ЗЕЛЁНЫЕ

---

## Итерация 4: Deploy & Monitoring (Operations Layer)

**Цель:** Деплой на серверы по SSH (логин/пароль), мониторинг прогресса (tqdm), конфигурация.

**Validates:** [REQ-INF-001](./requirements.md#req-inf-001), [REQ-INF-003](./requirements.md#req-inf-003), [REQ-INF-004](./requirements.md#req-inf-004)

---

### 🔴 RED (Test)

- [ ] **4.1** Написать E2E тест для Deployer (SSH deploy) {#task-41}
  - **📋 REQ:** [REQ-INF-001-1](./requirements.md#req-inf-001-1), [REQ-INF-001-2](./requirements.md#req-inf-001-2), [REQ-INF-001-3](./requirements.md#req-inf-001-3)
  - **🏗️ DESIGN:** [Deployer](./design.md#2-deployer), [Algorithm 5](./design.md#algorithm-deploy)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - SSH подключение по логину/паролю (НЕ ключи!)
    - Параллельный деплой на несколько серверов
    - Изоляция ошибок (провал на одном сервере НЕ блокирует остальные)
  - **🏷️ TAGS:** `@INF @integration @REQ-INF-001 @critical`
  - Создать файл `tests/features/deployment.feature`:
    ```gherkin
    @INF @integration @REQ-INF-001
    Feature: Деплой на удалённые серверы (SSH login/password)

      Scenario: Успешный деплой на один сервер
        Given конфигурация содержит сервер:
          | host          | user | password | workers_count |
          | 192.168.1.100 | root | secret   | 15            |
        When Deployer.deploy_to_servers() вызван
        Then SSH подключение установлено с логином/паролем (НЕ ключи)
        And Docker контейнер скопирован на сервер
        And docker-compose build && up выполнены
        And deploy_result.success = true

      Scenario: Параллельный деплой на несколько серверов
        Given конфигурация содержит 3 сервера
        When Deployer.deploy_to_servers() вызван
        Then деплой происходит параллельно (asyncio.gather)
        And 3 SSH подключения устанавливаются одновременно
        And все серверы развёрнуты за ~одинаковое время

      Scenario: Изоляция ошибок при деплое
        Given конфигурация содержит 2 сервера
        And сервер-1 недоступен (SSH connection error)
        When Deployer.deploy_to_servers() вызван
        Then сервер-1: deploy_result.success = false, error="Connection timeout"
        And сервер-2: deploy_result.success = true (деплой продолжился)
        And оба результата возвращены в списке
    ```
  - Mock SSH через `pytest-mock` (paramiko.SSHClient)
  - Ожидаемый результат: тест КРАСНЫЙ (Deployer не реализован)

- [ ] **4.2** Написать E2E тест для Progress Monitor (tqdm) {#task-42}
  - **📋 REQ:** [REQ-INF-003-1](./requirements.md#req-inf-003-1), [REQ-INF-003-2](./requirements.md#req-inf-003-2), [REQ-INF-003-3](./requirements.md#req-inf-003-3)
  - **🏗️ DESIGN:** [Progress Monitor](./design.md#11-progress-monitor)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Поллинг БД каждые 10 секунд
    - tqdm progress bar
  - **🏷️ TAGS:** `@INF @integration @REQ-INF-003`
  - Создать файл `tests/features/monitoring.feature`:
    ```gherkin
    @INF @integration @REQ-INF-003
    Feature: Мониторинг прогресса (Progress Monitor)

      Scenario: Отслеживание прогресса обработки
        Given таблица tasks содержит:
          | status     | count |
          | pending    | 50    |
          | processing | 10    |
          | completed  | 30    |
          | failed     | 5     |
        When ProgressMonitor.poll_database() вызван
        Then SQL запрос GROUP BY status выполнен
        And TaskStats содержит: pending=50, processing=10, completed=30, failed=5
        And tqdm прогресс бар обновлён: [###-----] 35/100 (completed+failed)

      Scenario: Завершение мониторинга
        Given все задачи обработаны (pending=0, processing=0)
        When ProgressMonitor.poll_database() вызван
        Then поллинг останавливается
        And финальный отчёт выводится: "Completed: 95, Failed: 5"
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (ProgressMonitor не реализован)

- [ ] **4.3** Написать unit тест для Config Module {#task-43}
  - **📋 REQ:** [REQ-INF-004-1](./requirements.md#req-inf-004-1), [REQ-INF-004-2](./requirements.md#req-inf-004-2), [REQ-INF-004-3](./requirements.md#req-inf-004-3)
  - **🏗️ DESIGN:** [Config Module](./design.md#12-config-module)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - servers.yaml для конфигурации серверов
    - .env для параметров контейнера
  - **🏷️ TAGS:** `@unit @config`
  - Создать файл `tests/unit/test_config.py`:
    - Тест загрузки servers.yaml (валидный файл)
    - Тест загрузки .env (валидные параметры)
    - Тест дефолтных значений (.env параметр отсутствует)
    - Тест валидации (обязательные параметры)
    - Тест невалидной конфигурации (ошибка и exit)
  - Ожидаемый результат: тест КРАСНЫЙ (ConfigModule не реализован)

---

### 🟢 GREEN (Implementation)

- [ ] **4.4** Реализовать Deployer (SSH login/password + docker-compose) {#task-44}
  - **📋 REQ:** [REQ-INF-001-1](./requirements.md#req-inf-001-1) через [REQ-INF-001-5](./requirements.md#req-inf-001-5)
  - **🏗️ DESIGN:** [Deployer](./design.md#2-deployer), [Algorithm 5](./design.md#algorithm-deploy)
  - Создать файл `local_validator/avito_scraper/deployer.py`:
    - Класс `Deployer` с методами `deploy_to_servers()`, `_deploy_to_server()`, `_ssh_connect()`, `_copy_container()`, `_docker_compose_up()`
    - Использовать `paramiko.SSHClient.connect(password=...)` (НЕ key_filename!)
    - Параллельный деплой через `asyncio.gather()`
    - Изоляция ошибок: try-except для каждого сервера
    - Генерация .env на удалённом сервере (с параметрами из конфигурации)
  - Запустить `pytest tests/features/deployment.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **4.5** Реализовать Progress Monitor (tqdm + поллинг БД) {#task-45}
  - **📋 REQ:** [REQ-INF-003-1](./requirements.md#req-inf-003-1), [REQ-INF-003-2](./requirements.md#req-inf-003-2)
  - **🏗️ DESIGN:** [Progress Monitor](./design.md#11-progress-monitor)
  - Создать файл `local_validator/avito_scraper/progress_monitor.py`:
    - Класс `ProgressMonitor` с методами `poll_database()`, `display_progress()`, `collect_results()`
    - SQL запрос: `SELECT status, COUNT(*) FROM tasks GROUP BY status`
    - tqdm progress bar:
      ```python
      from tqdm import tqdm

      total = pending + processing + completed + failed + removed
      progress = completed + failed + removed
      pbar = tqdm(total=total, initial=progress)
      ```
    - Поллинг каждые 10 секунд в цикле
    - Завершение при `pending=0 AND processing=0`
  - Запустить `pytest tests/features/monitoring.feature`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **4.6** Реализовать Config Module (YAML + .env) {#task-46}
  - **📋 REQ:** [REQ-INF-004-1](./requirements.md#req-inf-004-1), [REQ-INF-004-2](./requirements.md#req-inf-004-2), [REQ-INF-004-3](./requirements.md#req-inf-004-3)
  - **🏗️ DESIGN:** [Config Module](./design.md#12-config-module)
  - Создать файл `local_validator/avito_scraper/config.py`:
    - Функция `load_servers_config(path: str) -> ServersConfig`
    - Использовать `pyyaml` для парсинга servers.yaml
    - Функция `load_env_config() -> EnvConfig`
    - Использовать `python-dotenv` для загрузки .env
    - Функция `validate_config(config) -> bool`
    - Проверка обязательных параметров
    - Дефолтные значения для опциональных параметров
  - Запустить `pytest tests/unit/test_config.py`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ

- [ ] **4.7** Интеграция Controller + Deployer + ProgressMonitor (полный workflow) {#task-47}
  - **📋 REQ:** [REQ-INF-001](./requirements.md#req-inf-001), [REQ-INF-003](./requirements.md#req-inf-003)
  - **🏗️ DESIGN:** [Controller](./design.md#1-controller)
  - Обновить `local_validator/avito_scraper/controller.py`:
    - Метод `start_scraping(articles: List[str])`:
      1. Инициализация connection pool
      2. Загрузка задач из zamer_sys
      3. Создание задач в БД
      4. Загрузка прокси
      5. Деплой на серверы (Deployer)
      6. Мониторинг прогресса (ProgressMonitor)
  - Создать E2E тест `tests/features/full_workflow.feature`:
    ```gherkin
    @E2E @critical
    Feature: Полный workflow от входных данных до результатов

      Scenario: End-to-end scraping workflow
        Given список артикулов ["ABC123", "DEF456"]
        And zamer_sys содержит 2 объявления с final_passed=true
        And серверы доступны для деплоя
        When Controller.start_scraping(articles) вызван
        Then 2 задачи созданы в БД
        And прокси загружены
        And контейнеры развёрнуты на серверах
        And воркеры начинают обработку
        And прогресс отображается в tqdm
        And все задачи обработаны (completed или failed)
        And финальный отчёт выведен
    ```
  - Запустить полный E2E тест
  - Ожидаемый результат: весь workflow работает, тест ЗЕЛЁНЫЙ

---

### 🔵 REFACTOR

- [ ] **4.8** Рефакторинг Deployer: retry логика для SSH {#task-48}
  - **📋 REQ:** [REQ-INF-001-5](./requirements.md#req-inf-001-5)
  - **🏗️ DESIGN:** [Deployer](./design.md#2-deployer)
  - Добавить retry логику:
    - Retry SSH connect при timeout (3 попытки, exponential backoff)
    - Retry docker-compose build при transient errors
    - Детальное логирование каждой попытки
  - Запустить все тесты итерации 4
  - Ожидаемый результат: все тесты ЗЕЛЁНЫЕ, retry работает

- [ ] **4.9** Рефакторинг: configuration validation улучшение {#task-49}
  - **📋 REQ:** [REQ-INF-004-4](./requirements.md#req-inf-004-4)
  - **🏗️ DESIGN:** [Config Module](./design.md#12-config-module)
  - Улучшения:
    - Использовать `pydantic` для валидации конфигурации
    - Добавить схему валидации для servers.yaml и .env
    - Красивые error messages при невалидной конфигурации
  - Запустить все тесты
  - Ожидаемый результат: валидация строже, тесты ЗЕЛЁНЫЕ

---

## Итерация 5: NFR & Risk Testing (Quality Assurance)

**Цель:** Валидация нефункциональных требований (Performance, Reliability) и покрытие рисков тестами.

**Validates:** NFR-001 through NFR-005, RISK-001 through RISK-008

---

### 🔴 RED (Test)

- [ ] **5.1** Написать Performance тест (p95 latency < 15 секунд) {#task-51}
  - **📋 NFR:** [NFR-001](./requirements.md#nfr-001)
  - **🏗️ DESIGN:** [NFR секция](./design.md#nfr-002)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Использовать locust или k6 для load testing
    - Измерить p95 latency для happy path
  - **🏷️ TAGS:** `@performance @NFR`
  - Создать файл `tests/performance/locustfile.py`:
    ```python
    from locust import User, task, between

    class WorkerUser(User):
        wait_time = between(1, 2)

        @task
        def process_task(self):
            # Симуляция полного цикла обработки задачи
            # Захват задачи → переход на Avito → детекция → парсинг → сохранение
            pass
    ```
  - Запустить `locust -f tests/performance/locustfile.py --users 10 --spawn-rate 2`
  - Проверить метрики: p95 latency < 15 секунд
  - Ожидаемый результат: тест КРАСНЫЙ (performance недостаточен без оптимизаций)

- [ ] **5.2** Написать Reliability тест (heartbeat recovery) {#task-52}
  - **📋 NFR:** [NFR-002](./requirements.md#nfr-002)
  - **🏗️ DESIGN:** [Risk Register](./design.md#risk-register) (RISK-003)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Chaos testing: kill random worker
    - Проверить восстановление зависших задач
  - **🏷️ TAGS:** `@reliability @NFR @chaos`
  - Создать файл `tests/chaos/test_worker_crash.py`:
    ```python
    @pytest.mark.chaos
    async def test_worker_crash_recovery():
        # Запустить 3 воркера
        # Дать им захватить задачи
        # Убить воркер-2 (SIGKILL)
        # Подождать 5+ минут
        # Проверить что задача воркера-2 вернулась в pending
        # Проверить что другой воркер захватил и обработал задачу
        # Проверить zero data loss
        pass
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (без heartbeat monitor упавший воркер заблокирует задачу)

- [ ] **5.3** Написать Risk-based тест для RISK-001 (все прокси заблокированы) {#task-53}
  - **📋 RISK:** [RISK-001](./design.md#risk-register)
  - **🏗️ DESIGN:** [Risk Register](./design.md#risk-register)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Симуляция блокировки всех прокси
    - Проверить graceful degradation
  - **🏷️ TAGS:** `@risk @RISK-001`
  - Создать файл `tests/risk/test_proxy_exhaustion.py`:
    ```python
    @pytest.mark.risk
    async def test_all_proxies_blocked():
        # Создать 5 прокси в БД
        # Запустить воркера
        # Mock detect_page_state() → всегда возвращает proxy_block_403_detector
        # Проверить что все 5 прокси заблокированы
        # Проверить что воркер ждёт 10 секунд и логирует проблему
        # Проверить что воркер НЕ падает
        pass
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (без логики ожидания воркер упадёт)

- [ ] **5.4** Написать Risk-based тест для RISK-004 (изменение HTML Avito) {#task-54}
  - **📋 RISK:** [RISK-004](./design.md#risk-register)
  - **🏗️ DESIGN:** [Risk Register](./design.md#risk-register)
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Mock HTML с новой структурой
    - Проверить детектор not_detected
  - **🏷️ TAGS:** `@risk @RISK-004`
  - Создать файл `tests/risk/test_html_structure_change.py`:
    ```python
    @pytest.mark.risk
    async def test_html_structure_changed():
        # Mock page.content() → HTML с новыми селекторами
        # Mock detect_page_state() → возвращает not_detected
        # Проверить что задача помечена failed после 5 попыток
        # Проверить что error логируется с деталями (HTML snapshot)
        # Проверить что >10% not_detected триггерит алерт (если реализовано)
        pass
    ```
  - Ожидаемый результат: тест КРАСНЫЙ (алерты не настроены)

---

### 🟢 GREEN (Implementation)

- [ ] **5.5** Оптимизация Performance (достижение p95 < 15 секунд) {#task-55}
  - **📋 NFR:** [NFR-001](./requirements.md#nfr-001)
  - **🏗️ DESIGN:** [NFR секция](./design.md#nfr-001)
  - Оптимизации:
    - Connection pooling для asyncpg (min_size=5, max_size=20)
    - Переиспользование браузера (не закрывать после каждой задачи)
    - Параллельная обработка изображений в parse_card() (уже есть в avito-library)
    - Оптимизация SQL запросов (индексы на status, heartbeat_at)
  - Запустить `locust` performance тест
  - Ожидаемый результат: p95 latency < 15 секунд, тест ЗЕЛЁНЫЙ

- [ ] **5.6** Реализация Heartbeat Monitor для Reliability {#task-56}
  - **📋 NFR:** [NFR-002](./requirements.md#nfr-002)
  - **🏗️ DESIGN:** [Heartbeat Monitor](./design.md#7-heartbeat-monitor)
  - Уже реализовано в итерации 2 (Task 2.6)
  - Запустить chaos тест `tests/chaos/test_worker_crash.py`
  - Проверить восстановление зависших задач за <5 минут
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ, zero data loss

- [ ] **5.7** Реализация ожидания при exhausted прокси (RISK-001) {#task-57}
  - **📋 RISK:** [RISK-001](./design.md#risk-register)
  - **🏗️ DESIGN:** [Proxy Manager](./design.md#6-proxy-manager)
  - Добавить в `container/app/worker.py`:
    - Метод `_wait_for_proxy()`:
      ```python
      async def _wait_for_proxy(self):
          while True:
              proxy = await self.proxy_manager.acquire_proxy(self.worker_id)
              if proxy is not None:
                  return proxy
              print(f"[Worker {self.worker_id}] No available proxies, waiting 10s...")
              await asyncio.sleep(10)
      ```
  - Запустить `pytest tests/risk/test_proxy_exhaustion.py`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ, воркер ждёт прокси

- [ ] **5.8** Реализация мониторинга not_detected для RISK-004 {#task-58}
  - **📋 RISK:** [RISK-004](./design.md#risk-register)
  - **🏗️ DESIGN:** [Detector Handler](./design.md#8-detector-handler)
  - Добавить метрику:
    - Подсчёт not_detected детекторов за последний час
    - Логирование WARNING если >10% задач имеют not_detected
    - HTML snapshot в логах для отладки
  - Запустить `pytest tests/risk/test_html_structure_change.py`
  - Ожидаемый результат: тест ЗЕЛЁНЫЙ, метрики логируются

---

### 🔵 REFACTOR

- [ ] **5.9** Рефакторинг: индексы БД для performance {#task-59}
  - **📋 NFR:** [NFR-001](./requirements.md#nfr-001)
  - **🏗️ DESIGN:** [Database Module](./design.md#5-database-module)
  - Создать migration для индексов:
    ```sql
    CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
    CREATE INDEX IF NOT EXISTS idx_tasks_heartbeat ON tasks(heartbeat_at) WHERE status='processing';
    CREATE INDEX IF NOT EXISTS idx_proxies_available ON proxies(is_blocked, is_in_use);
    CREATE INDEX IF NOT EXISTS idx_images_hash ON images(image_hash);
    ```
  - Запустить performance тест
  - Проверить улучшение p95 latency
  - Ожидаемый результат: latency улучшен, тесты ЗЕЛЁНЫЕ

- [ ] **5.10** Рефакторинг: code coverage анализ {#task-510}
  - **📋 NFR:** [NFR-004](./requirements.md#nfr-004)
  - **🏗️ DESIGN:** —
  - Запустить `pytest --cov=container/app --cov-report=html`
  - Проверить coverage критических компонентов:
    - Worker: ≥80%
    - Detector Handler: ≥80%
    - Parser: ≥80%
    - Database Module: ≥80%
  - Добавить недостающие unit тесты для достижения 80%
  - Ожидаемый результат: coverage ≥80% для всех критических компонентов

---

## Итерация 6: Final Integration & RTM (Finalization)

**Цель:** Финальная интеграция, обновление RTM, backlinks, документация, готовность к production.

---

### 🔴 RED (Test)

- [ ] **6.1** Написать E2E smoke тест (полный happy path) {#task-61}
  - **📋 REQ:** Все требования
  - **🏗️ DESIGN:** Все компоненты
  - **⚠️ ОГРАНИЧЕНИЯ:**
    - Полный workflow от начала до конца
    - Реальный PostgreSQL (testcontainers)
    - Mock avito-library
  - **🏷️ TAGS:** `@E2E @smoke @critical`
  - Создать файл `tests/e2e/test_smoke.py`:
    ```python
    @pytest.mark.e2e
    @pytest.mark.smoke
    async def test_full_happy_path():
        # 1. Загрузка задач из zamer_sys (mock)
        # 2. Создание задач в БД
        # 3. Загрузка прокси
        # 4. Запуск воркера (subprocess)
        # 5. Обработка 1 задачи (mock detect_page_state → card_found)
        # 6. Парсинг (mock parse_card)
        # 7. Сохранение в БД
        # 8. Проверка результата (listings, images)
        # 9. Graceful shutdown
        pass
    ```
  - Ожидаемый результат: тест КРАСНЫЙ до финальной интеграции

---

### 🟢 GREEN (Implementation)

- [ ] **6.2** Финальная интеграция всех компонентов {#task-62}
  - **📋 REQ:** Все требования
  - **🏗️ DESIGN:** Все компоненты
  - Интеграционные правки:
    - Убедиться что все компоненты корректно взаимодействуют
    - Проверить все импорты и зависимости
    - Настроить logging (JSON формат, levels)
    - Добавить healthcheck endpoints (если нужно)
  - Запустить `pytest tests/e2e/test_smoke.py`
  - Ожидаемый результат: smoke тест ЗЕЛЁНЫЙ

- [ ] **6.3** Создать Dockerfile и docker-compose.yml {#task-63}
  - **📋 REQ:** [REQ-INF-001](./requirements.md#req-inf-001)
  - **🏗️ DESIGN:** [Deployer](./design.md#2-deployer)
  - Создать `container/Dockerfile`:
    ```dockerfile
    FROM python:3.11-slim

    # Установка Xvfb, Firefox зависимости
    RUN apt-get update && apt-get install -y \
        xvfb \
        x11vnc \
        firefox-esr \
        && rm -rf /var/lib/apt/lists/*

    # Playwright dependencies
    RUN pip install playwright && playwright install chromium --with-deps

    WORKDIR /app
    COPY requirements.txt .
    RUN pip install -r requirements.txt

    COPY app/ ./app/

    CMD ["python", "-m", "app.main"]
    ```
  - Создать `container/docker-compose.yml`:
    ```yaml
    version: '3.8'
    services:
      avito-scraper:
        build: .
        env_file: .env
        environment:
          - WORKERS_COUNT=${WORKERS_COUNT:-15}
        restart: unless-stopped
    ```
  - Запустить `docker-compose build && docker-compose up`
  - Проверить что контейнер стартует и воркеры запускаются
  - Ожидаемый результат: контейнер работает корректно

- [ ] **6.4** Обновить RTM (Requirements Traceability Matrix) {#task-64}
  - **📋 REQ:** Все требования
  - **🏗️ DESIGN:** —
  - Обновить таблицу RTM в `requirements.md`:
    - Для каждого REQ проставить ссылки на Tasks (реализованные)
    - Для каждого REQ проставить ссылки на Test Scenarios (номера строк в .feature)
    - Обновить статусы: ⏳ → 🔄 → ✅
  - Проверить что все 13 требований покрыты:
    - Design компонентом
    - Задачами из tasks.md
    - Тестовыми сценариями
  - Ожидаемый результат: RTM на 100% заполнена

- [ ] **6.5** Обновить Backlinks в requirements.md и design.md {#task-65}
  - **📋 REQ:** Все требования
  - **🏗️ DESIGN:** Все компоненты
  - Обновить секцию "🔗 Реализация" в каждом требовании:
    ```markdown
    **🔗 Реализация:** [Task 1.7](./tasks.md#task-17), [Task 3.4](./tasks.md#task-34)
    **🧪 Тесты:** `task_loading.feature:5`, `detectors.feature:25`
    ```
  - Обновить секцию "🔗 Реализация" в каждом компоненте design.md:
    ```markdown
    **🔗 Реализация:** [Task 1.6](./tasks.md#task-16), [Task 2.4](./tasks.md#task-24)
    ```
  - Проверить что все ссылки валидны (не битые)
  - Ожидаемый результат: все backlinks актуальны

---

### 🔵 REFACTOR

- [ ] **6.6** Финальный рефакторинг: code review и cleanup {#task-66}
  - **📋 REQ:** —
  - **🏗️ DESIGN:** Все компоненты
  - Code review чеклист:
    - Удалить закомментированный код
    - Удалить неиспользуемые импорты
    - Проверить соответствие PEP8 (black, isort)
    - Проверить type hints (mypy)
    - Проверить docstrings (все публичные функции)
    - Проверить TODO комментарии (удалить или создать issues)
  - Запустить `black .`, `isort .`, `mypy .`
  - Ожидаемый результат: 0 warnings, код чистый

- [ ] **6.7** Создать README.md и документацию {#task-67}
  - **📋 REQ:** —
  - **🏗️ DESIGN:** —
  - Создать `README.md`:
    - Обзор проекта
    - Быстрый старт (docker-compose up)
    - Конфигурация (servers.yaml, .env)
    - Примеры запуска
    - Troubleshooting (FAQ)
  - Создать `CHANGELOG.md`:
    - Версия 1.0 — Initial release
  - Создать `CONTRIBUTING.md` (если open-source):
    - Как запустить тесты
    - Как создать PR
  - Ожидаемый результат: документация готова

- [ ] **6.8** Запустить полный тестовый suite {#task-68}
  - **📋 REQ:** Все требования
  - **🏗️ DESIGN:** —
  - Запустить ВСЕ тесты:
    ```bash
    pytest tests/ --cov=container/app --cov=local_validator/avito_scraper \
      --cov-report=html --cov-report=term-missing \
      -m "not slow"
    ```
  - Проверить результаты:
    - [ ] Все unit тесты проходят (100%)
    - [ ] Все integration тесты проходят (100%)
    - [ ] Все E2E тесты проходят (100%)
    - [ ] Code coverage ≥ 80%
    - [ ] 0 critical/high bugs
  - Ожидаемый результат: все тесты ЗЕЛЁНЫЕ ✅

- [ ] **6.9** Production readiness checklist {#task-69}
  - **📋 REQ:** NFR-001 through NFR-005
  - **🏗️ DESIGN:** —
  - Чеклист:
    - [ ] Все тесты проходят
    - [ ] RTM заполнена на 100%
    - [ ] Backlinks актуальны
    - [ ] Docker build работает
    - [ ] docker-compose up стартует контейнер
    - [ ] Graceful shutdown работает (<30 сек)
    - [ ] Structured logging настроено
    - [ ] Performance метрики: p95 < 15s, throughput ≥ 4 tasks/min
    - [ ] Heartbeat recovery работает (<5 min)
    - [ ] Connection pool настроен (max 20)
    - [ ] Credentials в .env (не хардкод)
    - [ ] SSH deploy по логину/паролю работает
    - [ ] Мониторинг прогресса (tqdm) работает
  - Ожидаемый результат: система готова к production

---

## Легенда

### Статусы задач
- [ ] Не начата
- [x] Выполнена

### Приоритеты
- 🔴 RED — написание тестов (TDD first phase)
- 🟢 GREEN — реализация минимального кода для прохождения тестов
- 🔵 REFACTOR — улучшение кода без изменения поведения

### Теги для pytest-bdd
- `@DB` — Database тесты
- `@PAR` — Parser тесты
- `@INF` — Infrastructure тесты
- `@E2E` — End-to-end тесты
- `@integration` — Integration тесты
- `@unit` — Unit тесты
- `@critical` — Критические тесты (должны проходить всегда)
- `@smoke` — Smoke тесты (быстрые проверки основного функционала)
- `@performance` — Performance тесты
- `@chaos` — Chaos testing (reliability)
- `@risk` — Risk-based тесты

### Inline Traceability Tags
- **📋 REQ** — ссылки на Requirements
- **🏗️ DESIGN** — ссылки на Design компоненты
- **⚠️ ОГРАНИЧЕНИЯ** — важные ограничения и правила
- **🏷️ TAGS** — рекомендуемые pytest-bdd теги
- **📊 RTM** — напоминание обновить RTM

---

## Прогресс

**Итерация 1 (Database & Models):** 0/10 задач выполнено
**Итерация 2 (Worker Infrastructure):** 0/10 задач выполнено
**Итерация 3 (Detection & Parsing):** 0/10 задач выполнено
**Итерация 4 (Deploy & Monitoring):** 0/9 задач выполнено
**Итерация 5 (NFR & Risk Testing):** 0/10 задач выполнено
**Итерация 6 (Final Integration):** 0/9 задач выполнено

**Общий прогресс:** 0/58 задач выполнено (0%)

---

**Создано:** 2025-12-11
**Автор:** Claude Sonnet 4.5 (KIRO Spec Generator)
**Версия спецификации:** 1.0
