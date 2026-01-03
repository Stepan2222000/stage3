# Интеграция Pipeline: Соединение волн W1 → W2 → W3

## Обзор проблемы

### Текущее состояние

Система валидации разбита на три волны, которые реализованы **изолированно**:

- **Волна 1 (W1)** — инициализация сессии и группировка товаров по smart_article
- **Волна 2 (W2)** — быстрые проверки в Knowledge Base (KB Check)
- **Волна 3 (W3)** — парсинг объявлений Avito

Каждая волна работает корректно по отдельности, но **они не соединены в единый pipeline**. Функция `run_validation_batch()` выполняет только W1 и возвращает результат, не вызывая W2 и W3.

### Как это обнаружилось

При создании интеграционного теста `scripts/test_integration.py` выяснилось, что после вызова `run_validation_batch()` выполняется только группировка (W1). Pipeline останавливается после создания групп, не переходя к проверкам KB Check и парсингу Avito.

---

## Архитектура системы

### Файловая структура

```
src/orchestrator/
├── orchestrator.py              # Главный файл: run_validation_batch()
│   ├── run_validation_batch()   # Точка входа (W1)
│   ├── init_session()           # Task 1.2
│   ├── group_by_smart_article() # Task 1.3
│   ├── process_stage_kb_check() # Task 2.1 (существует, не вызывается)
│   └── process_stage_avito_parser() # (существует, не вызывается)
│
└── stages/
    └── avito_parser.py          # Tasks 3.1-3.9 (orchestrator часть W3)
        ├── expand_smart_articles()
        ├── build_article_mapping()
        ├── collect_articles_with_prices()
        ├── call_avito_module()
        ├── group_results_back()
        └── route_after_parsing()

src/kb_check/
├── checker.py                   # KBChecker — логика проверок
├── loader.py                    # Пакетная загрузка из БД
├── models.py                    # KBData, KBCheckResult, NextStage
└── calculations.py              # Формула маржи

src/avito/local/
├── controller.py                # Tasks 3.10-3.16 (модуль Avito)
│   ├── parse_articles_batch()   # Точка входа модуля
│   ├── fetch_from_zamer()       # Получение из zamer_sys
│   ├── pre_filter()             # Отсеивание невыгодных
│   ├── check_cache_and_create_tasks()
│   ├── run_parsing()            # SSH деплой
│   └── collect_results()        # Сбор результатов
│
├── ssh_deployer.py              # SSH деплой на серверы
└── models.py                    # ArticleInput, AvitoParseResult
```

---

## Детальное описание каждой волны

### Волна 1: Инициализация и группировка

**Назначение:** Подготовить пакет товаров к обработке.

**Задачи:**
- Task 1.1 `orchestrator/start` — точка входа, приём списка EbayListing
- Task 1.2 `orchestrator/init-session` — создание сессии, дедупликация по истории
- Task 1.3 `orchestrator/group-by-smart-article` — группировка товаров

**Логика группировки:**
1. Для каждого товара берём первый артикул из `article_values`
2. Ищем smart_article в БД parts_info по этому артикулу
3. Товары с одинаковым smart_article объединяются в группу
4. Товары без smart_article пропускаются (не REJECT, просто пропуск)

**Входные данные:**
```
List[EbayListing] — список товаров eBay
  - id: int
  - number: str (ebay_item_id)
  - title: str
  - price: Decimal (USD)
  - article_values: List[str] — артикулы товара
```

**Выходные данные:**
```
BatchResult
  - session: Session (id, status, timestamps)
  - groups: List[SmartArticleGroup]
      - smart_article: str
      - items: List[EbayListing]
  - skipped_items: List[EbayListing] — товары без smart_article
```

**Оптимизация:** Несколько товаров с одним smart_article обрабатываются вместе — экономия запросов к БД и API.

---

### Волна 2: KB Check (быстрые проверки)

**Назначение:** Быстро отсеять невыгодные товары до дорогих операций (парсинг, AI).

**Задачи:**
- Task 2.1-2.17 — пять проверок + маршрутизация

**Пять проверок:**
1. **Валидность данных** — есть ли цена Avito в KB?
2. **Формула маржи** — `max_buy = avito - delivery - margin`, если `ebay > max_buy` → REJECT
3. **Лимит пользователя** — не превышен ли порог цены для этого smart?
4. **Лимит Agent 2** — актуален ли лимит (TTL 60 дней)?
5. **Цена США** — не дешевле ли в США (если данные есть)?

**Формула маржи:**
```
max_buy_price = min_price_avito - delivery - margin

delivery = weight_kg × $18/кг
margin = MAX(min_price_avito × 10%, $20)

Если ebay_price > max_buy_price → товар невыгоден → REJECT
```

**Входные данные:**
```
BatchResult.groups — группы из W1
```

**Выходные данные:**
```
Dict[NextStage, List[KBCheckResult]]

NextStage — куда направить группу:
  - REJECT — отклонено (с указанием причины)
  - AVITO_PARSER — нужны данные Avito
  - WEB_SEARCH — нужна цена США
  - AGENT2 — ускоренный путь (early exit)

KBCheckResult:
  - smart_article: str
  - next_stage: NextStage
  - reject_reason: Optional[RejectReason]
  - max_buy_price: Optional[Decimal]
  - kb_data: Optional[KBData] — данные из KB (вес, цены, счётчики)
```

**Маршрутизация:**
- `REJECT` → конец обработки, сохранить результат
- `AVITO_PARSER` → передать в W3
- `WEB_SEARCH` → передать в W5 (не реализовано)
- `AGENT2` → передать в W6 (не реализовано)

---

### Волна 3: Avito Parser

**Назначение:** Получить эталонные данные с Avito для сравнения с eBay.

W3 состоит из **двух частей**:
1. **Orchestrator часть** (Tasks 3.1-3.5, 3.6-3.9) — подготовка и группировка
2. **Avito Module** (Tasks 3.10-3.16) — сам парсинг

#### Часть 1: Orchestrator (Tasks 3.1-3.5)

**Task 3.1: expand-smart-articles**
- Развернуть smart_article в список артикулов
- Запрос к БД parts_info
- Один smart может иметь 1-10+ артикулов (оригинал + аналоги + варианты написания)
- Пример: "SPARK-001" → ["90919-01253", "9091901253", "DENSO-K20PR"]

**Task 3.2: build-article-mapping**
- Создать обратный маппинг: articulum → smart_article
- Нужен для группировки результатов обратно после парсинга

**Task 3.3: collect-articles-with-prices**
- Собрать все артикулы в один список
- Для каждого добавить: min_ebay_price (из группы), weight_kg (из kb_data)
- Результат: List[ArticleInput]

**Task 3.4: call-avito-module**
- ОДИН батч-вызов модуля на все артикулы
- Вызов функции `parse_articles_batch()` из controller.py
- Возврат: Dict[articulum → AvitoParseResult]

**Task 3.5: group-results-back**
- Использовать маппинг из 3.2
- Распределить объявления по smart_article
- Дедупликация по avito_item_id (одно объявление может прийти от разных артикулов)
- Агрегировать статистику (from_cache, newly_parsed, failed, filtered)

#### Часть 1.5: Маршрутизация (Tasks 3.6-3.9)

**Task 3.6: check-need-agent1**
- Если есть новые объявления (newly_parsed > 0) → Agent 1

**Task 3.7: check-cache-valid**
- Если всё из кэша → проверить валидность кэша

**Task 3.8: reject-no-avito-data**
- Если нет данных Avito совсем → REJECT

**Task 3.9: reject-cached-insufficient**
- Если мало оригиналов в кэше (< MIN_ORIGINAL_COUNT) → REJECT

#### Часть 2: Avito Module (Tasks 3.10-3.16)

**Task 3.10: start (parse_articles_batch)**
- Точка входа модуля
- Принимает List[ArticleInput]
- Выполняет Tasks 3.11-3.16 последовательно

**Task 3.11: fetch-from-zamer**
- Запрос к БД zamer_sys (внешняя БД с объявлениями Avito)
- Логика приоритета валидации:
  - AI passed=true → берём
  - AI passed=false → НЕ берём (даже если mechanical passed)
  - Нет AI + mechanical passed=true → берём
- Retry 3 раза с exponential backoff при ошибках
- Возврат: Dict[articulum → List[ZamerListing]]

**Task 3.12: pre-filter**
- Отсеивание невыгодных объявлений ДО парсинга
- Формула: max_buy = avito_price - delivery - margin
- Если ebay > max_buy → отфильтровано
- Экономия ресурсов: не парсим то, что всё равно невыгодно
- Сохранение в таблицу kb.pre_filter_results

**Task 3.13: prepare-tasks**
- Проверка кэша: какие объявления уже спарсены (image_scraper.listings)
- Удаление старых задач (PENDING, FAILED)
- Создание новых задач (image_scraper.tasks)
- Если всё в кэше → пропустить парсинг

**Task 3.14: run-parsing**
- SSH деплой на серверы парсинга
- Копирование container/ на каждый сервер
- docker build + docker-compose up
- Параллельный деплой на все серверы
- Мониторинг выполнения (polling статусов)
- Ожидание завершения всех задач
- docker-compose down + закрытие SSH

**Task 3.15: collect-results**
- Загрузка результатов из image_scraper.listings
- Загрузка изображений из image_scraper.images
- Объединение кэша + новых результатов
- Подсчёт статистики (from_cache, newly_parsed, failed, filtered)

**Task 3.16: exit-results**
- Возврат результатов в orchestrator
- Dict[articulum → AvitoParseResult]

---

## Поток данных между волнами

### W1 → W2

```
BatchResult.groups: List[SmartArticleGroup]
  │
  │  SmartArticleGroup:
  │    - smart_article: str
  │    - items: List[EbayListing]
  │        - price: Decimal (min нужен для W3)
  │
  └──→ process_stage_kb_check(batch_result)
```

**Что передаётся:**
- Список групп с товарами
- Цены eBay для расчёта формулы маржи

### W2 → W3

```
kb_results[NextStage.AVITO_PARSER]: List[KBCheckResult]
  │
  │  KBCheckResult:
  │    - smart_article: str
  │    - kb_data: KBData
  │        - weight_kg: Decimal (для расчёта доставки)
  │        - original_count: int (для проверки кэша)
  │
  └──→ process_stage_avito_parser(kb_results, groups)
```

**Что передаётся:**
- Только группы с next_stage=AVITO_PARSER
- kb_data с весом для pre-filtering
- groups нужны для вычисления min_ebay_price

### Внутри W3: Orchestrator → Module → Orchestrator

```
List[ArticleInput]                    Dict[articulum → AvitoParseResult]
  │                                           │
  │  ArticleInput:                           │  AvitoParseResult:
  │    - articulum: str                      │    - articulum: str
  │    - ebay_price_usd: Decimal            │    - listings: List[Listing]
  │    - weight_kg: Optional[Decimal]       │    - from_cache: int
  │                                          │    - newly_parsed: int
  └──→ parse_articles_batch() ───────────────┘
```

---

## Текущая проблема в коде

### Где разрыв

В файле `src/orchestrator/orchestrator.py`:

```python
async def run_validation_batch(items: list[EbayListing]) -> BatchResult:
    # W1: Группировка (выполняется)
    session, active_items = await init_session(batch_items)
    groups, skipped = await group_by_smart_article(active_items)

    # СТОП! Возврат здесь, W2 и W3 не вызываются
    return BatchResult(session=session, groups=groups, skipped_items=skipped)

    # Эти функции существуют, но не вызываются:
    # process_stage_kb_check()
    # process_stage_avito_parser()
```

### Почему так получилось

Волны реализовывались последовательно и изолированно:
1. Сессия 1: реализовали W1, `run_validation_batch()` возвращает BatchResult
2. Сессия 2: реализовали W2, создали `process_stage_kb_check()` как отдельную функцию
3. Сессия 3: реализовали W3, создали `process_stage_avito_parser()` как отдельную функцию

При этом забыли добавить вызовы W2 и W3 в основной поток `run_validation_batch()`.

---

## План исправления

### Вопрос 1: Где соединять волны?

**Решение:** В функции `run_validation_batch()` — это точка входа по алгоритму.

### Вопрос 2: Что делать с результатами W2 кроме AVITO_PARSER?

**Решение:** Пока реализовать только связь W1 → W2 → W3:
- `AVITO_PARSER` → передать в W3
- `WEB_SEARCH` / `AGENT2` → логировать и пропускать (TODO для W5, W6)
- `REJECT` → сохранить для финального результата

### Вопрос 3: Что возвращать из run_validation_batch()?

**Решение:** Расширить возвращаемые данные:
```python
class FullBatchResult:
    session: Session                              # Сессия
    groups: List[SmartArticleGroup]               # W1: группы
    kb_results: Dict[NextStage, List[KBCheckResult]]  # W2: результаты KB
    avito_results: Dict[str, GroupedAvitoResult]  # W3: результаты Avito
    route: RouteResult                            # 3.6-3.9: маршрутизация
```

### Вопрос 4: Как передать min_ebay_price в W3?

**Решение:** Вычислять перед вызовом W3:
```python
min_prices = {}
for group in groups:
    if group.items:
        min_prices[group.smart_article] = min(item.price for item in group.items)
```

Это уже реализовано в текущем коде `process_stage_avito_parser()`.

### Вопрос 5: Ждать ли завершения SSH парсинга?

**Решение:** В production — ждать обязательно. Функция `wait_for_parsing_completion()` уже есть.

### Вопрос 6: Как обрабатывать ошибки?

**Решение:**
- Ошибка W2 → критическая ошибка batch, не продолжать
- Ошибка W3 (SSH недоступен) → логировать, вернуть пустой результат
- Частичная ошибка (один сервер упал) → продолжать на остальных

---

## Схема целевого состояния

```
run_validation_batch(items: List[EbayListing])
    │
    ├──→ W1: Инициализация и группировка
    │       init_session()
    │       group_by_smart_article()
    │       └──→ BatchResult(groups, skipped)
    │
    ├──→ W2: KB Check
    │       process_stage_kb_check(batch_result)
    │       └──→ Dict[NextStage, List[KBCheckResult]]
    │               ├── REJECT → сохранить
    │               ├── AVITO_PARSER → передать в W3
    │               ├── WEB_SEARCH → TODO (W5)
    │               └── AGENT2 → TODO (W6)
    │
    ├──→ W3: Avito Parser (только для AVITO_PARSER)
    │       process_stage_avito_parser(kb_results, groups)
    │       │
    │       ├── 3.1: expand_smart_articles()
    │       ├── 3.2: build_article_mapping()
    │       ├── 3.3: collect_articles_with_prices()
    │       ├── 3.4: call_avito_module()
    │       │         └──→ parse_articles_batch()
    │       │               ├── 3.11: fetch_from_zamer()
    │       │               ├── 3.12: pre_filter()
    │       │               ├── 3.13: check_cache_and_create_tasks()
    │       │               ├── 3.14: run_parsing()
    │       │               ├── 3.15: collect_results()
    │       │               └── 3.16: return results
    │       ├── 3.5: group_results_back()
    │       └── 3.6-3.9: route_after_parsing()
    │                     ├── to_agent1 → TODO (W4)
    │                     ├── to_web_search → TODO (W5)
    │                     └── rejected → сохранить
    │
    └──→ return FullBatchResult(...)
```

---

## Изменения в коде (план)

### Файл: src/orchestrator/orchestrator.py

1. Добавить вызов `process_stage_kb_check()` после W1
2. Фильтровать результаты по `next_stage`
3. Передать `AVITO_PARSER` в `process_stage_avito_parser()`
4. Создать новую модель `FullBatchResult`
5. Вернуть полные результаты

### Примерный код изменений

```python
async def run_validation_batch(items: list[EbayListing]) -> FullBatchResult:
    # W1: Группировка (уже есть)
    session, active_items = await init_session(batch_items)
    groups, skipped = await group_by_smart_article(active_items)
    batch_result = BatchResult(session=session, groups=groups, skipped_items=skipped)

    if not groups:
        return FullBatchResult(session=session, ...)

    # W2: KB Check (ДОБАВИТЬ)
    kb_results = await process_stage_kb_check(batch_result)

    # W3: Avito Parser (ДОБАВИТЬ)
    avito_results = {}
    route = None

    avito_groups = kb_results.get(NextStage.AVITO_PARSER, [])
    if avito_groups:
        avito_results = await process_stage_avito_parser(avito_groups, groups)
        # route = route_after_parsing(avito_results, avito_groups)

    # Логировать TODO для других маршрутов
    if kb_results.get(NextStage.WEB_SEARCH):
        logger.info(f"WEB_SEARCH: {len(kb_results[NextStage.WEB_SEARCH])} групп (TODO)")
    if kb_results.get(NextStage.AGENT2):
        logger.info(f"AGENT2: {len(kb_results[NextStage.AGENT2])} групп (TODO)")

    return FullBatchResult(
        session=session,
        groups=groups,
        skipped_items=skipped,
        kb_results=kb_results,
        avito_results=avito_results,
        route=route,
    )
```

---

## Зависимости и порядок реализации

1. **Создать модель FullBatchResult** в src/models.py
2. **Изменить run_validation_batch()** — добавить вызовы W2 и W3
3. **Обновить тест** scripts/test_integration.py — использовать новую модель
4. **Протестировать** полный pipeline

---

## Открытые вопросы для будущих волн

- **W4 (Agent 1):** Как передать результаты из W3? Структура данных?
- **W5 (Web Search):** Как получить группы с next_stage=WEB_SEARCH?
- **W6 (Agent 2):** Как реализовать ускоренный путь?
- **W7 (Results Storage):** Как сохранять все результаты?

---

## Дата создания документа

28 декабря 2025

## Статус

Ожидает реализации. План согласован.
