# Контекст реализации: Волна 2 (KB Check)

**Дата создания:** 2025-12-27
**Цель документа:** Передача полного контекста для реализации W2 другому агенту.

---

## 1. ЦЕЛЬ И СКОУП

### Что реализуем
**Волна 2 (KB Check)** — быстрые проверки в базе знаний для фильтрации невыгодных товаров.

**Checkpoint волны:** Товары отфильтрованы по формуле, лимитам, цене США.

### Tasks волны 2 (17 задач)
- 2.1: `orchestrator/process-stage-kb-check` — запуск этапа
- 2.2: `kb-check/start` — точка входа KB Check
- 2.3: `kb-check/validate-input-data` — валидация данных
- 2.4: `kb-check/check-price-limits` — проверка формулы + лимит пользователя
- 2.5: `kb-check/check-agent-max` — проверка лимита Agent 2
- 2.6: `kb-check/check-usa-early` — проверка цены США
- 2.7-2.11: exit-узлы REJECT (5 штук)
- 2.12: `kb-check/check-all-data-in-kb` — маршрутизация
- 2.13: `kb-check/calc-point-1-early-exit` — полный расчёт
- 2.14-2.17: exit-узлы маршрутизации (4 штуки)

### Бизнес-логика
KB Check выполняет **Fast Reject** — быстрое отклонение невыгодных товаров БЕЗ тяжёлых операций (парсинг, AI модели).

Порядок проверок:
1. Валидация входных данных (ebay_price, min_price_avito)
2. Ценовые лимиты (формула + лимит пользователя)
3. Лимит Agent 2 (если установлен и валиден)
4. Цена США (если известна)
5. Маршрутизация (early exit или следующий этап)

---

## 2. АРХИТЕКТУРА БАЗ ДАННЫХ

### Три базы данных

| БД | Назначение | Доступ | Хост |
|----|------------|--------|------|
| **parts_info** | Справочник запчастей (smart таблица) | READ ONLY | 81.30.105.134:5404 |
| **zamer_sys** | Исходные данные Avito (для парсера) | READ ONLY | 81.30.105.134 |
| **Новая БД** | Наша рабочая БД (результаты, кэш) | READ/WRITE | Данные позже |

### parts_info.public.smart (справочник)

Таблица с данными о запчастях:

| Поле | Тип | Описание |
|------|-----|----------|
| smart | varchar(20) | PK, идентификатор группировки |
| наименование | varchar(100) | Название запчасти |
| оригинальность | varchar(7) | — |
| бренд | varchar(15) | Бренд |
| коннект_бренд | varchar(15) | — |
| тип_транспорта | varchar(15) | — |
| область_применения | varchar(20) | — |
| **вес** | double | Вес в кг (для формулы доставки!) |
| **объем** | double | Объём в л |
| артикул | varchar(20) | — |
| коннект_артикул | varchar(20) | — |
| cual | boolean | default false |

**Подключение parts_info:**
```
Host: 81.30.105.134
Port: 5404
User: admin
Password: Password123
Database: parts_info
```

### zamer_sys (Avito данные)

БД с данными для Avito Parser. KB Check НЕ читает напрямую — данные уже обработаны и сохранены в нашу БД через Agent 1.

### Новая БД (наша рабочая)

Данные для подключения будут даны позже. БД почти пустая — нужно создать схему.

---

## 3. РЕШЕНИЯ ПО ВОПРОСАМ

### Вопрос 1: Структура модуля kb_check
**Решение:** Папка `src/kb_check/` с разделением на файлы по логике:
- `__init__.py`
- `kb_check.py` — основная логика проверок
- `calculations.py` — формула маржи (используется в нескольких местах)
- `models.py` — KBData, KBCheckResult
- `loader.py` — загрузка данных из БД

### Вопрос 2: Пакетная загрузка данных
**Решение:** Один большой JOIN или параллельные запросы батчами для максимальной скорости.

### Вопрос 3: Модели данных
**Решение:** Отдельный файл `src/kb_check/models.py`.

### Вопрос 4: Результат проверки
**Решение:** Один dataclass `KBCheckResult` с полями:
- `result_type`: "REJECT" | "NEED_AVITO" | "NEED_WEB_SEARCH" | "EARLY_EXIT"
- `reason`: str | None
- `reason_code`: str | None
- `details`: dict

### Вопрос 5: Конфигурация констант
**Решение:** Добавить в существующий `src/config.py`.

### Вопрос 6: Данные из zamer_sys
**Решение:** KB Check НЕ читает из zamer_sys напрямую. Данные Avito обрабатываются через Avito Parser → Agent 1 → сохраняются в НАШУ БД. KB Check читает уже обработанные данные из нашей БД.

### Вопрос 7: Данные Avito (min_price)
**Решение:** Flow данных:
```
zamer_sys (Avito исходные) → Avito Parser → Agent 1 → НАША БД (min_price_usd)
                                                            ↓
KB Check ←──────────────────────────────────────────────────┘
```

### Вопрос 8: Курс валют USD/RUB
**Решение:** Использовать бесплатный API https://github.com/fawazahmed0/exchange-api

### Вопрос 9: Формат входных данных eBay
**Решение:** Использовать существующую модель `EbayListing` из `src/models.py`.

### Вопрос 10: Таблицы в новой БД
**Решение:** Спроектировать схему (см. раздел 5).

### Вопрос 11: Новая БД — когда данные?
**Решение:** Спроектировать схему и SQL миграции сейчас. Код готов к подключению — когда будут данные, запустить миграции.

### Вопрос 12: Обработка ошибок БД
**Решение:**
- parts_info недоступна → использовать weight=None (расчёт без доставки)
- zamer_sys недоступна → CRITICAL (нет данных Avito)
- new_db недоступна → CRITICAL (не можем сохранить)
- Retry: exponential backoff, 3 попытки (1-2-4 сек)

---

## 4. СТРУКТУРЫ ДАННЫХ

### 4.1 Входные данные от Orchestrator

Orchestrator (W1) передаёт в KB Check:

```python
@dataclass
class BatchResult:
    session: Session
    groups: list[SmartArticleGroup]
    skipped_items: list[EbayListing]

@dataclass
class SmartArticleGroup:
    smart_article: str
    items: list[EbayListing]

    @property
    def count(self) -> int:
        return len(self.items)

@dataclass
class EbayListing:
    id: int
    number: str  # eBay Item ID
    title: str
    price: Decimal  # USD
    price_without_delivery: Decimal
    delivery_price: Decimal
    condition: str
    location: str
    seller: str
    seller_id: str | None
    item_specifics: dict
    brand_values: list[str]
    article_values: list[str]
    country_region: str
    articles: list[str]
    matched_articles_from_db: list[str]
```

### 4.2 KBData (предзагруженные данные)

```python
from dataclasses import dataclass
from decimal import Decimal
from datetime import datetime

@dataclass
class KBData:
    """Данные из Knowledge Base для одного smart_article."""

    smart_article: str

    # Цена Avito (результат Agent 1)
    min_price_avito_usd: Decimal | None
    min_price_avito_rub: Decimal | None
    min_price_avito_date: datetime | None

    # Физические характеристики
    weight_kg: Decimal | None  # приоритет: Smart таблица → Web Search
    volume_l: Decimal | None
    weight_source: str | None  # "smart" | "web_search" | None

    # Лимиты Agent 2
    agent2_limit_usd: Decimal | None
    agent2_limit_date: datetime | None

    # Лимиты пользователя
    user_limit_usd: Decimal | None
    user_limit_override: bool  # True = OVERRIDE режим (выше формулы)

    # Статусы
    has_reference_photos: bool
    has_web_search_data: bool
    original_count: int  # количество оригиналов на Avito

    # Цена США (если есть Web Search)
    price_usa_usd: Decimal | None
```

### 4.3 KBCheckResult (результат проверки)

```python
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

@dataclass
class KBCheckResult:
    """Результат проверки KB Check."""

    result_type: Literal["REJECT", "NEED_AVITO", "NEED_WEB_SEARCH", "EARLY_EXIT"]

    # Причина (для REJECT)
    reason: str | None  # человекочитаемое описание
    reason_code: str | None  # "formula" | "user_limit" | "agent_limit" | "usa_cheaper" | "no_price"

    # Экономические данные
    max_buy_price: Decimal | None
    delivery_cost: Decimal | None
    margin: Decimal | None

    # Данные для передачи дальше
    kb_data: KBData | None

    # Детали для логирования
    details: dict | None
```

### 4.4 Enum причин REJECT

```python
from enum import Enum

class RejectReason(str, Enum):
    NO_PRICE = "no_price"           # ebay_price отсутствует
    FORMULA = "formula"             # цена выше потолка по формуле
    USER_LIMIT = "user_limit"       # превышен лимит пользователя
    AGENT_LIMIT = "agent_limit"     # fast reject по лимиту Agent 2
    USA_CHEAPER = "usa_cheaper"     # в США дешевле
    EARLY_REJECT = "early_reject"   # невыгодно по данным KB (early exit)
```

---

## 5. СХЕМА ТАБЛИЦ (SQL)

### Полная схема для новой БД

```sql
-- =====================================================
-- СХЕМА ДЛЯ KB CHECK И ПОСЛЕДУЮЩИХ ВОЛН
-- =====================================================

-- Сессии валидации
CREATE TABLE validation_sessions (
    id SERIAL PRIMARY KEY,
    status VARCHAR(20) DEFAULT 'RUNNING',  -- RUNNING, COMPLETED, ERROR
    total_items INT NOT NULL,
    processed_items INT DEFAULT 0,
    skipped_items INT DEFAULT 0,
    started_at TIMESTAMP DEFAULT NOW(),
    finished_at TIMESTAMP,
    error_message TEXT
);

-- Статус артикула (результат Agent 1)
CREATE TABLE article_status (
    smart_article VARCHAR(50) PRIMARY KEY,

    -- Цена Avito
    min_price_avito_usd DECIMAL(10,2),
    min_price_avito_rub DECIMAL(10,2),
    min_price_date TIMESTAMP,

    -- Статистика
    original_count INT DEFAULT 0,
    processed_count INT DEFAULT 0,
    duplicate_groups INT DEFAULT 0,

    -- Статус
    status VARCHAR(20),  -- 'ok', 'insufficient', 'no_originals', 'error'
    incomplete_response BOOLEAN DEFAULT FALSE,

    -- Метаданные
    details JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_article_status_updated ON article_status(updated_at);

-- Эталонные фото (создаёт Agent 1)
CREATE TABLE reference_photos (
    id SERIAL PRIMARY KEY,
    smart_article VARCHAR(50) NOT NULL REFERENCES article_status(smart_article) ON DELETE CASCADE,
    avito_item_id VARCHAR(50) NOT NULL,
    image_order INT NOT NULL,  -- 1-based
    photo_data BYTEA NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(smart_article, avito_item_id, image_order)
);

CREATE INDEX idx_reference_photos_smart ON reference_photos(smart_article);

-- Данные Web Search
CREATE TABLE web_search_data (
    smart_article VARCHAR(50) PRIMARY KEY,

    -- Цена США
    price_usa_usd DECIMAL(10,2),
    price_source VARCHAR(200),  -- URL источника
    price_brand VARCHAR(50),

    -- Физические характеристики
    weight_kg DECIMAL(6,3),
    volume_l DECIMAL(6,3),
    dimensions JSONB,  -- {length, width, height}

    -- Все найденные цены (для аудита)
    all_prices JSONB,

    -- Метаданные поиска
    search_metadata JSONB,  -- {queries_count, pages_count, ...}
    search_date TIMESTAMP DEFAULT NOW()

    -- TTL: ВЕЧНЫЙ (не обновляется автоматически)
);

-- Лимиты Agent 2
CREATE TABLE agent2_limits (
    smart_article VARCHAR(50) PRIMARY KEY,
    limit_usd DECIMAL(10,2) NOT NULL,
    set_date TIMESTAMP NOT NULL DEFAULT NOW(),
    reasoning TEXT
);

CREATE INDEX idx_agent2_limits_date ON agent2_limits(set_date);

-- Лимиты пользователя
CREATE TABLE user_limits (
    smart_article VARCHAR(50) PRIMARY KEY,
    limit_usd DECIMAL(10,2) NOT NULL,
    override_mode BOOLEAN DEFAULT FALSE,  -- True = игнорировать формулу
    set_date TIMESTAMP DEFAULT NOW(),
    set_by VARCHAR(100)  -- кто установил
);

-- История решений Agent 2
CREATE TABLE decision_history (
    id SERIAL PRIMARY KEY,
    smart_article VARCHAR(50) NOT NULL,
    ebay_item_id VARCHAR(50) NOT NULL,

    -- Решение
    decision VARCHAR(20) NOT NULL,  -- 'BUY', 'REJECT', 'CLARIFY'
    reject_reason VARCHAR(50),  -- 'fake', 'price', 'quality', 'incomplete', 'usa_cheaper'

    -- Цены
    ebay_price_usd DECIMAL(10,2),
    max_price_usd DECIMAL(10,2),

    -- Анализ
    reasoning_summary TEXT,  -- краткое обоснование
    full_response JSONB,  -- полный ответ модели

    -- Метаданные
    processing_time_ms INT,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_decision_history_smart ON decision_history(smart_article);
CREATE INDEX idx_decision_history_ebay ON decision_history(ebay_item_id);
CREATE INDEX idx_decision_history_decision ON decision_history(decision);

-- Результаты валидации (финальные решения)
CREATE TABLE validation_results (
    id SERIAL PRIMARY KEY,
    session_id INT REFERENCES validation_sessions(id),
    ebay_item_id VARCHAR(50) UNIQUE NOT NULL,
    smart_article VARCHAR(50),

    -- Решение
    decision VARCHAR(20) NOT NULL,  -- 'BUY', 'REJECT', 'CLARIFY'
    reject_reason VARCHAR(50),
    reject_stage VARCHAR(50),  -- на каком этапе отклонено

    -- Цены
    ebay_price_usd DECIMAL(10,2),
    max_price_usd DECIMAL(10,2),
    min_price_avito_usd DECIMAL(10,2),
    price_usa_usd DECIMAL(10,2),

    -- Физика
    weight_kg DECIMAL(6,3),
    weight_source VARCHAR(20),  -- 'smart', 'web_search', 'agent2'

    -- Анализ модели
    model_response JSONB,
    chain_of_thought TEXT,

    -- Для CLARIFY
    seller_message TEXT,

    -- Метаданные
    processing_time_ms INT,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_validation_results_session ON validation_results(session_id);
CREATE INDEX idx_validation_results_smart ON validation_results(smart_article);
CREATE INDEX idx_validation_results_decision ON validation_results(decision);

-- История обработки (для дедупликации)
CREATE TABLE processing_history (
    ebay_item_id VARCHAR(50) PRIMARY KEY,
    smart_article VARCHAR(50),
    last_processed TIMESTAMP DEFAULT NOW(),
    decision VARCHAR(20),
    session_id INT
);

-- Кэш курсов валют
CREATE TABLE exchange_rates (
    currency_pair VARCHAR(10) PRIMARY KEY,  -- 'USD_RUB'
    rate DECIMAL(12,6) NOT NULL,
    source VARCHAR(100),
    fetched_at TIMESTAMP DEFAULT NOW()
);
```

---

## 6. API И ЗАВИСИМОСТИ

### 6.1 Exchange API (курс валют)

**Репозиторий:** https://github.com/fawazahmed0/exchange-api

**URL запроса:**
```
https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json
```

**Fallback URL:**
```
https://latest.currency-api.pages.dev/v1/currencies/usd.json
```

**Формат ответа:**
```json
{
  "date": "2025-12-27",
  "usd": {
    "rub": 103.5,
    "eur": 0.95,
    ...
  }
}
```

**Курс USD → RUB:** `response['usd']['rub']`

**Особенности:**
- Бесплатный, без rate limits
- Обновляется ежедневно
- 200+ валют + криптовалюты

**Пример кода (httpx):**

```python
import httpx
from decimal import Decimal
from datetime import datetime

class ExchangeRateClient:
    """Клиент для получения курсов валют."""

    PRIMARY_URL = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"
    FALLBACK_URL = "https://latest.currency-api.pages.dev/v1/currencies/usd.json"

    def __init__(self, cache_ttl_seconds: int = 3600):
        self.cache_ttl = cache_ttl_seconds
        self._cache: dict | None = None
        self._cache_time: datetime | None = None

    async def get_usd_rub_rate(self) -> Decimal | None:
        """@alg: currency/get-exchange-rate

        Получение курса USD/RUB с fallback и кэшированием.
        """
        # Проверка кэша
        if self._is_cache_valid():
            return Decimal(str(self._cache.get('rub')))

        async with httpx.AsyncClient(timeout=10.0) as client:
            for url in [self.PRIMARY_URL, self.FALLBACK_URL]:
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    data = resp.json()

                    # Кэшируем
                    self._cache = data.get('usd', {})
                    self._cache_time = datetime.now()

                    rate = self._cache.get('rub')
                    return Decimal(str(rate)) if rate else None

                except httpx.HTTPError:
                    continue

        return None

    def _is_cache_valid(self) -> bool:
        if not self._cache_time or not self._cache:
            return False
        elapsed = (datetime.now() - self._cache_time).total_seconds()
        return elapsed < self.cache_ttl
```

### 6.2 Зависимости Python

```
asyncpg>=0.29.0      # PostgreSQL async
httpx>=0.25.0        # HTTP клиент (для Exchange API)
pydantic>=2.0.0      # Модели данных (уже используется)
```

### 6.3 Существующие модули

| Модуль | Файл | Что использовать |
|--------|------|------------------|
| Models | `src/models.py` | EbayListing, Session, SmartArticleGroup, BatchResult |
| DB Connection | `src/db/connection.py` | get_smart_db_pool(), find_smart_by_article() |
| Config | `src/config.py` | SMART_DB_* параметры |

---

## 7. ФАЙЛЫ ДЛЯ СОЗДАНИЯ

### Структура модуля kb_check

```
src/
├── kb_check/
│   ├── __init__.py           # Экспорт публичного API
│   ├── models.py             # KBData, KBCheckResult, RejectReason
│   ├── calculations.py       # calculate_max_buy_price(), формула маржи
│   ├── loader.py             # KBDataLoader — загрузка из БД
│   ├── checker.py            # KBChecker — основная логика проверок
│   └── constants.py          # Константы (или в config.py)
├── currency/
│   ├── __init__.py
│   └── exchange.py           # ExchangeRateClient
├── db/
│   └── migrations/
│       └── 001_kb_check_schema.sql  # SQL схема
└── config.py                 # Добавить константы KB Check
```

### Описание файлов

| Файл | Назначение | Маркеры @alg: |
|------|------------|---------------|
| `kb_check/models.py` | Dataclass'ы KBData, KBCheckResult | — |
| `kb_check/calculations.py` | Формула маржи | docs: margin-formula |
| `kb_check/loader.py` | Загрузка данных батчем из БД | 2.1 |
| `kb_check/checker.py` | Логика проверок | 2.2-2.17 |
| `currency/exchange.py` | Клиент Exchange API | — |

---

## 8. КОНСТАНТЫ И КОНФИГ

### Добавить в src/config.py

```python
import os

# =====================================================
# KB CHECK CONFIGURATION
# =====================================================

# Формула маржи
DELIVERY_RATE_USD_PER_KG = float(os.getenv("DELIVERY_RATE", "18.0"))  # $18/кг
MARGIN_PERCENT = float(os.getenv("MARGIN_PERCENT", "0.10"))  # 10%
MARGIN_MIN_USD = float(os.getenv("MARGIN_MIN", "20.0"))  # минимум $20

# TTL для данных
MIN_PRICE_TTL_DAYS = int(os.getenv("MIN_PRICE_TTL_DAYS", "30"))  # устаревание цены Avito
AGENT2_LIMIT_TTL_DAYS = int(os.getenv("AGENT2_LIMIT_TTL_DAYS", "60"))  # TTL лимита Agent 2

# Пороги
MIN_ORIGINAL_COUNT = int(os.getenv("MIN_ORIGINAL_COUNT", "5"))  # минимум оригиналов

# Exchange API
EXCHANGE_CACHE_TTL_SECONDS = int(os.getenv("EXCHANGE_CACHE_TTL", "3600"))  # 1 час

# Retry
DB_RETRY_COUNT = int(os.getenv("DB_RETRY_COUNT", "3"))
DB_RETRY_DELAY_SECONDS = [1, 2, 4]  # exponential backoff
```

### Формула маржи (docs: margin-formula)

```
max_buy_price = min_price_avito - delivery - margin

где:
  delivery = weight_kg × $18 (DELIVERY_RATE_USD_PER_KG)
  margin = MAX(min_price_avito × 10%, $20) (MARGIN_PERCENT, MARGIN_MIN_USD)

Если weight_kg = None:
  delivery = 0 (предварительный расчёт без доставки)

Если max_buy_price <= 0:
  REJECT "невыгодно при любой цене"
```

---

## 9. МАРШРУТИЗАЦИЯ (FLOW)

### Входы и выходы KB Check

```
                    BatchResult.groups
                           │
                           ▼
              ┌────────────────────────┐
              │  orchestrator/         │
              │  process-stage-kb-check│  (task 2.1)
              │  Пакетная загрузка БД  │
              └───────────┬────────────┘
                          │
                          ▼
              ┌────────────────────────┐
              │  kb-check/start        │  (task 2.2)
              │  Точка входа           │
              └───────────┬────────────┘
                          │
                          ▼
              ┌────────────────────────┐
              │  validate-input-data   │  (task 2.3)
              └───────────┬────────────┘
                          │
         ┌────────────────┼────────────────┐
         │                │                │
         ▼                ▼                ▼
   exit-reject      check-price      exit-need-avito
   -no-price        -limits          (min_price нет)
         │                │
         │                ▼
         │     ┌────────────────────────┐
         │     │  check-price-limits    │  (task 2.4)
         │     └───────────┬────────────┘
         │                 │
         │    ┌────────────┼────────────┐
         │    │            │            │
         │    ▼            ▼            ▼
         │  exit-reject  exit-reject  check-agent-max
         │  -formula     -user
         │                              │
         │                              ▼
         │               ┌────────────────────────┐
         │               │  check-agent-max       │  (task 2.5)
         │               └───────────┬────────────┘
         │                           │
         │              ┌────────────┼────────────┐
         │              │            │            │
         │              ▼            ▼            │
         │        exit-reject   check-usa-early  │
         │        -agent                         │
         │                           │           │
         │                           ▼           │
         │               ┌────────────────────────┐
         │               │  check-usa-early      │  (task 2.6)
         │               └───────────┬────────────┘
         │                           │
         │              ┌────────────┼────────────┐
         │              │                         │
         │              ▼                         ▼
         │        exit-reject          check-all-data-in-kb
         │        -usa
         │                                       │
         │                                       ▼
         │               ┌────────────────────────────────────┐
         │               │  check-all-data-in-kb              │  (task 2.12)
         │               │  Маршрутизация                     │
         │               └───────────┬────────────────────────┘
         │                           │
         │    ┌──────────────────────┼──────────────────────┐
         │    │                      │                      │
         │    ▼                      ▼                      ▼
         │  exit-need-avito   exit-need-web-search   calc-point-1-early-exit
         │  (нет фото)        (есть фото, нет WS)    (все данные есть)
         │                                                  │
         │                                                  ▼
         │                           ┌────────────────────────────────────┐
         │                           │  calc-point-1-early-exit          │  (task 2.13)
         │                           │  Полный расчёт                    │
         │                           └───────────┬────────────────────────┘
         │                                       │
         │                          ┌────────────┼────────────┐
         │                          │                         │
         │                          ▼                         ▼
         │                   exit-early-reject         exit-early-to-agent2
         │                                                    │
         │                                                    │
         ▼                                                    ▼
┌─────────────────────┐                          ┌─────────────────────┐
│  Results Storage    │                          │  Agent 2            │
│  (REJECT)           │                          │  (EARLY EXIT)       │
└─────────────────────┘                          └─────────────────────┘
```

### Что передаётся на выходах

| Exit-узел | Куда | Данные |
|-----------|------|--------|
| `exit-reject-*` | Results Storage | ebay_item_id, decision="REJECT", reason_code, экономика |
| `exit-need-avito` | orchestrator → Avito Parser | smart_article, артикулы из smart.артикул[] |
| `exit-need-web-search` | orchestrator → Web Search | smart_article, kb_data |
| `exit-early-to-agent2` | orchestrator → Agent 2 | smart_article, kb_data, эталоны из БД |

---

## 10. ГРАНИЧНЫЕ СЛУЧАИ

### Из detail-wave-2.md (закрытые вопросы)

| Случай | Обработка |
|--------|-----------|
| ebay_price = NULL | REJECT "цена eBay не указана" |
| min_price_avito отсутствует | exit-need-avito (первое объявление) |
| max_buy_price <= 0 | REJECT "невыгодно при любой цене" |
| weight = None | расчёт без доставки (delivery = 0) |
| Лимит Agent 2 выше формулы | игнорировать лимит (устарел) |
| Лимит Agent 2 старше TTL | игнорировать лимит |
| Ошибка загрузки БД | retry 3 раза → fail batch |
| Ошибка обработки группы | skip группы (batch продолжается) |

### Дополнительные

| Случай | Обработка |
|--------|-----------|
| parts_info недоступна | weight = None (расчёт без доставки) |
| Exchange API недоступен | использовать последний кэшированный курс |
| Все группы отклонены | batch завершён успешно (все REJECT) |
| Пустой batch | ничего не делать, вернуть пустой результат |

---

## 11. СЛЕДУЮЩИЕ ШАГИ

### Порядок реализации

1. **Создать модели** (`src/kb_check/models.py`)
   - KBData, KBCheckResult, RejectReason
   - Маркеры @alg: не нужны (это dataclass'ы)

2. **Создать calculations.py**
   - `calculate_max_buy_price(min_price_avito, weight_kg) -> Decimal`
   - `calculate_delivery(weight_kg) -> Decimal`
   - `calculate_margin(min_price_avito) -> Decimal`
   - Маркер: @alg: kb-check/calc-point-1-early-exit (частично)

3. **Создать currency/exchange.py**
   - ExchangeRateClient с кэшированием
   - Fallback URL

4. **Создать loader.py**
   - `KBDataLoader.load_batch(smart_articles: list[str]) -> dict[str, KBData]`
   - Один JOIN или параллельные запросы
   - Маркер: @alg: orchestrator/process-stage-kb-check

5. **Создать checker.py**
   - `KBChecker.check(group: SmartArticleGroup, kb_data: KBData) -> KBCheckResult`
   - Вся логика проверок
   - Маркеры: @alg: kb-check/* для каждого метода

6. **Добавить константы в config.py**

7. **Создать SQL миграцию**
   - `src/db/migrations/001_kb_check_schema.sql`

8. **Обновить orchestrator.py**
   - Добавить вызов KB Check этапа
   - Маркер: @alg: orchestrator/process-stage-kb-check

9. **Обновить algorithms.yaml**
   - Добавить file: для каждого шага
   - Установить impl_status: partial

10. **Запустить /validate**

---

## 12. ССЫЛКИ НА ФАЙЛЫ

| Файл | Описание |
|------|----------|
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/algorithms.yaml` | Полная спецификация |
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/docs/detail-wave-2.md` | Решения по вопросам W2 |
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/models.py` | Существующие модели |
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/db/connection.py` | Подключение к БД |
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/config.py` | Конфигурация |
| `/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/orchestrator/orchestrator.py` | Orchestrator (W1) |

---

## 13. ВАЖНЫЕ ЗАМЕЧАНИЯ

1. **KB Check НЕ делает запросов к БД** — все данные загружены батчем в orchestrator/process-stage-kb-check (task 2.1)

2. **Параллельность** — группы обрабатываются через asyncio.gather без ограничения

3. **Конвертация валют** — Agent 1 сразу сохраняет min_price в USD, KB Check не конвертирует

4. **Лимит пользователя** — привязан к артикулу, имеет приоритет над формулой (если OVERRIDE)

5. **TTL данных:**
   - min_price_avito: MIN_PRICE_TTL_DAYS (если устарело → Agent 1)
   - agent2_limit: AGENT2_LIMIT_TTL_DAYS (60 дней по умолчанию)
   - web_search: ВЕЧНЫЙ (не обновляется)

6. **Эталонные фото** — BYTEA в PostgreSQL, 1-10 штук, выбирает Agent 1, при каждом вызове Agent 1 заменяются

---

*Документ создан для передачи контекста. При вопросах — смотреть algorithms.yaml и docs/detail-wave-2.md.*
