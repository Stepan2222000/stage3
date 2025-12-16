# Архитектура системы валидации импорта автозапчастей

## Схема потока данных

```mermaid
flowchart TD
    %% ============ СТИЛИ ============
    classDef orchestrator fill:#9E9E9E,stroke:#616161,color:#fff,stroke-width:2px
    classDef kbcheck fill:#B3E5FC,stroke:#0288D1,color:#000,stroke-width:2px
    classDef parser fill:#2196F3,stroke:#1565C0,color:#fff,stroke-width:2px
    classDef agent fill:#4CAF50,stroke:#2E7D32,color:#fff,stroke-width:2px
    classDef economics fill:#FF9800,stroke:#EF6C00,color:#fff,stroke-width:2px
    classDef results fill:#78909C,stroke:#455A64,color:#fff,stroke-width:2px
    classDef reject fill:#F44336,stroke:#C62828,color:#fff,stroke-width:2px
    classDef decision fill:#FFF59D,stroke:#F9A825,color:#000,stroke-width:2px
    classDef input fill:#E1BEE7,stroke:#7B1FA2,color:#000,stroke-width:2px

    %% ============ ВХОД ============
    INPUT[/"📦 eBay Batch<br/>───────────<br/>Артикулы + фото + цены"/]
    class INPUT input

    %% ============ ORCHESTRATOR ============
    ORCH["🎯 БЛОК 10: ORCHESTRATOR<br/>═══════════════════════<br/>Управление потоком данных<br/>───────────<br/>• Получает batch eBay<br/>• Группировка по smart_article<br/>• Собирает результаты"]
    class ORCH orchestrator

    %% ============ KB CHECK ============
    KB["🔍 БЛОК 3: KB CHECK<br/>═══════════════════════<br/>Быстрый отказ + early exit<br/>───────────<br/>Проверяет:<br/>• История reject по цене<br/>• Все данные в KB?<br/>  (→ Точка ① early exit)<br/>• web_search_data в KB<br/>• weight (Smart таблица)<br/>───────────<br/>НЕ проверяет avito_listings<br/>(это делает Parser)"]
    class KB kbcheck

    %% ============ УСЛОВИЯ KB ============
    D_FAST{"🚫 Быстрый отказ?<br/>(история reject<br/>по более низкой цене)"}
    D_KB_FULL{"📦 Все данные в KB?<br/>(reference_photos +<br/>web_search_data +<br/>avito_status='ok')"}
    D_CALC_KB{"💰 Точка ①:<br/>Полный расчёт<br/>(USA + delivery)<br/>выгодно?"}
    D_NEWLY{"📊 Нужен Agent 1?<br/>(newly_parsed > 0)"}
    D_CACHE_OK{"✅ Кэш валиден?<br/>(avito_status='ok'<br/>И original_count≥5)"}
    D_WEB{"🌐 web_search_data<br/>в KB?"}
    class D_FAST,D_KB_FULL,D_CALC_KB,D_NEWLY,D_CACHE_OK,D_WEB decision

    %% ============ AVITO PARSER ============
    AVITO["🔵 БЛОК 4: AVITO PARSER<br/>═══════════════════════<br/>Парсинг с кэшированием<br/>───────────<br/>• Запрос к zamer_sys<br/>• Сравнение с кэшем<br/>• Парсинг только новых<br/>───────────<br/>Только PASSED объявления<br/>───────────<br/>Выход: listings[],<br/>newly_parsed, from_cache"]
    class AVITO parser

    %% ============ AGENT 1 ============
    AGENT1["🟢 БЛОК 5: AGENT 1<br/>═══════════════════════<br/>Filter (PER-ARTICLE)<br/>Модель: qwen-vl-7b<br/>───────────<br/>Вход: ВСЕ объявления<br/>(старые + новые)<br/>───────────<br/>Делает:<br/>• Фильтрация подделок/б/у<br/>• Выбор reference_photos<br/>• original_count<br/>───────────<br/>ЗАМЕНЯЕТ старые данные"]
    class AGENT1 agent

    %% ============ УСЛОВИЕ ПОСЛЕ AGENT 1 ============
    D_ORIG{"📊 Достаточно<br/>оригиналов?<br/>(original_count ≥ 5)"}
    class D_ORIG decision

    %% ============ ECONOMICS ============
    ECON["🟠 БЛОК 6: ECONOMICS<br/>═══════════════════════<br/>Calculator + Инструкция<br/>+ Exchange API (курсы)<br/>───────────<br/>Формула:<br/>max_buy = min_avito<br/>  - delivery - margin<br/>───────────<br/>4 точки проверки:<br/>─────────────────────<br/>① Если данные в KB<br/>   (полный: USA+delivery)<br/>─────────────────────<br/>② После Agent 1<br/>   (без доставки)<br/>─────────────────────<br/>③ После Web Search<br/>   (сравнение с USA)<br/>─────────────────────<br/>④ В Agent 2<br/>   (инструкция, reasoning)"]
    class ECON economics

    %% ============ РАСЧЁТ 1 ============
    D_CALC1{"💰 Расчёт 1:<br/>ebay_price ><br/>max_buy_price?<br/>(без доставки)"}
    class D_CALC1 decision

    %% ============ WEB SEARCH ============
    WEBSEARCH["🔵 БЛОК 7: WEB SEARCH<br/>═══════════════════════<br/>Поиск данных (PER-ARTICLE)<br/>───────────<br/>Инструменты:<br/>• Serper.dev (Google API)<br/>• Scrapfly (scraping + AI)<br/>───────────<br/>Ищет:<br/>• min_price_usa + источник<br/>• weight (если нет в Smart)<br/>• габариты<br/>───────────<br/>Приоритет weight:<br/>Smart → Web → Visual"]
    class WEBSEARCH parser

    %% ============ РАСЧЁТ 2 ============
    D_CALC2{"💵 Расчёт 2:<br/>ebay_price ≥<br/>min_price_usa?<br/>(США дешевле?)"}
    class D_CALC2 decision

    %% ============ AGENT 2 ============
    AGENT2["🟢 БЛОК 8: AGENT 2<br/>═══════════════════════<br/>Main Brain (PER-ARTICLE)<br/>Модель: qwen-vl-72b<br/>───────────<br/>Вход:<br/>• eBay объявление (все фото)<br/>• reference_photos (Base64)<br/>• Экономика (предрассчитано)<br/>• Формула для пересчёта<br/>───────────<br/>Порядок анализа:<br/>1. Weight визуально<br/>2. Пересчёт экономики<br/>3. Проверка оригинальности<br/>4. Комплектность<br/>5. Решение<br/>───────────<br/>Tools: НЕТ (всё в prompt)"]
    class AGENT2 agent

    %% ============ РЕШЕНИЕ ============
    D_DECISION{"🎯 Решение?"}
    class D_DECISION decision

    %% ============ RESULTS ============
    RESULTS["📊 БЛОК 9: RESULTS STORAGE<br/>═══════════════════════<br/>Сохранение результатов<br/>───────────<br/>БД (PostgreSQL):<br/>• Все решения + reasoning<br/>• История по артикулам<br/>───────────<br/>Excel (только BUY)<br/>───────────<br/>Seller Reputation API:<br/>• /report/invalid<br/>  (при fake/quality)"]
    class RESULTS results

    %% ============ REJECT ============
    REJECT["❌ REJECT<br/>═══════════<br/>Сохранить в БД:<br/>• Причина отказа<br/>• reasoning<br/>• max_buy_price"]
    class REJECT reject

    %% ============ СВЯЗИ ОСНОВНОГО ПОТОКА ============
    INPUT --> ORCH
    ORCH --> KB
    KB --> D_FAST

    D_FAST -->|"Да"| REJECT
    D_FAST -->|"Нет"| D_KB_FULL

    %% Точка 1: Если ВСЕ данные в KB — early exit
    D_KB_FULL -->|"Да<br/>(всё есть)"| D_CALC_KB
    D_KB_FULL -->|"Нет"| AVITO

    D_CALC_KB -->|"Да<br/>(выгодно)"| AGENT2
    D_CALC_KB -->|"Нет<br/>(невыгодно)"| REJECT

    AVITO --> D_NEWLY

    D_NEWLY -->|"Да<br/>(есть новые)"| AGENT1
    D_NEWLY -->|"Нет<br/>(всё из кэша)"| D_CACHE_OK

    %% Проверка кэшированных данных от Agent 1
    D_CACHE_OK -->|"Да<br/>(статус ok)"| D_WEB
    D_CACHE_OK -->|"Нет<br/>(мало оригиналов)"| REJECT

    AGENT1 --> D_ORIG

    D_ORIG -->|"Нет<br/>(мало оригиналов)"| REJECT
    D_ORIG -->|"Да"| D_CALC1

    D_CALC1 -->|"Да<br/>(невыгодно)"| REJECT
    D_CALC1 -->|"Нет"| D_WEB

    D_WEB -->|"Нет"| WEBSEARCH
    D_WEB -->|"Да"| AGENT2
    WEBSEARCH --> D_CALC2

    D_CALC2 -->|"Да<br/>(США дешевле)"| REJECT
    D_CALC2 -->|"Нет"| AGENT2

    AGENT2 --> D_DECISION

    D_DECISION -->|"buy"| RESULTS
    D_DECISION -->|"reject"| REJECT
    D_DECISION -->|"clarify"| RESULTS

    REJECT --> RESULTS

    %% ============ СВЯЗИ ECONOMICS ============
    ECON -.->|"Точка 1"| D_CALC_KB
    ECON -.->|"Точка 2"| D_CALC1
    ECON -.->|"Точка 3"| D_CALC2
    ECON -.->|"Точка 4<br/>(инструкция)"| AGENT2
```

---

## Описания блоков

### БЛОК 10: ORCHESTRATOR

**Назначение:** Управление потоком данных между всеми блоками.

**Роль:** Тонкий координатор — вызывает блоки в нужном порядке. Вся логика внутри блоков.

**Режим работы:** BATCH — принимает много артикулов за один запуск.

**Порядок обработки (batch по этапам):**
- Весь batch обрабатывается **поэтапно**: сначала ВСЕ артикулы проходят этап 1, потом ВСЕ переходят к этапу 2, и т.д.
- **Внутри этапа:** обработка может быть **асинхронной** (например, парсинг Avito — параллельно для нескольких артикулов)
- **Между этапами:** синхронный переход (ждём завершения этапа для всех артикулов)
- Два разных артикула на разных этапах НЕ обрабатываются одновременно
- Один Orchestrator в момент времени (не несколько параллельно)

```
Пример для batch из 100 артикулов:

Этап 1 (KB_CHECK):     [A1, A2, A3, ... A100] → все проверены
                              ↓
Этап 2 (AVITO_PARSER): [A5, A12, A34, ...] → асинхронный парсинг (кому нужно)
                              ↓
Этап 3 (AGENT_1):      [A5, A12, A34, ...] → параллельная обработка ML
                              ↓
...и так далее
```

**Функционал:**
- Получает batch eBay объявлений (например, 100 артикулов)
- Инициализирует статусы для всего batch сразу при старте
- Для каждого артикула запускает пайплайн последовательно
- Собирает результаты в БД

**Сессия** = один запуск программы = один batch

**Важно про изоляцию batch:**
- Batch фиксируется в момент старта
- Если во время обработки batch появятся новые passed объявления — они **ИГНОРИРУЮТСЯ**
- Новые объявления попадут в следующий batch
- Это обеспечивает консистентность и избегает бесконечной работы

---

#### Группировка по smart_article (Q7)

**Принцип:** Несколько eBay listings с одним smart_article обрабатываются оптимально.

```
Batch (100 items) → Группировка по smart_article
                           │
         ┌─────────────────┼─────────────────┐
         ▼                 ▼                 ▼
     Group A           Group B           Group C
    (3 items)         (1 item)          (5 items)
    smart_123         smart_456         smart_789
         │                 │                 │
         ▼                 ▼                 ▼
   KB/Avito/Agent1    KB/Avito/Agent1   KB/Avito/Agent1
   WebSearch          WebSearch         WebSearch
   (1 раз)            (1 раз)           (1 раз)
         │                 │                 │
         ▼                 ▼                 ▼
   Agent 2 × 3        Agent 2 × 1       Agent 2 × 5
   (разные цены)      (1 решение)       (разные цены)
```

**Логика:**
- Этапы KB_CHECK, AVITO_PARSER, AGENT_1, WEB_SEARCH — **один раз на smart_article**
- Этап AGENT_2 — **для КАЖДОГО eBay item** (разные ebay_price, разные продавцы)
- Результат — **для КАЖДОГО eBay item** (разные решения)

**Реализация (поэтапная обработка ВСЕХ групп параллельно):**
```python
# Этап 0: Группировка на входе
groups = {}  # smart_article -> [ebay_items]
for item in batch:
    smart = find_smart_article(item)
    if smart:
        groups.setdefault(smart, []).append(item)
    else:
        log_error(f"Smart not found: {item}")  # Пропускаем, не блокируем batch

# ПОЭТАПНАЯ обработка: сначала ВСЕ группы проходят этап 1, потом ВСЕ этап 2, и т.д.
# Пользователь поправил kiro: Семафор ТОЛЬКО на AGENT_1, WEB_SEARCH, AGENT_2

# Этап 1: KB_CHECK — БЕЗ семафора (лёгкие запросы к PostgreSQL)
kb_results = await asyncio.gather(*[
    run_kb_check(smart_article)
    for smart_article in groups.keys()
], return_exceptions=True)  # Ошибка одной группы НЕ останавливает остальные

# Фильтруем: убираем отклонённые (быстрый отказ) и ошибочные
active_groups = {sa: items for sa, items in groups.items()
                 if kb_results[sa].status != 'REJECTED'}

# Этап 2: AVITO_PARSER — БЕЗ семафора (парсер сам управляет нагрузкой)
avito_results = await asyncio.gather(*[
    run_avito_parser(smart_article)
    for smart_article in active_groups.keys()
], return_exceptions=True)

# Этап 3: AGENT_1 — С СЕМАФОРОМ (тяжёлая ML модель)
groups_with_changes = {sa for sa in active_groups
                       if avito_results[sa].needs_agent1}
agent1_semaphore = Semaphore(config.agent1_semaphore)  # default=3
async def limited_agent1(sa):
    async with agent1_semaphore:
        return await run_agent_1(sa)
agent1_results = await asyncio.gather(*[
    limited_agent1(sa) for sa in groups_with_changes
], return_exceptions=True)

# Этап 4: WEB_SEARCH — С СЕМАФОРОМ (Serper API + Scrapfly)
groups_need_websearch = {sa for sa in active_groups
                         if not has_web_search_data(sa)}
websearch_semaphore = Semaphore(config.websearch_semaphore)  # default=5
async def limited_websearch(sa):
    async with websearch_semaphore:
        return await run_web_search(sa)
websearch_results = await asyncio.gather(*[
    limited_websearch(sa) for sa in groups_need_websearch
], return_exceptions=True)

# Этап 5: AGENT_2 — С СЕМАФОРОМ (тяжёлая VL модель qwen-vl-72b)
agent2_semaphore = Semaphore(config.agent2_semaphore)  # default=2
async def limited_agent2(item, sa):
    async with agent2_semaphore:
        return await run_agent_2(item, sa)
for smart_article, items in active_groups.items():
    agent2_results = await asyncio.gather(*[
        limited_agent2(item, smart_article)
        for item in items
    ], return_exceptions=True)  # Ошибка структуры JSON → STOP всего batch!

    for item, result in zip(items, agent2_results):
        save_result(item, result)
```

**Важно про ошибки:**
- Ошибки на этапах 1-4: группа пропускается, остальные продолжают
- **Только невалидный JSON** от Agent 2: **ВЕСЬ batch ОСТАНАВЛИВАЕТСЯ** (для отладки промпта)
- Другие ошибки Agent 2 (timeout, API): пропускаем item, batch продолжается

---

#### Сохранение состояния

**Принцип:** Явный tracking статусов через БД. При ошибке — сохраняем прогресс. При повторном запуске — продолжаем с места остановки.

**Дедупликация eBay items:**
- Нельзя обрабатывать один и тот же eBay item дважды
- При формировании batch проверяем validation_history по ebay_item_id
- Если item уже обработан (есть decision) — пропускаем
- Это предотвращает повторную обработку при перезапуске или новом batch

**Определение "этап пройден":** По наличию данных в соответствующих таблицах (не отдельная таблица статусов).

**Пропущенные этапы (SKIPPED):** Записываем в `stage_history` со статусом SKIPPED для полной картины.

**Схема БД:**

```sql
-- Сессии (один запуск программы)
sessions (
    id              SERIAL PRIMARY KEY,
    started_at      TIMESTAMP NOT NULL,
    completed_at    TIMESTAMP NULL,
    total_items     INT NOT NULL,
    processed_items INT DEFAULT 0,
    status          VARCHAR(20) NOT NULL  -- 'RUNNING', 'COMPLETED', 'FAILED'
)

-- Статус обработки каждого артикула
article_processing (
    ebay_item_id    VARCHAR(50) PRIMARY KEY,
    session_id      INT REFERENCES sessions(id),
    current_stage   VARCHAR(20) NOT NULL,  -- enum ниже
    overall_status  VARCHAR(20) NOT NULL,  -- 'PENDING', 'IN_PROGRESS', 'COMPLETED', 'ERROR'
    error_stage     VARCHAR(20) NULL,      -- где упал
    error_message   TEXT NULL,
    retry_count     INT DEFAULT 0,
    created_at      TIMESTAMP NOT NULL,
    updated_at      TIMESTAMP NOT NULL
)

-- История прохождения этапов (для аналитики)
stage_history (
    id              SERIAL PRIMARY KEY,
    ebay_item_id    VARCHAR(50) NOT NULL,
    stage           VARCHAR(20) NOT NULL,
    status          VARCHAR(20) NOT NULL,  -- 'STARTED', 'COMPLETED', 'SKIPPED', 'ERROR'
    error_message   TEXT NULL,
    started_at      TIMESTAMP NOT NULL,
    completed_at    TIMESTAMP NULL
)
```

**Этапы (current_stage enum):**
| Этап | Описание |
|------|----------|
| `KB_CHECK` | Проверка в Knowledge Base (вызывается дважды — перед AVITO и перед WEB_SEARCH) |
| `AVITO_PARSER` | Парсинг Avito |
| `AGENT_1` | Фильтрация (Agent 1) |
| `WEB_SEARCH` | Поиск в интернете |
| `AGENT_2` | Финальный анализ (Agent 2) |
| `DECISION` | Принятие решения |
| `DONE` | Завершено |

**Важно:** `KB_CHECK` — один блок, вызывается дважды в разных точках пайплайна.

---

#### Логика работы Orchestrator

```
┌─────────────────────────────────────────────────────────────┐
│  1. Создать сессию в БД (status='RUNNING')                  │
│  2. Создать записи article_processing для всего batch       │
│     (status='PENDING', current_stage='KB_CHECK')            │
│                                                             │
│  3. Для каждого артикула последовательно:                   │
│     ├─ Проверить current_stage и overall_status             │
│     │                                                       │
│     ├─ status='COMPLETED' → пропустить (уже обработан)      │
│     │                                                       │
│     ├─ status='ERROR' или 'IN_PROGRESS' → продолжить с      │
│     │  current_stage                                        │
│     │                                                       │
│     └─ Для каждого этапа:                                   │
│        ├─ UPDATE current_stage, status='IN_PROGRESS'        │
│        ├─ Проверить наличие данных (может SKIP)             │
│        ├─ Выполнить этап                                    │
│        ├─ Успех → сохранить данные, записать в stage_history│
│        └─ Ошибка → UPDATE status='ERROR', error_message     │
│                                                             │
│  4. Все артикулы обработаны → UPDATE session status         │
└─────────────────────────────────────────────────────────────┘
```

**Пример работы при падении:**

```
Первый запуск:
  Артикул X: KB_CHECK ✓ → AVITO ✓ → AGENT1 ✓ → WEB_SEARCH ✗ (таймаут)

  article_processing после падения:
    ebay_item_id: X
    current_stage: WEB_SEARCH
    overall_status: ERROR
    error_message: "Timeout after 30s"

Второй запуск:
  Orchestrator видит: current_stage=WEB_SEARCH, status=ERROR
  → Начинает с WEB_SEARCH (не с начала!)
  → WEB_SEARCH ✓ → AGENT2 ✓ → DECISION ✓
  → UPDATE status='COMPLETED', current_stage='DONE'
```

---

#### Конфигурация Orchestrator

| Параметр | Описание |
|----------|----------|
| `max_items_per_session` | Лимит артикулов за сессию |

**Семафоры параллелизма (# Пользователь поправил kiro):**

| Параметр | Default | Описание |
|----------|---------|----------|
| `agent1_semaphore` | 3 | Параллельных вызовов Agent 1 (ML модель) |
| `websearch_semaphore` | 5 | Параллельных Web Search (Serper + Scrapfly) |
| `agent2_semaphore` | 2 | Параллельных вызовов Agent 2 (VL модель qwen-vl-72b) |

**Этапы БЕЗ семафора:**
- `KB_CHECK` — лёгкие запросы к PostgreSQL
- `AVITO_PARSER` — парсер сам управляет своей нагрузкой

Остальные параметры (retry, timeout, rate limiting) — в соответствующих блоках.

---

#### Логирование

- **Консоль:** Прогресс обработки, ошибки
- **БД:** Таблица `stage_history` + можно отдельную таблицу `logs`

---

### Формат входных данных eBay

Каждое объявление eBay приходит в следующем формате:

```python
{
    # ===== ИДЕНТИФИКАТОРЫ =====
    'id': 12345678,                    # int: ID записи в PostgreSQL
    'number': '123456789012',          # str: eBay Item ID (номер объявления)

    # ===== ОСНОВНАЯ ИНФОРМАЦИЯ =====
    'title': 'DENSO OEM Ignition Coil 90919-02239 for Toyota Camry 2.4L',
    'description': 'Genuine DENSO OEM Ignition Coil...',  # может быть очень длинным
    'condition': 'New',                # 'New', 'Used', 'Refurbished', 'For parts or not working'
    'location': 'Tokyo, Japan',        # локация продавца

    # ===== ПРОДАВЕЦ =====
    'seller': 'japan_auto_parts_store', # имя/username продавца
    'seller_id': 567,                  # ID продавца в БД

    # ===== ЦЕНЫ (float, USD) =====
    'price': 45.99,                    # Полная цена (товар + доставка до США)
    'price_without_delivery': 35.99,   # Цена только товара
    'delivery_price': 10.00,           # Стоимость доставки до США

    # ===== ITEM SPECIFICS (Dict) =====
    'item_specifics': {
        'Brand': 'DENSO',
        'Manufacturer Part Number': '90919-02239',
        'OE/OEM Part Number': '90919-02239',
        'Country/Region of Manufacture': 'Japan',
        'Placement on Vehicle': 'Front',
        'Fitment Type': 'Direct Replacement',
        'Type': 'Ignition Coil',
        'Warranty': '1 Year',
        'Interchange Part Number': '90919-02239, 9091902239',
        'Other Part Number': 'IC123',
        'UPC': '012345678901',
        # ... могут быть и другие ключи
    },

    # ===== ИЗВЛЕЧЁННЫЕ ЗНАЧЕНИЯ (обработанные) =====
    'brand_values': ['DENSO'],           # List[str]: бренды из item_specifics
    'article_values': ['90919-02239'],   # List[str]: артикулы (MPN, OEM Part Number)
    'country_region': 'Japan',           # страна производства

    # ===== ПОИСКОВЫЕ ДАННЫЕ =====
    'query': '90919-02239',              # артикул по которому нашли
    'articles': ['90919-02239', '9091902239'],  # все артикулы объявления
    'matched_articles_from_db': ['90919-02239'], # какие артикулы совпали с поиском

    # ===== ФОТО eBay (Q8) =====
    'photos': [bytes, bytes, ...]        # List[bytes]: фото как BYTEA (бинарные данные)
}
```

**Важно про цены:**
- `price` = товар + доставка до склада в США (используем в расчётах!)
- `price_without_delivery` и `delivery_price` — справочно

**Поле `condition`:** НЕ проверяем программно, доверяем данным.

**Фото eBay (Q8, Q12):**
- Формат: **BYTEA** (бинарные данные)
- Передаются готовыми вместе с остальными данными batch
- Детали скачивания не релевантны для архитектуры

---

### БЛОК 3: KB CHECK (Knowledge Base)

**Назначение:** Быстрый отказ по истории + early exit если все данные в KB + роутинг.

**Порядок в pipeline:**
```
KB CHECK → быстрый отказ? → все данные в KB?
                              │
         ┌────────────────────┴────────────────────┐
         ▼                                         ▼
    Да (early exit)                          Нет (нужен парсинг)
         │                                         │
         ▼                                         ▼
    Точка ① расчёт                           AVITO PARSER
         │
         ▼
    выгодно? → Agent 2
```

**Определение smart_article:**
```
eBay listing содержит артикулы:
  article_values: ['90919-02239']
  articles: ['90919-02239', '9091902239']
        │
        ▼
Поиск в Smart таблице (parts_info.smart)
        │
        ▼
Найдено? → Используем эту строку
           (в ней все связанные артикулы)
        │
        ▼
smart_article = ID из Smart таблицы
```

**Важно:** Один eBay listing = один smart_article = один запуск пайплайна.

**Несколько smart_articles в одном eBay listing (Q11):**
- Если eBay listing матчится с несколькими smart_articles
- Берём **первый найденный** smart_article
- Остальные игнорируются

**Если артикул НЕ найден в Smart таблице:**
- **ПРОПУСКАЕМ** артикул (не обрабатываем)
- **ЛОГИРУЕМ** ошибку с деталями (ebay_item_id, артикулы из listing)
- Артикул НЕ блокирует обработку остального batch
- Причина: без smart_article невозможно связать данные между этапами

**Что проверяет KB CHECK:**

| Проверка | Действие |
|----------|----------|
| Быстрый отказ по истории | Если reject по более низкой цене → REJECT |
| **Все данные в KB** | reference_photos + web_search_data + avito_status='ok' → **Точка ① (early exit)** |
| web_search_data в KB | Есть → пропустить Web Search; Нет → запустить |
| weight в Smart таблице | Есть → использовать; Нет → искать в Web Search |

**Важно:** KB CHECK **НЕ проверяет** avito_listings — это делает Avito Parser с кэшем.

**Условие "Все данные в KB" (D_KB_FULL):**
- `reference_photos` существуют (Agent 1 уже запускался)
- `web_search_data` существует (Web Search уже запускался)
- `avito_status = 'ok'` (достаточно оригиналов)
- Если ВСЕ условия выполнены → Точка ① → Agent 2 (пропуск Avito Parser и Agent 1)

**Быстрый отказ:**
- Ищет в истории по smart_article
- Если раньше reject по более низкой цене → сразу REJECT
- **Если быстрый отказ — Avito Parser НЕ вызывается** (экономия ресурсов)

**Полный расчёт (Точка 1):**
Когда ВСЕ данные есть в KB (reference_photos, web_search_data, weight):
- Сравниваем ebay_price с min_price_usa
- Считаем max_buy_price с delivery
- Если невыгодно → REJECT
- Если выгодно → Agent 2

**Что хранится по каждому артикулу:**
- История анализов (даты, цены, решения, причины)
- Данные из web search (цены, вес, габариты)
- Reasoning модели (полный контекст)
- Эталонные фото оригиналов (от Agent 1)
- Счётчики: avito_count, original_count

**TTL данных в KB: БЕССРОЧНО**
- Данные в KB **НЕ устаревают** автоматически по времени
- reference_photos — ВЕЧНЫЕ (не устаревают); заменяются только при пересмотре (newly_parsed > 0)
- web_search_data — ВЕЧНЫЕ (не обновляются повторно, даже если min_price_usa=null)
- **Механика обновления:** только через Avito Parser (первый раз ИЛИ newly_parsed > 0 → запуск Agent 1)

---

### БЛОК 4: AVITO PARSER

**Назначение:** Парсинг объявлений с Avito по артикулам с умным кэшированием.

**Режим работы:** BATCH — получает все артикулы сразу.

**Когда запускается:** ВСЕГДА после KB CHECK (если не было быстрого отказа). Parser сам оптимизирует через кэш.

**Ключевой принцип:** Не парсим то, что уже спарсили. Только PASSED объявления из zamer_sys.

---

#### Алгоритм работы с кэшем

```
process_articles_with_cache(articles):

1. ЗАПРОС К zamer_sys (query_zamer_sys_batch)
   ┌────────────────────────────────────────────────┐
   │ SELECT DISTINCT articulum, avito_item_id       │
   │ FROM analytics_articulum_report                │
   │ WHERE articulum = ANY($1)                      │
   │ AND final_passed = true  ← ТОЛЬКО PASSED       │
   └────────────────────────────────────────────────┘
   → Dict[articulum] → ZamerSysItems(passed=[...])

2. ЗАПРОС КЭША (get_cached_listings_batch)
   ┌────────────────────────────────────────────────┐
   │ SELECT * FROM image_scraper.listings           │
   │ WHERE articulum = ANY($1)                      │
   └────────────────────────────────────────────────┘
   → Dict[articulum] → List[Listing]

3. СРАВНЕНИЕ (для каждого артикула)
   zamer_ids = set(zamer_items.passed)
   cached_ids = {l.avito_item_id for l in cache}
   new_ids = zamer_ids - cached_ids

   **ВАЖНО:**
   - Если new_ids ≠ ∅ → парсим только НОВЫЕ объявления
   - Старые данные в кэше НЕ УДАЛЯЮТСЯ (даже если объявлений стало меньше)
   - Возвращаются ВСЕ объявления: старые из кэша + новые после парсинга
   - Смысла повторно парсить нет — данные не устаревают в рамках нашей задачи

   ┌─────────────────┐     ┌─────────────────┐
   │ new_ids = ∅     │     │ new_ids ≠ ∅     │
   │ Всё в кэше      │     │ Нужен парсинг   │
   └────────┬────────┘     └────────┬────────┘
            ↓                       ↓
   Вернуть из кэша      4. СОЗДАТЬ ЗАДАЧИ
                           TaskData(articulum, avito_item_id, status=PASSED)
                                    ↓
                        5. ОЖИДАНИЕ ПАРСИНГА
                           (wait_for_tasks_completion)
                                    ↓
                        6. ПОЛУЧИТЬ РЕЗУЛЬТАТЫ
                           (get_listings_by_avito_ids)
```

---

#### Формат результата

```python
# Вызов
result = await controller.process_articles_with_cache(
    articles=["12345678", "87654321"],
    timeout_seconds=300,
)

# Результат
{
    "12345678": ArticleResult(
        articulum="12345678",
        listings=[Listing(...), Listing(...)],  # 3 объявления
        from_cache=2,      # 2 были в кэше
        newly_parsed=1,    # 1 спарсен сейчас
        failed=0,
    ),
    "87654321": ArticleResult(
        articulum="87654321",
        listings=[Listing(...)],  # 1 объявление
        from_cache=1,      # всё из кэша
        newly_parsed=0,    # ничего нового
        failed=0,
    ),
}
```

---

#### Структура Listing

```python
class Listing:
    id: int                     # ID в БД
    avito_item_id: str          # ID объявления на Avito ("2847563921")
    articulum: str              # Артикул (smart_article)
    title: str                  # Заголовок объявления
    price: int                  # Цена в РУБЛЯХ
    description: str            # Полный текст описания
    seller_name: str            # "АвтоЗапчасти_Москва"
    characteristics: dict       # Характеристики (JSONB) {"Бренд": "Denso", ...}
    photos: List[bytes]         # Фото как BYTEA (загружаются из image_scraper.images)
    validation_status: str      # "passed" (всегда, т.к. фильтр zamer_sys)
```

---

#### Логика пересмотра

```python
# После получения результата от Avito Parser
for articulum, result in results.items():
    # Проверяем: нужен ли Agent 1?
    kb_data = get_kb_data(articulum)
    has_changes = result.newly_parsed > 0

    if has_changes:
        # Появились новые объявления → Agent 1
        # Передать ВСЕ listings в Agent 1 (старые + новые)
        agent1_result = run_agent_1(result.listings)

        # Agent 1 ЗАМЕНЯЕТ старые reference_photos на новые
        update_reference_photos(articulum, agent1_result.reference_photos)
        update_counts(articulum,
            avito_count=len(result.listings),
            original_count=agent1_result.original_count
        )
    else:
        # Ничего нового → ПРОВЕРКА КЭША (D_CACHE_OK)
        # КРИТИЧНО: проверяем avito_status и original_count!
        if kb_data.avito_status != 'ok' or kb_data.original_count < MIN_ORIGINAL_COUNT:
            # Ранее был REJECT из-за недостатка оригиналов
            # БЕЗ новых объявлений ситуация не изменится → REJECT
            reject(articulum, reason='cached_insufficient_originals')
            continue

        # Кэш валиден → использовать KB данные
        use_existing_kb_data(articulum)
```

**Проверка кэша (D_CACHE_OK):**
При `newly_parsed = 0` система проверяет кэшированные данные от предыдущего Agent 1:
- `avito_status = 'ok'` — Agent 1 ранее нашёл достаточно оригиналов
- `original_count >= 5` — минимальный порог

Если условия НЕ выполнены → **REJECT** (артикул уже был отклонён ранее, и без новых объявлений ситуация не изменится).

---

#### Интеграция с Orchestrator

**Готовый код:** `avito_data_scrape/` — существующая библиотека с кэшированием.

**Режим взаимодействия:** Асинхронный вызов
```python
result = await controller.process_articles_with_cache(
    articles=smart_articles,
    timeout_seconds=300,
)
```

**Результаты сохраняются в БД:**
- `image_scraper.listings` — данные объявлений
- Фото — в поле `photos` объекта Listing (BYTEA)

**Связь данных:**
```
articulum (из Avito) → Smart таблица → smart_article
```

**Передача данных следующему этапу:**
- Если первый раз (нет данных в KB) ИЛИ `newly_parsed > 0` → передать `result.listings` в Agent 1
- Если данные в KB есть И `newly_parsed = 0` → использовать существующие данные из KB

---

### БЛОК 5: AGENT 1 (Filter)

**Назначение:** Фильтрация объявлений Avito. Перепроверяет данные от zamer_sys (который может ошибаться) и точно определяет оригинал/подделку.

**Модель:** qwen-vl-7b (fine-tuned на Avito объявлениях)

**Режим работы:** PER-ARTICLE — один вызов на артикул, но ВСЕ объявления обрабатываются СРАЗУ ВМЕСТЕ в одном вызове.

**Когда запускается:**
- При первой обработке артикула (нет данных в KB)
- При пересмотре (`newly_parsed > 0` от Avito Parser)

---

#### Входные данные

**От Avito Parser:** `ArticleResult`
```python
ArticleResult:
    articulum: str                # smart_article
    listings: List[Listing]       # все объявления (кэш + новые)
    from_cache: int
    newly_parsed: int
    failed: int
```

**Каждое объявление:** `Listing` (см. структуру выше в "Структура Listing")

**Фото:** Хранятся в ОТДЕЛЬНОЙ таблице `image_scraper.images`, но в объект Listing загружаются как `photos: List[bytes]`
```python
Image:
    listing_id: int               # FK → Listing.id
    image_order: int              # 1, 2, 3... (порядок НЕ важен для нас)
    image_data: bytes             # BYTEA (сами фото)
    image_hash: str               # SHA256 (для дедупликации)
    file_size: int
```

**Загрузка фото:** Отдельный запрос к таблице images по listing_id.

---

#### Лимиты и ограничения

| Параметр | Значение | Описание |
|----------|----------|----------|
| `max_images_per_listing` | 5 | Максимум фото с одного объявления (берём первые 5) |
| `max_images_total` | 100 | Максимум фото за один вызов модели |
| `max_listings` | 200 | Максимум объявлений на входе |
| `timeout_seconds` | 300 | Таймаут (5 минут) |

**Порядок обработки объявлений:** РАНДОМНЫЙ (не по дате, не по цене).

**Если лимит изображений достигнут:**
1. Обрабатываем сколько можем (до лимита)
2. Остальные объявления → статус "не обработанные"
3. **Важно:** Такое только когда УЖЕ нашли достаточно оригиналов (≥ min_original_count)
4. При следующем запуске (newly_parsed > 0) — необработанные будут обработаны

---

#### Что делает Agent 1

1. **Классифицирует каждое объявление:** оригинал/подделка, новое/б/у
2. **Определяет дубликаты** (многоуровневая проверка)
3. **Выбирает reference_photos** (эталонные фото оригиналов)
4. **Вычисляет min_price_avito** (в рублях)
5. **Подсчитывает original_count** (уникальных оригиналов после дедупликации)

**Важно:** Конвертация RUB → USD происходит **ПОСЛЕ** Agent 1, механически.

---

#### Критерии определения оригинала

**OEM (пропускаем):**
- Упаковка/маркировка производителя или OEM-поставщика
- Деталь без упаковки но с видимыми признаками оригинала
- ОБЯЗАТЕЛЬНО новое состояние

**Примеры OEM брендов:**
- Авто: Toyota, Mercedes-Benz, BMW, Audi, Porsche, Ferrari, Land Rover, Volvo...
- Мото/снегоходы: Yamaha, Kawasaki, Can-Am, Polaris, Sea-Doo, Arctic Cat...
- Морские: Mercury, Quicksilver, Yamaha Marine, Volvo Penta, Evinrude...
- Поставщики: Bosch, Denso, Continental, ZF, Valeo, Aisin, Mahle, Hella, Brembo, NGK, SKF, BorgWarner...

**FAKE (отклоняем):**
- Маркетинговое фото: белый/студийный фон + рекламный текст = ПОДОЗРИТЕЛЬНО
- Refurbished / Remanufactured / Used = Б/У = FAKE
- На фото ДРУГАЯ запчасть (не соответствует названию) = FAKE
- Безымянная/белая коробка без логотипа
- Aftermarket = копия
- Дефекты: плохая покраска, трещины
- Аномально низкая цена (относительно других оригиналов) — модель сама определяет

**Без коробки:** Смотрим название, описание и саму запчасть. Если явно указано что оригинал и визуально соответствует — OK.

**Б/У и восстановленное:** НЕ МОЖЕТ пройти фильтр. Только новое.

**Нет серой зоны:** Только binary — is_original: true/false.

---

#### Определение дубликатов (многоуровневое)

**Уровень 1: По image_hash (SHA256)** — быстрая проверка
- Одинаковый хеш фото = точный дубликат
- Выполняется ДО вызова модели (программно)

**Уровень 2: Визуально моделью**
- Похожие фото (но не идентичные) = дубликат
- Украденные фото разных продавцов

**Уровень 3: По продавцу**
- Один продавец + один артикул = автоматически дубликаты
- Берём только ОДНО объявление от продавца

**Уровень 4: По тексту**
- Очень похожее описание = подозрение на дубликат

**Влияние дубликатов:**
- Дубликаты НЕ учитываются в `original_count`
- `original_count` = количество УНИКАЛЬНЫХ оригиналов (после дедупликации)
- Пример: 10 объявлений, 2 группы дубликатов по 3 → `original_count` = 2

---

#### Два счётчика

```
avito_count    — сколько объявлений вернул Avito Parser (все passed)
original_count — уникальных оригиналов ПОСЛЕ дедупликации (≤ avito_count)

Пример:
  Avito Parser: 10 объявлений (avito_count = 10)
  Agent 1 нашёл:
    - 6 оригиналов
    - 4 подделки
    - Из 6 оригиналов: 2 группы дубликатов по 3

  original_count = 2 (не 6!)

  Если original_count < 5 → REJECT "мало оригиналов"
```

---

#### Вычисление min_price_avito

**Источник:** ВСЕ оригиналы (включая дубликаты с разными ценами)

**Логика:**
- Берём минимальную цену из всех оригинальных объявлений
- Если у дубликатов разные цены — берём минимальную
- Аномально низкая цена = признак не оригинала (модель отфильтрует)

**Конфигурация:**
- `price_strategy`: "min" (по умолчанию) или "median"
- При "median" — берём медиану вместо минимума

---

#### Выбор reference_photos

**Источник:** ТОЛЬКО из оригиналов (можно из разных объявлений)

**Количество:**
- `min_reference_photos`: 1 (конфиг)
- `max_reference_photos`: 10 (конфиг)
- Если только 2 хороших фото — берём 2

**Критерии выбора:**
- Видно конструктив запчасти (хорошо сфотографировано)
- Фото запчасти — приоритет
- Коробка с видимой запчастью — отлично
- Фото запчасти + коробка — идеально
- Комбинация разных ракурсов

**Как модель указывает фото:**
```json
{
  "reference_photos": [
    {"listing_id": 123, "image_order": 1},
    {"listing_id": 123, "image_order": 3},
    {"listing_id": 456, "image_order": 2}
  ]
}
```
→ Мы берём bytes из таблицы images по listing_id + image_order.

**Хранение:**
- Формат: **BYTEA** в PostgreSQL
- Сохраняем из какого объявления (listing_id)
- При пересмотре: **ЗАМЕНЯЮТСЯ** на новые (старые удаляются)

---

#### Формат ответа модели (JSON)

**Обязательные поля:**
```json
{
  "listings": [
    {
      "avito_item_id": "123456",
      "is_original": true,
      "is_new": true,
      "reason": "OEM упаковка Denso, маркировка соответствует",
      "duplicate_of": null
    },
    {
      "avito_item_id": "789012",
      "is_original": false,
      "is_new": false,
      "reason": "Aftermarket, белая коробка без логотипа",
      "duplicate_of": null
    },
    {
      "avito_item_id": "345678",
      "is_original": true,
      "is_new": true,
      "reason": "OEM Toyota",
      "duplicate_of": "123456"
    }
  ],
  "reference_photos": [
    {"listing_id": 123, "image_order": 1},
    {"listing_id": 123, "image_order": 3}
  ],
  "min_price_rub": 1500
}
```

**Обработка ошибок:**
- Невалидный JSON = **REJECT** (reject_type: `model_error`)
- Сырой ответ модели **СОХРАНЯЕТСЯ** в БД для отладки
- Исправления потом НЕ вносятся

---

#### Выходные данные

```python
class Agent1Result:
    # Счётчики
    original_count: int               # уникальных оригиналов (после дедупликации)
    processed_count: int              # сколько объявлений обработали
    duplicate_groups_count: int       # сколько групп дубликатов найдено

    # Детали по каждому объявлению
    listings_details: List[dict]      # [{avito_item_id, is_original, is_new, reason, duplicate_of}]

    # Reference photos
    reference_photos: List[bytes]     # эталонные фото (BYTEA)
    reference_photos_meta: List[dict] # [{listing_id, image_order}]

    # Цена
    min_price_avito_rub: Decimal      # минимальная цена в РУБЛЯХ

    # Для отладки
    model_response_raw: str           # сырой JSON ответ модели
    processing_time_ms: int           # время обработки
```

---

#### Условия STOP

| Условие | Действие | reject_type |
|---------|----------|-------------|
| 0 объявлений от Parser | REJECT сразу | `no_avito_listings` |
| original_count = 0 | REJECT | `no_originals` |
| original_count < min_original_count | REJECT | `insufficient_originals` |
| Невалидный JSON от модели | REJECT | `model_error` |

---

#### Поведение при пересмотре

```
День 1:
  Avito Parser → 3 объявления
  Agent 1 → 2 оригинала (после дедупликации) → REJECT "мало оригиналов"

  Сохранено:
    avito_count = 3
    original_count = 2
    avito_status = 'insufficient_originals'

День 7:
  Avito Parser → newly_parsed = 4 (новые объявления!)
  Avito Parser → всего 7 объявлений (3 из кэша + 4 новых)

  Agent 1 получает ВСЕ 7 объявлений
  Agent 1 → 6 оригиналов → после дедупликации = 5 уникальных → OK!

  Обновлено:
    avito_count = 7
    original_count = 5
    avito_status = 'ok'
    reference_photos → ЗАМЕНЕНЫ на новые
```

---

#### Edge Cases

| Сценарий | Результат |
|----------|-----------|
| 0 объявлений от Parser | REJECT сразу, reject_type: `no_avito_listings` |
| 1 объявление (оригинал) | REJECT если min_original_count > 1 |
| Все объявления — подделки | REJECT, reject_type: `no_originals` |
| Все 10 от одного продавца | Все дубликаты → original_count = 1 → REJECT |
| 200+ объявлений | Обрабатываем до лимита, остальные "не обработанные" |

---

#### Сохранение в БД

**Что сохраняется после Agent 1:**
- `smart_article` — идентификатор
- `avito_count` — всего объявлений на входе
- `processed_count` — сколько обработали (может быть < avito_count)
- `original_count` — уникальных оригиналов (после дедупликации)
- `duplicate_groups_count` — сколько групп дубликатов
- `min_price_avito_rub` — минимальная цена
- `avito_status` — 'ok' | 'insufficient_originals' | 'no_originals' | 'model_error'
- `listings_details` — JSONB с результатом по каждому объявлению
- `model_response_raw` — сырой ответ модели (для отладки)
- `processing_time_ms` — время обработки
- `created_at` — время

**Reference photos** — в отдельной таблице (см. Схема БД Knowledge Base).

---

#### Конфигурация Agent 1

```yaml
agent1:
  # Лимиты
  max_images_per_listing: 5       # фото с одного объявления
  max_images_total: 100           # всего фото за вызов
  max_listings: 200               # максимум объявлений

  # Оригиналы
  min_original_count: 5           # минимум для OK

  # Reference photos
  min_reference_photos: 1
  max_reference_photos: 10

  # Цена
  price_strategy: "min"           # "min" или "median"

  # Таймауты
  timeout_seconds: 300            # 5 минут
```

---

#### Связь с другими блоками

- **Agent 2:** НЕ перепроверяет оригинальность Avito объявлений. Доверяет Agent 1.
- **Invalid_listings:** НЕ используются далее в пайплайне
- **Seller Reputation:** Не отправляем данные об Avito продавцах (не eBay)

---

### БЛОК 6: ECONOMICS CALCULATOR + ИНСТРУКЦИЯ

**Назначение:** Расчёт экономики импорта + инструкция для Agent 2.

**Две составляющие доставки:**
```
ebay_price = цена товара + доставка до США (уже включена в price)
delivery_to_russia = weight × $18/кг

Полные издержки = ebay_price + delivery_to_russia
```

**Базовая формула:**
```
Издержки = ebay_price + delivery_to_russia
Доход = min_price_avito (в USD после конвертации)
Маржа = Доход - Издержки

required_margin = MAX(min_price_avito × 10%, $20)
max_buy_price = min_price_avito - delivery_to_russia - required_margin
delivery_to_russia = weight × $18/кг
```

**Важно:** `ebay_price` — это поле `price_with_delivery` из eBay (уже с доставкой до склада в США).

**4 точки проверки:**

| Точка | Когда | Что проверяет | Условие STOP |
|-------|-------|---------------|--------------|
| **① Early Exit** | После KB Check (до Avito Parser) | Полный расчёт если ВСЕ данные в KB | ebay_price > max_buy_price → REJECT, иначе → Agent 2 |
| **② После Agent 1** | После Agent 1 | Предварительный (delivery=0) | ebay_price > max_buy_price |
| **③ После Web Search** | После Web Search | Сравнение с США | ebay_price ≥ min_price_usa |
| **④ В Agent 2** | В Agent 2 | Финальный анализ (reasoning) | Часть reasoning, не отдельный вызов |

**Когда пропускается:**
- Точка 1: если данных нет в KB (нет reference_photos ИЛИ нет web_search_data ИЛИ avito_status≠'ok')
- Точка 2: если пошли через early exit (Точка 1)
- Точка 3: если web_search_data уже был в KB

**Если min_price_usa НЕ найден (Q5):**
- Web Search может не найти цену в США (редкая запчасть)
- **Точка 3 ПРОПУСКАЕТСЯ** — переходим сразу к Agent 2
- Agent 2 сделает финальный анализ без сравнения с USA
- Обоснование: если нет данных о США — товар специфичный, сравнение неуместно

**Точка 4 — инструкция для Agent 2:**
Agent 2 получает инструкцию по экономическому расчёту и сам анализирует в рамках reasoning (не tool call).

**Валюта:** Все расчёты в USD.

---

#### Конвертация валют (Exchange API)

**Назначение:** Конвертация всех валют в USD для единых расчётов.

**Когда используется:**
1. **RUB → USD:** После Agent 1 (min_price_avito_rub → min_price_avito_usd)
2. **EUR/GBP/CAD/etc → USD:** В Web Search при парсинге цен с разных сайтов

**API:** https://github.com/fawazahmed0/exchange-api (бесплатно, без лимитов)

**URL запроса:**
```
Основной: https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json
Fallback: https://latest.currency-api.pages.dev/v1/currencies/usd.json
```

**Формат ответа:**
```json
{
  "date": "2025-12-15",
  "usd": {
    "eur": 0.85178621,
    "gbp": 0.74802547,
    "cad": 1.37637904,
    "aud": 1.52,
    "jpy": 149.5,
    "rub": 99.58029707
  }
}
```

**Формула конвертации:**
```python
# API возвращает: 1 USD = X единиц валюты
# Пример: 1 USD = 0.85 EUR, 1 USD = 100 RUB

rate = api_response["usd"][currency.lower()]
price_usd = price_original / rate

# Примеры:
# 85 EUR → 85 / 0.85 = 100 USD
# 10000 RUB → 10000 / 100 = 100 USD
```

**Кэширование:**
- Курс запрашивается **ОДИН РАЗ на batch**
- Кэшируется в памяти на время обработки batch
- Следующий batch — новый запрос

**Поддерживаемые валюты:**
- USD (не конвертируем)
- EUR, GBP, CAD, AUD, JPY
- RUB (для Avito цен)
- И другие основные валюты

**Обработка ошибок:**
- При ошибке основного URL → fallback URL
- Неизвестная валюта → пропускаем эту цену
- API недоступен → batch останавливается с ошибкой

---

### БЛОК 7: WEB SEARCH

**Назначение:** Поиск данных в интернете — цены США, вес, объём.

**Режим работы:** PER-ARTICLE (можно параллельно, семафор ограничивает).

**Когда запускается:** Если нет web_search_data в KB (первый поиск для данного smart_article).

**ВАЖНО:** Если web_search_data существует с `min_price_usa: null` — повторный поиск НЕ выполняется. Если цена не была найдена ранее, вероятнее всего не найдётся и сейчас.

---

#### Инструменты

| Инструмент | Назначение | API Key |
|------------|------------|---------|
| **Serper.dev** | Google Search API — поиск URL | Из конфига |
| **Scrapfly** | Web scraping + AI extraction | Из конфига |

> **Exchange API** (курсы валют) описан в **БЛОК 6 (Economics)**.

**Важно:** Мы НЕ используем свою AI модель в Web Search. Scrapfly использует свою модель внутри за один API вызов.

---

#### Что ищет

1. **min_price_usa** — минимальная цена OEM/оригинала в США (USD)
2. **weight** — вес запчасти в кг (если нет в Smart таблице)
3. **volume** — объём в см³ (если нет в Smart таблице)

**Приоритет для weight и volume:**
```
1. Smart таблица (внешняя БД) — ПРИОРИТЕТНЕЕ ВСЕГО
2. Web Search (среднее из найденных)
3. Visual (Agent 2 определяет по фото) — fallback
```

**Важно:** Если weight/volume есть в Smart — запрос по весу/объёму НЕ делаем.

---

#### Алгоритм работы

```
WEB_SEARCH(article, smart_article):

1. ПРОВЕРКА Smart таблицы:
   ├─ weight в Smart? → weight_from_smart = Smart.weight
   ├─ volume в Smart? → volume_from_smart = Smart.volume
   └─ need_weight_search = (weight отсутствует ИЛИ volume отсутствует)

2. SERPER: Запрос по ЦЕНЕ
   query = config.search_queries.price  # '"{article}" OEM price buy in usa'
   price_results = serper.search(query, num=config.results_per_query)

   При ошибке Serper:
     retry до config.serper_retry_count раз
     логировать каждую попытку

3. SERPER: Запрос по ВЕСУ/ОБЪЁМУ (если нужно)
   if need_weight_search:
       query = config.search_queries.weight  # '"{article}" weight'
       weight_results = serper.search(query, num=config.results_per_query)
   else:
       weight_results = []

4. MERGE URLs:
   all_urls = unique(price_results + weight_results)

   # Приоритетные сайты ПЕРВЫМИ (из конфига)
   priority_urls = [u for u in all_urls if domain(u) in config.priority_sites]
   other_urls = [u for u in all_urls if domain(u) not in config.priority_sites]
   ordered_urls = priority_urls + other_urls

   urls_to_scrape = ordered_urls[:config.max_pages_to_scrape]

5. SCRAPE (параллельно, семафор = config.websearch_semaphore):  # Пользователь поправил kiro
   for url in urls_to_scrape:
       # Определяем prompt в зависимости от источника запроса
       if url from price_results:
           prompt = config.extraction_prompts.price
       else:
           prompt = config.extraction_prompts.weight

       result = scrapfly.scrape(url, extraction_prompt=prompt)

       # Обработка ошибок Scrapfly
       if result.error == "OUT_OF_CAPACITY":
           # Бесконечно ждём, интервал 10 сек, логируем каждую попытку
           while True:
               log("Scrapfly перегрузка, ждём 10 сек...")
               sleep(10)
               result = scrapfly.scrape(url, extraction_prompt=prompt)
               if result.error != "OUT_OF_CAPACITY":
                   break

       if result.error or result.invalid_json:
           log_error(url, result.error, result.raw_response)
           continue

       # Валидация цены
       if result.price:
           if result.currency is None or result.currency not in SUPPORTED_CURRENCIES:
               log("Неизвестная валюта, пропускаем цену")
               continue

           # Конвертация в USD (запрос курса перед КАЖДОЙ конвертацией)
           if result.currency != "USD":
               rate = exchange_api.get_rate(result.currency)
               result.price_usd = result.price / rate
           else:
               result.price_usd = result.price

           # Проверка OEM критериев
           if result.is_oem and result.in_stock != False and result.condition == "new":
               prices.append({
                   "price": result.price_usd,
                   "source": url,
                   "brand": result.brand,
                   "is_oem": result.is_oem,
                   "in_stock": result.in_stock
               })

       # Вес берём попутно если найдём
       if result.weight_kg:
           weights.append(result.weight_kg)
       if result.volume_cm3:
           volumes.append(result.volume_cm3)

6. AGGREGATE:
   # Цена — минимум из валидных
   min_price_usa = min(p["price"] for p in prices) if prices else None
   min_price_source = next(p["source"] for p in prices if p["price"] == min_price_usa)

   # Вес — приоритет Smart, иначе среднее из Web
   if weight_from_smart:
       weight = weight_from_smart
       weight_source = "smart"
   elif weights:
       weight = average(weights)
       weight_source = "web_average"
   else:
       weight = None
       weight_source = None

   # Объём — аналогично
   if volume_from_smart:
       volume = volume_from_smart
       volume_source = "smart"
   elif volumes:
       volume = average(volumes)
       volume_source = "web_average"
   else:
       volume = None
       volume_source = None

7. SAVE to web_search_data table
   # Сохраняем даже если ничего не найдено (search_completed: true)
```

---

#### Поисковые запросы (конфиг)

**По умолчанию:**
```yaml
search_queries:
  price: '"{article}" OEM price buy in usa'
  weight: '"{article}" weight'
```

**Логическое разделение:** Запросы разделены, чтобы давать разные extraction prompts в зависимости от источника URL.

---

#### Extraction Prompts

**Prompt для ЦЕНЫ** (URL из запроса по цене):
```
Goal: Find the price of an OEM/genuine auto part.

Extract from this page:
1. price - the selling price (number only, no currency symbol)
2. currency - detected currency code (USD, EUR, GBP, CAD, AUD, JPY)
3. is_oem - true if this is OEM/genuine/original part (look for: OEM, genuine, original, or brand names)
4. brand - manufacturer name
5. condition - "new", "used", or "refurbished" (default: "new" if not specified)
6. in_stock - true/false/null (null if no stock information found)

Article number: {article}
This part MUST match the article number above (ignore case, ignore dashes/spaces).

Return JSON: {"price": number, "currency": "USD"|"EUR"|..., "is_oem": bool, "brand": string, "condition": string, "in_stock": bool|null}

If no matching product found, return: {"error": "no_match"}
If multiple prices shown, return the actual selling price for NEW OEM part.
Currency symbols: $ = USD, € = EUR, £ = GBP, C$ = CAD, A$ = AUD, ¥ = JPY
```

**Prompt для ВЕСА/ОБЪЁМА** (URL из запроса по весу):
```
Goal: Find shipping weight and volume of an auto part.

Extract from this page:
1. weight_kg - shipping weight in kilograms (convert from lbs: lbs × 0.453592)
2. length_cm - length in centimeters (convert from inches: in × 2.54)
3. width_cm - width in centimeters
4. height_cm - height in centimeters
5. volume_cm3 - volume if directly specified, OR calculate from dimensions

Article number: {article}
This part MUST match the article number above.

Return JSON: {
  "weight_kg": number|null,
  "length_cm": number|null,
  "width_cm": number|null,
  "height_cm": number|null,
  "volume_cm3": number|null
}

If dimensions found but not volume, calculate: volume = length × width × height
If weight in pounds, convert to kg. If dimensions in inches, convert to cm.
```

---

#### Нормализация артикула

**Алгоритм сравнения:**
```python
def normalize_article(article: str) -> str:
    """Удаляем все кроме букв и цифр, приводим к верхнему регистру."""
    return re.sub(r'[^a-zA-Z0-9]', '', article).upper()

# Примеры:
# "90919-02239"  → "9091902239"
# "90919 02239"  → "9091902239"
# "K20TT"        → "K20TT"
# "k-20-tt"      → "K20TT"
```

**Используется:** При проверке совпадения артикула на странице (Scrapfly делает это внутри).

---

#### Приоритетные сайты

**Логика:** Если URL из приоритетного сайта попадается в выдаче Serper — скрейпим его ПЕРВЫМ.

**Порядок обработки:**
```
Serper вернул 10 URL:
  1. somesite.com
  2. othersite.com
  3. rockauto.com     ← приоритетный
  4. randomshop.com
  5. amazon.com       ← приоритетный
  ...

max_pages_to_scrape = 5

Порядок скрейпинга:
  1. rockauto.com (приоритетный)
  2. amazon.com (приоритетный)
  3. somesite.com
  4. othersite.com
  5. randomshop.com
```

**Список приоритетных сайтов:** Указывается в конфиге (заполняется позже).

**Конвертация валют:** См. БЛОК 6 (Economics) — Exchange API.

---

#### Определение OEM/оригинала

**Критерии (проверяет Scrapfly):**

| Критерий | Описание |
|----------|----------|
| **Артикул совпадает** | Нормализованный артикул должен быть на странице |
| **Ключевые слова** | "OEM", "genuine", "original" |
| **Бренд** | Название OEM бренда (Denso, Bosch, Toyota...) |
| **Состояние** | Только "new" (по умолчанию если не указано) |
| **В наличии** | `in_stock: true` или `null` (отсутствие информации ≠ "нет в наличии") |

**Условия пропуска цены:**
- `is_oem: false` — не OEM
- `in_stock: false` — явно указано "нет в наличии"
- `condition != "new"` — б/у или восстановленное
- `currency: null` или неизвестная валюта

---

#### Лимиты и таймауты

| Параметр | Значение | Описание |
|----------|----------|----------|
| `results_per_query` | 10 | Результатов от Serper за запрос |
| `max_pages_to_scrape` | 5 | Максимум страниц для скрейпинга |
| `page_timeout_seconds` | 180 | Таймаут на одну страницу (3 мин) |
| `total_timeout_seconds` | 600 | Общий таймаут на артикул (10 мин) |
| ~~`parallel_semaphore`~~ | — | ~~Удалено~~ → используй `websearch_semaphore` из Orchestrator |
| `serper_retry_count` | 3 | Retry при ошибке Serper |
| `scrapfly_wait_interval` | 10 | Секунд между retry при перегрузке |

**Все параметры указываются в конфиге.**

---

#### Обработка ошибок

| Ситуация | Действие |
|----------|----------|
| **Serper не нашёл результаты** | Логируем, сохраняем `search_completed: true`, `min_price_usa: null` |
| **Serper ошибка** | Retry до `serper_retry_count` раз |
| **Scrapfly не смог загрузить страницу** | Логируем ошибку, пропускаем страницу (НЕ retry) |
| **Scrapfly перегрузка (OUT_OF_CAPACITY)** | Бесконечно ждём с интервалом 10 сек, логируем каждую попытку |
| **Scrapfly невалидный JSON** | Логируем raw response, пропускаем страницу |
| **Цена не найдена** | Сохраняем `min_price_usa: null`, НЕ отклоняем артикул |
| **Weight не найден** | Сохраняем `weight: null`, НЕ отклоняем (Agent 2 определит визуально) |
| **Общий таймаут** | Сохраняем что успели, `search_completed: false` |

**Важно:** Web Search НИКОГДА не отклоняет артикул. Только собирает данные.

---

#### Дедупликация URL

**Правило:** Если один URL появился в обоих запросах (по цене и по весу):
- Скрейпим **ОДИН раз** с prompt для цены
- Вес берём **попутно** если найдём на странице

---

#### Выходные данные

```python
class WebSearchResult:
    # Цена
    min_price_usa: Optional[Decimal]       # минимальная цена OEM в USD
    min_price_source: Optional[str]        # URL источника
    min_price_brand: Optional[str]         # бренд

    all_prices: List[dict]                 # все найденные валидные цены
    # [{price, source, brand, is_oem, in_stock}, ...]

    # Вес
    weight_kg: Optional[Decimal]           # вес в кг
    weight_source: Optional[str]           # 'smart' | 'web_average'
    weight_values: Optional[List[Decimal]] # все найденные значения (для отладки)

    # Объём
    volume_cm3: Optional[Decimal]          # объём в см³
    volume_source: Optional[str]           # 'smart' | 'web_average'

    # Габариты (если найдены)
    dimensions: Optional[dict]             # {length_cm, width_cm, height_cm}

    # Мета
    search_completed: bool                 # завершился ли поиск полностью
    queries_executed: int                  # сколько запросов к Serper
    pages_scraped: int                     # сколько страниц скрейпили
    pages_failed: int                      # сколько страниц с ошибками
    total_time_ms: int                     # общее время
    errors: List[dict]                     # [{url, error, raw_response}, ...]

    created_at: datetime
```

---

#### Формат сохранения в БД

**Таблица `web_search_data`:**

```json
{
  "smart_article": "90919-02239",

  "min_price_usa": 45.00,
  "min_price_source": "https://www.rockauto.com/...",
  "min_price_brand": "Denso",

  "all_prices": [
    {
      "price": 45.00,
      "source": "rockauto.com",
      "is_oem": true,
      "brand": "Denso",
      "in_stock": true
    },
    {
      "price": 52.00,
      "source": "amazon.com",
      "is_oem": true,
      "brand": "Denso",
      "in_stock": true
    }
  ],

  "weight_kg": 0.85,
  "weight_source": "web_average",
  "weight_values": [0.8, 0.9],

  "volume_cm3": 250.0,
  "volume_source": "smart",

  "dimensions": {
    "length_cm": 10,
    "width_cm": 5,
    "height_cm": 5
  },

  "search_meta": {
    "search_completed": true,
    "queries_executed": 2,
    "pages_scraped": 5,
    "pages_failed": 1,
    "total_time_ms": 45000,
    "errors": [
      {"url": "https://...", "error": "timeout", "raw_response": null}
    ]
  },

  "created_at": "2024-12-15T10:30:00Z"
}
```

**Примечание:** Структура не окончательная, возможны правки.

---

#### Формат при "ничего не найдено"

```json
{
  "smart_article": "90919-02239",

  "min_price_usa": null,
  "min_price_source": null,
  "min_price_brand": null,
  "all_prices": [],

  "weight_kg": null,
  "weight_source": null,

  "volume_cm3": null,
  "volume_source": null,

  "dimensions": null,

  "search_meta": {
    "search_completed": true,
    "queries_executed": 2,
    "pages_scraped": 5,
    "pages_failed": 0,
    "total_time_ms": 30000,
    "errors": []
  },

  "created_at": "2024-12-15T10:30:00Z"
}
```

**Важно:** Сохраняем запись даже если ничего не нашли (`search_completed: true`).

---

#### Использование объёма в доставке

**Объём учитывается при расчёте стоимости доставки:**
- Формула расчёта объёмного веса → в конфиге Economics
- Пока не обговариваем детали формулы
- Приоритет: Smart таблица → Web Search

---

#### Edge Cases

| Сценарий | Результат |
|----------|-----------|
| 0 результатов от Serper | `search_completed: true`, `min_price_usa: null` |
| Все страницы с ошибками | `pages_scraped: 0`, `pages_failed: N`, сохраняем ошибки |
| Все цены не-OEM | `min_price_usa: null`, `all_prices: []` |
| Все цены не в наличии | `min_price_usa: null` (пропускаем цены с `in_stock: false`) |
| Weight в Smart + Web | Используем Smart (приоритетнее) |
| Разный weight на разных сайтах | Берём **среднее** |
| Volume только через габариты | Вычисляем: `length × width × height` |
| Общий таймаут превышен | `search_completed: false`, сохраняем что успели |

---

#### Связь с другими блоками

**KB CHECK:**
- Проверяет наличие web_search_data
- Если web_search_data существует (любая) → пропускаем Web Search (даже если `min_price_usa: null`)
- Если web_search_data НЕТ → запускаем Web Search
- Проверяет weight/volume в Smart таблице → если есть, Web Search не ищет

**Economics (Точка 3):**
- Получает `min_price_usa` для сравнения с ebay_price
- Если `min_price_usa: null` → Точка 3 ПРОПУСКАЕТСЯ

**Agent 2:**
- Получает weight из web_search_data
- Перепроверяет weight визуально (если source = 'web')
- Может переопределить weight на основе визуальной оценки

---

#### Конфигурация Web Search

```yaml
web_search:
  # Serper
  serper_api_key: "..."  # из секретов
  search_queries:
    price: '"{article}" OEM price buy in usa'
    weight: '"{article}" weight'
  results_per_query: 10
  serper_retry_count: 3

  # Scrapfly
  scrapfly_api_key: "..."  # из секретов
  max_pages_to_scrape: 5
  page_timeout_seconds: 180
  scrapfly_wait_interval: 10  # секунд между retry при перегрузке

  # Extraction prompts (можно в отдельном файле)
  extraction_prompts:
    price: |
      Goal: Find the price of an OEM/genuine auto part.
      ...
    weight: |
      Goal: Find shipping weight and volume of an auto part.
      ...

  # Общее
  total_timeout_seconds: 600
  # parallel_semaphore: 5  # УДАЛЕНО — используется config.websearch_semaphore из Orchestrator

  # Приоритетные сайты
  priority_sites:
    - rockauto.com
    - amazon.com
    - partzilla.com
    - boats.net
    # ... заполняется позже

  # Валюты
  supported_currencies:
    - USD
    - EUR
    - GBP
    - CAD
    - AUD
    - JPY

  # Exchange API
  exchange_api:
    primary_url: "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"
    fallback_url: "https://latest.currency-api.pages.dev/v1/currencies/usd.json"
```

---

#### TTL данных

**web_search_data: ВЕЧНЫЙ**
- Данные НЕ устаревают автоматически
- НЕ обновляются повторно никогда (включая случай `min_price_usa: null` — если не нашли раньше, искать снова бессмысленно)
- Ручное обновление — вне скоупа текущей системы

---

### БЛОК 8: AGENT 2 (Main Brain)

**Назначение:** Финальный анализ и принятие решения по покупке товара с eBay.

**Модель:** qwen-vl-72b (multimodal, vision-language)

**Режим работы:** PER-ARTICLE — один eBay item = один вызов модели.

**Когда запускается:** После всех предварительных проверок (Точки 1-3 Economics).

**Timeout:** 5 минут (300 секунд)

**При ошибке (невалидный JSON, timeout):** Весь batch останавливается + логирование.

---

#### Формат взаимодействия с моделью

**Структура запроса:**
- Один system prompt + один user message со всеми данными
- Фото передаются как **Base64** inline в prompt
- **Лимита на количество фото НЕТ** — передаём все

**Порядок фото в prompt:**
1. Сначала фото eBay объявления (с пометкой "eBay photos")
2. Потом reference_photos (с пометкой "Reference photos — эталоны оригинала")

**Tools НЕ используются:**
- Все данные (экономика, weight) передаются предрассчитанными
- Модель сама пересчитывает если нужно (даём формулу в prompt)

**История НЕ передаётся в Agent 2:**
- История сохраняется в БД
- Но Agent 2 её не видит (не используется в анализе)

---

#### Входные данные (передаются в prompt)

**Данные eBay объявления (всё):**
```
- ebay_item_id: ID объявления
- title: заголовок
- description: полное описание
- condition: состояние (New, Used, etc.)
- seller_name: имя продавца
- seller_location: локация продавца
- ebay_price: цена в USD (включая доставку до США)
- item_specifics: все характеристики (Brand, MPN, Country, etc.)
- photos: все фото объявления (Base64)
```

**Эталонные фото:**
```
- reference_photos: все эталонные фото от Agent 1 (Base64)
```

**Экономические данные (предрассчитаны):**
```
- min_price_avito_usd: минимальная цена оригинала на Avito (USD)
- max_buy_price: максимальная цена покупки (USD)
- weight_kg: вес в кг (источник: Smart/Web Search)
- weight_source: откуда вес ('smart' | 'web_average')
- volume_cm3: объём в см³ (если есть)
- delivery_to_russia: стоимость доставки в РФ (USD)
- required_margin: требуемая маржа (USD)
- min_price_usa: минимальная цена в США (USD) или null
```

**Формула для пересчёта (в prompt):**
```
delivery_to_russia = weight_kg × {delivery_rate_per_kg} USD
required_margin = MAX(min_price_avito × {margin_percent}, {margin_min_usd})
max_buy_price = min_price_avito - delivery_to_russia - required_margin

Параметры из конфига:
- delivery_rate_per_kg: $18/кг (по умолчанию)
- margin_percent: 10% (по умолчанию)
- margin_min_usd: $20 (по умолчанию)
```

**Курс USD/RUB:** Получается из Exchange API (см. БЛОК 6 Economics), НЕ из конфига.

---

#### Порядок анализа Agent 2

**ВАЖНО:** Модель должна следовать строгому порядку:

```
1. ОЦЕНКА ВЕСА (визуально)
   ├─ Посмотреть на фото eBay
   ├─ Оценить вес визуально
   ├─ Сравнить с предоставленным weight_kg
   └─ Если не согласен → указать свою оценку + причину

2. ПЕРЕСЧЁТ ЭКОНОМИКИ (если weight изменён)
   ├─ Пересчитать delivery_to_russia с новым весом
   ├─ Пересчитать max_buy_price
   └─ Использовать пересчитанные значения далее

3. ПРОВЕРКА ОРИГИНАЛЬНОСТИ
   ├─ Сравнить фото eBay с эталонами
   ├─ Проверить маркировку, упаковку, качество
   ├─ Определить: оригинал / подделка / непонятно

4. ПРОВЕРКА КОМПЛЕКТНОСТИ
   ├─ Все ли детали комплекта на фото?
   └─ Если набор (4 свечи) — видно все 4?

5. ПРИНЯТИЕ РЕШЕНИЯ
   ├─ buy: оригинал + экономика выгодна
   ├─ reject: подделка ИЛИ невыгодно
   └─ clarify: нужна дополнительная информация
```

---

#### Критерии определения оригинала

**OEM (пропускаем — оригинал):**
- Упаковка/маркировка производителя или OEM-поставщика
- Деталь без упаковки но с видимыми признаками оригинала
- Визуальное соответствие эталонным фото

**Примеры OEM брендов** (список дополняется):
- Авто: Toyota, Mercedes-Benz, BMW, Audi, Porsche, Ferrari, Land Rover, Volvo...
- Мото/снегоходы: Yamaha, Kawasaki, Can-Am, Polaris, Sea-Doo, Arctic Cat...
- Морские: Mercury, Quicksilver, Yamaha Marine, Volvo Penta, Evinrude...
- Поставщики: Bosch, Denso, Continental, ZF, Valeo, Aisin, Mahle, Hella, Brembo, NGK, SKF, BorgWarner...

**FAKE (отклоняем — подделка):**
- Маркетинговое фото: белый/студийный фон + рекламный текст = ПОДОЗРИТЕЛЬНО
- Refurbished / Remanufactured / Used = Б/У = FAKE
- На фото ДРУГАЯ запчасть (не соответствует названию) = FAKE
- Безымянная/белая коробка без логотипа
- Aftermarket = копия
- Дефекты: плохая покраска, трещины
- Визуальное несоответствие эталонам

**НЕЙТРАЛЬНО (не влияет на решение):**
- Артикул на фото (aftermarket тоже ставят)
- Нет упаковки = OK если деталь визуально оригинальная

---

#### Когда CLARIFY, когда REJECT

**CLARIFY (нужна дополнительная информация):**
- Фото размытые / низкого качества
- Не видно маркировку / артикул
- Закрытая коробка — непонятно содержимое
- Сомнения в комплектности (не видно все детали)
- Нет фото на eBay, но по описанию может быть оригинал

**REJECT (точно отклоняем):**
- Явные признаки подделки
- Aftermarket бренд (не OEM)
- Б/У / Refurbished
- ebay_price > max_buy_price (невыгодно)
- Визуальное несоответствие эталонам

**Модель сама решает** в пограничных случаях.

---

#### Проверка комплектности

```
Набор деталей (например, 4 свечи зажигания):
├─ Видно все 4 на фото? → OK
├─ Видно только 1-2? → CLARIFY (уточнить комплект)
└─ Явно написано "1 шт" → REJECT если ожидали набор

Одиночная деталь (сальник, прокладка):
└─ Очевидно что комплект = 1 деталь → OK

Закрытая коробка:
├─ Оригинальная упаковка OEM → доверяем, OK
├─ Описание явно указывает комплект → OK
└─ Непонятно → CLARIFY
```

---

#### eBay без фото

**Модель сама решает по описанию:**
- Если по названию/описанию явно оригинал (OEM бренд, артикул) → может быть BUY
- Если есть сомнения → CLARIFY + запрос фото
- Если явные признаки подделки в описании → REJECT

---

#### Визуальная оценка weight

**Приоритет weight:**
```
1. Smart таблица (внешняя БД) — ПРИОРИТЕТНЕЕ ВСЕГО
2. Web Search (среднее из найденных)
3. Visual оценка Agent 2 — fallback если нет данных
```

**Логика переопределения:**
- Если weight из Smart → Agent 2 НЕ переопределяет (доверяем)
- Если weight из Web Search → Agent 2 может переопределить визуально
- Если weight = null → Agent 2 определяет визуально сам

**При переопределении:**
- Agent 2 указывает свою оценку в `weight_assessment`
- Пересчитывает экономику с новым весом
- Расхождение логируется для анализа

---

#### Визуальная оценка volume

- Volume передаётся для информации
- Agent 2 может визуально оценить габариты
- Используется для понимания размера запчасти

---

#### Формат ответа модели (JSON)

**Модель возвращает JSON** с `reasoning_full` внутри:

```json
{
  "decision": "buy" | "reject" | "clarify",
  "reject_type": "fake" | "price" | "quality" | "incomplete" | "usa_cheaper" | null,

  "reasoning_full": "Полный chain-of-thought анализ модели...",

  "weight_assessment": {
    "provided_kg": 0.85,
    "provided_source": "web_average",
    "visual_estimate_kg": 0.9,
    "used_kg": 0.9,
    "override": true,
    "override_reason": "На фото запчасть выглядит массивнее, оцениваю ~0.9 кг"
  },

  "economics_recalculated": {
    "weight_changed": true,
    "new_delivery_to_russia": 16.20,
    "new_max_buy_price": 83.80,
    "is_profitable": true
  },

  "originality_assessment": {
    "is_original": true,
    "confidence_factors": [
      "Оригинальная упаковка Denso",
      "Маркировка соответствует эталону",
      "Качество печати высокое"
    ],
    "suspicious_factors": []
  },

  "completeness_check": {
    "expected_items": 1,
    "visible_items": 1,
    "is_complete": true
  },

  "clarify_message": null
}
```

**Поля ответа:**

| Поле | Тип | Описание |
|------|-----|----------|
| `decision` | string | "buy" / "reject" / "clarify" |
| `reject_type` | string/null | Тип отказа (если reject) |
| `reasoning_full` | string | Полный chain-of-thought анализ |
| `weight_assessment` | object | Оценка веса |
| `economics_recalculated` | object | Пересчитанная экономика (если weight изменён) |
| `originality_assessment` | object | Оценка оригинальности |
| `completeness_check` | object | Проверка комплектности |
| `clarify_message` | string/null | Сообщение продавцу (если clarify) |

---

#### reject_type — типы отказа

| reject_type | Описание |
|-------------|----------|
| `fake` | Подделка / не оригинал |
| `price` | Цена выше max_buy_price |
| `quality` | Плохое качество (повреждения, дефекты) |
| `incomplete` | Некомплект |
| `usa_cheaper` | В США дешевле (сравнение с min_price_usa) |

---

#### Сообщение CLARIFY

**Язык:** Английский (для eBay продавцов)

**Формат:** Свободный текст, как будто пишет человек

**Примеры:**
```
"Hello! I'm interested in this part. Could you please provide clearer photos
showing the part number marking and the packaging label? Thank you!"

"Hi! Before purchasing, could you confirm if this is a complete set of 4 spark
plugs as shown? The photos only show 2 pieces. Thanks!"

"Hello! Could you send photos of the actual item? The listing only shows
marketing images. I'd like to see the real product. Thank you!"
```

---

#### Обработка ошибок

| Ситуация | Действие |
|----------|----------|
| **Невалидный JSON от модели** | **Весь batch ОСТАНАВЛИВАЕТСЯ** + логирование (для отладки prompt!) |
| Timeout (> 5 минут) | Сохраняем состояние, пропускаем item, batch продолжается |
| Ошибка API (сеть, лимиты) | Retry до N раз, при неуспехе — пропускаем item, batch продолжается |
| reference_photos = 0 | Такого НЕ бывает (гарантируется предыдущими этапами) |

**Важно:**
- **Только невалидный JSON** останавливает весь batch (это сигнал о проблеме с prompt)
- Остальные ошибки — пропускаем item, сохраняем состояние, продолжаем batch

---

#### Структура prompt (предварительная)

**SYSTEM PROMPT:**
```
Ты эксперт по автозапчастям. Твоя задача — определить оригинальность
товара на eBay и принять решение о покупке для перепродажи.

## ПОРЯДОК АНАЛИЗА (строго по шагам):
1. Оцени weight визуально...
2. Пересчитай экономику если weight изменён...
3. Сравни фото eBay с эталонами...
4. Проверь комплектность...
5. Прими решение...

## КРИТЕРИИ OEM/FAKE:
[Полный список критериев]

## OEM БРЕНДЫ:
[Список брендов — добавляется позже]

## ФОРМУЛА РАСЧЁТА:
delivery_to_russia = weight_kg × {delivery_rate_per_kg} USD
required_margin = MAX(min_price_avito × {margin_percent}, {margin_min_usd})
max_buy_price = min_price_avito - delivery_to_russia - required_margin

## ФОРМАТ ОТВЕТА:
Верни JSON со следующими полями:
[Описание полей]

## ПРИМЕРЫ ОТВЕТОВ:
[Примеры BUY, REJECT, CLARIFY — добавляются позже]
```

**USER MESSAGE:**
```
## Данные eBay объявления:
- ebay_item_id: {id}
- Артикул: {article}
- Название: {title}
- Описание: {description}
- Состояние: {condition}
- Продавец: {seller_name}
- Локация: {seller_location}
- Цена: ${ebay_price} (включая доставку до США)

## Item Specifics:
{item_specifics в формате key: value}

## Экономика (предрассчитано):
- min_price_avito: ${min_price_avito_usd}
- max_buy_price: ${max_buy_price}
- weight: {weight_kg} kg (источник: {weight_source})
- volume: {volume_cm3} см³
- delivery_to_russia: ${delivery_to_russia}
- required_margin: ${required_margin}
- min_price_usa: ${min_price_usa} или "не найдено"

## Фото eBay объявления ({N} штук):
[Base64 images с пометками]

## Эталонные фото оригинала ({M} штук):
[Base64 images с пометками]

Проанализируй и верни JSON с решением.
```

**Примечание:** Prompt будет дорабатываться при реализации.

---

#### Сохранение результата

**В таблицу `validation_history`:**
- ebay_item_id
- smart_article
- decision, reject_type
- reasoning_full (полный текст)
- weight_used (финальный вес)
- max_buy_price (пересчитанный если изменён)
- clarify_message (если CLARIFY)
- model_response_json (весь JSON ответа)
- processing_time_ms

---

#### Конфигурация Agent 2

```yaml
agent2:
  # Модель
  model: "qwen-vl-72b"

  # Таймаут
  timeout_seconds: 300  # 5 минут

  # Экономика (параметры для формулы в prompt)
  economics:
    delivery_rate_per_kg: 18      # $/kg
    margin_percent: 0.10          # 10%
    margin_min_usd: 20            # минимум $20

  # Курс USD/RUB — из Exchange API (НЕ из конфига!)
  # Используется тот же API что в БЛОКЕ 7
```

---

#### Связь с другими блоками

**Agent 1:**
- Agent 2 доверяет reference_photos от Agent 1
- НЕ перепроверяет оригинальность Avito объявлений

**Economics (Точка 4):**
- Agent 2 получает предрассчитанные данные
- Может пересчитать если изменил weight

**Results Storage:**
- Сохраняет decision, reasoning_full, weight_used
- При fake/quality → отправка в Seller Reputation API

**Exchange API:**
- Курс USD/RUB получается из того же API что в БЛОКЕ 7
- НЕ хранится в конфиге

---

### БЛОК 9: RESULTS STORAGE

**Назначение:** Сохранение всех результатов работы системы.

**Принцип:** Система принимает решения, но НЕ действует (не покупает, не отправляет сообщения).

**БД (PostgreSQL) — хранит ВСЁ:**
- Все решения (buy / reject / clarify)
- reasoning_full — полный chain-of-thought анализ
- model_response_json — весь JSON ответа модели
- История по артикулам
- Сообщение продавцу (при clarify)
- Экономические данные (max_buy_price, weight_used и т.д.)

**Excel — только BUY:**
- Файл: session_1.xlsx, session_2.xlsx, ...
- Колонки: Артикул, Ссылка eBay, Цена eBay, Max Buy Price, Мин. Avito, Маржа
- REJECT и CLARIFY в Excel НЕ попадают

---

#### Интеграция с Seller Reputation API

**URL:** `http://81.30.105.134:8081`

**Когда отправлять:** При REJECT с причиной `fake` или `quality` (объявление отклонено как неоригинал).

**Что НЕ отправляем:**
- REJECT по цене (товар ок, просто дорого)
- REJECT "usa_cheaper"
- REJECT "мало оригиналов"
- CLARIFY (ещё не знаем)
- BUY (не invalid)

**Формат вызова:**
```python
# Только при reject + fake/quality
if decision == 'reject' and reject_type in ('fake', 'quality'):
    await send_to_reputation_api(
        endpoint='/api/v1/report/invalid',
        data={
            'validations': [{
                'ebay_number': ebay_item_id,
                'seller_name': seller_name
            }]
        }
    )
```

**Важно:** Мы только ОТПРАВЛЯЕМ данные. НЕ проверяем blacklist продавцов.

---

#### CLARIFY Workflow

**Принцип:** CLARIFY не останавливает обработку. Собираем всю информацию.

```
Agent 2 → решение CLARIFY
         ├── Рассчитать и сохранить max_buy_price
         ├── Сохранить все экономические данные
         ├── Записать причину неуверенности
         ├── Сгенерировать сообщение продавцу
         └── Сохранить в БД со статусом 'clarify'

Дальнейшая обработка — вне скоупа системы.
Человек сам решает что делать с ответом продавца.
```

**Что сохраняется при CLARIFY:**
```python
{
    'decision': 'clarify',
    'max_buy_price': 70.00,
    'min_price_avito': 120.00,
    'min_price_usa': 45.00,
    'weight_used': 0.8,
    'clarify_message': 'Could you please provide...',
    'reasoning_full': '...',
    'model_response_json': {...}  # весь JSON ответа модели
}
```

**Сообщение продавцу:**
- Хранится только в БД
- Язык: английский
- Человек сам копирует и отправляет вручную

---

## Сводная таблица условий STOP

| Этап | Блок | Точка | Условие STOP | Причина |
|------|------|-------|--------------|---------|
| KB Check | 3 | — | Быстрый отказ по истории | "Ранее отклонено по более низкой цене" |
| **После KB Check** | 3+6 | **①** | Все данные в KB + ebay_price > max_buy_price | "Невыгодно по данным из KB (early exit)" |
| **Кэш невалиден** | 4 | — | newly_parsed=0 И (avito_status≠'ok' ИЛИ original_count<5) | "Ранее недостаточно оригиналов" |
| После Agent 1 | 5 | — | Уникальных оригиналов < min | "Недостаточно оригиналов" |
| После Agent 1 | 5 | — | Нет оригиналов | "Оригиналы не найдены" |
| После Agent 1 | 6 | **②** | ebay_price > max_buy_price (без delivery) | "Цена выше максимальной" |
| После Web Search | 6 | **③** | ebay_price ≥ min_price_usa | "Дешевле в США: $X" |
| В Agent 2 | 8 | **④** | ebay_price > max_buy_price (с delivery) | "Невыгодно с учётом доставки" |
| Проверка eBay | 8 | — | Явная подделка | "Не соответствует эталонам" |
| Проверка eBay | 8 | — | Нет эталонных фото | "Нет эталонов для сравнения" (если require_reference_photos=true) |
| Проверка eBay | 8 | — | Нужно уточнение | CLARIFY (не STOP) |

---

## Технический стек

| Компонент | Технология |
|-----------|------------|
| БД | PostgreSQL (без pgvector) |
| Внешняя БД | postgres_fdw + MATERIALIZED VIEW |
| Хранение фото | PostgreSQL BYTEA |
| Парсер Avito | Существующий код |
| Web Search | Serper.dev + Scrapfly |
| Economics | Exchange API (курсы валют) |
| Agent 2 | qwen-vl-72b |
| API | OpenAI SDK (совместимый) |
| Экспорт | Excel (.xlsx) |

---

## Внешние базы данных

### Smart таблица (parts_info)

**Назначение:** Справочник артикулов с весом и объёмом.

**Подключение:**
```
Host:     81.30.105.134
Port:     5404
Database: parts_info
Schema:   public
Table:    smart
User:     admin
Password: Password123
```

**Структура таблицы smart:**
| Поле | Описание | Используем? |
|------|----------|-------------|
| smart | Smart артикул (объединяет все варианты) | ✅ Да — для связи |
| articles | Массив всех артикулов запчасти | ✅ Да — для поиска |
| weight | Вес в кг | ✅ **ДА — приоритетный источник** |
| volume | Объём в см³ | ✅ **ДА — приоритетный источник** |
| наименование | Название | ❌ Нет (заглушка) |
| оригинальность | OEM / Unknown / Auto Part | ❌ Нет (заглушка) |
| бренд | Список брендов | ❌ Нет (заглушка) |

**Приоритет:** Если weight/volume есть в Smart — Web Search НЕ ищет эти данные.

**Важно:** Остальные поля — заглушки, будут заполняться позже.

---

### Avito данные (ebay_validation_info)

**Назначение:** Хранение спарсенных объявлений Avito.

**Подключение:**
```
Host:     81.30.105.134
Port:     5401
Database: ebay_validation_info
Schema:   image_scraper
User:     admin
Password: Password123
```

**Таблица listings — данные объявлений:**
| Поле | Тип | Описание |
|------|-----|----------|
| avito_item_id | VARCHAR(100) | ID объявления на Авито |
| articulum | VARCHAR(100) | Артикул товара |
| title | VARCHAR(500) | Заголовок объявления |
| price | INTEGER | **Цена в рублях!** |
| description | TEXT | Полное описание |
| seller_name | VARCHAR(200) | Имя продавца |
| characteristics | JSONB | Характеристики товара (ключ-значение) |

**Таблица images — изображения:**
| Поле | Тип | Описание |
|------|-----|----------|
| listing_id | INTEGER | FK на listings |
| image_order | INTEGER | Порядковый номер (1, 2, 3...) |
| image_data | **BYTEA** | Полные бинарные данные изображения |
| image_hash | VARCHAR(64) | SHA256 хеш (для дедупликации) |
| file_size | INTEGER | Размер в байтах |

**Особенности:**
- Фото хранятся как BYTEA (не URL!)
- SHA256 хеш для быстрой дедупликации на уровне БД
- Цена в **рублях** — конвертация в USD после получения

---

## Схема БД Knowledge Base (наша БД)

**Назначение:** Хранение результатов валидации, эталонов и истории.

### smart_article_status

```sql
-- Агрегированный статус по smart_article
smart_article_status (
    smart_article       VARCHAR(20) PRIMARY KEY,

    -- От Avito Parser
    avito_count         INTEGER,      -- всего объявлений на входе (passed из zamer_sys)
    last_avito_parse    TIMESTAMP,

    -- От Agent 1: счётчики
    processed_count     INTEGER,      -- сколько объявлений обработали (может быть < avito_count)
    original_count      INTEGER,      -- уникальных оригиналов (ПОСЛЕ дедупликации!)
    duplicate_groups_count INTEGER,   -- сколько групп дубликатов найдено

    -- От Agent 1: результат
    avito_status        VARCHAR(30),  -- 'ok' | 'insufficient_originals' | 'no_originals' | 'model_error'
    min_price_avito_rub DECIMAL(10,2),
    min_price_avito_usd DECIMAL(10,2),
    last_agent1_run     TIMESTAMP,

    -- От Agent 1: для отладки
    listings_details    JSONB,        -- [{avito_item_id, is_original, is_new, reason, duplicate_of}]
    model_response_raw  TEXT,         -- сырой JSON ответ модели
    processing_time_ms  INTEGER,      -- время обработки Agent 1

    -- Для быстрого отказа
    min_rejected_price  DECIMAL(10,2), -- минимальная цена при которой был reject

    created_at          TIMESTAMP NOT NULL,
    updated_at          TIMESTAMP NOT NULL
)
```

**Логика обновления:**
- `min_rejected_price` — обновляется только если новая цена < текущей
- При пересмотре (newly_parsed > 0) — ВСЕ поля Agent 1 перезаписываются
- `model_response_raw` — сохраняется ВСЕГДА (для отладки и анализа ошибок)

### reference_photos

```sql
-- Эталонные фото (от Agent 1)
reference_photos (
    id                  SERIAL PRIMARY KEY,
    smart_article       VARCHAR(20) REFERENCES smart_article_status(smart_article),

    -- Сами фото
    image_data          BYTEA NOT NULL,
    image_hash          VARCHAR(64),  -- SHA256 для дедупликации

    -- Откуда взято (для трассировки)
    source_listing_id   INTEGER,      -- из какого Avito объявления
    source_image_order  INTEGER,      -- какое фото по порядку

    created_at          TIMESTAMP NOT NULL
)
```

**При пересмотре:** Старые записи УДАЛЯЮТСЯ, создаются новые (полная замена).

### web_search_data

```sql
-- Данные из Web Search
web_search_data (
    smart_article       VARCHAR(20) PRIMARY KEY,

    -- Цена США
    min_price_usa       DECIMAL(10,2),
    min_price_source    TEXT,
    min_price_brand     VARCHAR(100),
    all_prices          JSONB,        -- [{price, source, brand, is_oem, in_stock}, ...]

    -- Вес
    weight_kg           DECIMAL(6,3),
    weight_source       VARCHAR(20),  -- 'smart' | 'web_average'
    weight_values       JSONB,        -- [0.8, 0.9] — все найденные (для отладки)

    -- Объём
    volume_cm3          DECIMAL(10,2),
    volume_source       VARCHAR(20),  -- 'smart' | 'web_average'

    -- Габариты
    dimensions          JSONB,        -- {length_cm, width_cm, height_cm}

    -- Мета поиска
    search_meta         JSONB,        -- {search_completed, queries_executed, pages_scraped, ...}

    created_at          TIMESTAMP NOT NULL
)
```

**TTL:** Вечный (не обновляется автоматически).
**Повторный поиск:** НЕ выполняется, даже если `min_price_usa: null` — если цена не найдена ранее, повторный поиск бессмыслен.

### validation_history

```sql
-- История валидации (по каждому eBay item)
validation_history (
    id                  SERIAL PRIMARY KEY,
    ebay_item_id        VARCHAR(50) NOT NULL,
    smart_article       VARCHAR(20),
    seller_id           INTEGER,
    seller_name         VARCHAR(200),

    -- Решение
    decision            VARCHAR(20),  -- 'buy' | 'reject' | 'clarify'
    reject_type         VARCHAR(30),  -- 'price' | 'fake' | 'quality' | 'incomplete' | 'usa_cheaper'

    -- Экономика
    ebay_price          DECIMAL(10,2),
    max_buy_price       DECIMAL(10,2),  -- пересчитанный если Agent 2 изменил weight
    min_price_avito     DECIMAL(10,2),
    min_price_usa       DECIMAL(10,2),
    weight_used         DECIMAL(6,3),   -- финальный вес (может отличаться от исходного)
    weight_override     BOOLEAN,        -- true если Agent 2 переопределил вес

    -- Reasoning (от Agent 2)
    reasoning_full      TEXT,           -- полный chain-of-thought анализ
    model_response_json JSONB,          -- весь JSON ответа модели

    -- CLARIFY
    clarify_message     TEXT,           -- сообщение продавцу (английский)

    -- Мета
    processing_time_ms  INTEGER,        -- время обработки Agent 2

    created_at          TIMESTAMP NOT NULL
)
```

---

## Конвертация валют

> Полное описание: **БЛОК 6 (Economics) → Конвертация валют (Exchange API)**

**Краткое:**
- Курс: из **Exchange API** (бесплатно)
- Кэширование: один запрос на batch
- RUB → USD: после Agent 1
- EUR/GBP/etc → USD: в Web Search

---

## Параметры по умолчанию

### Agent 1

| Параметр | Значение | Описание |
|----------|----------|----------|
| `max_images_per_listing` | **5** | Максимум фото с одного объявления |
| `max_images_total` | **100** | Максимум фото за один вызов модели |
| `max_listings` | **200** | Максимум объявлений на входе |
| `min_original_count` | **5** | Минимум уникальных оригиналов для OK |
| `min_reference_photos` | **1** | Минимум эталонных фото |
| `max_reference_photos` | **10** | Максимум эталонных фото |
| `price_strategy` | **"min"** | "min" или "median" для min_price_avito |
| `timeout_seconds` | **300** | Таймаут (5 минут) |

### Agent 2

| Параметр | Значение | Описание |
|----------|----------|----------|
| `require_reference_photos` | **true** | REJECT если нет эталонов |
| `timeout_seconds` | **300** | Таймаут (5 минут) |

> **Примечание:** history и reasoning_summary НЕ используются.
> Agent 2 получает все данные в prompt, история сохраняется только в БД.

### Economics

| Параметр | Значение | Описание |
|----------|----------|----------|
| `required_margin_percent` | **10%** | Минимальная маржа в % |
| `required_margin_min_usd` | **$20** | Минимальная маржа в USD |
| `delivery_rate_per_kg` | **$18** | Стоимость доставки за кг |

> **Примечание:** `usd_rub_rate` получается из Exchange API (см. "Конвертация валют").
