# Дизайн: Import Validation Pipeline

## Связанные документы

| Файл | Роль | Когда обращаться |
|------|------|------------------|
| [requirements.md](./requirements.md) | ЧТО реализовать | При проверке требований |
| [tasks.md](./tasks.md) | В КАКОМ ПОРЯДКЕ | При планировании работы |

> **ИСТОЧНИК ИСТИНЫ**: Алгоритмы в директории `scenarios/` определяют КАК работает система.
> Этот файл содержит только ссылки и обзор архитектуры.

---

## Обзор системы

Import Validation Pipeline — система автоматической валидации импорта автозапчастей с eBay для перепродажи на Avito. Пайплайн анализирует объявления, определяет оригинальность товара и экономическую целесообразность покупки.

**Режим работы:** Batch — поэтапная обработка всех артикулов.

---

## Архитектура пайплайна

```mermaid
flowchart TD
    subgraph "ВХОД"
        INPUT[/"eBay Batch<br/>Артикулы + фото + цены"/]
    end

    subgraph "ORCHESTRATOR"
        ORCH["БЛОК 10: Orchestrator<br/>Управление потоком"]
    end

    subgraph "БЫСТРЫЕ ПРОВЕРКИ"
        KB["БЛОК 3: KB Check"]
        D_FAST{Быстрый отказ?}
        D_KB_FULL{Все данные в KB?}
        D_CALC_KB{Точка 1: Выгодно?}
    end

    subgraph "СБОР ДАННЫХ AVITO"
        AVITO["БЛОК 4: Avito Parser"]
        D_NEWLY{newly_parsed > 0?}
        D_CACHE{Кэш валиден?}
        AGENT1["БЛОК 5: Agent 1"]
        D_ORIG{Достаточно оригиналов?}
        D_CALC1{Точка 2: ebay > max?}
    end

    subgraph "WEB SEARCH"
        D_WEB{web_search_data в KB?}
        WEBSEARCH["БЛОК 7: Web Search"]
        D_CALC2{Точка 3: USA дешевле?}
    end

    subgraph "ФИНАЛЬНЫЙ АНАЛИЗ"
        AGENT2["БЛОК 8: Agent 2<br/>qwen-vl-72b"]
        D_DECISION{Решение?}
    end

    subgraph "РЕЗУЛЬТАТЫ"
        RESULTS["БЛОК 9: Results Storage"]
        REJECT["REJECT"]
    end

    INPUT --> ORCH
    ORCH --> KB
    KB --> D_FAST

    D_FAST -->|Да| REJECT
    D_FAST -->|Нет| D_KB_FULL

    D_KB_FULL -->|Да| D_CALC_KB
    D_KB_FULL -->|Нет| AVITO

    D_CALC_KB -->|Выгодно| AGENT2
    D_CALC_KB -->|Невыгодно| REJECT

    AVITO --> D_NEWLY
    D_NEWLY -->|Да| AGENT1
    D_NEWLY -->|Нет| D_CACHE

    D_CACHE -->|ok| D_WEB
    D_CACHE -->|Нет| REJECT

    AGENT1 --> D_ORIG
    D_ORIG -->|Нет| REJECT
    D_ORIG -->|Да| D_CALC1

    D_CALC1 -->|Невыгодно| REJECT
    D_CALC1 -->|OK| D_WEB

    D_WEB -->|Да| AGENT2
    D_WEB -->|Нет| WEBSEARCH

    WEBSEARCH --> D_CALC2
    D_CALC2 -->|USA дешевле| REJECT
    D_CALC2 -->|OK| AGENT2

    AGENT2 --> D_DECISION
    D_DECISION -->|buy| RESULTS
    D_DECISION -->|reject| REJECT
    D_DECISION -->|clarify| RESULTS

    REJECT --> RESULTS
```

---

## Компоненты системы

### 1. Orchestrator

Управление batch-обработкой с группировкой по smart_article.

| Сценарий | Описание |
|----------|----------|
| [@scenario:orchestration:session-management](../../scenarios/orchestration/session-management.md) | Управление сессиями и состоянием |
| [@scenario:orchestration:ebay-input-format](../../scenarios/orchestration/ebay-input-format.md) | Формат входных данных eBay |
| [@scenario:orchestration:batch-processing](../../scenarios/orchestration/batch-processing.md) | Поэтапная обработка batch |
| [@scenario:orchestration:cache-validation](../../scenarios/orchestration/cache-validation.md) | Проверка валидности кэша (D_CACHE_OK) |

**Семафоры параллелизма:**
| Этап | Семафор | Default |
|------|---------|---------|
| KB_CHECK | Без семафора | - |
| AVITO_PARSER | Без семафора | - |
| AGENT_1 | agent1_semaphore | 3 |
| WEB_SEARCH | websearch_semaphore | 5 |
| AGENT_2 | agent2_semaphore | 2 |

---

### 2. KB Check

Быстрые проверки и early exit.

| Сценарий | Описание |
|----------|----------|
| [@scenario:kb-check:fast-reject](../../scenarios/kb-check/fast-reject.md) | Быстрый отказ по истории цен |
| [@scenario:kb-check:early-exit](../../scenarios/kb-check/early-exit.md) | Пропуск этапов если данные в KB |

**Условия early exit:** reference_photos + web_search_data + avito_status='ok'

---

### 3. Avito Parser

Получение объявлений Avito с кэшированием.

| Сценарий | Описание |
|----------|----------|
| [@scenario:avito-parser:cached-parsing](../../scenarios/avito-parser/cached-parsing.md) | Парсинг с умным кэшированием |

**Реализация:** `avito_data_scrape/` (существующая библиотека)

---

### 4. Agent 1 (Filter)

Фильтрация оригиналов и выбор эталонных фото.

| Сценарий | Описание |
|----------|----------|
| [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md) | Классификация и дедупликация |

**Модель:** qwen-vl-7b
**Режим:** PER-ARTICLE (все объявления сразу)

---

### 5. Economics Calculator

Расчёт экономической целесообразности.

| Сценарий | Описание |
|----------|----------|
| [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md) | 4 точки проверки экономики |

**Формула:**
```
max_buy_price = min_price_avito - delivery_to_russia - required_margin
delivery_to_russia = weight_kg * 18 USD
required_margin = MAX(min_price_avito * 10%, $20)
```

---

### 6. Web Search

Поиск данных в интернете.

| Сценарий | Описание |
|----------|----------|
| [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md) | Serper + Scrapfly |

**Ищет:** min_price_usa, weight_kg, volume_cm3

---

### 7. Agent 2 (Main Brain)

Финальный анализ и принятие решения.

| Сценарий | Описание |
|----------|----------|
| [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md) | Multimodal анализ |

**Модель:** qwen-vl-72b
**Режим:** PER-ITEM (каждый eBay item отдельно)
**Timeout:** 300 секунд

---

### 8. Results Storage

Сохранение результатов.

| Сценарий | Описание |
|----------|----------|
| [@scenario:results:save-decision](../../scenarios/results/save-decision.md) | БД + Excel + Seller API |

---

### 9. Database Schema

Схема базы данных Knowledge Base.

| Сценарий | Описание |
|----------|----------|
| [@scenario:infrastructure:database-schema](../../scenarios/infrastructure/database-schema.md) | PostgreSQL таблицы |

---

## Модели данных

### EbayItem (входные данные)

```python
@dataclass
class EbayItem:
    id: int                          # ID в PostgreSQL
    number: str                      # eBay Item ID
    title: str
    description: str
    condition: str                   # 'New', 'Used', etc.
    seller: str
    seller_id: int
    price: float                     # Полная цена (товар + доставка до США)
    price_without_delivery: float
    delivery_price: float
    item_specifics: dict
    brand_values: list[str]
    article_values: list[str]
    photos: list[bytes]              # BYTEA
```

### Listing (Avito объявление)

```python
@dataclass
class Listing:
    id: int
    avito_item_id: str
    articulum: str                   # smart_article
    title: str
    price: int                       # Цена в РУБЛЯХ
    description: str
    seller_name: str
    characteristics: dict            # JSONB
    photos: list[bytes]              # BYTEA
    validation_status: str           # всегда 'passed'
```

### ArticleResult (от Avito Parser)

```python
@dataclass
class ArticleResult:
    articulum: str
    listings: list[Listing]
    from_cache: int
    newly_parsed: int
    failed: int
```

### Agent1Result

```python
@dataclass
class Agent1Result:
    original_count: int              # уникальных после дедупликации
    processed_count: int
    duplicate_groups_count: int
    listings_details: list[dict]     # [{avito_item_id, is_original, is_new, reason, duplicate_of}]
    reference_photos: list[bytes]
    reference_photos_meta: list[dict]  # [{listing_id, image_order}]
    min_price_avito_rub: Decimal
    model_response_raw: str
    processing_time_ms: int
```

### Agent2Result

```python
@dataclass
class Agent2Result:
    decision: str                    # 'buy', 'reject', 'clarify'
    reject_type: str | None          # 'fake', 'price', 'quality', 'incomplete', 'usa_cheaper'
    reasoning_full: str
    weight_assessment: dict
    economics_recalculated: dict
    originality_assessment: dict
    completeness_check: dict
    clarify_message: str | None
```

---

## Технический стек

| Компонент | Технология |
|-----------|------------|
| Язык | Python 3.10+ |
| Async | asyncio, asyncpg, aiohttp |
| БД | PostgreSQL |
| ML Agent 1 | qwen-vl-7b |
| ML Agent 2 | qwen-vl-72b |
| Web Search | Serper.dev + Scrapfly |
| Exchange API | currency-api |

---

## Внешние зависимости

### Базы данных

| БД | Host | Назначение |
|----|------|------------|
| Knowledge Base | localhost:5432 | Основная БД системы |
| Smart таблица | 81.30.105.134:5404/parts_info | Справочник артикулов |
| Avito данные | 81.30.105.134:5401/ebay_validation_info | Кэш объявлений |

### API

| API | Назначение |
|-----|------------|
| Exchange API | Курс RUB/USD |
| Serper.dev | Google Search |
| Scrapfly | Web scraping + AI extraction |
| Seller Reputation | Репорт продавцов |

---

## Этапы обработки (current_stage)

| Этап | Описание |
|------|----------|
| `KB_CHECK` | Проверка в Knowledge Base |
| `AVITO_PARSER` | Парсинг Avito |
| `AGENT_1` | Фильтрация (Agent 1) |
| `WEB_SEARCH` | Поиск в интернете |
| `AGENT_2` | Финальный анализ (Agent 2) |
| `DECISION` | Принятие решения |
| `DONE` | Завершено |

---

## Типы решений

| decision | reject_type | Описание |
|----------|-------------|----------|
| `buy` | NULL | Покупаем |
| `reject` | `fake` | Подделка |
| `reject` | `price` | Цена выше max_buy_price |
| `reject` | `quality` | Плохое качество |
| `reject` | `incomplete` | Некомплект |
| `reject` | `usa_cheaper` | В США дешевле |
| `clarify` | NULL | Нужно уточнение |

---

## Success Criteria

- [ ] Batch из 100 items обрабатывается без ошибок
- [ ] Early exit работает корректно
- [ ] Быстрый отказ экономит ресурсы
- [ ] Agent 1 находит >= 5 оригиналов
- [ ] Agent 2 принимает корректные решения
- [ ] Все результаты сохраняются в БД
- [ ] Excel генерируется для BUY решений
- [ ] При падении продолжение с места остановки
