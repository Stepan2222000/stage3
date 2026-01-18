-- ============================================================================
-- Migration: 008_reference_photos.sql
-- Description: Таблица для эталонных фото Agent1
-- Date: 2026-01-18
-- ============================================================================

-- Таблица для эталонных фото Agent1
-- Хранит копии бинарных данных, независимые от TTL listings
CREATE TABLE IF NOT EXISTS image_scraper.reference_photos (
    id SERIAL PRIMARY KEY,

    -- Связь с артикулом (НЕ с listing!)
    smart_article VARCHAR(50) NOT NULL,

    -- Источник фото (для отладки и аудита)
    source_avito_item_id VARCHAR(50),
    source_image_order INTEGER,

    -- Бинарные данные (КОПИЯ из image_scraper.images)
    image_data BYTEA NOT NULL,
    image_hash VARCHAR(64) NOT NULL,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Уникальность: одно фото не дублируется для артикула
    CONSTRAINT uq_reference_photos UNIQUE (smart_article, image_hash)
);

-- Индекс для быстрой загрузки по артикулу
CREATE INDEX IF NOT EXISTS idx_reference_photos_article
ON image_scraper.reference_photos(smart_article);

-- Комментарии
COMMENT ON TABLE image_scraper.reference_photos
IS 'Эталонные фото для сравнения с eBay. Независимы от TTL listings. Удаляются только при пересчёте Agent1.';

COMMENT ON COLUMN image_scraper.reference_photos.smart_article
IS 'Артикул товара. Связь с agent1_results.smart_article';

COMMENT ON COLUMN image_scraper.reference_photos.source_avito_item_id
IS 'ID объявления-источника фото (для аудита)';

COMMENT ON COLUMN image_scraper.reference_photos.source_image_order
IS 'Номер фото в объявлении (для аудита)';

COMMENT ON COLUMN image_scraper.reference_photos.image_hash
IS 'SHA256 хеш для дедупликации в рамках артикула';

-- ============================================================================
-- Готово!
-- ============================================================================
