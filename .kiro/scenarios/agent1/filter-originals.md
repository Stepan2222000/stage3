---
id: "@scenario:agent1:filter-originals"
domain: agent1
name: filter-originals
title: "Фильтрация оригиналов и выбор эталонных фото (Agent 1)"
status: implemented
source: greenfield
validates:
  - US-4
implemented_by:
  # Scenario: Подготовка входных данных
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#prepare-input-data"
  # Scenario: Классификация - оригинал
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#classify-original"
  # Scenario: Классификация - подделка
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#classify-fake"
  # Scenario: Классификация - б/у
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#classify-used"
  # Scenario: Подсчёт уникальных оригиналов
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#count-unique-originals"
  # Scenario: Вычисление минимальной цены
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#calculate-min-price"
  # Scenario: STOP - нет оригиналов
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#stop-no-originals"
  # Scenario: STOP - недостаточно оригиналов
  - path: src/stages/agent_1.py
    method: Agent1Stub.filter
    scenario: "#stop-insufficient-originals"
  # Scenario: Результат Agent 1
  - path: src/stages/agent_1.py
    method: Agent1Result
    scenario: "#json-response-format"
navigation:
  previous: "@scenario:orchestration:cache-validation"
  next: "@scenario:economics:profit-calculation"
---

# Фильтрация оригиналов и выбор эталонных фото (Agent 1)

> **ID:** `@scenario:agent1:filter-originals`
> **Status:** approved
> **Validates:** US-4

## Обзор процесса

Agent 1 (модель qwen ) анализирует ВСЕ объявления Avito за один вызов: классифицирует оригинал/подделку, выполняет дедупликацию, выбирает эталонные фото.

## Алгоритм

```gherkin
Feature: Фильтрация оригиналов (Agent 1)
  """
  Режим: PER-ARTICLE — один вызов на артикул, все объявления сразу.
  """

  Background:
    Given ArticleResult получен от Avito Parser
    And newly_parsed > 0 ИЛИ первый раз обрабатываем артикул

  # ═══════════════════════════════════════════════════════════════
  # 1. ПОДГОТОВКА ДАННЫХ ДЛЯ МОДЕЛИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Подготовка входных данных
    """
    Передаём ВСЕ объявления (кэш + новые) за один вызов.
    """
    Given ArticleResult с 10 listings
    And лимиты:
      | max_images_per_listing | 5   |
      | max_images_total       | 100 |
      | max_listings           | 200 |

    When подготавливаются данные для модели:
      """
      Для каждого listing:
        - avito_item_id
        - title
        - price (RUB)
        - description
        - seller_name
        - photos (первые 5, BYTEA -> Base64)
      """
    And порядок объявлений: РАНДОМНЫЙ

    Then данные готовы для отправки в модель

  Scenario: Превышен лимит изображений
    """
    Если больше 100 фото — обрабатываем до лимита.
    """
    Given 25 listings по 5 фото = 125 фото > 100

    When лимит превышен

    Then обрабатываем первые 20 listings (100 фото)
    And остальные 5 listings — статус "не обработанные"
    And при следующем запуске (newly_parsed > 0) будут обработаны

  # ═══════════════════════════════════════════════════════════════
  # 2. КЛАССИФИКАЦИЯ ОБЪЯВЛЕНИЙ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Классификация — оригинал
    """
    OEM (пропускаем):
    - Упаковка/маркировка производителя или OEM-поставщика
    - Деталь без упаковки но с признаками оригинала
    - ОБЯЗАТЕЛЬНО новое состояние
    """
    Given объявление с фото оригинальной упаковки Denso

    When модель анализирует фото и описание

    Then is_original = true
    And is_new = true
    And reason = "OEM упаковка Denso, маркировка соответствует"

  Scenario: Классификация — подделка
    """
    FAKE (отклоняем):
    - Маркетинговое фото (белый фон + текст)
    - Refurbished / Used / Remanufactured
    - Aftermarket бренд
    - Безымянная коробка
    - Дефекты качества
    """
    Given объявление с белой коробкой без логотипа

    When модель анализирует

    Then is_original = false
    And is_new = true
    And reason = "Aftermarket, белая коробка без логотипа производителя"

  Scenario: Классификация — б/у
    """
    Б/У не может пройти фильтр, даже если оригинал.
    """
    Given объявление с текстом "б/у в отличном состоянии"

    When модель анализирует

    Then is_original = false (или true)
    And is_new = false
    And объявление НЕ учитывается в original_count

  # ═══════════════════════════════════════════════════════════════
  # 3. МНОГОУРОВНЕВАЯ ДЕДУПЛИКАЦИЯ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Уровень 1 — дедупликация по image_hash
    """
    Быстрая проверка ДО вызова модели.
    SHA256 хеш фото = точный дубликат.
    """
    Given фото A1.jpg с hash = 'abc123'
    And фото A2.jpg с hash = 'abc123'

    When проверяется image_hash

    Then A1 и A2 — точные дубликаты
    And один из них помечается duplicate_of

  Scenario: Уровень 2 — визуальная дедупликация моделью
    """
    Похожие фото (но не идентичные).
    """
    Given две карточки с почти одинаковыми фото

    When модель анализирует визуально

    Then объявления помечены как дубликаты
    And duplicate_of указывает на первое

  Scenario: Уровень 3 — дедупликация по продавцу
    """
    Один продавец + один артикул = автоматически дубликаты.
    """
    Given 3 объявления от продавца "АвтоЗапчасти_Москва"
    And все по артикулу SMART_123

    When проверяется seller_name

    Then берём только ОДНО объявление
    And остальные 2 — duplicate_of первого

  Scenario: Уровень 4 — дедупликация по тексту
    """
    Очень похожее описание + название.
    """
    Given два объявления с 95% совпадением текста

    When модель анализирует описание

    Then помечаются как дубликаты

  # ═══════════════════════════════════════════════════════════════
  # 4. ПОДСЧЁТ ORIGINAL_COUNT
  # ═══════════════════════════════════════════════════════════════

  Scenario: Подсчёт уникальных оригиналов
    """
    original_count = уникальных оригиналов ПОСЛЕ дедупликации.
    """
    Given 10 объявлений
    And 6 из них — оригиналы
    And среди 6 оригиналов: 2 группы дубликатов по 3

    When подсчитывается original_count

    Then original_count = 2 (НЕ 6!)
    And duplicate_groups_count = 2

  # ═══════════════════════════════════════════════════════════════
  # 5. ВЫБОР REFERENCE_PHOTOS
  # ═══════════════════════════════════════════════════════════════

  Scenario: Выбор эталонных фото
    """
    Эталоны выбираются ТОЛЬКО из оригиналов.
    Можно из разных объявлений.
    """
    Given 5 уникальных оригиналов
    And критерии:
      | min_reference_photos | 1  |
      | max_reference_photos | 10 |

    When модель выбирает лучшие фото:
      """
      Критерии:
      - Видно конструктив запчасти
      - Качественное фото
      - Фото запчасти — приоритет
      - Коробка + запчасть — идеально
      - Разные ракурсы
      """

    Then reference_photos содержит 5 фото
    And reference_photos_meta:
      | listing_id | image_order |
      | 123        | 1           |
      | 123        | 3           |
      | 456        | 2           |
      | 789        | 1           |
      | 789        | 4           |

  # ═══════════════════════════════════════════════════════════════
  # 6. ВЫЧИСЛЕНИЕ MIN_PRICE_AVITO
  # ═══════════════════════════════════════════════════════════════

  Scenario: Вычисление минимальной цены
    """
    Берём минимум из ВСЕХ оригиналов (включая дубликаты).
    """
    Given оригиналы с ценами: [1500, 1800, 1500, 2000, 1600] RUB
    And дубликаты тоже учитываются (могут иметь разные цены)

    When вычисляется min_price_avito

    Then min_price_avito_rub = 1500 RUB

  # ═══════════════════════════════════════════════════════════════
  # 7. ФОРМАТ ОТВЕТА МОДЕЛИ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Формат JSON ответа
    Given модель завершила анализ

    When формируется ответ

    Then JSON структура:
      """
      {
        "listings": [
          {
            "avito_item_id": "123456",
            "is_original": true,
            "is_new": true,
            "reason": "OEM упаковка Denso",
            "duplicate_of": null
          },
          {
            "avito_item_id": "789012",
            "is_original": true,
            "is_new": true,
            "reason": "OEM Toyota",
            "duplicate_of": "123456"
          }
        ],
        "reference_photos": [
          {"listing_id": 123, "image_order": 1}
        ],
        "min_price_rub": 1500
      }
      """

  # ═══════════════════════════════════════════════════════════════
  # 8. УСЛОВИЯ STOP
  # ═══════════════════════════════════════════════════════════════

  Scenario: STOP — нет оригиналов
    Given все 10 объявлений — подделки

    When original_count = 0

    Then REJECT с reject_type = 'no_originals'
    And avito_status = 'no_originals'

  Scenario: STOP — недостаточно оригиналов
    Given original_count = 3
    And min_original_count = 5

    When original_count < min_original_count

    Then REJECT с reject_type = 'insufficient_originals'
    And avito_status = 'insufficient_originals'

  Scenario: STOP — невалидный JSON от модели
    Given модель вернула некорректный JSON

    When JSON не парсится

    Then REJECT с reject_type = 'model_error'
    And model_response_raw СОХРАНЯЕТСЯ для отладки
    And avito_status = 'model_error'

  # ═══════════════════════════════════════════════════════════════
  # 9. СОХРАНЕНИЕ РЕЗУЛЬТАТОВ
  # ═══════════════════════════════════════════════════════════════

  Scenario: Сохранение в БД при пересмотре
    """
    При newly_parsed > 0: ЗАМЕНИТЬ старые данные на новые.
    """
    Given newly_parsed > 0
    And Agent 1 завершил анализ

    When сохраняются результаты

    Then smart_article_status обновляется:
      | avito_count            | 10                    |
      | processed_count        | 10                    |
      | original_count         | 5                     |
      | duplicate_groups_count | 2                     |
      | avito_status           | 'ok'                  |
      | min_price_avito_rub    | 1500                  |
      | listings_details       | JSONB с деталями      |
      | model_response_raw     | сырой ответ модели    |
    And reference_photos: старые УДАЛЯЮТСЯ, новые СОЗДАЮТСЯ
```

## OEM бренды (примеры)

| Категория | Бренды |
|-----------|--------|
| Авто | Toyota, Mercedes-Benz, BMW, Audi, Porsche, Ferrari, Land Rover, Volvo |
| Мото/снегоходы | Yamaha, Kawasaki, Can-Am, Polaris, Sea-Doo, Arctic Cat |
| Морские | Mercury, Quicksilver, Yamaha Marine, Volvo Penta, Evinrude |
| Поставщики | Bosch, Denso, Continental, ZF, Valeo, Aisin, Mahle, Hella, Brembo, NGK, SKF, BorgWarner |

## Навигация по пайплайну

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Cache Validation](../orchestration/cache-validation.md) | Filter Originals | [Profit Calculation](../economics/profit-calculation.md) |
