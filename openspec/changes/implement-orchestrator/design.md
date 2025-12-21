# Design: Orchestrator Implementation

## Context

Orchestrator — центральный контроллер системы валидации. Принимает batch eBay объявлений, управляет поэтапной обработкой, вызывает 6 внешних алгоритмов.

### Stakeholders
- Бизнес: нужна автоматическая валидация для масштабирования
- Разработка: нужна точка входа для интеграции алгоритмов

### Constraints
- Python 3.11+, asyncio
- PostgreSQL через asyncpg
- Совместимость с существующей `avito_data_scrape` библиотекой

---

## Goals / Non-Goals

### Goals
- Реализовать полный цикл batch-обработки от start до exit
- Связать все 6 внешних алгоритмов через flow
- Обеспечить корректную маршрутизацию через decision-узлы
- Сохранять результаты и историю валидации в БД

### Non-Goals
- Реализация внешних алгоритмов (KB-Check, Agent 1, etc.) — только mock-классы
- Интеграция с реальными API (Serper, Scrapfly) — вне scope
- UI/API для запуска batch — только программный вызов

---

## Decisions

### 1. Структура проекта

```
src/
├── __init__.py
├── config.py              # Конфигурация, константы
├── models.py              # Dataclass-модели
├── db/
│   ├── __init__.py
│   ├── connection.py      # Database pool
│   └── schema.sql         # SQL schema
├── orchestrator/
│   ├── __init__.py
│   ├── orchestrator.py    # Главный класс Orchestrator
│   ├── session.py         # SessionManager
│   └── ebay_input.py      # Парсинг входных данных
└── stages/
    ├── __init__.py
    ├── kb_check.py        # Mock KB Check
    ├── avito_parser.py    # Mock Avito Parser
    ├── agent_1.py         # Mock Agent 1
    ├── web_search.py      # Mock Web Search
    ├── agent_2.py         # Mock Agent 2
    └── results_storage.py # Mock Results Storage
```

**Rationale**: Модульная структура позволяет заменять mock-классы на реальные реализации постепенно.

### 2. Dataclass-модели

```python
@dataclass
class EbayListing:
    """Структура eBay listing после обогащения item_specifics (см. docs: ebay-listing-structure)"""
    # Базовые поля
    id: int                           # ID в PostgreSQL
    number: str                       # eBay Item ID (например '1234567890')
    query: str                        # артикул поиска
    title: str                        # заголовок объявления
    description: str                  # описание
    price: Decimal                    # полная цена в USD
    price_without_delivery: Decimal   # цена без доставки
    delivery_price: Decimal           # стоимость доставки
    condition: str                    # состояние ('New', 'Used', etc.)
    location: str                     # локация продавца ('USA', etc.)
    seller: str                       # имя продавца
    seller_id: int | None             # ID продавца (только в NEW системе)

    # Поля после загрузки item_specifics
    item_specifics: dict              # {'MPN': '34116761280', 'Brand': 'BMW', ...}
    brand_values: list[str]           # извлечённые бренды ['BMW']
    article_values: list[str]         # извлечённые артикулы ['34116761280']
    country_region: str               # страна/регион ('United States')

    # Поля только в NEW системе
    articles: list[str]               # все варианты артикула
    matched_articles_from_db: list[str]  # найденные в Smart таблице

@dataclass
class ArticleGroup:
    """Группа eBay listings с одинаковым smart (ID группировки запчасти)"""
    smart: str                        # ID группировки (PK в таблице parts_info.smart)
    items: list[EbayListing]          # eBay listings в группе
    # Данные из KB (после kb-check)
    avito_status: str | None = None   # 'ok', 'insufficient_originals', None
    original_count: int = 0           # количество уникальных оригиналов
    # Данные от mock-классов
    max_buy_price: Decimal | None = None   # от Agent 1 mock
    min_price_usa: Decimal | None = None   # от Web Search mock
    web_search_data: dict | None = None    # данные web search

@dataclass
class StageResult:
    status: Literal['success', 'reject', 'error']
    data: dict
    reject_reason: str | None = None

@dataclass
class ValidationDecision:
    decision: Literal['buy', 'reject', 'clarify']
    reject_type: str | None = None
    max_buy_price: float | None = None
    reasoning: str
```

**Rationale**: Dataclasses обеспечивают type safety и удобную сериализацию.

### 3. Session Management

```python
class SessionManager:
    async def create_session(self, batch_id: str) -> int:
        """Создаёт сессию в БД, возвращает session_id"""

    async def update_status(self, session_id: int, status: str):
        """Обновляет статус сессии"""

    async def finalize_session(self, session_id: int, success: bool):
        """Завершает сессию с итоговым статусом"""
```

**Rationale**: Отдельный класс для управления сессиями упрощает тестирование и логирование.

### 4. Поэтапная обработка

```python
class Orchestrator:
    async def process_batch(self, listings: list[EbayListing]) -> SessionResult:
        """
        @alg: orchestrator/start

        Главная точка входа.
        """
        session_id = await self.session_manager.create_session()
        groups = self._group_by_smart_article(listings)

        # Этап 1: KB Check
        await self._process_stage_kb_check(groups)

        # Этап 2: Avito Parser
        await self._process_stage_avito_parser(groups)

        # ... остальные этапы
```

**Alternatives considered**:
- Event-driven (Celery, Redis queues) — избыточно для текущего масштаба
- Pipeline pattern — менее гибко для complex routing

### 5. Decision Logic (7 узлов)

Каждый decision-узел реализуется как метод. Всего 7 decision-узлов в orchestrator:

```python
# 1. Нужен ли Agent 1?
async def _check_need_agent1(self, group: ArticleGroup, newly_parsed: int) -> str:
    """@alg: orchestrator/check-need-agent1"""
    return 'agent1' if newly_parsed > 0 else 'cache_valid'

# 2. Валидность кэша
async def _check_cache_valid(self, group: ArticleGroup) -> str:
    """@alg: orchestrator/check-cache-valid"""
    if group.avito_status is None:
        return 'reject_no_data'
    if group.avito_status != 'ok' or group.original_count < 5:
        return 'reject_insufficient'
    return 'web_search_check'

# 3. Достаточно оригиналов?
async def _check_original_count(self, group: ArticleGroup) -> str:
    """@alg: orchestrator/check-original-count"""
    return 'calc_point_2' if group.original_count >= 5 else 'reject'

# 4. Сравнение с max_buy_price (Точка 2)
async def _calc_point_2(self, item: EbayListing, group: ArticleGroup) -> str:
    """@alg: orchestrator/calc-point-2"""
    # max_buy_price приходит от mock Agent 1 (готовое значение)
    if group.max_buy_price is None:
        return 'reject'  # нет данных
    return 'web_search_check' if item.price <= group.max_buy_price else 'reject'

# 5. Есть ли web_search_data?
async def _check_web_search_data(self, group: ArticleGroup) -> str:
    """@alg: orchestrator/check-web-search-data"""
    return 'agent2' if group.web_search_data else 'web_search'

# 6. Сравнение с США (Точка 3)
async def _calc_point_3(self, item: EbayListing, group: ArticleGroup) -> str:
    """@alg: orchestrator/calc-point-3"""
    # min_price_usa приходит от mock Web Search (готовое значение)
    if group.min_price_usa is None:
        return 'agent2'  # пропускаем сравнение
    return 'agent2' if item.price < group.min_price_usa else 'reject'

# 7. Batch завершён?
async def _check_batch_complete(self, session_id: int) -> str:
    """@alg: orchestrator/check-batch-complete"""
    session = await self.session_manager.get(session_id)
    return 'exit_completed' if session.processed == session.total else 'next_stage'
```

**Note**: `handle-decision` — это process-узел (не decision), он просто вызывает results_storage.save().

**Rationale**: Явные методы для каждого decision позволяют unit-тестирование.

### 6. Обработка ошибок

| Ситуация | Поведение |
|----------|-----------|
| Ошибка группы в KB CHECK / AVITO / AGENT 1 | Пропуск группы, batch продолжается |
| Ошибка в mock-классе | Логирование, пропуск item |

```python
async def _process_stage(self, groups):
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for result in results:
        if isinstance(result, Exception):
            # Пропускаем группу/item
            logger.error("Stage failed", exc_info=result)
```

---

## Database Schema

```sql
-- Сессии обработки
CREATE TABLE sessions (
    id SERIAL PRIMARY KEY,
    batch_id TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'RUNNING',  -- RUNNING, COMPLETED, FAILED
    total_items INTEGER NOT NULL,
    processed_items INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP
);

-- Обработка артикулов (группы)
CREATE TABLE article_processing (
    id SERIAL PRIMARY KEY,
    session_id INTEGER REFERENCES sessions(id),
    smart_article TEXT NOT NULL,
    stage TEXT NOT NULL,  -- kb_check, avito_parser, agent_1, web_search, agent_2
    status TEXT NOT NULL,  -- pending, processing, completed, failed
    result JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- История валидации
CREATE TABLE validation_history (
    id SERIAL PRIMARY KEY,
    session_id INTEGER REFERENCES sessions(id),
    ebay_item_id TEXT NOT NULL,
    smart_article TEXT NOT NULL,
    decision TEXT NOT NULL,  -- buy, reject, clarify
    reject_type TEXT,
    reject_reason TEXT,
    max_buy_price NUMERIC(10,2),
    created_at TIMESTAMP DEFAULT NOW()
);
```

---

## Risks / Trade-offs

### Risk 1: Сложность интеграции с внешними алгоритмами
- **Impact**: High
- **Probability**: Medium
- **Mitigation**: Mock-классы позволяют тестировать orchestrator изолированно. Интеграция поэтапная.

### Risk 2: Race conditions при параллельной обработке
- **Impact**: High
- **Probability**: Low
- **Mitigation**: Семафоры, asyncio.gather с return_exceptions=True.

### Risk 3: Memory при большом batch
- **Impact**: Medium
- **Probability**: Low
- **Mitigation**: Batch processing, не загружаем все данные в память.

---

## Migration Plan

1. **Phase 1**: Инфраструктура
   - Создание структуры проекта
   - SQL-схема и миграции
   - Database connection pool

2. **Phase 2**: Core Orchestrator
   - SessionManager
   - Группировка по smart_article
   - Главный цикл обработки

3. **Phase 3**: Mock-классы
   - Заглушки для всех внешних алгоритмов
   - Предсказуемые результаты для тестирования

4. **Phase 4**: Decision Logic
   - Все 7 decision-узлов
   - 5 REJECT-узлов

5. **Phase 5**: Финализация
   - Обновление статусов в БД
   - Проверка завершения batch
   - Error handling

### Rollback
- Откат через git revert
- Нет breaking changes в существующем коде
- Mock-классы изолированы от production

---



## Open Questions

1. **Retry логика** — сколько раз повторять при ошибках mock-классов?
   - Предполагаем: для base orchestrator — без retry, просто skip группы/item при ошибке

2. **Логирование** — structlog или стандартный logging?
   - Решение: structlog (согласно project.md)

---

## Resolved Questions

1. **Формат входных данных** — структура EbayListing описана в `algorithms.yaml` → `docs: ebay-listing-structure`
   - Полная структура с 20+ полями после обогащения item_specifics
   - Ключевые поля: number (ebay_item_id), price, matched_articles_from_db
  
2. structlog исопльзуем для логирвоания