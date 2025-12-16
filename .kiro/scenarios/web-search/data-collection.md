---
id: "@scenario:web-search:data-collection"
domain: web-search
name: data-collection
title: "Поиск данных в интернете (Web Search)"
status: implemented
source: greenfield
validates:
  - US-6
implemented_by:
  # Scenario: Web Search НЕ выполняется если данные есть
  - path: src/stages/web_search.py
    method: WebSearchStub.search
    scenario: "#skip-if-data-exists"
  # Scenario: Агрегация цен - минимум
  - path: src/stages/web_search.py
    method: WebSearchStub.search
    scenario: "#aggregate-prices-min"
  # Scenario: Агрегация веса - приоритет Smart
  - path: src/stages/web_search.py
    method: WebSearchStub.search
    scenario: "#aggregate-weight-smart-priority"
  # Scenario: Агрегация веса - среднее из Web
  - path: src/stages/web_search.py
    method: WebSearchStub.search
    scenario: "#aggregate-weight-web-average"
  # Scenario: Сохранение - данные найдены
  - path: src/stages/web_search.py
    method: WebSearchStub.search
    scenario: "#save-data-found"
  # Scenario: Результат Web Search
  - path: src/stages/web_search.py
    method: WebSearchResult
    scenario: "#web-search-result-format"
navigation:
  previous: "@scenario:economics:profit-calculation"
  next: "@scenario:agent2:final-decision"
---

# Поиск данных в интернете (Web Search)

> **ID:** `@scenario:web-search:data-collection`
> **Status:** approved
> **Validates:** US-6

## Обзор процесса

Web Search собирает данные из интернета: min_price_usa (цена OEM в USA), weight_kg, volume_cm3. Использует Serper.dev для поиска URL и Scrapfly для AI-извлечения данных.

## Алгоритм

```gherkin
Feature: Поиск данных в интернете
  """
  Инструменты:
  - Serper.dev — Google Search API (поиск URL)
  - Scrapfly — Web scraping + AI extraction

  Мы НЕ используем свою AI модель — Scrapfly делает extraction внутри.
  """

  Background:
    Given smart_article определён
    And web_search_data для smart_article НЕ существует в KB

  # ═══════════════════════════════════════════════════════════════
  # 1. ПРОВЕРКА НЕОБХОДИМОСТИ ПОИСКА
  # ═══════════════════════════════════════════════════════════════

  Scenario: Web Search НЕ выполняется если данные есть
    """
    Повторный поиск НЕ выполняется, даже если min_price_usa=null.
    """
    Given web_search_data существует для smart_article
    And min_price_usa = NULL (не найдено ранее)

    When проверяется наличие web_search_data

    Then Web Search НЕ запускается
    And используются существующие данные (даже с null)

  Scenario: Проверка данных в Smart таблице
    """
    Если weight/volume есть в Smart — не ищем в интернете.
    """
    Given smart_article = 'SMART_123'
    And в Smart таблице:
      | weight | 0.8   |
      | volume | 250.0 |

    When проверяется Smart таблица

    Then weight_from_smart = 0.8
    And volume_from_smart = 250.0
    And need_weight_search = FALSE

  # ═══════════════════════════════════════════════════════════════
  # 2. ПОИСК URL ЧЕРЕЗ SERPER
  # ═══════════════════════════════════════════════════════════════

  Scenario: Запрос к Serper по цене
    Given артикул = '90919-02239'

    When выполняется запрос к Serper:
      """
      query: '"90919-02239" OEM price buy in usa'
      num: 10 (results_per_query)
      """

    Then получен список из 10 URL
    And price_results = [url1, url2, ..., url10]

  Scenario: Запрос к Serper по весу (если нужно)
    Given need_weight_search = TRUE

    When выполняется запрос:
      """
      query: '"90919-02239" weight'
      num: 10
      """

    Then получен список URL
    And weight_results = [url1, url2, ...]

  Scenario: Ошибка Serper — retry
    Given Serper вернул ошибку

    When ошибка обнаружена

    Then retry до serper_retry_count (3) раз
    And логирование каждой попытки

  # ═══════════════════════════════════════════════════════════════
  # 3. ПРИОРИТИЗАЦИЯ И ДЕДУПЛИКАЦИЯ URL
  # ═══════════════════════════════════════════════════════════════

  Scenario: Приоритетные сайты первыми
    """
    Приоритетные сайты скрейпим ПЕРВЫМИ.
    """
    Given Serper вернул:
      | somesite.com   |
      | rockauto.com   |  <- приоритетный
      | amazon.com     |  <- приоритетный
      | othersite.com  |
    And priority_sites = ['rockauto.com', 'amazon.com']

    When URL сортируются

    Then порядок скрейпинга:
      | 1. rockauto.com  |
      | 2. amazon.com    |
      | 3. somesite.com  |
      | 4. othersite.com |

  Scenario: Дедупликация URL между запросами
    """
    Если URL в обоих запросах — скрейпим ОДИН раз с prompt для цены.
    """
    Given price_results содержит 'rockauto.com/part123'
    And weight_results содержит 'rockauto.com/part123'

    When URL объединяются

    Then 'rockauto.com/part123' скрейпится ОДИН раз
    And используется prompt для цены
    And вес берётся попутно если найдём

  # ═══════════════════════════════════════════════════════════════
  # 4. SCRAPING ЧЕРЕЗ SCRAPFLY
  # ═══════════════════════════════════════════════════════════════

  Scenario: Scraping страницы с AI extraction
    Given URL = 'https://www.rockauto.com/part123'
    And prompt для цены из конфига

    When Scrapfly скрейпит страницу:
      """
      extraction_prompt: "Find OEM auto part price..."
      """

    Then Scrapfly возвращает JSON:
      | price     | 45.00   |
      | currency  | 'USD'   |
      | is_oem    | true    |
      | brand     | 'Denso' |
      | condition | 'new'   |
      | in_stock  | true    |

  Scenario: Scrapfly перегрузка (OUT_OF_CAPACITY)
    """
    Бесконечно ждём с интервалом 10 сек.
    """
    Given Scrapfly вернул ошибку OUT_OF_CAPACITY

    When ошибка = "OUT_OF_CAPACITY"

    Then бесконечный цикл:
      """
      while True:
          log("Scrapfly перегрузка, ждём 10 сек...")
          sleep(10)
          result = scrapfly.scrape(url)
          if result.error != "OUT_OF_CAPACITY":
              break
      """

  Scenario: Scrapfly невалидный JSON
    Given Scrapfly вернул некорректный ответ

    When JSON не парсится

    Then логируем raw response
    And пропускаем страницу (НЕ retry)
    And продолжаем с другими URL

  # ═══════════════════════════════════════════════════════════════
  # 5. ВАЛИДАЦИЯ ДАННЫХ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Валидация цены — OEM критерии
    """
    Цена учитывается только если:
    - is_oem = true
    - in_stock != false
    - condition = 'new'
    - currency известна
    """
    Given результат scraping:
      | is_oem    | true  |
      | in_stock  | true  |
      | condition | 'new' |
      | currency  | 'USD' |
      | price     | 45.00 |

    When проверяются критерии OEM

    Then цена ВАЛИДНА
    And добавляется в список prices

  Scenario: Валидация цены — НЕ OEM
    Given результат: is_oem = false

    When is_oem != true

    Then цена НЕ учитывается
    And пропускаем

  Scenario: Валидация цены — нет в наличии
    Given результат: in_stock = false

    When in_stock = false

    Then цена НЕ учитывается
    And пропускаем

  Scenario: Конвертация валюты
    """
    Если не USD — конвертируем через Exchange API.
    """
    Given результат:
      | price    | 38.50 |
      | currency | 'EUR' |
    And курс: 1 USD = 0.85 EUR

    When конвертируется:
      """
      price_usd = price / rate = 38.50 / 0.85 = 45.29 USD
      """

    Then price_usd = 45.29 USD

  Scenario: Неизвестная валюта
    Given результат: currency = 'XYZ'

    When валюта НЕ в списке поддерживаемых

    Then логируем "Неизвестная валюта"
    And пропускаем цену

  # ═══════════════════════════════════════════════════════════════
  # 6. АГРЕГАЦИЯ РЕЗУЛЬТАТОВ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Агрегация цен — минимум
    Given валидные цены: [45.00, 52.00, 48.00, 55.00]

    When агрегируется min_price_usa

    Then min_price_usa = 45.00 USD
    And min_price_source = URL источника
    And all_prices содержит все 4 цены

  Scenario: Агрегация веса — приоритет Smart
    Given weight_from_smart = 0.8 кг
    And weights из Web = [0.75, 0.85]

    When агрегируется weight

    Then weight_kg = 0.8 (из Smart)
    And weight_source = 'smart'

  Scenario: Агрегация веса — среднее из Web
    Given weight_from_smart = NULL
    And weights из Web = [0.8, 0.9, 0.85]

    When агрегируется weight

    Then weight_kg = average([0.8, 0.9, 0.85]) = 0.85
    And weight_source = 'web_average'
    And weight_values = [0.8, 0.9, 0.85]

  # ═══════════════════════════════════════════════════════════════
  # 7. СОХРАНЕНИЕ РЕЗУЛЬТАТОВ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Сохранение — данные найдены
    Given min_price_usa = 45.00
    And weight_kg = 0.85
    And volume_cm3 = 250.0

    When сохраняется в web_search_data

    Then запись создана:
      | smart_article    | 'SMART_123'   |
      | min_price_usa    | 45.00         |
      | min_price_source | 'rockauto...' |
      | weight_kg        | 0.85          |
      | weight_source    | 'web_average' |
      | search_completed | true          |

  Scenario: Сохранение — ничего не найдено
    """
    Сохраняем запись даже если ничего не нашли.
    """
    Given 0 валидных цен найдено
    And weight из Smart = 0.8

    When сохраняется

    Then запись создана:
      | min_price_usa    | NULL         |
      | all_prices       | []           |
      | weight_kg        | 0.8          |
      | weight_source    | 'smart'      |
      | search_completed | true         |

  # ═══════════════════════════════════════════════════════════════
  # 8. EDGE CASES
  # ═══════════════════════════════════════════════════════════════

  Scenario: Serper вернул 0 результатов
    Given Serper вернул пустой список

    When results = []

    Then search_completed = true
    And min_price_usa = NULL
    And артикул НЕ отклоняется (Web Search не отклоняет)

  Scenario: Все страницы с ошибками
    Given 5 страниц для scraping
    And все 5 — ошибки

    When pages_failed = 5

    Then search_completed = true
    And min_price_usa = NULL
    And errors содержит детали всех ошибок

  Scenario: Общий таймаут превышен
    Given total_timeout_seconds = 600
    And прошло > 600 секунд

    When таймаут превышен

    Then search_completed = FALSE
    And сохраняем что успели собрать
```

## Extraction Prompts

### Prompt для цены
```
Goal: Find the price of an OEM/genuine auto part.
Extract: price, currency, is_oem, brand, condition, in_stock
Article number: {article}
```

### Prompt для веса
```
Goal: Find shipping weight and volume of an auto part.
Extract: weight_kg, length_cm, width_cm, height_cm, volume_cm3
Article number: {article}
```

## Конфигурация

| Параметр | Значение | Описание |
|----------|----------|----------|
| results_per_query | 10 | URL от Serper |
| max_pages_to_scrape | 5 | Страниц для scraping |
| page_timeout_seconds | 180 | Таймаут на страницу |
| total_timeout_seconds | 600 | Общий таймаут |
| parallel_semaphore | 5 | Параллельных запросов |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Profit Calculation](../economics/profit-calculation.md) | Data Collection | [Final Decision](../agent2/final-decision.md) |
