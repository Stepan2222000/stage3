-- ============================================================================
-- Migration: 003_web_search_pending.sql
-- Description: Таблица pending URLs для Web Search (recovery mode)
-- Date: 2025-01-15
-- ============================================================================

-- Удаляем если существует
DROP TABLE IF EXISTS image_scraper.pending_urls CASCADE;

-- ============================================================================
-- PENDING_URLS - URL для скрейпинга через Scrapfly
-- ============================================================================
CREATE TABLE image_scraper.pending_urls (
    id SERIAL PRIMARY KEY,

    -- Идентификация артикула
    smart_article VARCHAR(100) NOT NULL,

    -- URL и флаги что нужно извлечь
    url TEXT NOT NULL,
    needs_price BOOLEAN NOT NULL DEFAULT TRUE,
    needs_weight BOOLEAN NOT NULL DEFAULT TRUE,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Индексы
CREATE INDEX idx_pending_urls_article ON image_scraper.pending_urls(smart_article);
CREATE INDEX idx_pending_urls_created ON image_scraper.pending_urls(created_at);

-- Уникальность: один URL на артикул
ALTER TABLE image_scraper.pending_urls
    ADD CONSTRAINT uq_pending_urls_article_url UNIQUE (smart_article, url);

COMMENT ON TABLE image_scraper.pending_urls IS 'URL для скрейпинга через Scrapfly (recovery mode)';
COMMENT ON COLUMN image_scraper.pending_urls.smart_article IS 'Артикул товара';
COMMENT ON COLUMN image_scraper.pending_urls.needs_price IS 'Нужно извлечь цену';
COMMENT ON COLUMN image_scraper.pending_urls.needs_weight IS 'Нужно извлечь вес';

-- ============================================================================
-- FILTER_AUDIT - Аудит отфильтрованных URL (REQ-12)
-- ============================================================================
DROP TABLE IF EXISTS image_scraper.web_search_filter_audit CASCADE;

CREATE TABLE image_scraper.web_search_filter_audit (
    id SERIAL PRIMARY KEY,

    -- Идентификация
    smart_article VARCHAR(100) NOT NULL,
    url TEXT NOT NULL,

    -- Причина фильтрации
    filter_reason VARCHAR(255),

    -- Данные для анализа
    title TEXT,
    snippet TEXT,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_filter_audit_article ON image_scraper.web_search_filter_audit(smart_article);
CREATE INDEX idx_filter_audit_reason ON image_scraper.web_search_filter_audit(filter_reason);

COMMENT ON TABLE image_scraper.web_search_filter_audit IS 'Аудит отфильтрованных URL Web Search';

-- ============================================================================
-- Готово!
-- ============================================================================
