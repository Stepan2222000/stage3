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
