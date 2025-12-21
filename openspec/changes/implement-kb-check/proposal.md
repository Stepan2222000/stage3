# Change: Implement KB Check

## Why

KB Check — первый этап валидации после группировки. Его задача — **быстрый отказ (fast reject)** для экономии ресурсов: если товар заведомо невыгоден, не тратим время на Avito Parser, Agent 1, Web Search и Agent 2.

Сейчас KB Check — это **mock-заглушка**, возвращающая hardcoded значения. Нужна полная реализация:
- Пакетная загрузка данных из БД
- 4 проверки fast reject
- Маршрутизация (early exit к Agent 2 если все данные есть)

## What Changes

### 1. Новая таблица БД: `smart_article_status`

Хранит кэшированные данные по каждому smart_article:
- `min_price_avito_usd` — минимальная цена оригинала на Avito (от Agent 1)
- `original_count` — количество уникальных оригиналов
- `avito_status` — 'ok' / 'insufficient_originals' / null
- `reference_photos_exist` — BOOLEAN флаг наличия эталонных фото
- `web_search_data_exist` — был ли Web Search
- `min_price_usa` — цена в США (от Web Search)
- `weight` — вес товара в кг
- `user_max_price` — лимит пользователя (ручной ввод)
- `agent_max_price` — лимит от Agent 2
- `agent_max_price_date` — дата установки лимита (для TTL)

### 2. Новая таблица БД: `reference_photos_data`

Хранит бинарные данные эталонных фото:
- `smart_article` — FK на smart_article_status
- `photo_index` — порядковый номер (0-9)
- `photo_data` — BYTEA бинарные данные фото
- `source_url` — оригинальный URL (для отладки)
- `content_type` — MIME тип (image/jpeg, image/png)
- `created_at` — когда сохранено

Agent 1 сохраняет до 10 фото, Agent 2 получает готовые бинарные данные.

### 3. Реализация класса `KBCheck` (замена MockKBCheck)

**Пакетная загрузка:**
- Один SQL запрос загружает данные для ВСЕХ smart_article в batch

**4 проверки Fast Reject:**
1. `check-formula` — ebay_price > max_buy_price (по формуле) → REJECT
2. `check-user-max` — ebay_price > user_max_price → REJECT
3. `check-agent-max` — ebay_price > agent_max_price (если TTL < 60 дней) → REJECT
4. `check-usa-early` — ebay_price >= min_price_usa → REJECT

**Маршрутизация:**
- Все данные в KB → early exit к Agent 2 (пропуск Avito, Agent 1, Web Search)
- Есть фото, нет Web Search → к Web Search
- Нет фото или мало оригиналов → к Avito Parser

### 4. Обновление `KBCheckResult` модели

Расширение полей для передачи данных между этапами:
- `min_price_usa`
- `weight`
- `user_max_price`
- `agent_max_price`
- `reference_photos_exist` (BOOLEAN флаг наличия фото)
- `web_search_data_exist`
- `routing_decision` — куда направить группу

### 5. Интеграция с Orchestrator

Orchestrator использует `routing_decision` для маршрутизации:
- `early_exit_agent2` → пропуск к Agent 2
- `need_web_search` → к Web Search
- `need_avito` → к Avito Parser
- `reject` → к Results Storage

## Impact

- **Affected specs**: новая capability `kb-check`
- **Affected code**:
  - `src/db/schema.sql` — новая таблица
  - `src/stages/kb_check.py` — полная реализация
  - `src/models.py` — расширение KBCheckResult
  - `src/orchestrator/orchestrator.py` — использование routing_decision
- **New migrations**: `002_add_smart_article_status.sql`

## Risks

1. **Нет данных в smart_article_status при первом запуске**
   - Mitigation: если данных нет → направляем в Avito Parser (стандартный flow)

2. **Производительность пакетного запроса**
   - Mitigation: индексы на smart_article, batch размером до 1000

3. **Рассинхронизация данных**
   - Mitigation: Agent 1, Web Search, Agent 2 обновляют smart_article_status после каждого прохода

## Success Criteria

- [ ] Таблица `smart_article_status` создана с правильной схемой
- [ ] Пакетная загрузка данных работает (один запрос на весь batch)
- [ ] Все 4 fast reject проверки работают корректно
- [ ] Маршрутизация early exit работает
- [ ] Формула max_buy_price рассчитывается правильно
- [ ] TTL 60 дней для agent_max_price соблюдается
- [ ] MockKBCheck заменён на реальный KBCheck
