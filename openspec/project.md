# Project Context

## Purpose

**eBay Validation System** — система автоматической валидации импорта автозапчастей с eBay для перепродажи на Avito.

### Бизнес-цель
Автоматическая проверка объявлений eBay на:
1. **Оригинальность товара** — OEM vs подделка (FAKE)
2. **Экономическую целесообразность** — выгодно ли покупать для перепродажи

### Решаемая проблема
- Ручная проверка тысяч объявлений eBay занимает много времени
- Нужна автоматизация для масштабирования бизнеса перепродаж
- Требуется ML-анализ фото для определения оригинальности

### Ключевые метрики
- **BUY** — товар оригинальный, экономика выгодна
- **REJECT** — подделка или невыгодно
- **CLARIFY** — нужна дополнительная информация от продавца

---

## Tech Stack

### Основные технологии
- **Python 3.11+** — asyncio, async/await
- **PostgreSQL** — основная БД (asyncpg)
- **Qwen VL** — vision-language модель для Agent 1 и Agent 2
- **Docker** — контейнеризация воркеров
- **Playwright** — browser automation для парсинга Avito

### Внешние API
- **Serper.dev** — Google Search API (поиск цен и веса)
- **Scrapfly** — Web scraping + AI extraction
- **Exchange API** — курсы валют (бесплатный, без auth)
- **Seller Reputation API** — отчёты о недобросовестных продавцах

### Библиотеки
- `asyncpg` — асинхронный PostgreSQL клиент
- `playwright` — browser automation
- `structlog` — structured JSON logging
- `avito-library` — парсинг Avito (внутренняя библиотека)

---

## Project Conventions

### Code Style
- **Язык кода**: Python
- **Async-first**: все I/O операции асинхронные
- **Type hints**: обязательны для публичных функций
- **Docstrings**: Google-style с `@alg:` маркерами

### Naming Conventions
- **Файлы**: `snake_case.py`
- **Классы**: `PascalCase`
- **Функции/методы**: `snake_case`
- **Константы**: `UPPER_SNAKE_CASE`
- **Алгоритмы в YAML**: `kebab-case`

### Маркеры в коде
Связь кода с алгоритмами в `algorithms.yaml`:
```python
async def search_chat(self, username: str) -> bool:
    """
    @alg: worker/search-chat

    Описание функции.
    """
```

### Формат коммитов
```
<type>(<scope>): <description>

Types: feat, fix, refactor, docs, test, chore
Scope: orchestrator, agent-1, agent-2, web-search, avito-parser, kb-check
```

---

## Architecture Patterns

### 7 основных алгоритмов (блоков)
1. **Orchestrator** — управление потоком batch-обработки
2. **KB Check** — проверка в Knowledge Base, fast reject, early exit
3. **Avito Parser** — парсинг объявлений с кэшированием
4. **Agent 1** — фильтрация (оригинал/подделка) через Qwen
5. **Web Search** — поиск данных в интернете (цены США, вес)
6. **Agent 2** — финальный анализ и решение через Qwen
7. **Results Storage** — сохранение результатов

### Режим обработки: BATCH
- Весь batch обрабатывается поэтапно
- Сначала ВСЕ артикулы проходят этап 1, потом ВСЕ переходят к этапу 2
- Внутри этапа: асинхронная обработка
- Между этапами: синхронный переход

### Паттерны
- **Strategy Pattern** — DetectorHandler для разных состояний страницы
- **Singleton** — Database connection pool
- **Batch processing** — групповая обработка с семафорами
- **Cache-first** — максимальное использование кэша

### Семафоры (concurrency control)
| Этап | Семафор | Default |
|------|---------|---------|
| KB Check | без семафора | ∞ |
| Avito Parser | без семафора | ∞ |
| Agent 1 | agent1_semaphore | 3 |
| Web Search | websearch_semaphore | 5 |
| Agent 2 | agent2_semaphore | 2 |

---

## Testing Strategy

### Подход
- **Тестирование через терминал** — без отдельных файлов тестов
- **pytest-bdd** — для feature-тестов (где есть)
- **Manual testing** — проверка через реальные запросы

### Что тестировать
- Корректность парсинга JSON от моделей
- Экономические расчёты (формула max_buy_price)
- Корректность маршрутизации (flow между этапами)
- Обработка edge cases (пустые данные, ошибки API)

---

## Git Workflow

### Ветки
- `main` — production-ready код
- `feature/*` — новые фичи
- `fix/*` — исправления

### PR process
1. Создать feature branch
2. Реализовать изменения
3. Создать PR с описанием
4. Code review
5. Merge в main

---

## Domain Context

### Экономическая модель

**Формула max_buy_price (максимальная цена покупки на eBay):**
```
max_buy_price = min_price_avito - delivery_to_russia - required_margin
```

Где:
- `min_price_avito` — минимальная цена оригинала на Avito (в USD)
- `delivery_to_russia = weight_kg × $18`
- `required_margin = MAX(min_price_avito × 10%, $20)`

**Пример:**
```
min_price_avito = $100
weight = 0.5 кг
delivery = 0.5 × $18 = $9
margin = MAX($10, $20) = $20
max_buy_price = $100 - $9 - $20 = $71

Если ebay_price <= $71 → выгодно (BUY возможен)
Если ebay_price > $71 → невыгодно (REJECT)
```

### Критерии оригинальности

**OEM (оригинал):**
- Упаковка/маркировка производителя (Toyota, Denso, Bosch, etc.)
- Деталь с признаками оригинала
- ОБЯЗАТЕЛЬНО новое состояние

**FAKE (подделка):**
- Маркетинговое фото (белый фон + реклама)
- Refurbished / Used / Б/У
- Aftermarket бренд
- Безымянная коробка
- Дефекты качества

### Типы решений Agent 2

| Решение | Условие | Действие |
|---------|---------|----------|
| BUY | original + complete + profitable | Рекомендация к покупке |
| REJECT:fake | is_original = false | Подделка |
| REJECT:price | is_profitable = false | Невыгодно |
| REJECT:quality | Дефекты на фото | Качество |
| REJECT:incomplete | Некомплект | Недостаточно деталей |
| REJECT:usa_cheaper | ebay_price >= min_price_usa | В США дешевле |
| CLARIFY | Нужна информация | Вопрос продавцу |

---

## Important Constraints

### Технические ограничения
- **Невалидный JSON от Agent 2** → ВЕСЬ BATCH ОСТАНАВЛИВАЕТСЯ
- **TTL web_search_data** = ВЕЧНЫЙ (не обновляется автоматически)
- **TTL agent_max_price** = 60 дней (после этого пересмотр)
- **min_original_count** = 5 (минимум уникальных оригиналов)

### Лимиты
- **max_images_per_listing**: 5 (Agent 1)
- **max_images_total**: 100 (Agent 1)
- **max_listings**: 200 (Agent 1)
- **timeout Agent 2**: 300 секунд (5 минут)
- **max_pages_to_scrape**: 5 (Web Search)

### Бизнес-правила
- Цены Avito в РУБЛЯХ, конвертация в USD после Agent 1
- min_price_usa = null → точка 3 пропускается
- Seller Reputation API вызывается ТОЛЬКО при reject:fake или reject:quality
- Система НЕ покупает, НЕ отправляет сообщения — только принимает решения

---

## External Dependencies

### Базы данных

**image_scraper (парсинг Avito):**
```
Host: 81.30.105.134
Port: 5401
Database: ebay_validation_info
Schema: image_scraper
```


### API Endpoints

| API | URL/Endpoint | Назначение |
|-----|--------------|------------|
| Exchange API | cdn.jsdelivr.net/.../currencies/{code}.json | Курсы валют |
| Serper | serper.dev | Google Search |
| Scrapfly | scrapfly.io | Web scraping |
| Seller Reputation | 81.30.105.134:8081/api/v1/report/invalid | Отчёты о продавцах |

### Внутренние библиотеки
- **avito-library** — github.com/Stepan2222000/avito-library.git
  - `detect_page_state()` — определение состояния страницы
  - `resolve_captcha_flow()` — решение капчи
  - `parse_card()` — парсинг карточки объявления

---

## File Structure

```
stage3/
├── algorithms.yaml          # Главный файл алгоритмов (Mermaid source)
├── generate_flowchart.py    # Генератор FLOWCHART.md
├── CLAUDE.md                # Инструкции для AI
├── IMPLEMENTATION_STAGES.md # Этапы реализации
├── openspec/                # OpenSpec спецификации
│   ├── AGENTS.md            # Инструкции для AI
│   ├── project.md           # Этот файл
│   ├── specs/               # Спецификации (текущая правда)
│   └── changes/             # Proposals (изменения)
└── avito_data_scrape/       # Готовая библиотека парсинга Avito
    ├── container/           # Docker контейнер
    │   ├── app/             # Код воркеров
    │   │   ├── controller.py
    │   │   ├── database.py
    │   │   ├── worker.py
    │   │   └── ...
    │   ├── Dockerfile
    │   └── docker-compose.yml
    ├── local/               # Локальные утилиты
    └── migrations/          # SQL миграции
```

---

## Flowchart System

Проект использует систему `algorithms.yaml` → `FLOWCHART.md`:

1. **algorithms.yaml** — источник правды для всех алгоритмов
2. **generate_flowchart.py** — генерирует Mermaid диаграмму
3. **FLOWCHART.md** — визуализация в Obsidian

**Правила работы с algorithms.yaml — см. CLAUDE.md**

### Ключевые принципы
- ВСЕ алгоритмы связаны в ОДНУ СВЯЗНУЮ диаграмму
- Exit-узлы ДОЛЖНЫ вести дальше (кроме финальных)
- После изменения YAML → `python generate_flowchart.py`
- Описания СЛОВАМИ, без кода
