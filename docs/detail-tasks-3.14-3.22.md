# Детализация: Tasks 3.14-3.22 (pack-websearch-scrapfly + pack-websearch-save)

**Статус:** 0/9 закрыто | **Итерация:** 1 | **Дата:** 2026-01-15

**Scope:** Скрейпинг страниц через Scrapfly, извлечение данных, конвертация валют, агрегация и сохранение результатов Web Search.

**Уже реализовано (pack-websearch-serper):** serper_client.py, filters.py, weight_extractor.py, pending.py, search.py, storage.py

**Удалено из YAML:** web-search-check-scrapfly-status (3.15), web-search-exit-credits-exhausted (3.16) — проверка credits не нужна.

---

## Вопрос 1: [ОТКРЫТ] — Противоречие

**Тема:** Несуществующий шаг abort-batch

**Шаги:** web-search-exit-no-search-flags, web-search-exit-fatal-api-error, web-search-exit-exchange-api-failed

**Контекст:**
Все эти exit-шаги в flow ссылаются на `orchestrator-abort-batch-websearch`.
При поиске в YAML этот шаг НЕ НАЙДЕН — он не определён.

**Ситуация:**
Если API курсов недоступен или API Serper вернёт fatal ошибку — система попытается перейти на несуществующий шаг.
Это сломает генерацию flowchart и сделает граф некорректным.

**Вопрос:**
Как обрабатывать abort batch в Web Search?
- Вариант A: Создать шаг orchestrator-abort-batch-websearch в волне 5 (orchestrator)
- Вариант B: Вернуть специальный результат из модуля Web Search, orchestrator сам решит что делать
- Вариант C: Exit-шаги не должны ссылаться на orchestrator (модуль изолирован)

**Рекомендация:** Вариант C — модуль изолирован, должен возвращать ошибку, а не знать про orchestrator. Exit-шаги должны иметь `flow: []` (терминальные) или возвращать результат с флагом ошибки.

**Ответ:**
С
---


## Вопрос 3: [ОТКРЫТ] — Неполнота

**Тема:** Таблицы БД для Scrapfly результатов

**Шаги:** web-search-scrape-with-scrapfly, web-search-save-results

**Контекст:**
В docs упоминаются:
- `image_scraper.pending_urls` — уже используется в pending.py
- `image_scraper.web_search_filter_audit` — уже используется в storage.py
- `scrapfly_results` — упоминается в description, но НЕТ структуры таблицы

В шаге web-search-save-results описаны поля: smart_article, min_price_usa, min_price_source_url, min_price_brand, all_prices, weight_kg, weight_source, status, search_stats.

**Ситуация:**
Для реализации нужно:
1. Структура таблицы `scrapfly_results` (сырые данные от AI)
2. Структура таблицы для финальных результатов (web_search_results?)
3. Понять — это одна таблица или две разные

**Вопрос:**
Какая структура таблиц для хранения?
- Вариант A: Две таблицы — scrapfly_results (сырые) + web_search_results (агрегированные)
- Вариант B: Одна таблица web_search_results со всеми полями
- Вариант C: Нужна миграция — определить структуру

**Рекомендация:** Две таблицы — разделение сырых данных и агрегированных. scrapfly_results хранит каждый URL, web_search_results хранит итог по артикулу.

**Ответ:**

---

## Вопрос 4: [ОТКРЫТ] — Граничный случай

**Тема:** is_oem = null от AI несмотря на промпт

**Шаг:** web-search-extract-validate-data

**Контекст:**
В docs scrapfly-api написано: "is_oem НЕ может быть null — только true/false".
В description extract-validate-data: "is_oem = null — ПРОПУСКАЕМ цену (неизвестно = риск)".

**Ситуация:**
Промпт говорит AI "Если OEM статус неизвестен — ставь false".
Но AI — это LLM, он может:
1. Всё равно вернуть `null` или `"unknown"`
2. Вернуть строку `"true"` вместо boolean `true`
3. Пропустить поле is_oem вообще

**Вопрос:**
Как валидировать is_oem от AI?
- Вариант A: Строгая валидация — только boolean, иначе пропускаем
- Вариант B: Coercion — `null`/`"unknown"`/missing → `false` (как просили в промпте)
- Вариант C: Coercion — `"true"`→`true`, `"false"`→`false`, остальное → пропуск

**Рекомендация:** Вариант B — если AI не уверен, значит не OEM. Это соответствует логике "неизвестно = риск = не берём".

**Ответ:**
B
---

## Вопрос 5: [ОТКРЫТ] — Неполнота

**Тема:** Exchange API — направление конвертации

**Шаг:** web-search-extract-validate-data, web-search-check-exchange-status

**Контекст:**
В docs exchange-api:
- Эндпоинт: `GET https://api.exchangerate-api.com/v4/latest/USD`
- Это даёт курсы ОТ USD к другим валютам

Но нам нужно ОБРАТНОЕ — конвертировать EUR, GBP, RUB В USD.

**Ситуация:**
Scrapfly может вернуть цену в EUR: `{price: 100, currency: "EUR"}`.
API даёт: `{"rates": {"EUR": 0.92, "GBP": 0.79, ...}}`
Это значит 1 USD = 0.92 EUR.
Чтобы конвертировать 100 EUR → USD: `100 / 0.92 = 108.7 USD`.

**Вопрос:**
Правильная формула конвертации?
- Вариант A: `price_usd = price_original / rates[currency]`
- Вариант B: `price_usd = price_original * rates[currency]`
- Вариант C: Использовать другой API с обратными курсами

**Рекомендация:** Вариант A — делить на курс. 100 EUR / 0.92 = 108.7 USD. Но нужно уточнить формат ответа API.

**Ответ:**
Гибридный подход с Pair Conversion API (требует бесплатный API ключ).

**Эндпоинты:**
1. Загрузка всех курсов (1 запрос на batch): `GET /v6/{KEY}/latest/USD`
2. Прямая конвертация (fallback): `GET /v6/{KEY}/pair/EUR/USD/100` → `{"conversion_result": 108.81}`

**Формула локальной конвертации:** `price_usd = price_original / rates[currency]`
- API возвращает курсы ОТ USD: `rates["EUR"] = 0.919` означает `1 USD = 0.919 EUR`
- Для 100 EUR → USD: `100 / 0.919 = 108.81 USD`

**Стратегия:**
1. В начале batch — загрузить все курсы одним запросом `/latest/USD`
2. Кэшировать в памяти (курсы обновляются раз в сутки)
3. Конвертировать локально через формулу
4. Pair Conversion — только для редких валют вне кэша

**Лимиты бесплатного плана:** 1,500 запросов/месяц (достаточно при кэшировании).

**Обработка ошибок:**
- `invalid-key`, `inactive-account`, `quota-reached` → FATAL (stop batch)
- `unsupported-code` → пропустить цену, логировать

**Конфиг:** `EXCHANGE_API_KEY` в переменных окружения.

---

## Вопрос 6: [ОТКРЫТ] — Граничный случай

**Тема:** Вес из snippet vs вес из Scrapfly — разные значения

**Шаги:** web-search-try-extract-weight-from-snippets, web-search-aggregate-results

**Контекст:**
Вес может быть извлечён из ДВУХ источников:
1. Snippet от Serper (в weight_extractor.py) — уже реализовано
2. Страница через Scrapfly (в extract-validate-data) — будет реализовано

В description aggregate-results: "Агрегация: МИНИМАЛЬНЫЙ из найденных".

**Ситуация:**
Snippet показывает: "Weight: 2.5 kg" → извлекаем 2.5 kg.
Scrapfly парсит страницу того же URL: `{weight: 1.8, unit: "kg"}`.
Разница: 2.5 vs 1.8 — какой вес правильный?

- Snippet может быть устаревшим (Google кэширует)
- Scrapfly видит актуальную страницу
- Но snippet может быть от ДРУГОГО URL (мы не парсили его через Scrapfly)

**Вопрос:**
Как агрегировать вес из разных источников?
- Вариант A: Минимальный всегда (консервативно)
- Вариант B: Приоритет Scrapfly (актуальнее), snippet как fallback
- Вариант C: Только Scrapfly, snippet игнорируем при агрегации
- Вариант D: Среднее значение

**Рекомендация:** Вариант A — минимальный. Для расчёта доставки лучше занизить вес (меньше стоимость доставки = более консервативный расчёт маржи).

**Ответ:**
по одному url всегда будет один и тот же вес 
---

## Вопрос 7: [ОТКРЫТ] — Неполнота

**Тема:** JSON Schema для валидации Scrapfly ответа

**Шаг:** web-search-scrape-with-scrapfly

**Контекст:**
В description: "Валидация JSON Schema (СТРОГАЯ — точное соответствие полей и типов)".
Но сама схема НЕ ОПРЕДЕЛЕНА в YAML.

**Ситуация:**
Scrapfly extraction может вернуть:
```json
{"price": 99.99, "currency": "USD", "is_oem": true, "brand": "BMW", "in_stock": true}
```
Или:
```json
{"extracted_price": "99.99 USD", "oem_status": "original"}
```
Зависит от промпта и модели.

**Вопрос:**
Какая точная структура ожидаемого JSON?
- Для price запроса: `{price: number, currency: string, is_oem: bool, brand: string?, in_stock: bool?}`
- Для weight запроса: `{weight: number, unit: string}`
- Для обоих: объединение

Нужно определить:
1. Какие поля обязательные, какие optional
2. Типы данных (number или string для price?)
3. Допустимые значения (unit: "kg"|"lb"|"oz"|"g"?)

**Рекомендация:** Определить схему в конфиге или docs. Использовать pydantic для валидации.

**Ответ:**
да, все гибко настрваивается в конфиге
---
## Вопрос 8: [ОТКРЫТ] — Граничный случай

**Тема:** Удаление pending URL — когда именно

**Шаг:** web-search-scrape-with-scrapfly

**Контекст:**
В description: "5. Удалить URL из pending_urls".
Но не ясно КОГДА именно удалять.

**Ситуация:**
Сценарий 1: Удаляем СРАЗУ после обработки каждого URL.
- Плюс: При падении не обработаем URL дважды
- Минус: Если упадём после удаления, но до сохранения результата — потеряем URL

Сценарий 2: Удаляем ПОСЛЕ сохранения результата в scrapfly_results.
- Плюс: Гарантируем что результат сохранён
- Минус: Нужна транзакция (delete + insert atomic)

Сценарий 3: Удаляем ВСЕ pending_urls ПОСЛЕ агрегации.
- Плюс: Проще логика
- Минус: При падении можем обработать URL дважды

**Вопрос:**
Когда удалять URL из pending?
- Вариант A: Сразу после HTTP запроса к Scrapfly
- Вариант B: После сохранения в scrapfly_results (транзакция)
- Вариант C: После агрегации всех URL артикула

**Рекомендация:** Вариант B — атомарно: сохранить результат + удалить pending в одной транзакции.

**Ответ:**
B
---

## Вопрос 9: [ОТКРЫТ] — Неполнота

**Тема:** Формат all_prices — что именно хранить

**Шаг:** web-search-save-results

**Контекст:**
В description: "all_prices... Формат (предварительный, может измениться)".
Написано: "Для каждой: цена, валюта, URL, бренд, статус валидации".

**Ситуация:**
Структура не определена точно:
```python
# Вариант A — плоский список
all_prices = [
    {"price_usd": 99.99, "original_price": 89.99, "currency": "EUR",
     "url": "...", "brand": "BMW", "is_valid": True, "validation_reason": None}
]

# Вариант B — только валидные
all_prices = [
    {"price_usd": 99.99, "url": "...", "brand": "BMW"}
]

# Вариант C — JSONB со статистикой
all_prices = {
    "valid": [...],
    "invalid": [...],
    "stats": {"total": 10, "valid": 7, "invalid": 3}
}
```

**Вопрос:**
Какой формат all_prices?
- Вариант A: Все цены (валидные + невалидные) с причиной
- Вариант B: Только валидные цены
- Вариант C: Структура с разделением valid/invalid

**Рекомендация:** Вариант A — хранить все для аудита. Фильтрация при использовании.

**Ответ:**
A
---

## Вопрос 10: [ОТКРЫТ] — Неполнота

**Тема:** brand — откуда брать для min_price_brand

**Шаг:** web-search-aggregate-results, web-search-save-results

**Контекст:**
В save-results: "min_price_source_url + min_price_brand".
В промпте Scrapfly: `{price, currency, is_oem, brand, in_stock}`.

**Ситуация:**
Scrapfly может вернуть brand = "BMW" или brand = null.
При агрегации выбираем минимальную цену.
min_price_brand — это бренд товара с минимальной ценой.

Проблема:
1. Что если brand = null для минимальной цены?
2. Что если на странице несколько брендов?
3. Нужно ли валидировать brand (из списка OEM_BRANDS)?

**Вопрос:**
Как обрабатывать brand?
- Вариант A: brand optional, сохраняем как есть (может быть null)
- Вариант B: brand = null → пропускаем эту цену (как is_oem = null)
- Вариант C: brand не валидируем, просто сохраняем строку

**Рекомендация:** Вариант C — brand информационное поле, не влияет на валидность цены. Сохраняем как есть.

**Ответ:**
B (по бренду оригинальность возможно проверять будем)
---

