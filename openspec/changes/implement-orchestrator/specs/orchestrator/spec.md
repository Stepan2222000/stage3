# Спецификация Orchestrator

## ADDED Requirements

### Requirement: Точка входа для обработки batch

Система SHALL принимать batch eBay объявлений и создавать сессию обработки.

#### Scenario: Успешная инициализация batch
- **WHEN** orchestrator получает список eBay объявлений
- **THEN** создать новую сессию со статусом 'RUNNING'
- **AND** дедуплицировать объявления по ebay_item_id
- **AND** сгруппировать объявления по smart_article
- **AND** начать поэтапную обработку

#### Scenario: Пустой batch
- **WHEN** orchestrator получает пустой список
- **THEN** создать сессию со статусом 'COMPLETED'
- **AND** установить processed_items = 0

---

### Requirement: Управление сессиями

Система SHALL отслеживать сессии обработки в базе данных.

#### Scenario: Создание сессии
- **WHEN** начинается обработка batch
- **THEN** вставить запись в таблицу sessions
- **AND** установить status = 'RUNNING'
- **AND** установить total_items = количество уникальных ebay_item_id

#### Scenario: Завершение сессии
- **WHEN** все items обработаны
- **THEN** обновить status = 'COMPLETED'
- **AND** установить completed_at timestamp

#### Scenario: Ошибка сессии
- **WHEN** происходит критическая ошибка (к примеру Невалидный JSON от Agent 2)
- **THEN** обновить status = 'FAILED'
- **AND** установить completed_at timestamp

---

### Requirement: Поэтапная обработка

Система SHALL обрабатывать items через 6 этапов по порядку: KB Check, Avito Parser, Agent 1, Web Search, Agent 2, Results Storage.

#### Scenario: Нормальный переход между этапами
- **WHEN** этап завершается успешно
- **THEN** перейти к следующему этапу на основе decision-логики

#### Scenario: Обработка ошибок этапа
- **WHEN** ошибка происходит в KB Check, Avito Parser или Agent 1
- **THEN** пропустить затронутую группу
- **AND** продолжить обработку остальных групп

---

### Requirement: Группировка по Smart Article

Система SHALL группировать eBay объявления по smart_article для эффективной batch-обработки.

#### Scenario: Группировка по smart_article
- **WHEN** batch содержит объявления с одинаковым smart_article
- **THEN** сгруппировать их вместе
- **AND** обработать группу один раз для KB Check, Avito Parser, Agent 1, Web Search
- **AND** обработать каждый item отдельно для Agent 2 (разные ebay_price)

---

### Requirement: Decision-узел - Проверка необходимости Agent 1

Система SHALL определять, требуется ли обработка Agent 1, на основе количества newly_parsed.

#### Scenario: Новые объявления распарсены
- **WHEN** newly_parsed > 0 (после Avito Parser)
- **THEN** направить на этап Agent 1

#### Scenario: Нет новых объявлений
- **WHEN** newly_parsed = 0
- **THEN** направить на проверку валидности кэша

---

### Requirement: Decision-узел - Валидация кэша

Система SHALL валидировать закэшированные данные Avito когда новый парсинг не происходил.

#### Scenario: Данные Avito отсутствуют
- **WHEN** avito_status = null
- **THEN** REJECT с причиной 'no_avito_data'

#### Scenario: Закэшированные данные недостаточны
- **WHEN** avito_status != 'ok'
- **THEN** REJECT с причиной 'cached_insufficient'

#### Scenario: Кэш валиден
- **WHEN** avito_status = 'ok' AND original_count >= 5
- **THEN** направить на проверку данных web search

---

### Requirement: Decision-узел - Проверка количества оригиналов

Система SHALL проверять минимальное количество оригиналов после фильтрации Agent 1.

#### Scenario: Достаточно оригиналов
- **WHEN** original_count >= 5
- **THEN** перейти к сравнению цен (Точка 2)

#### Scenario: Недостаточно оригиналов
- **WHEN** original_count < 5
- **THEN** REJECT с причиной 'insufficient_originals'

---

### Requirement: Сравнение цен Точка 2

Система SHALL сравнивать ebay_price с max_buy_price (полученным от mock Agent 1).

#### Scenario: Цена в пределах лимита
- **WHEN** ebay_price <= max_buy_price (от mock)
- **THEN** перейти к проверке данных web search

#### Scenario: Цена слишком высокая
- **WHEN** ebay_price > max_buy_price
- **THEN** REJECT с причиной 'price_too_high'

---

### Requirement: Decision-узел - Проверка данных Web Search

Система SHALL проверять наличие данных web search перед Agent 2.

#### Scenario: Данные существуют
- **WHEN** запись web_search_data существует для smart_article
- **THEN** перейти напрямую к Agent 2

#### Scenario: Данные отсутствуют
- **WHEN** web_search_data не существует
- **THEN** направить на этап Web Search

---

### Requirement: Сравнение цен Точка 3

Система SHALL сравнивать ebay_price с min_price_usa (полученным от mock Web Search).

#### Scenario: Цена США недоступна
- **WHEN** min_price_usa = null (от mock)
- **THEN** пропустить сравнение и перейти к Agent 2

#### Scenario: eBay дешевле чем США
- **WHEN** ebay_price < min_price_usa
- **THEN** перейти к Agent 2

#### Scenario: США дешевле
- **WHEN** ebay_price >= min_price_usa
- **THEN** REJECT с причиной 'usa_cheaper'

---

### Requirement: Обработка решений

Система SHALL обрабатывать решения Agent 2 и направлять в Results Storage.

#### Scenario: Решение Buy
- **WHEN** Agent 2 возвращает decision = 'buy'
- **THEN** сохранить в results_storage с max_buy_price

#### Scenario: Решение Reject
- **WHEN** Agent 2 возвращает decision = 'reject'
- **THEN** сохранить в results_storage с reject_type и reasoning

#### Scenario: Решение Clarify
- **WHEN** Agent 2 возвращает decision = 'clarify'
- **THEN** сохранить в results_storage с clarify_message

---

### Requirement: Обработка REJECT

Система SHALL записывать все причины отклонения в validation_history.

#### Scenario: REJECT no_avito_data
- **WHEN** данные Avito недоступны
- **THEN** записать reject_type = 'no_avito_data'

#### Scenario: REJECT cached_insufficient
- **WHEN** закэшированные данные имеют недостаточно оригиналов
- **THEN** записать reject_type = 'cached_insufficient'

#### Scenario: REJECT insufficient_originals
- **WHEN** original_count < 5 после Agent 1
- **THEN** записать reject_type = 'insufficient_originals'

#### Scenario: REJECT price_too_high
- **WHEN** ebay_price > max_buy_price
- **THEN** записать reject_type = 'price_too_high'

#### Scenario: REJECT usa_cheaper
- **WHEN** ebay_price >= min_price_usa
- **THEN** записать reject_type = 'usa_cheaper'

---

### Requirement: Проверка завершения Batch

Система SHALL проверять, все ли items обработаны после каждой финализации.

#### Scenario: Batch завершён
- **WHEN** processed_items == total_items
- **THEN** перейти к exit-batch-completed

#### Scenario: Остались items
- **WHEN** processed_items < total_items
- **THEN** продолжить обработку следующего этапа

---

### Requirement: Обработка ошибок

Система SHALL обрабатывать ошибки в mock-классах без остановки batch.

#### Scenario: Ошибка в mock
- **WHEN** mock-класс возвращает ошибку
- **THEN** залогировать ошибку
- **AND** пропустить затронутый item/группу
- **AND** продолжить обработку batch
