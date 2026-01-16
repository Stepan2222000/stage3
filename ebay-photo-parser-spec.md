# eBay Photo Parser — Спецификация модуля

> **Статус:** Обсуждение (размещение в YAML — позже)
> **Дата:** 2026-01-16
> **Расположение в pipeline:** ПЕРЕД Avito Parser (волна 1)

---

## Содержание

1. [Контекст и цель](#контекст-и-цель)
2. [Архитектурные решения](#архитектурные-решения)
3. [Существующий код](#существующий-код)
4. [Недостающие компоненты](#недостающие-компоненты)
5. [Структура галереи eBay](#структура-галереи-ebay)
6. [Техническая инфраструктура](#техническая-инфраструктура)
7. [Предлагаемая структура алгоритма](#предлагаемая-структура-алгоритма)
8. [Вопросы и ответы](#вопросы-и-ответы)
9. [Следующие шаги](#следующие-шаги)

---

## Контекст и цель

### Проблема

В текущем YAML (`algorithms.yaml`) **отсутствует** алгоритм получения фотографий eBay.

В документации `ebay-listing-structure` указано:
> `photos (BYTEA) загружаются отдельно при необходимости`

Поле предусмотрено, но алгоритм загрузки не описан.

### Зачем нужны фото eBay

**Agent 2** (финальный анализ) должен сравнивать:
- **Фото eBay товара** — то, что продаётся
- **Эталонные фото Avito** — известные оригиналы из Agent 1

Без фото eBay невозможно провести визуальное сравнение.

### Место в pipeline

```
[eBay Photo Parser] → [Avito Parser] → [Agent 1] → [Web Search] → [Agent 2]
       ↑                    ↑
   Волна 1              Волна 2
   (новая)            (существует)
```

Модуль должен выполняться **ПЕРЕД** Avito Parser.

---

## Архитектурные решения

### Принцип изоляции

Модуль **полностью изолирован**:
- Не знает про Orchestrator, Avito, Agent 1/2
- Получает на вход: список `item_id` (артикулов eBay)
- Возвращает: результаты парсинга (фото в БД)
- Источник `item_id` — **вне скоупа модуля** (приходят извне)

### Формат хранения

**Решение:** BYTEA (бинарные данные в PostgreSQL)

**Причины:**
- Agent 2 работает с бинарными данными напрямую (да он и не может анализ проводить без фото)

### Количество изображений

**Решение:** Все изображения из галереи (обычно 1-12 штук)

**Причины:**
- Agent 2 сравнивает визуально — больше фото = точнее
- Галерея eBay редко содержит >12 фото
- Ограничение на максимальное количество фото для парсинга можно добавить в конфиг (`MAX_EBAY_IMAGES`)

---

## Существующий код

### Расположение

```
trush/photo_eb/
├── __init__.py
├── config.py                 # Конфигурация (workers, DB, прокси)
├── main.py                   # Application + воркеры
├── browser/
│   ├── __init__.py
│   ├── manager.py            # BrowserManager (Camoufox)
│   └── cloudflare.py         # Обход Cloudflare
├── database/
│   ├── __init__.py
│   ├── connection.py         # Пул соединений
│   └── queries.py            # SQL запросы
├── proxy/
│   ├── __init__.py
│   └── manager.py            # ProxyManager
├── tasks/
│   ├── __init__.py
│   └── manager.py            # TaskManager
└── utils/
    ├── __init__.py
    └── logging.py            # Логирование
```

### Что уже реализовано

| Компонент | Статус | Описание |
|-----------|--------|----------|
| Application | ✅ | Воркеры с graceful shutdown, signal handlers |
| BrowserManager | ✅ | Camoufox с `block_images=False` |
| ProxyManager | ✅ | FOR UPDATE SKIP LOCKED, ротация, заморозка |
| TaskManager | ✅ | listing_tasks с retry (до 3 попыток) |
| CloudflareHandler | ✅ | Детекция и ожидание прохождения |
| Логирование | ✅ | В БД + консоль |

### Текущая логика `_process_listing()`

```python
# main.py:252-290 (упрощённо)
async def _process_listing(self, task, ...):
    item_id = task["item_id"]
    url = f"https://www.ebay.com/itm/{item_id}"

    # Навигация с обходом Cloudflare
    await cf_handler.handle_navigation(browser.page, url, proxy_manager)

    # Проверка 404
    is_error = await cf_handler.is_error_page(browser.page)
    result = "not_found" if is_error else "completed"

    # Завершение задачи (БЕЗ парсинга изображений!)
    await task_manager.complete_listing_task(task["id"], result=result)
```

**Проблема:** Парсинг изображений **не реализован** — только навигация и проверка 404.
Важно уточнить, актуальный код не завершенный и требует яыных доработок
---

## Недостающие компоненты

### 1. Парсинг галереи eBay

```python
# photo_eb/parser/gallery.py (НЕ СУЩЕСТВУЕТ)
async def extract_image_urls(page: Page) -> List[str]:
    """Извлечь URL изображений из галереи eBay."""
    pass
```

### 2. Загрузка изображений

```python
# photo_eb/parser/downloader.py (НЕ СУЩЕСТВУЕТ)
async def download_images(urls: List[str]) -> List[bytes]:
    """Загрузить изображения по URL."""
    pass
```

### 3. Сохранение в БД

```python
# photo_eb/parser/storage.py (НЕ СУЩЕСТВУЕТ)
async def save_ebay_images(item_id: str, images: List[bytes]):
    """Сохранить с SHA256 дедупликацией."""
    pass
```

### 4. Deployer

```python
# photo_eb/local/deployer.py (НЕ СУЩЕСТВУЕТ)
# Копировать из avito_data_scrape/local/deployer.py
```

### 5. Controller

```python
# photo_eb/local/controller.py (НЕ СУЩЕСТВУЕТ)
# Точка входа для Orchestrator
```

### 6. Миграция БД

```sql
-- Схема ebay_photos (НЕ СУЩЕСТВУЕТ)
CREATE SCHEMA IF NOT EXISTS ebay_photos;

CREATE TABLE ebay_photos.listings (...);
CREATE TABLE ebay_photos.images (...);
```
Важно уточнить в идеале именно работу парсера, там прокси и задачи вынести в отдельную схему.
---

## Структура галереи eBay

> **Источник:** Анализ страницы eBay через DevTools (2026-01-16)



### HTML структура галереи

```html
<div class="ux-image-carousel">
  <div class="ux-image-carousel-item">
    <img
      src="https://i.ebayimg.com/images/g/{hash}/s-l1600.webp"
      srcset="...s-l140.webp 140w, ...s-l960.webp 960w, ...s-l1600.webp"
      data-zoom-src="..."
      aria-label="Opens image gallery dialog ... Picture 1 of 6"
    />
  </div>
  <!-- ... остальные изображения -->
</div>
```
точные селекторы еще надо получить.

### Атрибуты изображения

| Атрибут | Описание |
|---------|----------|
| `src` | Текущий URL (может быть средний размер) |
| `srcset` | Все размеры с указанием ширины |
| `data-zoom-src` | URL для полноразмерного просмотра |
| `aria-label` | "Picture X of Y" — количество фото |



**Важно:** Точный алгоритм будет уточнён с использованием Claude Chrome .

---

## Техническая инфраструктура

### Система браузера (Camoufox)

| Параметр | Значение | Описание |
|----------|----------|----------|
| `headless` | `"virtual"` | Virtual display (боевой режим) |
| `geoip` | `proxy.host` | Локация по IP прокси |
| `humanize` | `True` | Имитация движений мыши |
| `os` | `"windows"` | Эмуляция Windows |
| `window` | `(1280, 800)` | Фиксированный размер |
| `enable_cache` | `True` | Кэширование JS/CSS |
| `block_images` | `False` | **Изображения НЕ блокируются** |

### Система прокси

| Механизм | Описание |
|----------|----------|
| Атомарный захват | `SELECT FOR UPDATE SKIP LOCKED` |
| Ротация | При ошибках — освобождаем, берём новый |
| Заморозка | 10 Cloudflare fails → freeze 24 часа |
| Очистка | При старте — освобождаем прокси упавших воркеров |

### Система воркеров

| Механизм | Описание |
|----------|----------|
| Параллельность | Каждый воркер = браузер + прокси |
| Перезапуск | Автоматический при падении |
| Graceful shutdown | Возврат задач, освобождение ресурсов |
| Идентификация | `server_id + worker_id` |

### Обработка ошибок

| Ошибка | Действие |
|--------|----------|
| `CloudflareError` | Заморозка прокси, закрытие браузера |
| `PageLoadError` | Пересоздание браузера (прокси НЕ замораживаем) |
| Падение браузера | Пересоздание (прокси НЕ замораживаем) |
| Неизвестные ошибки | Заморозка прокси |

### Система задач

| Механизм | Описание |
|----------|----------|
| Таблица | `listing_tasks` |
| Статусы | `pending`, `in_progress`, `completed`, `failed` |
| Retry | До 3 попыток |
| Cleanup | Зависшие >5 минут → возврат в очередь |
| Проверка 404 | title содержит "Error Page" / "We looked everywhere" |

---

## Предлагаемая структура алгоритма

### Волна 1: eBay Photo Parser

```
ebay-parser-start (1.1)
    │
    ▼
ebay-parser-deploy-workers (1.2)
    │   - SSH + rsync + Docker Compose
    │   - Параллельно на все серверы
    │
    ▼
ebay-parser-load-tasks (1.3)
    │   - Загрузка item_id в очередь задач
    │   - Источник item_id — внешний (вне скоупа)
    │
    ▼
ebay-parser-wait-completion (1.4)
    │   - Поллинг БД каждые N секунд
    │   - tqdm progress bar
    │   - Таймаут по неактивности
    │
    ▼
ebay-parser-exit-results (1.5) ──→ [Avito Parser / Orchestrator]
```

### Воркер (в контейнере)

```
ebay-worker-start (1.6)
    │
    ▼
ebay-worker-acquire-proxy (1.7)
    │   - SELECT FOR UPDATE SKIP LOCKED
    │
    ▼
ebay-worker-create-browser (1.8)
    │   - Camoufox с настройками
    │
    ▼
ebay-worker-main-loop (1.9) ◄────────────────────┐
    │                                             │
    ▼                                             │
ebay-worker-acquire-task (1.10)                   │
    │   - Атомарный захват задачи                 │
    │                                             │
    ▼                                             │
ebay-worker-navigate (1.11)                       │
    │   - https://www.ebay.com/itm/{item_id}      │
    │   - Обход Cloudflare                        │
    │                                             │
    ▼                                             │
ebay-worker-check-page (1.12)                     │
    │                                             │
    ├── 404/Error ──→ mark as not_found ──────────┤
    │                                             │
    ▼                                             │
ebay-worker-parse-gallery (1.13)                  │
    │   - Извлечение URL изображений              │
    │   - Селекторы галереи eBay                  │
    │                                             │
    ▼                                             │
ebay-worker-download-images (1.14)                │
    │   - aiohttp GET запросы                     │
    │   - Параллельная загрузка                   │
    │   - Retry при ошибках                       │
    │                                             │
    ▼                                             │
ebay-worker-deduplicate-hash (1.15)               │
    │   - SHA256 для каждого изображения          │
    │   - Пропуск дубликатов                      │
    │                                             │
    ▼                                             │
ebay-worker-save-to-db (1.16)                     │
    │   - INSERT ebay_photos.images               │
    │   - ON CONFLICT DO NOTHING (по хешу)        │
    │                                             │
    ▼                                             │
ebay-worker-complete-task (1.17) ─────────────────┘
```

---

## Вопросы и ответы

### Q1: Когда загружать фото eBay?

**Ответ:** ПЕРЕД Avito Parser.

**Обоснование:**
- Сначала получаем все данные eBay
- Потом парсим Avito для сравнения
- Логичная последовательность данных

### Q2: Отдельная волна или часть существующей?

**Ответ:** Новая волна (Можно другие все ствинуть на 1 волну вперед при необъодимости) (перед волной 2 Avito Parser). это будет волной номер 2

**Обоснование:**
- Принцип изоляции модулей
- Модуль не знает про Avito/Agent 1/Agent 2
- Чёткое разделение ответственности

### Q3: Откуда берутся item_id?

**Ответ:** Вне скоупа модуля.

**Принцип:**
- Модуль получает item_id на вход
- Откуда они приходят — не его забота
- Изоляция: модуль не знает про источник

### Q4: Формат хранения изображений?

**Ответ:** BYTEA (бинарные данные в PostgreSQL).

**Причины:**
- Консистентность с Avito Parser
- Независимость от доступности eBay
- SHA256 дедупликация

### Q5: Сколько изображений загружать?

**Ответ:** Все из галереи (1-12).

**Причины:**
- Agent 2 нужно максимум информации
- eBay галерея ограничена
- Ограничение в конфиге при необходимости


### Q7: Нужен ли Deployer?

**Ответ:** Да, аналогично Avito Parser.

**Компоненты:**
- SSH + rsync для копирования кода
- Docker Compose для запуска
- servers.yaml для конфигурации серверов

