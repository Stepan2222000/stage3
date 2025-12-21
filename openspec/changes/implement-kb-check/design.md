# Design: KB Check Implementation

## Context

KB Check — первый этап валидации после группировки по smart_article. Его главная цель — **экономия ресурсов** через ранний отказ (fast reject) и раннее завершение (early exit).

### Stakeholders
- Бизнес: быстрая обработка batch, экономия на API вызовах
- Разработка: замена mock на production-ready код

### Constraints
- Python 3.11+, asyncio
- PostgreSQL через asyncpg
- Совместимость с существующим Orchestrator
- Все константы из config.py

---

## Goals / Non-Goals

### Goals
- Реализовать пакетную загрузку данных из БД
- Реализовать все 4 fast reject проверки
- Реализовать маршрутизацию (early exit, need_avito, need_web_search)
- Рассчитывать max_buy_price по формуле

### Non-Goals
- Реализация Agent 1, Web Search, Agent 2 — они остаются mock
- Интеграция с Exchange API — используем фиксированный курс для теста
- UI для управления user_max_price

---

## Decisions

### 1. Схема таблицы `smart_article_status`

```sql
-- Основная таблица статуса артикулов
CREATE TABLE smart_article_status (
    smart_article TEXT PRIMARY KEY,

    -- Данные от Agent 1
    min_price_avito_usd NUMERIC(10,2),    -- минимальная цена в USD
    original_count INTEGER DEFAULT 0,
    avito_status TEXT,                     -- 'ok', 'insufficient_originals', null
    reference_photos_exist BOOLEAN DEFAULT FALSE,  -- флаг наличия фото

    -- Данные от Web Search
    web_search_data_exist BOOLEAN DEFAULT FALSE,
    min_price_usa NUMERIC(10,2),           -- цена OEM в США
    weight NUMERIC(5,2),                   -- вес в кг
    volume NUMERIC(8,2),                   -- объём в см³

    -- Лимиты пользователя
    user_max_price NUMERIC(10,2),          -- ручной лимит

    -- Лимиты Agent 2
    agent_max_price NUMERIC(10,2),
    agent_max_price_date TIMESTAMP,        -- для TTL 60 дней

    -- Метаданные
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_smart_article_status_updated ON smart_article_status(updated_at);

-- Таблица бинарных данных эталонных фото
CREATE TABLE reference_photos_data (
    id SERIAL PRIMARY KEY,
    smart_article TEXT NOT NULL REFERENCES smart_article_status(smart_article) ON DELETE CASCADE,
    photo_index INTEGER NOT NULL,          -- 0-9, порядковый номер
    photo_data BYTEA NOT NULL,             -- бинарные данные фото
    source_url TEXT,                       -- оригинальный URL (для отладки)
    content_type TEXT DEFAULT 'image/jpeg', -- MIME тип
    created_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(smart_article, photo_index)     -- один индекс = одно фото
);

CREATE INDEX idx_reference_photos_smart ON reference_photos_data(smart_article);
```

**Rationale**: Одна таблица для всех данных KB упрощает пакетную загрузку (один JOIN-free запрос).

### 2. Структура класса KBCheck

```python
class KBCheck:
    """
    Knowledge Base Check — первый этап валидации.

    Загружает данные пакетно, выполняет fast reject проверки,
    возвращает routing decision.
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def load_batch_data(
        self, smart_articles: list[str]
    ) -> dict[str, SmartArticleData]:
        """
        Пакетная загрузка данных для всех smart_article.

        @alg: orchestrator/process-stage-kb-check (ШАГ 1)

        Один SQL запрос:
        SELECT * FROM smart_article_status
        WHERE smart_article = ANY($1)
        """

    async def check(
        self, group: ArticleGroup, data: SmartArticleData
    ) -> KBCheckResult:
        """
        Проверка одной группы.

        @alg: kb-check/start

        1. validate_input_data — min_price_avito не null
        2. check_formula — ebay_price <= max_buy_price
        3. check_user_max — ebay_price <= user_max_price
        4. check_agent_max — ebay_price <= agent_max_price (TTL)
        5. check_usa_early — ebay_price < min_price_usa
        6. check_all_data_in_kb — маршрутизация
        """
```

### 3. Формула max_buy_price

```python
def calculate_max_buy_price(
    min_price_avito_usd: Decimal,
    weight_kg: Optional[float],
    delivery_rate: float = 18.0,      # DELIVERY_RATE_USD_PER_KG
    margin_percent: float = 0.10,     # MARGIN_PERCENT
    margin_min: float = 20.0          # MARGIN_MIN_USD
) -> Decimal:
    """
    Расчёт максимальной цены покупки на eBay.

    Формула:
    max_buy_price = min_price_avito - delivery - margin

    где:
    - delivery = weight_kg × $18 (или 0 если вес неизвестен)
    - margin = MAX(min_price_avito × 10%, $20)
    """
    # Delivery
    if weight_kg is not None:
        delivery = Decimal(str(weight_kg)) * Decimal(str(delivery_rate))
    else:
        delivery = Decimal("0")

    # Margin
    margin_by_percent = min_price_avito_usd * Decimal(str(margin_percent))
    margin = max(margin_by_percent, Decimal(str(margin_min)))

    # Result
    return min_price_avito_usd - delivery - margin
```

### 4. Fast Reject Logic

```python
async def _check_formula(
    self, ebay_price: Decimal, max_buy_price: Decimal
) -> Optional[RejectResult]:
    """
    @alg: kb-check/check-formula

    Первая проверка: экономический потолок.
    """
    if ebay_price > max_buy_price:
        return RejectResult(
            type='price',
            reason=f"Цена eBay ${ebay_price} выше максимальной ${max_buy_price}"
        )
    return None

async def _check_user_max(
    self, ebay_price: Decimal, user_max_price: Optional[Decimal]
) -> Optional[RejectResult]:
    """
    @alg: kb-check/check-user-max

    Вторая проверка: лимит пользователя.

    Два режима:
    1. OVERRIDE — user_max > formula → используем user_max как потолок
    2. ДОПОЛНИТЕЛЬНЫЙ — user_max < formula → дополнительное ограничение
    """
    if user_max_price is None:
        return None
    if ebay_price > user_max_price:
        return RejectResult(
            type='user_limit',
            reason=f"Цена eBay ${ebay_price} выше лимита пользователя ${user_max_price}"
        )
    return None

async def _check_agent_max(
    self,
    ebay_price: Decimal,
    agent_max_price: Optional[Decimal],
    agent_max_price_date: Optional[datetime],
    formula_max_price: Decimal,
    ttl_days: int = 60
) -> Optional[RejectResult]:
    """
    @alg: kb-check/check-agent-max

    Третья проверка: лимит Agent 2 с TTL.

    Пропускаем если:
    - agent_max_price не установлен
    - agent_max_price > formula (нужен пересмотр)
    - TTL истёк (> 60 дней)
    """
    if agent_max_price is None:
        return None
    if agent_max_price > formula_max_price:
        return None  # Формула изменилась, нужен пересмотр
    if agent_max_price_date:
        days_passed = (datetime.now() - agent_max_price_date).days
        if days_passed > ttl_days:
            return None  # TTL истёк

    if ebay_price > agent_max_price:
        return RejectResult(
            type='agent_limit',
            reason=f"Fast reject: Agent 2 ранее установил лимит ${agent_max_price}"
        )
    return None

async def _check_usa_early(
    self, ebay_price: Decimal, min_price_usa: Optional[Decimal]
) -> Optional[RejectResult]:
    """
    @alg: kb-check/check-usa-early

    Четвёртая проверка: цена в США.
    """
    if min_price_usa is None:
        return None  # Данных нет, пропускаем
    if ebay_price >= min_price_usa:
        return RejectResult(
            type='usa_cheaper',
            reason=f"В США можно купить за ${min_price_usa}, eBay цена ${ebay_price}"
        )
    return None
```

### 5. Маршрутизация

```python
class RoutingDecision(Enum):
    REJECT = "reject"                    # Fast reject → Results Storage
    EARLY_EXIT_AGENT2 = "early_exit"     # Все данные есть → Agent 2
    NEED_WEB_SEARCH = "need_web_search"  # Фото есть, Web Search нет
    NEED_AVITO = "need_avito"            # Нет фото или мало оригиналов

async def _determine_routing(
    self, data: SmartArticleData
) -> RoutingDecision:
    """
    @alg: kb-check/check-all-data-in-kb

    Маршрутизация на основе полноты данных.
    """
    # Условие 1: Есть эталонные фото?
    has_photos = data.reference_photos_exist

    # Условие 2: Web Search запускался?
    has_web_search = data.web_search_data_exist

    # Условие 3: Достаточно оригиналов?
    has_enough_originals = (
        data.avito_status == 'ok' and
        data.original_count >= MIN_ORIGINAL_COUNT
    )

    if has_photos and has_web_search and has_enough_originals:
        return RoutingDecision.EARLY_EXIT_AGENT2
    elif has_photos and not has_web_search:
        return RoutingDecision.NEED_WEB_SEARCH
    else:
        return RoutingDecision.NEED_AVITO
```

### 6. Интеграция с Orchestrator

```python
# orchestrator.py

async def _stage_kb_check(
    self, session_id: int, groups: list[ArticleGroup]
) -> dict[RoutingDecision, list[ArticleGroup]]:
    """
    @alg: orchestrator/process-stage-kb-check

    Этап 1: KB Check с маршрутизацией.

    Returns:
        Словарь: routing_decision → список групп
    """
    # ШАГ 1: Пакетная загрузка
    smart_articles = [g.smart for g in groups]
    batch_data = await self.kb_check.load_batch_data(smart_articles)

    # ШАГ 2: Проверка каждой группы
    routed: dict[RoutingDecision, list[ArticleGroup]] = defaultdict(list)

    for group in groups:
        data = batch_data.get(group.smart)
        result = await self.kb_check.check(group, data)

        # Обновляем группу данными из KB
        group.avito_status = result.avito_status
        group.original_count = result.original_count
        group.min_price_avito = result.min_price_avito
        group.weight = result.weight
        group.reference_photos_exist = result.reference_photos_exist

        routed[result.routing_decision].append(group)

    return routed
```

---

## Database Schema (полная)

```sql
-- Миграция 002_add_smart_article_status.sql

-- Основная таблица статуса артикулов
CREATE TABLE IF NOT EXISTS smart_article_status (
    smart_article TEXT PRIMARY KEY,

    -- Данные от Agent 1
    min_price_avito_usd NUMERIC(10,2),
    original_count INTEGER DEFAULT 0,
    avito_status TEXT CHECK (avito_status IN ('ok', 'insufficient_originals')),
    reference_photos_exist BOOLEAN DEFAULT FALSE,

    -- Данные от Web Search
    web_search_data_exist BOOLEAN DEFAULT FALSE,
    min_price_usa NUMERIC(10,2),
    weight NUMERIC(5,2),
    volume NUMERIC(8,2),

    -- Лимиты
    user_max_price NUMERIC(10,2),
    agent_max_price NUMERIC(10,2),
    agent_max_price_date TIMESTAMP,

    -- Метаданные
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Индекс для быстрого поиска
CREATE INDEX IF NOT EXISTS idx_smart_article_status_updated
ON smart_article_status(updated_at);

-- Таблица бинарных данных эталонных фото
CREATE TABLE IF NOT EXISTS reference_photos_data (
    id SERIAL PRIMARY KEY,
    smart_article TEXT NOT NULL REFERENCES smart_article_status(smart_article) ON DELETE CASCADE,
    photo_index INTEGER NOT NULL CHECK (photo_index >= 0 AND photo_index < 10),
    photo_data BYTEA NOT NULL,
    source_url TEXT,
    content_type TEXT DEFAULT 'image/jpeg',
    created_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(smart_article, photo_index)
);

CREATE INDEX IF NOT EXISTS idx_reference_photos_smart
ON reference_photos_data(smart_article);

-- Триггер для updated_at
CREATE OR REPLACE FUNCTION update_smart_article_status_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_smart_article_status_updated_at
    BEFORE UPDATE ON smart_article_status
    FOR EACH ROW
    EXECUTE FUNCTION update_smart_article_status_updated_at();
```

---

## Risks / Trade-offs

### Risk 1: Пустая таблица при первом запуске
- **Impact**: Medium
- **Probability**: High (первый запуск)
- **Mitigation**: Если данных нет → `routing_decision = NEED_AVITO` (стандартный flow)

### Risk 2: Устаревшие данные в smart_article_status
- **Impact**: Low
- **Probability**: Medium
- **Mitigation**: Agent 1, Web Search, Agent 2 обновляют данные после каждого прохода

### Risk 3: Производительность при большом batch
- **Impact**: Medium
- **Probability**: Low
- **Mitigation**:
  - Один SQL запрос с `WHERE smart_article = ANY($1)`
  - Индекс на smart_article (PRIMARY KEY)
  - Batch размером до 1000

---

## Migration Plan

1. **Phase 1**: Схема БД
   - Создать таблицу `smart_article_status`
   - Миграция `002_add_smart_article_status.sql`

2. **Phase 2**: Модели
   - Dataclass `SmartArticleData`
   - Расширить `KBCheckResult`
   - Enum `RoutingDecision`

3. **Phase 3**: KBCheck класс
   - `load_batch_data()` — пакетная загрузка
   - `check()` — логика проверок
   - `calculate_max_buy_price()` — формула

4. **Phase 4**: Fast Reject
   - `_check_formula()`
   - `_check_user_max()`
   - `_check_agent_max()`
   - `_check_usa_early()`

5. **Phase 5**: Маршрутизация
   - `_determine_routing()`
   - Интеграция с Orchestrator

6. **Phase 6**: Тестирование
   - Тест пакетной загрузки
   - Тест каждого fast reject
   - Тест маршрутизации

### Rollback
- DROP TABLE smart_article_status
- Восстановить MockKBCheck
- Git revert

---

## Open Questions

1. **Заполнение user_max_price** — как пользователь будет устанавливать лимиты?
   - Предположение: отдельный API/UI (вне scope этого change)

2. **Exchange API** — использовать реальный или фиксированный курс?
   - Решение: для этого change — фиксированный курс $1 = 90 RUB

---

## Resolved Questions

1. **reference_photos** — Хранятся как BYTEA в таблице reference_photos_data
   - Флаг reference_photos_exist в smart_article_status
   - Agent 2 получает bytes через load_reference_photos()
2. **web_search_data_exist** — означает "Web Search ЗАПУСКАЛСЯ" (min_price_usa может быть null)
3. **Откуда данные** — Agent 1, Web Search, Agent 2 обновляют smart_article_status (mock для тестов)
