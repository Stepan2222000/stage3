-- ============================================================================
-- Migration: 005_pending_snippet_weights.sql
-- Description: Snippet weights for Web Search recovery mode
-- Date: 2026-01-16
-- ============================================================================

-- ============================================================================
-- PENDING_SNIPPET_WEIGHTS - Веса, извлечённые из snippet (для recovery)
-- ============================================================================
CREATE TABLE IF NOT EXISTS image_scraper.pending_snippet_weights (
    id SERIAL PRIMARY KEY,

    -- Идентификация артикула
    smart_article VARCHAR(100) NOT NULL,

    -- URL источника веса
    url TEXT NOT NULL,

    -- Данные веса
    value DECIMAL(10,4),
    unit VARCHAR(10),
    value_kg DECIMAL(10,4),

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Индексы
CREATE INDEX IF NOT EXISTS idx_pending_snippet_weights_article
    ON image_scraper.pending_snippet_weights(smart_article);
CREATE INDEX IF NOT EXISTS idx_pending_snippet_weights_created
    ON image_scraper.pending_snippet_weights(created_at);

-- Уникальность: один URL на артикул
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE table_schema = 'image_scraper'
          AND table_name = 'pending_snippet_weights'
          AND constraint_name = 'uq_pending_snippet_weights_article_url'
    ) THEN
        ALTER TABLE image_scraper.pending_snippet_weights
            ADD CONSTRAINT uq_pending_snippet_weights_article_url
            UNIQUE (smart_article, url);
    END IF;
END
$$;

COMMENT ON TABLE image_scraper.pending_snippet_weights IS
    'Веса из Serper snippet для восстановления (Web Search)';
COMMENT ON COLUMN image_scraper.pending_snippet_weights.smart_article IS 'Артикул товара';
COMMENT ON COLUMN image_scraper.pending_snippet_weights.url IS 'URL источника веса';
COMMENT ON COLUMN image_scraper.pending_snippet_weights.value IS 'Вес в исходных единицах';
COMMENT ON COLUMN image_scraper.pending_snippet_weights.unit IS 'Единица веса (kg, lb, oz, g)';
COMMENT ON COLUMN image_scraper.pending_snippet_weights.value_kg IS 'Вес в килограммах';

-- ============================================================================
-- Готово!
-- ============================================================================
