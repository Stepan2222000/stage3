---
id: "@scenario:infrastructure:database-schema"
domain: infrastructure
name: database-schema
title: "Схема базы данных Knowledge Base"
status: implemented
source: greenfield
validates:
  - US-1
  - US-8
implemented_by:
  # Scenario: Структура таблицы sessions
  - path: src/db/schema.sql
    method: CREATE TABLE sessions
    scenario: "#sessions-table-structure"
  # Scenario: Структура таблицы article_processing
  - path: src/db/schema.sql
    method: CREATE TABLE article_processing
    scenario: "#article-processing-table-structure"
  # Scenario: Структура таблицы stage_history
  - path: src/db/schema.sql
    method: CREATE TABLE stage_history
    scenario: "#stage-history-table-structure"
  # Scenario: Структура таблицы smart_article_status
  - path: src/db/schema.sql
    method: CREATE TABLE smart_article_status
    scenario: "#smart-article-status-table-structure"
  # Scenario: Структура таблицы reference_photos
  - path: src/db/schema.sql
    method: CREATE TABLE reference_photos
    scenario: "#reference-photos-table-structure"
  # Scenario: Структура таблицы web_search_data
  - path: src/db/schema.sql
    method: CREATE TABLE web_search_data
    scenario: "#web-search-data-table-structure"
  # Scenario: Структура таблицы validation_history
  - path: src/db/schema.sql
    method: CREATE TABLE validation_history
    scenario: "#validation-history-table-structure"
  # Scenario: Создание индексов для производительности
  - path: src/db/schema.sql
    method: CREATE INDEX
    scenario: "#create-indexes"
  # Константы статусов
  - path: src/config.py
    method: SessionStatus
    scenario: "#sessions-table-structure"
  - path: src/config.py
    method: ProcessingStage
    scenario: "#article-processing-table-structure"
  - path: src/config.py
    method: OverallStatus
    scenario: "#article-processing-table-structure"
navigation:
  previous: null
  next: null
---

# Схема базы данных Knowledge Base

> **ID:** `@scenario:infrastructure:database-schema`
> **Status:** approved
> **Validates:** US-1, US-8

## Обзор

Knowledge Base хранит все результаты работы системы: статусы артикулов, эталонные фото, данные web search, историю валидации.

## Алгоритм

```gherkin
Feature: Схема базы данных Knowledge Base
  """
  Основная БД системы валидации.
  PostgreSQL без pgvector.
  """

  Background:
    Given PostgreSQL сервер доступен
    And пользователь имеет права на создание таблиц

  # ===================================================================
  # 1. ТАБЛИЦА SESSIONS
  # ===================================================================

  Scenario: Структура таблицы sessions
    """
    Один запуск программы = одна сессия.
    """
    Given схема:
      """sql
      CREATE TABLE sessions (
          id              SERIAL PRIMARY KEY,
          started_at      TIMESTAMP NOT NULL,
          completed_at    TIMESTAMP NULL,
          total_items     INT NOT NULL,
          processed_items INT DEFAULT 0,
          status          VARCHAR(20) NOT NULL
      );
      """

    When создаётся новая сессия

    Then status IN ('RUNNING', 'COMPLETED', 'FAILED')

  # ===================================================================
  # 2. ТАБЛИЦА ARTICLE_PROCESSING
  # ===================================================================

  Scenario: Структура таблицы article_processing
    """
    Статус обработки каждого eBay item.
    """
    Given схема:
      """sql
      CREATE TABLE article_processing (
          ebay_item_id    VARCHAR(50) PRIMARY KEY,
          session_id      INT REFERENCES sessions(id),
          current_stage   VARCHAR(20) NOT NULL,
          overall_status  VARCHAR(20) NOT NULL,
          error_stage     VARCHAR(20) NULL,
          error_message   TEXT NULL,
          retry_count     INT DEFAULT 0,
          created_at      TIMESTAMP NOT NULL,
          updated_at      TIMESTAMP NOT NULL
      );
      """

    When item обрабатывается

    Then current_stage IN ('KB_CHECK', 'AVITO_PARSER', 'AGENT_1',
                           'WEB_SEARCH', 'AGENT_2', 'DECISION', 'DONE')
    And overall_status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'ERROR')

  # ===================================================================
  # 3. ТАБЛИЦА STAGE_HISTORY
  # ===================================================================

  Scenario: Структура таблицы stage_history
    """
    История прохождения этапов для аналитики.
    """
    Given схема:
      """sql
      CREATE TABLE stage_history (
          id              SERIAL PRIMARY KEY,
          ebay_item_id    VARCHAR(50) NOT NULL,
          stage           VARCHAR(20) NOT NULL,
          status          VARCHAR(20) NOT NULL,
          error_message   TEXT NULL,
          started_at      TIMESTAMP NOT NULL,
          completed_at    TIMESTAMP NULL
      );
      """

    When этап завершён

    Then status IN ('STARTED', 'COMPLETED', 'SKIPPED', 'ERROR')

  # ===================================================================
  # 4. ТАБЛИЦА SMART_ARTICLE_STATUS
  # ===================================================================

  Scenario: Структура таблицы smart_article_status
    """
    Агрегированный статус по smart_article от Agent 1.
    """
    Given схема:
      """sql
      CREATE TABLE smart_article_status (
          smart_article           VARCHAR(20) PRIMARY KEY,

          -- От Avito Parser
          avito_count             INTEGER,
          last_avito_parse        TIMESTAMP,

          -- От Agent 1: счётчики
          processed_count         INTEGER,
          original_count          INTEGER,
          duplicate_groups_count  INTEGER,

          -- От Agent 1: результат
          avito_status            VARCHAR(30),
          min_price_avito_rub     DECIMAL(10,2),
          min_price_avito_usd     DECIMAL(10,2),
          last_agent1_run         TIMESTAMP,

          -- От Agent 1: для отладки
          listings_details        JSONB,
          model_response_raw      TEXT,
          processing_time_ms      INTEGER,

          -- Для быстрого отказа
          min_rejected_price      DECIMAL(10,2),

          created_at              TIMESTAMP NOT NULL,
          updated_at              TIMESTAMP NOT NULL
      );
      """

    When Agent 1 завершает анализ

    Then avito_status IN ('ok', 'insufficient_originals',
                          'no_originals', 'model_error')

  Scenario: Обновление min_rejected_price
    """
    Сохраняем минимальную цену отказа для быстрых отказов.
    """
    Given текущий min_rejected_price = 50.00
    And новый reject по цене 45.00

    When обновляется min_rejected_price

    Then:
      """sql
      UPDATE smart_article_status
      SET min_rejected_price = LEAST(
          COALESCE(min_rejected_price, new_price),
          new_price
      )
      WHERE smart_article = ?;
      """

  # ===================================================================
  # 5. ТАБЛИЦА REFERENCE_PHOTOS
  # ===================================================================

  Scenario: Структура таблицы reference_photos
    """
    Эталонные фото от Agent 1.
    """
    Given схема:
      """sql
      CREATE TABLE reference_photos (
          id                  SERIAL PRIMARY KEY,
          smart_article       VARCHAR(20) REFERENCES smart_article_status,
          image_data          BYTEA NOT NULL,
          image_hash          VARCHAR(64),
          source_listing_id   INTEGER,
          source_image_order  INTEGER,
          created_at          TIMESTAMP NOT NULL
      );
      """

    When Agent 1 выбирает эталоны

    Then фото сохраняются как BYTEA

  Scenario: Замена reference_photos при пересмотре
    """
    При newly_parsed > 0 старые фото удаляются.
    """
    Given smart_article = 'SMART_123'
    And newly_parsed > 0

    When Agent 1 завершил анализ

    Then:
      """sql
      DELETE FROM reference_photos WHERE smart_article = 'SMART_123';
      INSERT INTO reference_photos (...) VALUES (...);
      """

  # ===================================================================
  # 6. ТАБЛИЦА WEB_SEARCH_DATA
  # ===================================================================

  Scenario: Структура таблицы web_search_data
    """
    Данные из Web Search (ВЕЧНЫЕ, не обновляются).
    """
    Given схема:
      """sql
      CREATE TABLE web_search_data (
          smart_article       VARCHAR(20) PRIMARY KEY,

          -- Цена США
          min_price_usa       DECIMAL(10,2),
          min_price_source    TEXT,
          min_price_brand     VARCHAR(100),
          all_prices          JSONB,

          -- Вес
          weight_kg           DECIMAL(6,3),
          weight_source       VARCHAR(20),
          weight_values       JSONB,

          -- Объём
          volume_cm3          DECIMAL(10,2),
          volume_source       VARCHAR(20),

          -- Габариты
          dimensions          JSONB,

          -- Мета поиска
          search_meta         JSONB,

          created_at          TIMESTAMP NOT NULL
      );
      """

    When Web Search завершён

    Then weight_source IN ('smart', 'web_average')
    And volume_source IN ('smart', 'web_average')

  Scenario: TTL web_search_data - вечный
    """
    Данные НЕ обновляются, даже если min_price_usa=null.
    """
    Given web_search_data существует для smart_article
    And min_price_usa = NULL

    When проверяется необходимость Web Search

    Then Web Search НЕ запускается
    And используются существующие данные

  # ===================================================================
  # 7. ТАБЛИЦА VALIDATION_HISTORY
  # ===================================================================

  Scenario: Структура таблицы validation_history
    """
    История валидации по каждому eBay item.
    """
    Given схема:
      """sql
      CREATE TABLE validation_history (
          id                  SERIAL PRIMARY KEY,
          ebay_item_id        VARCHAR(50) NOT NULL,
          smart_article       VARCHAR(20),
          seller_id           INTEGER,
          seller_name         VARCHAR(200),

          -- Решение
          decision            VARCHAR(20),
          reject_type         VARCHAR(30),

          -- Экономика
          ebay_price          DECIMAL(10,2),
          max_buy_price       DECIMAL(10,2),
          min_price_avito     DECIMAL(10,2),
          min_price_usa       DECIMAL(10,2),
          weight_used         DECIMAL(6,3),
          weight_override     BOOLEAN,

          -- Reasoning (от Agent 2)
          reasoning_full      TEXT,
          model_response_json JSONB,

          -- CLARIFY
          clarify_message     TEXT,

          -- Мета
          processing_time_ms  INTEGER,
          created_at          TIMESTAMP NOT NULL
      );
      """

    When решение сохраняется

    Then decision IN ('buy', 'reject', 'clarify')
    And reject_type IN ('fake', 'price', 'quality',
                        'incomplete', 'usa_cheaper',
                        'no_avito_listings', 'no_originals',
                        'insufficient_originals', 'cached_insufficient_originals',
                        'model_error', NULL)

  # ===================================================================
  # 8. ИНДЕКСЫ
  # ===================================================================

  Scenario: Создание индексов для производительности
    Given таблицы созданы

    When создаются индексы:
      """sql
      -- Быстрый поиск по smart_article
      CREATE INDEX idx_reference_photos_smart
          ON reference_photos(smart_article);

      -- Быстрый поиск по ebay_item_id в истории
      CREATE INDEX idx_validation_history_ebay
          ON validation_history(ebay_item_id);

      -- Быстрый поиск по smart_article в истории
      CREATE INDEX idx_validation_history_smart
          ON validation_history(smart_article);

      -- Поиск активных сессий
      CREATE INDEX idx_sessions_status
          ON sessions(status) WHERE status = 'RUNNING';

      -- Поиск незавершённых items
      CREATE INDEX idx_article_processing_status
          ON article_processing(overall_status)
          WHERE overall_status IN ('PENDING', 'IN_PROGRESS', 'ERROR');
      """

    Then запросы выполняются быстро
```

## Диаграмма связей

```mermaid
erDiagram
    sessions ||--o{ article_processing : "содержит"
    article_processing ||--o{ stage_history : "логирует"

    smart_article_status ||--o{ reference_photos : "имеет"
    smart_article_status ||--|| web_search_data : "связан"

    article_processing }o--|| validation_history : "результат"
    smart_article_status }o--|| validation_history : "по артикулу"
```

## Внешние базы данных

### Smart таблица (parts_info)
```
Host:     81.30.105.134:5404
Database: parts_info
Schema:   public
Table:    smart
```

| Поле | Используем |
|------|------------|
| smart | Да - для связи |
| articles | Да - для поиска |
| weight | Да - приоритетный источник |
| volume | Да - приоритетный источник |

### Avito данные (ebay_validation_info)
```
Host:     81.30.105.134:5401
Database: ebay_validation_info
Schema:   image_scraper
Tables:   listings, images
```

## Навигация

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| -- | Database Schema | -- |
