-- Миграция: Таблицы для KB Check
-- @alg: kb-check/start

-- =============================================================================
-- Основная таблица статуса артикулов
-- =============================================================================

CREATE TABLE IF NOT EXISTS smart_article_status (
    smart_article TEXT PRIMARY KEY,

    -- Данные от Agent 1
    min_price_avito_usd NUMERIC(10,2),    -- минимальная цена оригинала в USD
    original_count INTEGER DEFAULT 0,
    avito_status TEXT CHECK (avito_status IN ('ok', 'insufficient_originals')),
    reference_photos_exist BOOLEAN DEFAULT FALSE,  -- флаг наличия эталонных фото

    -- Данные от Web Search
    web_search_data_exist BOOLEAN DEFAULT FALSE,  -- был ли Web Search запущен
    min_price_usa NUMERIC(10,2),           -- цена OEM в США
    weight NUMERIC(5,2),                   -- вес в кг
    volume NUMERIC(8,2),                   -- объём в см³

    -- Лимиты пользователя
    user_max_price NUMERIC(10,2),          -- ручной лимит

    -- Лимиты Agent 2
    agent_max_price NUMERIC(10,2),
    agent_max_price_date TIMESTAMP,        -- для TTL 60 дней

    -- Метаданные
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_smart_article_status_updated
ON smart_article_status(updated_at);

-- =============================================================================
-- Таблица бинарных данных эталонных фото
-- =============================================================================

CREATE TABLE IF NOT EXISTS reference_photos_data (
    id SERIAL PRIMARY KEY,
    smart_article TEXT NOT NULL REFERENCES smart_article_status(smart_article) ON DELETE CASCADE,
    photo_index INTEGER NOT NULL CHECK (photo_index >= 0 AND photo_index < 10),
    photo_data BYTEA NOT NULL,             -- бинарные данные фото
    source_url TEXT,                       -- оригинальный URL (для отладки)
    content_type TEXT DEFAULT 'image/jpeg', -- MIME тип
    created_at TIMESTAMP DEFAULT NOW(),

    UNIQUE(smart_article, photo_index)     -- один индекс = одно фото
);

CREATE INDEX IF NOT EXISTS idx_reference_photos_smart
ON reference_photos_data(smart_article);

-- =============================================================================
-- Триггер для автообновления updated_at
-- =============================================================================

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
