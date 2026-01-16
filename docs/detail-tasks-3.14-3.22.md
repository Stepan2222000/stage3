# Детализация: Tasks 3.14-3.22 (pack-websearch-scrapfly + pack-websearch-save)

**Статус:** 9/9 закрыто | **Итерация:** 2 | **Дата:** 2026-01-15

**Scope:** Скрейпинг страниц через Scrapfly, извлечение данных, конвертация валют, агрегация и сохранение результатов Web Search.

**Уже реализовано (pack-websearch-serper):** serper_client.py, filters.py, weight_extractor.py, pending.py, search.py, storage.py

**Удалено из YAML:** web-search-check-scrapfly-status (3.15), web-search-exit-credits-exhausted (3.16) — проверка credits не нужна.

---

## Вопрос 1: [ЗАКРЫТ]
**Тема:** Несуществующий шаг abort-batch
**Шаги:** web-search-exit-no-search-flags, web-search-exit-fatal-api-error, web-search-exit-exchange-api-failed
**Решение:** Модуль изолирован. Exit-шаги терминальные (`flow: []`). Модуль возвращает результат с флагом ошибки (`error: str | None`). Orchestrator сам решает что делать на основе результата.

---

## Вопрос 3: [ЗАКРЫТ]
**Тема:** Таблицы БД для Scrapfly результатов
**Шаги:** web-search-scrape-with-scrapfly, web-search-save-results
**Решение:** Две таблицы: `scrapfly_results` (сырые данные по каждому URL) + `web_search_results` (агрегированные по артикулу). Разделение для аудита и возможности пересчёта.

---

## Вопрос 4: [ЗАКРЫТ]
**Тема:** is_oem = null от AI несмотря на промпт
**Шаг:** web-search-extract-validate-data
**Решение:** Coercion: `null`/`"unknown"`/missing → `false`. Логика: "AI не уверен = не OEM = риск = не берём цену".

---

## Вопрос 5: [ЗАКРЫТ]
**Тема:** Exchange API — направление конвертации
**Шаг:** web-search-extract-validate-data
**Решение:** Гибридный подход. Загрузка курсов в начале batch (`/v6/{KEY}/latest/USD`), кэш в памяти. Формула: `price_usd = price_original / rates[currency]`. Fallback: Pair Conversion API для редких валют. Лимит 1500 запросов/месяц достаточен при кэшировании. Конфиг: `EXCHANGE_API_KEY`.

---

## Вопрос 6: [ЗАКРЫТ]
**Тема:** Вес из snippet vs вес из Scrapfly — разные значения
**Шаги:** web-search-try-extract-weight-from-snippets, web-search-aggregate-results
**Решение:** По одному URL всегда один вес. Если вес извлечён из snippet — URL не идёт в Scrapfly для веса (needs_weight=false). Конфликт невозможен. При агрегации — минимальный вес из РАЗНЫХ URL.

---

## Вопрос 7: [ЗАКРЫТ]
**Тема:** JSON Schema для валидации Scrapfly ответа
**Шаг:** web-search-scrape-with-scrapfly
**Решение:** Схема гибко настраивается в конфиге. Pydantic модели для валидации. Поля и типы определяются при реализации на основе промпта.

---

## Вопрос 8: [ЗАКРЫТ]
**Тема:** Удаление pending URL — когда именно
**Шаг:** web-search-scrape-with-scrapfly
**Решение:** Атомарная транзакция: сохранить результат в scrapfly_results + удалить из pending_urls. Гарантирует консистентность при падении.

---

## Вопрос 9: [ЗАКРЫТ]
**Тема:** Формат all_prices — что именно хранить
**Шаг:** web-search-save-results
**Решение:** Все цены (валидные + невалидные) с причиной. Структура: `{price_usd, price_original, currency, url, brand, is_valid, validation_reason}`. Аудит и анализ качества источников.

---

## Вопрос 10: [ЗАКРЫТ]
**Тема:** brand — откуда брать для min_price_brand
**Шаги:** web-search-aggregate-results, web-search-save-results
**Решение:** brand = null → пропускаем цену (не используем для расчётов). По бренду будем проверять оригинальность. brand — обязательное поле для валидной цены.

---

# ИТЕРАЦИЯ 2
**Дата:** 2026-01-15

---

## Вопрос 11: [ЗАКРЫТ]
**Тема:** Race condition — два процесса на один артикул
**Шаги:** web-search-start, web-search-check-processing-status
**Решение:** Проверка статуса "processing" в web_search_results перед началом работы. Если артикул уже обрабатывается — пропускаем (exit-already-processing). Добавлен decision-шаг web-search-check-processing-status.

---

## Вопрос 12: [ЗАКРЫТ]
**Тема:** Восстановление с дубликатами в scrapfly_results
**Шаг:** web-search-scrape-with-scrapfly
**Решение:** Транзакции атомарные. Если транзакция не закоммитилась — результата в scrapfly_results нет, URL остаётся в pending. URL в pending = нужно обработать. Дополнительных проверок не требуется.

---

## Вопрос 13: [ЗАКРЫТ]
**Тема:** Частичный успех Scrapfly — часть URL упала
**Шаг:** web-search-scrape-with-scrapfly
**Решение:** Retry каждого URL до 3 раз для внешних ошибок (timeout, 503). После 3 попыток — сохраняем null с error (причина ошибки). Ошибки сохраняются для анализа. Pending не накапливается бесконечно.

---

## Вопрос 14: [ЗАКРЫТ]
**Тема:** Пустой результат AI — "не нашёл" vs "ошибка парсинга"
**Шаг:** web-search-scrape-with-scrapfly
**Решение:** JSON невалидный → НЕ retry, сразу error="invalid_json", сохраняем raw_response для анализа. Валидный JSON с null полями = "не нашли" (result=null, error=null). Retry только для внешних ошибок (timeout, сеть).

---

## Вопрос 15: [ЗАКРЫТ]
**Тема:** Валидация brand — какие бренды считать OEM
**Шаги:** web-search-extract-validate-data, web-search-aggregate-results
**Решение:** Все бренды из OEM_BRANDS — оригинальные (регистронезависимое сравнение). brand не в OEM_BRANDS → цена невалидна. Нормализация написания при сравнении.

---

