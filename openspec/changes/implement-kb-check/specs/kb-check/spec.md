# Capability: KB Check

Knowledge Base Check — первый этап валидации после группировки. Выполняет быстрые проверки на основе кэшированных данных для экономии ресурсов.

## ADDED Requirements

### Requirement: Batch Data Loading

Система SHALL загружать данные из Knowledge Base пакетно (один SQL запрос на весь batch).

#### Scenario: Load data for multiple smart articles
- **GIVEN** batch содержит 50 групп с разными smart_article
- **WHEN** KB Check запускается
- **THEN** выполняется ОДИН SQL запрос к smart_article_status
- **AND** возвращается dict[smart_article, SmartArticleData] для всех групп

#### Scenario: Missing data for smart article
- **GIVEN** smart_article отсутствует в smart_article_status
- **WHEN** load_batch_data() вызывается
- **THEN** для этого smart_article возвращается None
- **AND** группа направляется в NEED_AVITO (стандартный flow)

---

### Requirement: Formula Max Price Calculation

Система SHALL рассчитывать максимальную цену покупки по формуле:
```
max_buy_price = min_price_avito - delivery - margin

где:
  delivery = weight_kg × $18 (или 0 если вес неизвестен)
  margin = MAX(min_price_avito × 10%, $20)
```

#### Scenario: Full calculation with weight
- **GIVEN** min_price_avito = $100, weight = 0.5 kg
- **WHEN** calculate_max_buy_price() вызывается
- **THEN** delivery = 0.5 × $18 = $9
- **AND** margin = MAX($10, $20) = $20
- **AND** max_buy_price = $100 - $9 - $20 = $71

#### Scenario: Calculation without weight
- **GIVEN** min_price_avito = $100, weight = None
- **WHEN** calculate_max_buy_price() вызывается
- **THEN** delivery = $0
- **AND** margin = MAX($10, $20) = $20
- **AND** max_buy_price = $100 - $0 - $20 = $80

#### Scenario: Low price item
- **GIVEN** min_price_avito = $50, weight = 0.5 kg
- **WHEN** calculate_max_buy_price() вызывается
- **THEN** delivery = $9
- **AND** margin = MAX($5, $20) = $20
- **AND** max_buy_price = $50 - $9 - $20 = $21

---

### Requirement: Fast Reject - Formula Check

Система SHALL отклонять товар если цена eBay выше расчётного потолка.

#### Scenario: Price above formula max
- **GIVEN** ebay_price = $100, max_buy_price = $71
- **WHEN** _check_formula() вызывается
- **THEN** возвращается RejectResult(type='price')
- **AND** группа направляется в REJECT

#### Scenario: Price within formula max
- **GIVEN** ebay_price = $70, max_buy_price = $71
- **WHEN** _check_formula() вызывается
- **THEN** возвращается None
- **AND** проверка продолжается

---

### Requirement: Fast Reject - User Max Price

Система SHALL отклонять товар если цена eBay выше лимита пользователя.

#### Scenario: Price above user limit
- **GIVEN** ebay_price = $100, user_max_price = $80
- **WHEN** _check_user_max() вызывается
- **THEN** возвращается RejectResult(type='user_limit')

#### Scenario: No user limit set
- **GIVEN** ebay_price = $100, user_max_price = None
- **WHEN** _check_user_max() вызывается
- **THEN** возвращается None (проверка пропускается)

---

### Requirement: Fast Reject - Agent Max Price with TTL

Система SHALL отклонять товар если цена eBay выше лимита Agent 2, при условии что TTL не истёк.

TTL = 60 дней (из config.AGENT_MAX_PRICE_TTL_DAYS)

#### Scenario: Price above valid agent limit
- **GIVEN** ebay_price = $100, agent_max_price = $90
- **AND** agent_max_price_date = 30 дней назад
- **WHEN** _check_agent_max() вызывается
- **THEN** возвращается RejectResult(type='agent_limit')

#### Scenario: Agent limit expired (TTL)
- **GIVEN** ebay_price = $100, agent_max_price = $90
- **AND** agent_max_price_date = 70 дней назад
- **WHEN** _check_agent_max() вызывается
- **THEN** возвращается None (лимит игнорируется, нужен пересмотр)

#### Scenario: Agent limit above formula
- **GIVEN** agent_max_price = $100, formula_max_price = $71
- **WHEN** _check_agent_max() вызывается
- **THEN** возвращается None (формула изменилась, нужен пересмотр)

---

### Requirement: Fast Reject - USA Price Check

Система SHALL отклонять товар если цена eBay >= цены в США.

#### Scenario: eBay price equals USA price
- **GIVEN** ebay_price = $100, min_price_usa = $100
- **WHEN** _check_usa_early() вызывается
- **THEN** возвращается RejectResult(type='usa_cheaper')

#### Scenario: eBay price above USA price
- **GIVEN** ebay_price = $100, min_price_usa = $95
- **WHEN** _check_usa_early() вызывается
- **THEN** возвращается RejectResult(type='usa_cheaper')

#### Scenario: No USA price data
- **GIVEN** ebay_price = $100, min_price_usa = None
- **WHEN** _check_usa_early() вызывается
- **THEN** возвращается None (проверка пропускается)

---

### Requirement: Routing Decision

Система SHALL определять маршрут обработки на основе полноты данных в KB.

Маршруты:
- EARLY_EXIT_AGENT2 — все данные есть, пропуск к Agent 2
- NEED_WEB_SEARCH — есть фото, нет Web Search данных
- NEED_AVITO — нет фото или недостаточно оригиналов

#### Scenario: Early exit to Agent 2
- **GIVEN** reference_photos_exist = true
- **AND** web_search_data_exist = true
- **AND** avito_status = 'ok', original_count >= 5
- **WHEN** _determine_routing() вызывается
- **THEN** возвращается EARLY_EXIT_AGENT2

#### Scenario: Need Web Search
- **GIVEN** reference_photos_exist = true
- **AND** web_search_data_exist = false
- **WHEN** _determine_routing() вызывается
- **THEN** возвращается NEED_WEB_SEARCH

#### Scenario: Need Avito Parser
- **GIVEN** reference_photos_exist = false
- **WHEN** _determine_routing() вызывается
- **THEN** возвращается NEED_AVITO

#### Scenario: Insufficient originals
- **GIVEN** reference_photos_exist = true
- **AND** original_count = 3 (< 5)
- **WHEN** _determine_routing() вызывается
- **THEN** возвращается NEED_AVITO

---

### Requirement: Input Validation

Система SHALL отклонять группу если обязательные данные отсутствуют.

#### Scenario: Missing min_price_avito
- **GIVEN** min_price_avito = null
- **WHEN** _validate_input_data() вызывается
- **THEN** возвращается RejectResult(type='error')
- **AND** routing = REJECT

---

### Requirement: Order of Checks

Система SHALL выполнять проверки в определённом порядке:

1. validate_input_data
2. check_formula
3. check_user_max
4. check_agent_max
5. check_usa_early
6. determine_routing

#### Scenario: First reject wins
- **GIVEN** ebay_price = $150
- **AND** max_buy_price = $71 (formula reject)
- **AND** user_max_price = $100 (также reject)
- **WHEN** check() вызывается
- **THEN** возвращается reject с type='price' (формула первая)

---

## Related Capabilities

- **orchestrator** — вызывает KB Check, использует routing_decision
- **agent-1** — обновляет smart_article_status (min_price_avito, original_count)
- **web-search** — обновляет smart_article_status (min_price_usa, weight)
- **agent-2** — обновляет smart_article_status (agent_max_price)
- **results-storage** — сохраняет reject результаты
