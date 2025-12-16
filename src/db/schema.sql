-- ============================================================
-- Схема базы данных Import Validation Pipeline
--
-- Validates: US-1, US-8
-- ============================================================

-- Создание схемы
CREATE SCHEMA IF NOT EXISTS import_validation;

-- ============================================================
-- 1. ТАБЛИЦА SESSIONS
-- @scenario:infrastructure:database-schema#sessions-table-structure
-- ============================================================
-- Один запуск программы = одна сессия.

CREATE TABLE IF NOT EXISTS import_validation.sessions (
    id              SERIAL PRIMARY KEY,
    started_at      TIMESTAMP NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMP NULL,
    total_items     INT NOT NULL,
    processed_items INT DEFAULT 0,
    status          VARCHAR(20) NOT NULL DEFAULT 'RUNNING',
    error_reason    TEXT NULL,

    CONSTRAINT chk_sessions_status
        CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED'))
);

COMMENT ON TABLE import_validation.sessions
    IS 'Сессии batch-обработки. Один запуск = одна сессия.';

-- ============================================================
-- 2. ТАБЛИЦА ARTICLE_PROCESSING
-- @scenario:infrastructure:database-schema#article-processing-table-structure
-- ============================================================
-- Статус обработки каждого eBay item.

CREATE TABLE IF NOT EXISTS import_validation.article_processing (
    ebay_item_id    VARCHAR(50) PRIMARY KEY,
    session_id      INT NOT NULL REFERENCES import_validation.sessions(id),
    current_stage   VARCHAR(20) NOT NULL,
    overall_status  VARCHAR(20) NOT NULL,
    error_stage     VARCHAR(20) NULL,
    error_message   TEXT NULL,
    retry_count     INT DEFAULT 0,
    created_at      TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMP NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_article_current_stage CHECK (
        current_stage IN ('KB_CHECK', 'AVITO_PARSER', 'AGENT_1',
                          'WEB_SEARCH', 'AGENT_2', 'DECISION', 'DONE')
    ),
    CONSTRAINT chk_article_overall_status CHECK (
        overall_status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'ERROR')
    )
);

COMMENT ON TABLE import_validation.article_processing
    IS 'Статус обработки каждого eBay item.';

-- ============================================================
-- 3. ТАБЛИЦА STAGE_HISTORY
-- @scenario:infrastructure:database-schema#stage-history-table-structure
-- ============================================================
-- История прохождения этапов для аналитики.

CREATE TABLE IF NOT EXISTS import_validation.stage_history (
    id              SERIAL PRIMARY KEY,
    ebay_item_id    VARCHAR(50) NOT NULL,
    stage           VARCHAR(20) NOT NULL,
    status          VARCHAR(20) NOT NULL,
    error_message   TEXT NULL,
    started_at      TIMESTAMP NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMP NULL,

    CONSTRAINT chk_stage_history_status CHECK (
        status IN ('STARTED', 'COMPLETED', 'SKIPPED', 'ERROR')
    )
);

COMMENT ON TABLE import_validation.stage_history
    IS 'История прохождения этапов для аналитики.';

-- ============================================================
-- 4. ТАБЛИЦА SMART_ARTICLE_STATUS
-- @scenario:infrastructure:database-schema#smart-article-status-table-structure
-- ============================================================
-- Агрегированный статус по smart_article от Agent 1.

CREATE TABLE IF NOT EXISTS import_validation.smart_article_status (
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

    created_at              TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMP NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_smart_avito_status CHECK (
        avito_status IS NULL OR avito_status IN (
            'ok', 'insufficient_originals', 'no_originals', 'model_error'
        )
    )
);

COMMENT ON TABLE import_validation.smart_article_status
    IS 'Агрегированный статус по smart_article от Agent 1.';

-- ============================================================
-- 5. ТАБЛИЦА REFERENCE_PHOTOS
-- @scenario:infrastructure:database-schema#reference-photos-table-structure
-- ============================================================
-- Эталонные фото от Agent 1.

CREATE TABLE IF NOT EXISTS import_validation.reference_photos (
    id                  SERIAL PRIMARY KEY,
    smart_article       VARCHAR(20) NOT NULL,
    image_data          BYTEA NOT NULL,
    image_hash          VARCHAR(64),
    source_listing_id   INTEGER,
    source_image_order  INTEGER,
    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_reference_photos_smart_article
        FOREIGN KEY (smart_article)
        REFERENCES import_validation.smart_article_status(smart_article)
        ON DELETE CASCADE
);

COMMENT ON TABLE import_validation.reference_photos
    IS 'Эталонные фото от Agent 1.';

-- ============================================================
-- 6. ТАБЛИЦА WEB_SEARCH_DATA
-- @scenario:infrastructure:database-schema#web-search-data-table-structure
-- ============================================================
-- Данные из Web Search (ВЕЧНЫЕ, не обновляются).

CREATE TABLE IF NOT EXISTS import_validation.web_search_data (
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
    search_completed    BOOLEAN DEFAULT FALSE,

    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_web_weight_source CHECK (
        weight_source IS NULL OR weight_source IN ('smart', 'web_average')
    ),
    CONSTRAINT chk_web_volume_source CHECK (
        volume_source IS NULL OR volume_source IN ('smart', 'web_average')
    )
);

COMMENT ON TABLE import_validation.web_search_data
    IS 'Данные из Web Search (ВЕЧНЫЕ, не обновляются).';

-- ============================================================
-- 7. ТАБЛИЦА VALIDATION_HISTORY
-- @scenario:infrastructure:database-schema#validation-history-table-structure
-- ============================================================
-- История валидации по каждому eBay item.

CREATE TABLE IF NOT EXISTS import_validation.validation_history (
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
    weight_override     BOOLEAN DEFAULT FALSE,

    -- Reasoning (от Agent 2)
    reasoning_full      TEXT,
    model_response_json JSONB,

    -- CLARIFY
    clarify_message     TEXT,

    -- Мета
    processing_time_ms  INTEGER,
    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_validation_decision CHECK (
        decision IS NULL OR decision IN ('buy', 'reject', 'clarify')
    ),
    CONSTRAINT chk_validation_reject_type CHECK (
        reject_type IS NULL OR reject_type IN (
            'fake', 'price', 'quality', 'incomplete',
            'usa_cheaper', 'no_avito_listings', 'no_originals',
            'insufficient_originals', 'cached_insufficient_originals',
            'model_error'
        )
    )
);

COMMENT ON TABLE import_validation.validation_history
    IS 'История валидации по каждому eBay item.';

-- ============================================================
-- 8. ИНДЕКСЫ
-- @scenario:infrastructure:database-schema#create-indexes
-- ============================================================

-- Быстрый поиск по smart_article в reference_photos
CREATE INDEX IF NOT EXISTS idx_reference_photos_smart
    ON import_validation.reference_photos(smart_article);

-- Быстрый поиск по ebay_item_id в истории
CREATE INDEX IF NOT EXISTS idx_validation_history_ebay
    ON import_validation.validation_history(ebay_item_id);

-- Быстрый поиск по smart_article в истории
CREATE INDEX IF NOT EXISTS idx_validation_history_smart
    ON import_validation.validation_history(smart_article);

-- Поиск активных сессий
CREATE INDEX IF NOT EXISTS idx_sessions_status
    ON import_validation.sessions(status)
    WHERE status = 'RUNNING';

-- Поиск незавершённых items
CREATE INDEX IF NOT EXISTS idx_article_processing_status
    ON import_validation.article_processing(overall_status)
    WHERE overall_status IN ('PENDING', 'IN_PROGRESS', 'ERROR');

-- Поиск по stage_history для артикула
CREATE INDEX IF NOT EXISTS idx_stage_history_ebay
    ON import_validation.stage_history(ebay_item_id);

-- ============================================================
-- 9. ТРИГГЕР ДЛЯ updated_at
-- ============================================================

CREATE OR REPLACE FUNCTION import_validation.update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Триггер для article_processing
DROP TRIGGER IF EXISTS trigger_article_processing_updated_at
    ON import_validation.article_processing;
CREATE TRIGGER trigger_article_processing_updated_at
    BEFORE UPDATE ON import_validation.article_processing
    FOR EACH ROW EXECUTE FUNCTION import_validation.update_updated_at_column();

-- Триггер для smart_article_status
DROP TRIGGER IF EXISTS trigger_smart_article_status_updated_at
    ON import_validation.smart_article_status;
CREATE TRIGGER trigger_smart_article_status_updated_at
    BEFORE UPDATE ON import_validation.smart_article_status
    FOR EACH ROW EXECUTE FUNCTION import_validation.update_updated_at_column();
