# Документ требований: Import Validation Pipeline

## Связанные документы

| Файл | Роль | Когда обращаться |
|------|------|------------------|
| [design.md](./design.md) | КАК реализовать | При вопросах об архитектуре |
| [tasks.md](./tasks.md) | В КАКОМ ПОРЯДКЕ | При планировании работы |

> **ИСТОЧНИК ИСТИНЫ**: Этот файл определяет ЧТО делать.
> Любая реализация ДОЛЖНА соответствовать требованиям отсюда.

---

## Введение

Данный документ определяет требования для **системы автоматической валидации импорта автозапчастей** — пайплайна принятия решений о покупке товаров с eBay для перепродажи на Avito.

**Бизнес-цель:** Автоматизировать анализ объявлений eBay, определять оригинальность товара и экономическую целесообразность покупки.

**Скоуп:** Полный пайплайн от получения batch eBay объявлений до сохранения решений (BUY/REJECT/CLARIFY).

---

## Архитектура системы

```mermaid
flowchart TD
    subgraph "Вход"
        INPUT[eBay Batch]
    end

    subgraph "Orchestrator"
        ORCH[БЛОК 10: Orchestrator]
    end

    subgraph "Быстрые проверки"
        KB[БЛОК 3: KB Check]
        D_FAST{Быстрый отказ?}
        D_KB_FULL{Все данные в KB?}
    end

    subgraph "Сбор данных Avito"
        AVITO[БЛОК 4: Avito Parser]
        AGENT1[БЛОК 5: Agent 1]
        D_ORIG{Достаточно оригиналов?}
    end

    subgraph "Экономика и Web"
        ECON[БЛОК 6: Economics]
        WEBSEARCH[БЛОК 7: Web Search]
    end

    subgraph "Финальный анализ"
        AGENT2[БЛОК 8: Agent 2]
    end

    subgraph "Результаты"
        RESULTS[БЛОК 9: Results Storage]
        REJECT[REJECT]
    end

    INPUT --> ORCH
    ORCH --> KB
    KB --> D_FAST
    D_FAST -->|Да| REJECT
    D_FAST -->|Нет| D_KB_FULL
    D_KB_FULL -->|Да: Early Exit| ECON
    D_KB_FULL -->|Нет| AVITO
    AVITO --> AGENT1
    AGENT1 --> D_ORIG
    D_ORIG -->|Нет| REJECT
    D_ORIG -->|Да| ECON
    ECON --> WEBSEARCH
    WEBSEARCH --> AGENT2
    AGENT2 --> RESULTS
    REJECT --> RESULTS
```

---

## Глоссарий

- **smart_article**: Уникальный идентификатор артикула из Smart таблицы, объединяющий все варианты написания одного артикула
- **batch**: Набор eBay объявлений для обработки за один запуск программы
- **session**: Один запуск программы = один batch
- **reference_photos**: Эталонные фото оригинальных запчастей, выбранные Agent 1 из Avito объявлений
- **original_count**: Количество уникальных оригиналов после дедупликации (не путать с avito_count)
- **early exit**: Пропуск этапов Avito/Agent1 если все данные уже есть в KB
- **KB (Knowledge Base)**: База знаний системы с историей валидаций и кэшированными данными
- **PASSED**: Статус объявления Avito, прошедшего фильтрацию в zamer_sys
- **OEM**: Original Equipment Manufacturer — оригинальная запчасть от производителя

---

## User Stories

### US-1: Оркестрация batch-обработки {#us-1}

**Как** система, **я хочу** обрабатывать batch eBay объявлений поэтапно с группировкой по smart_article, **чтобы** оптимизировать ресурсы и обеспечить консистентность.

**Критерии приёмки:**
- Batch фиксируется в момент старта (новые объявления игнорируются)
- Группировка по smart_article: KB/Avito/Agent1/WebSearch — один раз на артикул
- Agent 2 вызывается для КАЖДОГО eBay item (разные цены/продавцы)
- Поэтапная обработка: все группы проходят этап N, затем все переходят к этапу N+1
- При ошибке группы — остальные продолжают; при невалидном JSON от Agent 2 — STOP всего batch
- Состояние сохраняется в БД; при перезапуске — продолжение с места остановки
- Дедупликация: один eBay item не обрабатывается дважды

**Связь:** [@scenario:orchestration:batch-processing](../../scenarios/orchestration/batch-processing.md) | [Этап 1](./tasks.md#stage-1)

---

### US-2: Быстрый отказ и early exit {#us-2}

**Как** система, **я хочу** быстро отклонять невыгодные артикулы и пропускать этапы если данные уже есть, **чтобы** экономить ресурсы.

**Критерии приёмки:**
- Быстрый отказ: если ранее reject по более низкой цене — сразу REJECT
- Early exit: если reference_photos + web_search_data + avito_status='ok' — сразу к расчёту экономики
- При early exit: полный расчёт с USA + delivery; если невыгодно — REJECT, иначе — Agent 2
- Определение smart_article через поиск в Smart таблице
- Если артикул НЕ найден в Smart — пропустить с логированием

**Связь:** [@scenario:kb-check:fast-reject](../../scenarios/kb-check/fast-reject.md), [@scenario:kb-check:early-exit](../../scenarios/kb-check/early-exit.md) | [Этап 2](./tasks.md#stage-2)

---

### US-3: Парсинг Avito с кэшированием {#us-3}

**Как** система, **я хочу** получать объявления Avito с умным кэшированием, **чтобы** не парсить одно и то же повторно.

**Критерии приёмки:**
- Запрос к zamer_sys возвращает только PASSED объявления (final_passed=true)
- Сравнение с кэшем: new_ids = zamer_ids - cached_ids
- Парсинг только НОВЫХ объявлений; старые данные в кэше НЕ удаляются
- Возврат ВСЕХ объявлений: старые из кэша + новые после парсинга
- Результат: ArticleResult с listings, from_cache, newly_parsed, failed

**Связь:** [@scenario:avito-parser:cached-parsing](../../scenarios/avito-parser/cached-parsing.md) | [Этап 3](./tasks.md#stage-3)

---

### US-4: Фильтрация оригиналов (Agent 1) {#us-4}

**Как** система, **я хочу** определять оригинальность каждого Avito объявления и выбирать эталонные фото, **чтобы** подготовить данные для сравнения с eBay.

**Критерии приёмки:**
- Классификация: оригинал/подделка, новое/б/у для каждого объявления
- Многоуровневая дедупликация: по image_hash, визуально, по продавцу, по тексту
- original_count = уникальных оригиналов ПОСЛЕ дедупликации
- Выбор reference_photos (1-10 штук) из оригиналов
- Вычисление min_price_avito_rub (минимум из всех оригиналов)
- При newly_parsed > 0: ЗАМЕНИТЬ старые reference_photos на новые
- Условия STOP: original_count < 5 или 0 объявлений

**Связь:** [@scenario:agent1:filter-originals](../../scenarios/agent1/filter-originals.md) | [Этап 4](./tasks.md#stage-4)

---

### US-5: Расчёт экономики импорта {#us-5}

**Как** система, **я хочу** рассчитывать экономическую целесообразность покупки, **чтобы** отсеивать невыгодные товары.

**Критерии приёмки:**
- Формула: max_buy_price = min_price_avito - delivery_to_russia - required_margin
- delivery_to_russia = weight_kg * $18/кг
- required_margin = MAX(min_price_avito * 10%, $20)
- 4 точки проверки: Early Exit, После Agent 1, После Web Search, В Agent 2
- Конвертация RUB -> USD через Exchange API (один запрос на batch)
- Если min_price_usa не найден — Точка 3 пропускается

**Связь:** [@scenario:economics:profit-calculation](../../scenarios/economics/profit-calculation.md) | [Этап 5](./tasks.md#stage-5)

---

### US-6: Поиск данных в интернете (Web Search) {#us-6}

**Как** система, **я хочу** находить цены USA, вес и объём через веб-поиск, **чтобы** иметь данные для сравнения и расчёта доставки.

**Критерии приёмки:**
- Инструменты: Serper.dev (поиск URL) + Scrapfly (scraping + AI extraction)
- Поиск: min_price_usa (OEM в USA), weight_kg, volume_cm3
- Приоритет weight/volume: Smart таблица > Web Search > Visual (Agent 2)
- Если данные есть в Smart — соответствующий запрос НЕ делается
- Сохранение даже если ничего не найдено (search_completed: true)
- Повторный поиск НЕ выполняется (даже если min_price_usa: null)

**Связь:** [@scenario:web-search:data-collection](../../scenarios/web-search/data-collection.md) | [Этап 6](./tasks.md#stage-6)

---

### US-7: Финальный анализ (Agent 2) {#us-7}

**Как** система, **я хочу** принимать финальное решение о покупке через multimodal ML-модель, **чтобы** учесть визуальный анализ и все собранные данные.

**Критерии приёмки:**
- Порядок анализа: Weight визуально -> Пересчёт экономики -> Оригинальность -> Комплектность -> Решение
- Решения: BUY (оригинал + выгодно), REJECT (подделка/невыгодно), CLARIFY (нужно уточнение)
- reject_type: fake, price, quality, incomplete, usa_cheaper
- При CLARIFY: генерация сообщения продавцу на английском
- Visual weight: может переопределить weight из Web Search (но не из Smart)
- При невалидном JSON — STOP всего batch (сигнал о проблеме с prompt)

**Связь:** [@scenario:agent2:final-decision](../../scenarios/agent2/final-decision.md) | [Этап 7](./tasks.md#stage-7)

---

### US-8: Сохранение результатов {#us-8}

**Как** система, **я хочу** сохранять все результаты в БД и экспортировать BUY в Excel, **чтобы** иметь полную историю и удобный вывод для действий.

**Критерии приёмки:**
- БД PostgreSQL: все решения, reasoning_full, model_response_json, история
- Excel: только BUY (Артикул, Ссылка eBay, Цена, Max Buy Price, Мин. Avito, Маржа)
- При REJECT(fake/quality): отправка в Seller Reputation API
- При CLARIFY: сохранение clarify_message, max_buy_price, всех экономических данных
- Система НЕ действует (не покупает, не отправляет сообщения) — только принимает решения

**Связь:** [@scenario:results:save-decision](../../scenarios/results/save-decision.md) | [Этап 8](./tasks.md#stage-8)

---

## Ограничения

- **Один Orchestrator**: Не запускать несколько параллельно
- **Batch изоляция**: Новые объявления во время обработки игнорируются
- **TTL данных**: reference_photos и web_search_data — ВЕЧНЫЕ, обновляются только при пересмотре
- **Только PASSED**: Avito Parser работает только с объявлениями из zamer_sys с final_passed=true
- **Smart обязателен**: Без smart_article артикул пропускается
- **Фото BYTEA**: Все фото хранятся как бинарные данные в PostgreSQL

---

## Модели данных

### eBay Item (входные данные)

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

### ArticleResult (результат Avito Parser)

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

---

## Легенда

| Элемент | Описание |
|---------|----------|
| `US-{N}` | Уникальный ID User Story |
| `{#anchor}` | Якорь для ссылок из других документов |
| `@scenario:domain:name` | Semantic ID сценария |
| **Связь** | Ссылки на сценарий и этап |
