-- =============================================================================
-- Миграция 001: Схема kb для KB Check (Волна 2)
-- БД: ebay_validation_info
-- =============================================================================

-- Создание схемы
CREATE SCHEMA IF NOT EXISTS kb;

-- -----------------------------------------------------------------------------
-- Статус артикула (результат Agent 1)
-- -----------------------------------------------------------------------------
CREATE TABLE kb.article_status (
    smart_article VARCHAR(50) PRIMARY KEY,
    min_price_avito_usd DECIMAL(10,2),
    min_price_avito_rub DECIMAL(10,2),
    min_price_date TIMESTAMP,
    original_count INT DEFAULT 0,
    status VARCHAR(20),  -- 'ok', 'insufficient', 'no_originals', 'error'
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_article_status_updated ON kb.article_status(updated_at);

-- -----------------------------------------------------------------------------
-- Эталонные фото (создаёт Agent 1)
-- -----------------------------------------------------------------------------
CREATE TABLE kb.reference_photos (
    id SERIAL PRIMARY KEY,
    smart_article VARCHAR(50) NOT NULL REFERENCES kb.article_status(smart_article) ON DELETE CASCADE,
    avito_item_id VARCHAR(50) NOT NULL,
    image_order INT NOT NULL,
    photo_data BYTEA NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(smart_article, avito_item_id, image_order)
);

CREATE INDEX idx_reference_photos_smart ON kb.reference_photos(smart_article);

-- -----------------------------------------------------------------------------
-- Данные Web Search
-- -----------------------------------------------------------------------------
CREATE TABLE kb.web_search_data (
    smart_article VARCHAR(50) PRIMARY KEY,
    price_usa_usd DECIMAL(10,2),
    price_source VARCHAR(200),
    weight_kg DECIMAL(6,3),
    search_date TIMESTAMP DEFAULT NOW()
);

-- -----------------------------------------------------------------------------
-- Лимиты Agent 2
-- -----------------------------------------------------------------------------
CREATE TABLE kb.agent2_limits (
    smart_article VARCHAR(50) PRIMARY KEY,
    limit_usd DECIMAL(10,2) NOT NULL,
    set_date TIMESTAMP DEFAULT NOW(),
    reasoning TEXT
);

CREATE INDEX idx_agent2_limits_date ON kb.agent2_limits(set_date);

-- -----------------------------------------------------------------------------
-- Лимиты пользователя
-- -----------------------------------------------------------------------------
CREATE TABLE kb.user_limits (
    smart_article VARCHAR(50) PRIMARY KEY,
    limit_usd DECIMAL(10,2) NOT NULL,
    override_mode BOOLEAN DEFAULT FALSE,
    set_date TIMESTAMP DEFAULT NOW(),
    set_by VARCHAR(100)
);

-- -----------------------------------------------------------------------------
-- Результаты валидации
-- -----------------------------------------------------------------------------
CREATE TABLE kb.validation_results (
    id SERIAL PRIMARY KEY,
    ebay_item_id VARCHAR(50) UNIQUE NOT NULL,
    smart_article VARCHAR(50),
    decision VARCHAR(20) NOT NULL,  -- 'BUY', 'REJECT', 'CLARIFY'
    reject_reason VARCHAR(50),
    reject_stage VARCHAR(50),
    ebay_price_usd DECIMAL(10,2),
    max_price_usd DECIMAL(10,2),
    min_price_avito_usd DECIMAL(10,2),
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_validation_results_smart ON kb.validation_results(smart_article);
CREATE INDEX idx_validation_results_decision ON kb.validation_results(decision);

-- -----------------------------------------------------------------------------
-- Кэш курсов валют
-- -----------------------------------------------------------------------------
CREATE TABLE kb.exchange_rates (
    currency_pair VARCHAR(10) PRIMARY KEY,  -- 'USD_RUB'
    rate DECIMAL(12,6) NOT NULL,
    fetched_at TIMESTAMP DEFAULT NOW()
);
