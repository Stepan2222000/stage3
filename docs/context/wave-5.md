# План реализации: Wave 5 (Agent 2)

**Scope:** tasks 5.1 - 5.26
**Алгоритм:** agent-2 (финальный арбитр покупки)
**Дата создания:** 2026-01-18
**Последнее обновление:** 2026-01-18

---

> **ВАЖНО:** Схемы баз данных, точные конфигурации параметров, названия таблиц и полей могут уточняться и дорабатываться в процессе реализации. Данный план описывает бизнес-логику и архитектуру, конкретные технические детали определяются при написании кода.

---

Вся работа проходит в папках и файлах /Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/stages/agent2
также можно работать с [ ](../../src/config.py)
/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/models
/Users/stepanorlov/Desktop/STERTED/local-validation/local_validator/stage3/src/db
[text](wave-5.md) (в этом файле просто бренды)
обязателен запуск ранера и долгий прогон с доведением до идеала


Старайся лишние файлы не сомтреть

ГЛАВНОЕ ПРАВИЛО, ТЕСТИРУЙ И РАБОТАЙ ОЧЕНЬ ДОЛГО, тетируй и проверяй


## Технические детали

- **API ключ:** Fireworks AI
- **Модель:** `accounts/fireworks/models/qwen3-vl-235b-a22b-thinking`
- **Reputation API URL:** http://81.30.105.134:8081
- **OpenAI SDK:** версия 2.11.0 минимум
- **Библиотеки:** использовать актуальные версии
- **Документация:** обязательно использовать ref MCP и web search для поиска информации

---

## 0. Принципы (из algorithms.yaml)

### Принципы проекта (principles.project)

#### error_persistence
ВСЕ ошибки сохраняются в БД для дальнейшей отладки.

**Типы ошибок:**

1. **Обработанные ошибки** (есть явный обработчик):
   - Невалидный JSON от моделей → REJECT + сохранение raw
   - Таймаут API → retry → сохранение если не помогло
   - Ошибка БД → retry → FATAL если не помогло

2. **Ошибки "не по плану"** (НЕТ явного обработчика):
   - Непредвиденные исключения (KeyError, AttributeError, и т.д.)
   - Ловятся верхнеуровневым обработчиком модуля
   - Сохраняются в БД
   - Логируются с полным traceback
   - Batch продолжается (товар пропускается)

**НЕ является ошибкой:**
- Бизнес-reject (цена высокая, подделка, США дешевле)
- Пустые результаты поиска (это валидный результат)
- Нормальные exit-ветки

**Поведение:**
- Любая ошибка сохраняется по месту возникновения
- Ошибка НЕ останавливает batch (кроме критических: БД недоступна)
- После batch — сводка по ошибкам в консоль

#### incremental_persistence
Результаты фиксируются динамически по мере поступления.

- Каждый обработанный элемент сохраняется в БД сразу после обработки, а не в конце batch
- При сбое — уже обработанные данные не теряются
- При перезапуске — пропускаем сохранённые (проверка статуса в БД)

#### efficient_db_operations
Работа с БД — максимально быстро, но без overengineering.

**Когда батчи нужны:**
- Загрузка/сохранение множества записей (десятки, сотни)
- Параллельные запросы к разным таблицам/БД

**Когда батчи НЕ нужны:**
- Одиночные записи (INSERT одного результата)
- Простые SELECT по ключу

**Избегать:**
- N+1 запросов
- Синхронных операций там, где можно параллельно
- Батчей ради батчей

#### practical_first
Технические детали определяются при реализации, не при проектировании.

**НЕ детализируем заранее:**
- HTTP коды ошибок (401, 429, 500)
- Конкретные значения timeout
- Интервалы backoff и количество retry
- Размеры буферов, лимиты

**В спецификации описываем:**
- Логику: "при ошибке API → retry, затем NULL"
- Бизнес-смысл: "зачем делаем"

#### api_keys_in_code
API ключи хранятся в коде (`src/config.py`) — это допустимо для данного проекта.

---

### Принципы Wave 5 (wave-5-agent2)

**Роль:**
- Принимает финальное решение BUY / REJECT / CLARIFY
- Работает с готовым досье по объявлению
- Не добывает данные сам, только анализирует

**Два этапа анализа:**
1. Рациональность: экономика и потолок цены
2. Оригинальность и комплектность по фото

**Ключевой принцип:** если невыгодно по цене, визуальная проверка НЕ проводится.

**Логирование и сохранение:**
- В консоли: минимум (старт, pre-check, вызов, решение, статус репутации)
- В БД: всё, без дублирования в логи

---

## 1. Цель

Agent 2 - финальный арбитр покупки, который принимает решение BUY, REJECT или CLARIFY на основе досье по eBay объявлению. Модуль анализирует экономику (потолок цены), оригинальность и комплектность товара по фото. Не добывает данные сам - работает с готовым досье от предыдущих этапов.

**Вход:** Досье по eBay объявлению (фото eBay, эталонные фото, данные объявления, экономические параметры, история решений).

**Выход:** Решение (BUY/REJECT/CLARIFY), максимальная цена, обоснование, данные для Reputation API при fake/quality.

---

## 2. Шаги (IN SCOPE)

| # | Task | Step ID | Тип | Назначение |
|---|------|---------|-----|------------|
| 1 | 5.1 | agent-2-start | start | Точка входа, получение досье |
| 2 | 5.2 | agent-2-load-history | process | Загрузка истории решений по smart_article |
| 3 | 5.3 | agent-2-calc-dynamic-max | decision | Расчёт динамического потолка цены |
| 4 | 5.4 | agent-2-calc-formula-max | process | Расчёт базового потолка по формуле маржи |
| 5 | 5.5 | agent-2-build-prompt | process | Формирование system и user сообщения для VLM |
| 6 | 5.6 | agent-2-call-vlm | decision | Отправка запроса в VLM провайдер |
| 7 | 5.7 | agent-2-vlm-retry | warning | Повтор запроса при временных ошибках |
| 8 | 5.8 | agent-2-model-reasoning-start | process | Логический старт цепочки рассуждения модели |
| 9 | 5.9 | agent-2-model-step-weight | process | Оценка веса модели |
| 10 | 5.10 | agent-2-model-step-economics | decision | Расчёт final_max и проверка выгодности |
| 11 | 5.11 | agent-2-model-step-originality | decision | Проверка оригинальности по фото |
| 12 | 5.12 | agent-2-model-step-completeness | decision | Проверка комплектности |
| 13 | 5.13 | agent-2-model-step-final-decision | process | Формирование итогового JSON ответа |
| 14 | 5.14 | agent-2-parse-vlm-response | decision | Парсинг и валидация ответа модели |
| 15 | 5.15 | agent-2-apply-weight-policy | decision | Применение правил веса |
| 16 | 5.16 | agent-2-update-smart-weight | process | Обновление веса в Smart таблице |
| 17 | 5.17 | agent-2-log-weight-action | process | Логирование действий по весу |
| 18 | 5.18 | agent-2-route-decision | decision | Маршрутизация по решению модели |
| 19 | 5.19 | agent-2-exit-buy | exit | EXIT: BUY |
| 20 | 5.20 | agent-2-exit-reject-fake | exit | EXIT: REJECT fake |
| 21 | 5.21 | agent-2-exit-reject-quality | exit | EXIT: REJECT quality |
| 22 | 5.22 | agent-2-exit-reject-incomplete | exit | EXIT: REJECT incomplete |
| 23 | 5.23 | agent-2-exit-reject-price | exit | EXIT: REJECT price |
| 24 | 5.24 | agent-2-exit-clarify | exit | EXIT: CLARIFY |
| 25 | 5.25 | agent-2-exit-model-error | exit | EXIT: Ошибка ответа модели |
| 26 | 5.26 | agent-2-exit-unprocessed | exit | EXIT: Не обработано (ошибки API) |

---

## 3. Flow-условия переходов

### agent-2-start (5.1)
→ `agent-2-load-history`

### agent-2-load-history (5.2)
→ `agent-2-calc-dynamic-max`

### agent-2-calc-dynamic-max (5.3)
→ `agent-2-calc-formula-max`: dynamic_max рассчитан
→ `agent-2-calc-formula-max`: dynamic_max отсутствует

### agent-2-calc-formula-max (5.4)
→ `agent-2-build-prompt`

### agent-2-build-prompt (5.5)
→ `agent-2-call-vlm`

### agent-2-call-vlm (5.6)
→ `agent-2-model-reasoning-start`: ответ получен
→ `agent-2-vlm-retry`: ошибка сети, таймаут или 429

### agent-2-vlm-retry (5.7)
→ `agent-2-call-vlm`: повторяем запрос
→ `agent-2-exit-unprocessed`: попытки исчерпаны

### agent-2-model-reasoning-start (5.8)
→ `agent-2-model-step-weight`

### agent-2-model-step-weight (5.9)
→ `agent-2-model-step-economics`

### agent-2-model-step-economics (5.10)
→ `agent-2-model-step-originality`: цена допустима
→ `agent-2-model-step-final-decision`: цена невыгодна

### agent-2-model-step-originality (5.11)
→ `agent-2-model-step-completeness`: OEM
→ `agent-2-model-step-final-decision`: FAKE
→ `agent-2-model-step-final-decision`: CLARIFY

### agent-2-model-step-completeness (5.12)
→ `agent-2-model-step-final-decision`: комплект полный
→ `agent-2-model-step-final-decision`: некомплект
→ `agent-2-model-step-final-decision`: сильные сомнения

### agent-2-model-step-final-decision (5.13)
→ `agent-2-parse-vlm-response`

### agent-2-parse-vlm-response (5.14)
→ `agent-2-apply-weight-policy`: ответ валиден
→ `agent-2-exit-model-error`: JSON невалиден или проверки не пройдены

### agent-2-apply-weight-policy (5.15)
→ `agent-2-exit-model-error`: недопустимое изменение веса или неизвестный source
→ `agent-2-update-smart-weight`: вес изменён и запись разрешена
→ `agent-2-log-weight-action`: запись не требуется или запрещена

### agent-2-update-smart-weight (5.16)
→ `agent-2-log-weight-action`

### agent-2-log-weight-action (5.17)
→ `agent-2-route-decision`

### agent-2-route-decision (5.18)
→ `agent-2-exit-buy`: BUY
→ `agent-2-exit-reject-fake`: REJECT fake
→ `agent-2-exit-reject-quality`: REJECT quality
→ `agent-2-exit-reject-incomplete`: REJECT incomplete
→ `agent-2-exit-reject-price`: REJECT price
→ `agent-2-exit-clarify`: CLARIFY

### Все exit-узлы (5.19-5.26)
→ `orchestrator-handle-agent2-decision`

---

## 4. Требования

### REQ-1: Точка входа (5.1)
- WHEN получено досье по eBay объявлению
- THEN проверить наличие критичных полей (brand_values, article_values не пустые)
- AND проверить наличие фото eBay
- AND перейти к загрузке истории

### REQ-2: Загрузка истории (5.2)
- WHEN начата обработка объявления
- THEN получить историю решений по smart_article из БД
- AND добавить решения из текущего batch если они уже есть
- AND ограничить последними history_limit записями по времени
- AND разделить историю для расчёта медианы (только BUY) и для передачи модели

### REQ-3: Расчёт dynamic_max (5.3)
- WHEN история загружена
- THEN если ignore_history включён, dynamic_max = null
- WHEN нет BUY записей в истории
- THEN dynamic_max не используется
- WHEN есть BUY записи
- THEN dynamic_max = медиана(BUY) x (1 + tolerance)
- AND tolerance линейно от tolerance_max (при 1-2 записях) до tolerance_min (при 10+ записях)

### REQ-4: Расчёт formula_max (5.4)
- WHEN dynamic_max рассчитан или отсутствует
- THEN рассчитать доставку: delivery = weight_kg x delivery_per_kg
- AND рассчитать маржу: margin = MAX(min_price_avito x margin_percent, margin_min_usd)
- AND formula_max = min_price_avito - delivery - margin
- WHEN вес неизвестен
- THEN delivery = 0 (предварительный расчёт)

### REQ-5: Формирование промпта (5.5)
- WHEN formula_max рассчитан
- THEN сформировать system prompt с ролью, этапами анализа, критериями
- AND сформировать user message с данными объявления и фото
- AND передать formula_max, dynamic_max, доставку
- AND передать историю решений в формате: `[DECISION] $price - "reasoning_summary"`
- AND передать item_specifics ПОЛНОСТЬЮ, без фильтрации
- AND передать description ПОЛНОСТЬЮ
- WHEN фото превышают лимит max_photos_per_request
- THEN приоритет eBay фото, затем эталонные

### REQ-6: Вызов VLM (5.6)
- WHEN промпт сформирован
- THEN отправить system и user сообщения
- AND использовать `response_format: {"type": "json_object"}` — ОБЯЗАТЕЛЬНО
- AND использовать семафор max_concurrent_vlm_requests
- AND соблюдать таймаут vlm_timeout
- AND использовать thinking_budget если поддерживается моделью
- WHEN ответ получен
- THEN перейти к парсингу
- WHEN ошибка сети, таймаут или 429
- THEN перейти к retry

### REQ-7: Retry VLM (5.7)
- WHEN произошла временная ошибка VLM
- THEN ждать по exponential backoff (vlm_retry_base_delay)
- AND повторить запрос
- WHEN попытки исчерпаны (vlm_retry_attempts)
- THEN exit как не обработано

### REQ-8: Парсинг ответа (5.14)
- WHEN получен ответ от VLM
- THEN выделить последний JSON объект в ответе
- AND сохранить текст до JSON как reasoning_full
- AND проверить: decision только BUY/REJECT/CLARIFY
- AND проверить: REJECT требует reject_reason (fake/price/quality/incomplete)
- AND проверить: BUY и CLARIFY требуют max_price > 0
- AND проверить: weight.changed = true требует weight.used
- AND проверить: CLARIFY при ebay_price > max_price считается ошибкой
- AND проверить: reasoning_summary обязателен и хранится без сокращения
- AND проверить: message_to_seller может отсутствовать (фиксируется как неполный ответ, не фатально)
- WHEN проверки не пройдены или JSON невалиден
- THEN exit как ошибка модели (retry НЕ выполняется)

**Важно:** max_price рассчитывается моделью, сервер НЕ пересчитывает.

### REQ-9: Применение правил веса (5.15)
- WHEN ответ распарсен и валиден
- THEN проверить weight_source входит в допустимые (smart, websearch, null)
- WHEN weight_source = smart И модель изменила вес
- THEN это ошибка модели (недопустимое переопределение)
- WHEN модель не изменила вес
- THEN запись не требуется
- WHEN weight_source = websearch или null И вес изменён
- THEN запись разрешена
- AND запись веса НЕ зависит от решения модели, включая REJECT fake и quality

### REQ-10: Обновление веса (5.16)
- WHEN запись веса разрешена
- THEN записать новый вес для smart_article в справочник
- AND выполнять ТОЛЬКО после успешного сохранения решения
- WHEN конфликт значений
- THEN сохранять первое значение

### REQ-11: Логирование веса (5.17)
- WHEN обработка веса завершена
- THEN сохранить в лог: время, smart_article, ebay_item_id
- AND сохранить: вес входной, вес визуальный
- AND сохранить: weight_changed, smart_table_updated, decision, weight_source_input

### REQ-12: Маршрутизация решения (5.18)
- WHEN вес обработан
- THEN направить в exit по decision модели:
  - BUY -> agent-2-exit-buy
  - REJECT fake -> agent-2-exit-reject-fake
  - REJECT quality -> agent-2-exit-reject-quality
  - REJECT incomplete -> agent-2-exit-reject-incomplete
  - REJECT price -> agent-2-exit-reject-price
  - CLARIFY -> agent-2-exit-clarify

### REQ-13: EXIT BUY (5.19)
- WHEN decision = BUY
- THEN вернуть max_price и reasoning_summary
- AND Reputation API НЕ вызывается

### REQ-14: EXIT REJECT fake (5.20)
- WHEN decision = REJECT с reject_reason = fake
- THEN вызвать Reputation API: POST /api/v1/report/invalid
- AND payload: `{"validations": [{"ebay_number": ebay_item_id, "seller_name": seller_name.lower()}]}`
- AND использовать таймаут reputation_api_timeout
- AND при временных ошибках выполнить retry с exponential backoff
- AND сохранить результат вызова для отладки
- AND ошибка Reputation API НЕ блокирует сохранение решения Agent 2

### REQ-15: EXIT REJECT quality (5.21)
- WHEN decision = REJECT с reject_reason = quality
- THEN вызвать Reputation API (аналогично REQ-14)
- AND ошибка Reputation API НЕ блокирует сохранение решения Agent 2

### REQ-16: EXIT REJECT incomplete (5.22)
- WHEN decision = REJECT с reject_reason = incomplete
- THEN сохранить результат
- AND Reputation API НЕ вызывается

### REQ-17: EXIT REJECT price (5.23)
- WHEN decision = REJECT с reject_reason = price
- THEN сохранить max_price
- AND Reputation API НЕ вызывается

### REQ-18: EXIT CLARIFY (5.24)
- WHEN decision = CLARIFY
- THEN сохранить max_price (финальная цена после визуальной корректировки веса)
- AND сохранить message_to_seller (сообщение продавцу на английском)
- AND сохранить reasoning_summary
- AND Reputation API НЕ вызывается

### REQ-19: EXIT Model Error (5.25)
- WHEN ответ модели невалиден или нарушены правила данных
- THEN статус ERROR, retry НЕ выполняется
- AND сырой ответ сохраняется для отладки
- AND используется также при нарушении правил ответа или данных

### REQ-20: EXIT Unprocessed (5.26)
- WHEN попытки VLM исчерпаны из-за ошибок API
- THEN статус ERROR, элемент остаётся в очереди

---

## 5. Граничные случаи (расширенные)

| Ситуация | Поведение | Источник |
|----------|-----------|----------|
| История пустая | dynamic_max не используется | agent-2-calc-dynamic-max |
| ignore_history = true | dynamic_max = null передаётся модели | agent-2-calc-dynamic-max |
| Записи без цены в истории | Фиксируются как неконсистентные, обработка продолжается | agent-2-load-history |
| Вес неизвестен | delivery = 0 | agent-2-calc-formula-max |
| Фото превышают лимит | Приоритет eBay фото, затем эталонные | agent-2-build-prompt |
| Сетевая ошибка VLM | Retry с backoff | agent-2-vlm-retry |
| 429 rate limit | Retry с backoff | agent-2-vlm-retry |
| Невалидный JSON | Ошибка модели, retry НЕ выполняется | agent-2-parse-vlm-response |
| weight_source = smart и модель изменила вес | Ошибка модели | agent-2-apply-weight-policy |
| Неизвестный weight_source | Ошибка данных | agent-2-apply-weight-policy |
| Конфликт значений веса | Сохранять первое значение | agent-2-update-smart-weight |
| CLARIFY при ebay_price > max_price | Ошибка модели | agent-2-parse-vlm-response |
| message_to_seller отсутствует при CLARIFY | Фиксируется как неполный ответ (не фатально) | agent-2-parse-vlm-response |
| seller_location = Китай | Повышенное внимание модели | agent2-decision-criteria |
| **usa_cheaper** | **REJECT, Reputation API НЕ вызывается** | reputation-api |
| Таймаут Reputation API | Retry с exponential backoff, затем логирование ошибки | REQ-14, REQ-15 |
| Ошибка сети Reputation API | Retry с exponential backoff, затем логирование ошибки | REQ-14, REQ-15 |
| 422 Validation Error Reputation API | Не retry, логирование ошибки, решение сохраняется | REQ-14, REQ-15 |
| 500 Internal Error Reputation API | Retry с exponential backoff, затем логирование ошибки | REQ-14, REQ-15 |
| Reputation API недоступен | Логирование ошибки, решение Agent 2 сохраняется | REQ-14, REQ-15 |
| **Повреждённая упаковка** | **REJECT только если влияет на деталь** | agent2-decision-criteria |
| **Один плохой кадр** | **Может привести к REJECT** | agent2-decision-criteria |
| **Эталоны отличаются** | **Допустимо (партии, ракурсы)** | agent2-decision-criteria |
| **Toyota в коробке Denso** | **Допустимо (OEM поставщики)** | agent2-decision-criteria |
| **Объём может уточняться** | **Визуально по габаритам на фото** | agent2-weight-rules |
| **Модель не получает подсказок по весу** | **Оценка только по фото, риск ошибки принимается** | agent2-weight-rules |

---

## 6. Параметры (из docs)

### Бизнес-логика (agent2-config)

| Параметр | Назначение | Примечание |
|----------|------------|------------|
| history_limit | Лимит записей истории | По умолчанию 10 |
| reference_photos_limit | Лимит эталонных фото | null = все |
| tolerance_min | Минимальная надбавка к медиане | ~3% |
| tolerance_max | Максимальная надбавка к медиане | ~25% |
| margin_percent | Процент маржи | |
| margin_min_usd | Минимальная маржа | |
| delivery_per_kg | Стоимость доставки за кг | |
| **require_min_price_avito** | Требовать наличие min_price_avito | |
| include_clarify_in_median | Включать CLARIFY в медиану | По умолчанию false |
| include_reject_in_history | Включать REJECT в историю модели | По умолчанию false |
| include_clarify_in_history | Включать CLARIFY в историю модели | По умолчанию true |
| ignore_history | Отключить dynamic_max | |
| max_photos_per_request | Единый лимит фото | |
| reputation_api_url | URL Reputation API | http://81.30.105.134:8081 |
| reputation_api_timeout | Таймаут запроса к Reputation API | По умолчанию 10 секунд |
| reputation_api_retry_attempts | Количество retry при ошибках | По умолчанию 2 |
| reputation_api_retry_base_delay | Базовая задержка retry (секунды) | По умолчанию 1.0 |

### VLM Provider (agent2-config)

| Параметр | Назначение |
|----------|------------|
| vlm_provider | Тип провайдера |
| vlm_model | Название модели |
| vlm_base_url | Base URL API |
| vlm_api_key | API ключ |
| vlm_deployment_id | ID деплоймента (для собственного) |
| vlm_thinking_budget | Бюджет "размышлений" (если поддерживается моделью) |
| vlm_timeout | Таймаут запроса |
| vlm_max_concurrent | Макс. параллельных запросов |
| vlm_retry_attempts | Количество retry |
| vlm_retry_base_delay | Базовая задержка retry |
| max_concurrent_vlm_requests | Семафор VLM |

**Важно:**
- Провайдер определяется динамически по конфигу
- Нельзя хардкодить base_url или модель
- vlm_deployment_id используется только при собственном deployment
- Метрики usage/cost НЕ сохраняются

---

## 7. Детали из docs

### Входное досье (agent2-input-dossier)

**Входные данные:**
- Фото eBay
- ebay_item_id, title, description (ПОЛНОСТЬЮ), condition
- seller_name, seller_location
- ebay_price
- item_specifics (ПОЛНЫЙ набор полей, без фильтрации)
- brand_values и article_values (нормализованные списки, всегда присутствуют и не пустые)
- Эталонные фото от Agent 1
- min_price_avito_usd
- weight_kg и weight_source
- volume_cm3 и габариты (если есть)
- min_price_usa (может отсутствовать)
- История решений по smart_article

**НЕ переопределяется моделью:**
- min_price_avito_usd
- min_price_usa

### Dynamic price и история (agent2-dynamic-price)

**История:**
- Ключ истории: smart_article
- История хранит все решения (BUY, REJECT, CLARIFY)
- Для медианы по умолчанию используются только BUY
- CLARIFY может включаться в медиану через конфиг
- История обновляется после каждого решения и учитывается в текущем batch

**smart_article:**
- Объединяет разные артикулы одной запчасти
- Пример: '90919-01210' и '9091901211' могут быть одной деталью
- История накапливается по smart_article, а не по объявлению

**Dynamic_max:**
```
median = медиана ebay_price из BUY решений
tolerance = линейно от tolerance_max (1-2 записи) до tolerance_min (10+ записей)
dynamic_max = median x (1 + tolerance)
```

**По умолчанию:**
- tolerance_max около 25%
- tolerance_min около 3%

**Особые случаи:**
- История пустая — dynamic_max не используется
- ignore_history: true — отключает dynamic_max, передаётся как null
- TTL не нужен, цены меняются редко

### Правила веса (agent2-weight-rules)

**Приоритет источников веса:**
1. smart — не переопределять
2. websearch — можно переопределить при явном расхождении
3. null — определять визуально

**Запись в Smart:**
- Если weight_source отсутствует — записать вес
- Если weight_source = websearch — перезаписать вес
- Если weight_source = smart — не менять вес
- При конфликте значений — сохраняется первое значение

**Лог действий:**
- Каждое решение по весу фиксируется в отдельной таблице
- Поля: время, smart_article, ebay_item_id, вес входной, вес визуальный, weight_changed, smart_table_updated, decision, weight_source_input

**Решение и вес:**
- Запись веса НЕ зависит от решения, включая REJECT fake и quality

**Объём и габариты:**
- Объём может уточняться визуально по габаритам на фото
- Если объём корректируется — действие фиксируется в логе

**Визуальная оценка:**
- Модель НЕ получает подсказок по весу
- Оценка только по фото
- Риск ошибки принимается

### Критерии оригинальности (agent2-decision-criteria)

**OEM (оригинал) — ВСЕ условия:**
- Упаковка с брендом OEM
- Визуальное соответствие эталонным фото
- Новое состояние по фото
- Бренд в списке OEM из конфига
- OEM поставщики не противоречат друг другу
- Пример: Toyota в коробке Denso — допустимо

**FAKE (подделка) — ЛЮБОЙ признак:**
- Refurbished или Used признаки
- Aftermarket бренд
- Безымянная коробка
- Несоответствие упаковки бренду
- Явные отличия от эталонов

**QUALITY (дефекты):**
- Царапины, сколы, ржавчина, трещины
- Деформация, следы использования
- Мелкие косметические дефекты допустимы
- Повреждённая упаковка = REJECT только если влияет на деталь

**COMPLETENESS (комплектность):**
- Явный некомплект на фото или в тексте = REJECT incomplete
- Если не видно комплектность — обычно пропускаем лояльно
- При сильных сомнениях по комплектности = CLARIFY

**CLARIFY:**
- Фото размытые, не видно маркировку
- Рекламные фото без реальных деталей
- Подозрительно, но не подтверждена подделка
- Сильные сомнения по комплектности

**Особенности:**
- seller_location = Китай означает повышенное внимание
- Поле condition учитывается, но фото имеют приоритет
- Все фото объявления анализируются целиком
- Один плохой кадр может привести к REJECT
- Эталоны могут немного отличаться (партии, ракурсы)

### Формула маржи (margin-formula)

```
formula_max = min_price_avito - delivery - margin

Где:
- delivery = weight_kg x delivery_per_kg
- margin = MAX(min_price_avito x margin_percent, margin_min_usd)

final_max = MIN(formula_max, dynamic_max, adjusted_by_weight)
Если min_price_usa известна, final_max НЕ выше этой цены.
```

### Reputation API (reputation-api)

**Вызывать ТОЛЬКО при:**
- REJECT fake
- REJECT quality

**НЕ вызывать при:**
- REJECT price
- REJECT incomplete
- REJECT usa_cheaper
- CLARIFY
- BUY

**Endpoint:** POST http://81.30.105.134:8081/api/v1/report/invalid

**Payload:**
```json
{
  "validations": [{
    "ebay_number": "<ebay_item_id>",
    "seller_name": "<seller_name>"  // нормализуется через .lower()
  }]
}
```

**Особенности:**
- seller_name нормализуется через `.lower()` на стороне API
- Идемпотентность: повторная валидация перезаписывает результат
- Ошибка API НЕ блокирует сохранение решения Agent 2

### Формат ответа модели (agent2-response-schema)

**Обязательные поля:**
- decision: BUY | REJECT | CLARIFY
- reasoning_summary: 1-2 предложения, хранится без сокращения
- weight.changed: true | false

**При REJECT:**
- reject_reason: fake | price | quality | incomplete

**При BUY или CLARIFY:**
- max_price: финальная цена после корректировки веса, > 0

**При CLARIFY:**
- message_to_seller: сообщение на английском (желательно, отсутствие не фатально)

**Дополнительно:**
- weight.used: использованный вес
- weight.visual_estimate: true если вес определён визуально

**Валидация:**
- decision только BUY, REJECT, CLARIFY
- REJECT требует reject_reason из списка
- weight.changed = true требует weight.used

**Рассуждения:**
- reasoning_full сохраняется как текст до JSON
- Парсер берёт последний JSON объект в ответе
- reasoning_summary используется для истории решений

---

## 8. Структура промпта модели (agent2-prompt-structure)

### System Prompt содержит:

1. Роль: эксперт по автозапчастям
2. Порядок анализа: вес → экономика → оригинальность → комплектность → решение
3. Формулы: delivery, margin, formula_max, dynamic_max, final_max
4. Критерии OEM, FAKE, QUALITY, COMPLETENESS
5. Критерии решений BUY, REJECT, CLARIFY
6. Логика smart_article и истории
7. Примечание про seller_location = Китай
8. Ответ в режиме JSON обязателен
9. Если цена невыгодна, оригинальность НЕ анализируется
10. Модель сама считает final_max и возвращает max_price
11. min_price_avito и min_price_usa НЕ переопределяются моделью

### User Message содержит:

- Данные eBay объявления и item_specifics ПОЛНОСТЬЮ, без фильтрации
- description передаётся ПОЛНОСТЬЮ
- brand_values, article_values
- Фото eBay и эталонные фото раздельными секциями (base64)
- Экономика: min_price_avito, weight, weight_source, min_price_usa
- Предрасчёты: formula_max, dynamic_max, delivery
- История решений в формате: `[DECISION] $price — "reasoning_summary"`
- Рейтинг и feedback продавца НЕ передаются

### Фото:
- Все изображения передаются в base64
- Секции фото помечены заголовками
- max_photos_per_request — единый лимит

### CLARIFY:
- Можно задавать прямые вопросы продавцу
- Дополнительные фото не обязательны

---

## 9. Шаги рассуждения модели (5.8 - 5.13)

Эти шаги описывают логический порядок анализа ВНУТРИ одного ответа модели. Это НЕ отдельные вызовы API.

1. **agent-2-model-reasoning-start (5.8):** Старт цепочки рассуждения
2. **agent-2-model-step-weight (5.9):** Оценка веса (учёт weight_source, возможная визуальная корректировка, может уточнить объём по габаритам)
3. **agent-2-model-step-economics (5.10):** Расчёт final_max, проверка выгодности. Если невыгодно → REJECT price, оригинальность НЕ проверяется
4. **agent-2-model-step-originality (5.11):** Проверка OEM/FAKE/CLARIFY по фото (только если цена допустима)
5. **agent-2-model-step-completeness (5.12):** Проверка комплектности (только если OEM)
6. **agent-2-model-step-final-decision (5.13):** Формирование JSON с decision, max_price, reasoning_summary

**Реализация:** эти шаги описаны в system prompt как инструкция для модели. Код НЕ управляет ими напрямую.

---

## 10. Порядок реализации

### Фаза 1: Подготовка

- [ ] Создать директорию src/stages/agent2/
- [ ] Создать __init__.py с публичным API
- [ ] Добавить конфигурацию Agent 2 в src/config.py

### Фаза 2: Модели данных

- [ ] Создать src/models/agent2.py с Pydantic моделями
      Содержит: Agent2Response, WeightInfo, Agent2Result, Agent2Dossier
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 3: Входная точка и история

- [ ] Логика точки входа Agent 2
      Маркер: @alg: agent-2-start
      Файл: src/stages/agent2/analyzer.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика загрузки истории решений по smart_article
      Маркер: @alg: agent-2-load-history
      Файл: src/stages/agent2/history.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 4: Расчёт потолков цены

- [ ] Логика расчёта dynamic_max по истории BUY
      Маркер: @alg: agent-2-calc-dynamic-max
      Файл: src/stages/agent2/price_calculator.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика расчёта formula_max по формуле маржи
      Маркер: @alg: agent-2-calc-formula-max
      Файл: src/stages/agent2/price_calculator.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 5: Промпт и VLM

- [ ] Логика формирования system и user промптов
      Маркер: @alg: agent-2-build-prompt
      Файл: src/stages/agent2/prompt.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика вызова VLM провайдера
      Маркер: @alg: agent-2-call-vlm
      Файл: src/stages/agent2/api_client.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика retry при временных ошибках
      Маркер: @alg: agent-2-vlm-retry
      Файл: src/stages/agent2/api_client.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 6: Парсинг ответа

- [ ] Логика парсинга и валидации JSON ответа модели
      Маркер: @alg: agent-2-parse-vlm-response
      Файл: src/stages/agent2/parser.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 7: Обработка веса

- [ ] Логика применения правил веса
      Маркер: @alg: agent-2-apply-weight-policy
      Файл: src/stages/agent2/weight_handler.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика обновления веса в Smart таблице
      Маркер: @alg: agent-2-update-smart-weight
      Файл: src/stages/agent2/weight_handler.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика логирования действий по весу
      Маркер: @alg: agent-2-log-weight-action
      Файл: src/stages/agent2/weight_handler.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 8: Маршрутизация и выходы

- [ ] Логика маршрутизации по решению модели
      Маркер: @alg: agent-2-route-decision
      Файл: src/stages/agent2/analyzer.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT BUY
      Маркер: @alg: agent-2-exit-buy
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT REJECT fake (+ Reputation API)
      Маркер: @alg: agent-2-exit-reject-fake
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT REJECT quality (+ Reputation API)
      Маркер: @alg: agent-2-exit-reject-quality
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT REJECT incomplete
      Маркер: @alg: agent-2-exit-reject-incomplete
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT REJECT price
      Маркер: @alg: agent-2-exit-reject-price
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT CLARIFY
      Маркер: @alg: agent-2-exit-clarify
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT Model Error
      Маркер: @alg: agent-2-exit-model-error
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

- [ ] Логика EXIT Unprocessed
      Маркер: @alg: agent-2-exit-unprocessed
      Файл: src/stages/agent2/exits.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 9: Reputation API

- [ ] Логика вызова Reputation API
      Файл: src/stages/agent2/reputation.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 10: Сохранение результатов

- [ ] Логика сохранения решения в БД
      Файл: src/stages/agent2/storage.py
      Статус: НЕ РЕАЛИЗОВАНО

### Фаза 11: Интеграция

- [ ] Подключить модуль к orchestrator-handle-agent2-decision
- [ ] Проверить flow переходы
- [ ] Создать runner для тестирования wave-5-agent2.py

---

## 11. Critical Files

| Файл | Назначение |
|------|------------|
| src/stages/agent2/analyzer.py | Точка входа, основной pipeline |
| src/stages/agent2/api_client.py | HTTP клиент к VLM (OpenAI SDK) |
| src/stages/agent2/prompt.py | Формирование промптов |
| src/stages/agent2/parser.py | Парсинг JSON ответа |
| src/stages/agent2/price_calculator.py | Расчёт formula_max и dynamic_max |
| src/stages/agent2/weight_handler.py | Логика веса и Smart таблицы |
| src/stages/agent2/history.py | Загрузка истории решений |
| src/stages/agent2/exits.py | Обработка exit-ов |
| src/stages/agent2/reputation.py | Вызов Reputation API |
| src/stages/agent2/storage.py | Сохранение в БД |
| src/models/agent2.py | Pydantic модели |
| src/config.py | Конфигурация (добавить Agent 2 параметры) |
| src/stages/agent1/api_client.py | Паттерн для VLM клиента |
| src/stages/agent1/parser.py | Паттерн для парсинга JSON |

---

## 12. Технический контекст

### Входные данные (от orchestrator)
- **От:** orchestrator-handle-ebay-photo-results
- **Тип:** Agent2Dossier (создать)
- **Поля:**
  - ebay_item_id (строка)
  - ebay_photos (список bytes)
  - reference_photos (список bytes, от Agent 1)
  - title, description, condition (строки)
  - seller_name, seller_location (строки)
  - ebay_price (Decimal)
  - item_specifics (словарь, ПОЛНЫЙ набор)
  - brand_values, article_values (списки строк)
  - min_price_avito_usd (Decimal)
  - weight_kg (Decimal или null)
  - weight_source (строка: smart/websearch/null)
  - volume_cm3 (Decimal или null)
  - габариты (если есть)
  - min_price_usa (Decimal или null)
  - smart_article (строка)

### Выходные данные
- **Для:** orchestrator-handle-agent2-decision
- **Тип:** Agent2Result (создать)
- **Поля:**
  - success (boolean)
  - decision (строка: BUY/REJECT/CLARIFY)
  - reject_reason (строка или null: fake/price/quality/incomplete)
  - max_price (Decimal или null)
  - reasoning_summary (строка)
  - message_to_seller (строка или null)
  - weight_changed (boolean)
  - weight_used (Decimal или null)
  - smart_table_updated (boolean)
  - raw_response (строка, для отладки)
  - error_message (строка или null)
  - reputation_api_result (dict или null, для отладки)

### Зависимости
- openai (OpenAI SDK для VLM, версия ≥ 2.11.0)
- asyncpg (работа с PostgreSQL)
- httpx (для Reputation API)
- pydantic (валидация моделей)

### Паттерны из Agent 1
- api_client.py: семафор, retry с backoff, обработка ошибок
- parser.py: извлечение JSON, валидация Pydantic
- storage.py: сохранение в БД с retry

---

## 13. Связанные задачи (НЕ в scope)

> Эти задачи НЕ реализовывать в рамках этого плана!

| Task | Что делает | Почему не сейчас |
|------|------------|------------------|
| 7.x | Orchestrator | Wave 7 - финальная интеграция |
| 4.x | eBay Photo Parser | Wave 4 - уже реализован или в процессе |
| 2.x | Agent 1 | Wave 2 - уже реализован |
| 3.x | Web Search | Wave 3 - уже реализован |

---
