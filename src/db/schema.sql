-- Schema для системы валидации Stage 3
-- @alg: orchestrator/init-session

-- Сессии обработки batch
CREATE TABLE IF NOT EXISTS sessions (
    id SERIAL PRIMARY KEY,
    batch_id TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'RUNNING',  -- RUNNING, COMPLETED, FAILED
    total_items INTEGER NOT NULL,
    processed_items INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP
);

-- Обработка артикулов (группы по smart)
CREATE TABLE IF NOT EXISTS article_processing (
    id SERIAL PRIMARY KEY,
    session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
    smart_article TEXT NOT NULL,
    current_stage TEXT NOT NULL DEFAULT 'kb_check',  -- kb_check, avito_parser, agent_1, web_search, agent_2, done
    overall_status TEXT NOT NULL DEFAULT 'pending',  -- pending, processing, completed, failed, rejected
    result JSONB,
    reject_type TEXT,
    reject_reason TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- История валидации (все решения по каждому eBay item)
CREATE TABLE IF NOT EXISTS validation_history (
    id SERIAL PRIMARY KEY,
    session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
    ebay_item_id TEXT NOT NULL,
    smart_article TEXT NOT NULL,
    decision TEXT NOT NULL,  -- buy, reject, clarify
    reject_type TEXT,  -- no_avito_data, cached_insufficient, insufficient_originals, price_too_high, usa_cheaper, fake, quality
    reject_reason TEXT,
    max_buy_price NUMERIC(10,2),
    reasoning TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Индексы
CREATE INDEX IF NOT EXISTS idx_sessions_batch_id ON sessions(batch_id);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status);
CREATE INDEX IF NOT EXISTS idx_article_processing_session ON article_processing(session_id);
CREATE INDEX IF NOT EXISTS idx_article_processing_smart ON article_processing(smart_article);
CREATE INDEX IF NOT EXISTS idx_article_processing_status ON article_processing(overall_status);
CREATE INDEX IF NOT EXISTS idx_validation_history_session ON validation_history(session_id);
CREATE INDEX IF NOT EXISTS idx_validation_history_ebay_item ON validation_history(ebay_item_id);
CREATE INDEX IF NOT EXISTS idx_validation_history_decision ON validation_history(decision);

-- =============================================================================
-- KB Check: Статус артикулов (кэш данных)
-- =============================================================================

CREATE TABLE IF NOT EXISTS smart_article_status (
    smart_article TEXT PRIMARY KEY,

    -- Данные от Agent 1
    min_price_avito_usd NUMERIC(10,2),
    original_count INTEGER DEFAULT 0,
    avito_status TEXT CHECK (avito_status IN ('ok', 'insufficient_originals', 'model_error')),
    reference_photos_exist BOOLEAN DEFAULT FALSE,
    incomplete_response BOOLEAN DEFAULT FALSE,  -- частичный ответ модели
    raw_response TEXT,  -- сырой JSON ответ для отладки

    -- Данные от Web Search
    web_search_data_exist BOOLEAN DEFAULT FALSE,
    min_price_usa NUMERIC(10,2),
    weight NUMERIC(5,2),
    volume NUMERIC(8,2),

    -- Лимиты
    user_max_price NUMERIC(10,2),
    agent_max_price NUMERIC(10,2),
    agent_max_price_date TIMESTAMP,

    -- Метаданные
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_smart_article_status_updated
ON smart_article_status(updated_at);

-- KB Check: Эталонные фото (BYTEA)
CREATE TABLE IF NOT EXISTS reference_photos_data (
    id SERIAL PRIMARY KEY,
    smart_article TEXT NOT NULL REFERENCES smart_article_status(smart_article) ON DELETE CASCADE,
    photo_index INTEGER NOT NULL CHECK (photo_index >= 0 AND photo_index < 10),
    photo_data BYTEA NOT NULL,
    source_url TEXT,
    content_type TEXT DEFAULT 'image/jpeg',
    created_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(smart_article, photo_index)
);

CREATE INDEX IF NOT EXISTS idx_reference_photos_smart
ON reference_photos_data(smart_article);

-- Триггер для автообновления updated_at
CREATE OR REPLACE FUNCTION update_smart_article_status_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trigger_smart_article_status_updated_at ON smart_article_status;

CREATE TRIGGER trigger_smart_article_status_updated_at
    BEFORE UPDATE ON smart_article_status
    FOR EACH ROW
    EXECUTE FUNCTION update_smart_article_status_updated_at();
