---
id: "@scenario:orchestration:ebay-input-format"
domain: orchestration
name: ebay-input-format
title: "Формат входных данных eBay объявлений"
status: implemented
source: greenfield
validates:
  - US-1
implemented_by:
  # Scenario: Полная структура eBay объявления
  - path: src/orchestrator/ebay_input.py
    method: EbayItem
    scenario: "#full-ebay-structure"
  # Scenario: Понимание полей цены
  # Scenario: Доставка включена в price
  - path: src/orchestrator/ebay_input.py
    method: EbayItem.price
    scenario: "#price-fields-understanding, #delivery-included-in-price"
  # Scenario: Структура item_specifics
  - path: src/orchestrator/ebay_input.py
    method: EbayItemParser.extract_article_values
    scenario: "#item-specifics-structure"
  # Scenario: item_specifics отсутствует
  - path: src/orchestrator/ebay_input.py
    method: EbayItemParser.parse
    scenario: "#item-specifics-missing"
  # Scenario: Формат фотографий eBay
  - path: src/orchestrator/ebay_input.py
    method: EbayItem.photos_to_base64
    scenario: "#photos-format"
  # Scenario: eBay объявление без фото
  - path: src/orchestrator/ebay_input.py
    method: EbayItemParser.parse
    scenario: "#ebay-without-photos"
  # Scenario: Поле condition не проверяется программно
  # Scenario: Возможные значения condition
  - path: src/orchestrator/ebay_input.py
    method: EbayItemParser.parse
    scenario: "#condition-not-validated, #condition-possible-values"
  # Scenario: Артикулы для поиска smart_article
  - path: src/orchestrator/ebay_input.py
    method: EbayItem.get_articles_for_lookup
    scenario: "#articles-for-lookup"
  # Scenario: Нет артикулов в item
  - path: src/orchestrator/ebay_input.py
    method: EbayItemParser.parse
    scenario: "#no-articles-in-item"
navigation:
  previous: "@scenario:orchestration:session-management"
  next: "@scenario:orchestration:batch-processing"
---

# Формат входных данных eBay объявлений

> **ID:** `@scenario:orchestration:ebay-input-format`
> **Status:** approved
> **Validates:** US-1

## Обзор процесса

Каждое eBay объявление приходит в структурированном формате. Orchestrator получает batch таких объявлений и передаёт их по пайплайну.

## Алгоритм

```gherkin
Feature: Формат входных данных eBay
  """
  Структура данных eBay объявления на входе системы.
  """

  Background:
    Given batch eBay объявлений получен из внешнего источника

  # ===================================================================
  # 1. СТРУКТУРА ОДНОГО eBay ITEM
  # ===================================================================

  Scenario: Полная структура eBay объявления
    """
    Все поля которые приходят в batch.
    """
    Given eBay item в формате dict

    When структура валидируется

    Then item содержит обязательные поля:
      | поле     | тип    | описание                              |
      | id       | int    | ID записи в PostgreSQL                |
      | number   | str    | eBay Item ID (номер объявления)       |
      | title    | str    | Заголовок объявления                  |
      | price    | float  | Полная цена (товар + доставка до США) |
      | seller   | str    | Username продавца                     |
      | photos   | bytes[]| Фотографии как BYTEA                  |

    And item содержит опциональные поля:
      | поле                 | тип     | описание                        |
      | description          | str     | Описание (может быть длинным)   |
      | condition            | str     | 'New', 'Used', 'Refurbished'    |
      | location             | str     | Локация продавца                |
      | seller_id            | int     | ID продавца в БД                |
      | price_without_delivery| float  | Цена только товара              |
      | delivery_price       | float   | Стоимость доставки до США       |
      | item_specifics       | dict    | Характеристики товара           |
      | brand_values         | str[]   | Бренды из item_specifics        |
      | article_values       | str[]   | Артикулы (MPN, OEM Part Number) |
      | country_region       | str     | Страна производства             |
      | query                | str     | Артикул по которому нашли       |
      | articles             | str[]   | Все артикулы объявления         |
      | matched_articles_from_db | str[]| Совпавшие артикулы с поиском   |

  # ===================================================================
  # 2. ЦЕНЫ
  # ===================================================================

  Scenario: Понимание полей цены
    """
    price = товар + доставка до США.
    Это основное поле для расчётов.
    """
    Given eBay item:
      | price                  | 45.99 |
      | price_without_delivery | 35.99 |
      | delivery_price         | 10.00 |

    When используется в расчётах

    Then ebay_price = 45.99 (price с доставкой)
    And price_without_delivery и delivery_price - справочно

  Scenario: Доставка включена в price
    """
    Всегда используем price, не price_without_delivery.
    """
    Given ebay_price = item['price']

    When экономика рассчитывается

    Then формула использует ebay_price
    And доставка до США УЖЕ учтена

  # ===================================================================
  # 3. ITEM SPECIFICS
  # ===================================================================

  Scenario: Структура item_specifics
    """
    Dict с характеристиками от eBay.
    """
    Given item_specifics:
      """python
      {
        'Brand': 'DENSO',
        'Manufacturer Part Number': '90919-02239',
        'OE/OEM Part Number': '90919-02239',
        'Country/Region of Manufacture': 'Japan',
        'Placement on Vehicle': 'Front',
        'Fitment Type': 'Direct Replacement',
        'Type': 'Ignition Coil',
        'Warranty': '1 Year',
        'Interchange Part Number': '90919-02239, 9091902239',
        'Other Part Number': 'IC123',
        'UPC': '012345678901'
      }
      """

    When извлекаются артикулы

    Then article_values = ['90919-02239'] (из MPN, OEM Part Number)
    And brand_values = ['DENSO'] (из Brand)

  Scenario: item_specifics отсутствует
    Given item_specifics = None или {}

    When проверяется

    Then обработка продолжается
    And article_values берутся из поля articles

  # ===================================================================
  # 4. ФОТО
  # ===================================================================

  Scenario: Формат фотографий eBay
    """
    Фото приходят как BYTEA (бинарные данные).
    """
    Given item['photos'] = [bytes1, bytes2, bytes3]

    When фото передаются в Agent 2

    Then конвертируются в Base64 для модели
    And порядок сохраняется

  Scenario: eBay объявление без фото
    Given item['photos'] = []

    When фото отсутствуют

    Then обработка продолжается
    And Agent 2 анализирует по описанию
    And может быть CLARIFY с запросом фото

  # ===================================================================
  # 5. ПОЛЕ CONDITION
  # ===================================================================

  Scenario: Поле condition не проверяется программно
    """
    Доверяем данным от eBay.
    """
    Given item['condition'] = 'New'

    When condition обрабатывается

    Then НЕ проверяем программно
    And передаём как есть в Agent 2

  Scenario: Возможные значения condition
    Given condition может быть:
      | значение                    |
      | 'New'                       |
      | 'Used'                      |
      | 'Refurbished'               |
      | 'For parts or not working'  |

    When condition = 'Used' или 'Refurbished'

    Then Agent 2 сам решит по этому признаку

  # ===================================================================
  # 6. АРТИКУЛЫ
  # ===================================================================

  Scenario: Артикулы для поиска smart_article
    """
    Используем article_values и articles для поиска в Smart таблице.
    """
    Given item:
      | article_values | ['90919-02239'] |
      | articles       | ['90919-02239', '9091902239'] |

    When ищется smart_article

    Then поиск по:
      """sql
      SELECT smart FROM parts_info.smart
      WHERE articles && ARRAY['90919-02239', '9091902239']
      LIMIT 1
      """

  Scenario: Нет артикулов в item
    Given item без article_values и articles

    When артикулы не найдены

    Then item ПРОПУСКАЕТСЯ
    And логируется ошибка
```

## Пример полного eBay item

```python
{
    # ИДЕНТИФИКАТОРЫ
    'id': 12345678,                    # int: ID записи в PostgreSQL
    'number': '123456789012',          # str: eBay Item ID

    # ОСНОВНАЯ ИНФОРМАЦИЯ
    'title': 'DENSO OEM Ignition Coil 90919-02239 for Toyota Camry 2.4L',
    'description': 'Genuine DENSO OEM Ignition Coil...',
    'condition': 'New',
    'location': 'Tokyo, Japan',

    # ПРОДАВЕЦ
    'seller': 'japan_auto_parts_store',
    'seller_id': 567,

    # ЦЕНЫ (float, USD)
    'price': 45.99,                    # ГЛАВНАЯ: товар + доставка до США
    'price_without_delivery': 35.99,
    'delivery_price': 10.00,

    # ITEM SPECIFICS
    'item_specifics': {
        'Brand': 'DENSO',
        'Manufacturer Part Number': '90919-02239',
        ...
    },

    # ИЗВЛЕЧЁННЫЕ ДАННЫЕ
    'brand_values': ['DENSO'],
    'article_values': ['90919-02239'],
    'country_region': 'Japan',

    # ПОИСКОВЫЕ ДАННЫЕ
    'query': '90919-02239',
    'articles': ['90919-02239', '9091902239'],
    'matched_articles_from_db': ['90919-02239'],

    # ФОТО (BYTEA)
    'photos': [bytes, bytes, ...]
}
```

## Валидация на входе

| Поле | Обязательно | Действие при отсутствии |
|------|------------|------------------------|
| `number` | Да | Пропустить item |
| `price` | Да | Пропустить item |
| `articles` или `article_values` | Да | Пропустить item |
| `photos` | Нет | Продолжить (Agent 2 решит) |
| `item_specifics` | Нет | Продолжить |
| `description` | Нет | Продолжить |

## Навигация

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Session Management](session-management.md) | eBay Input Format | [Batch Processing](batch-processing.md) |
