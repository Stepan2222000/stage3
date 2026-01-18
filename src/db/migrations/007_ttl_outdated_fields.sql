-- ============================================================================
-- Migration: 007_ttl_outdated_fields.sql
-- Description: TTL поля для отслеживания устаревших записей в listings
-- Date: 2026-01-18
-- ============================================================================

-- Добавить поля для отслеживания устаревших записей
ALTER TABLE image_scraper.listings
ADD COLUMN IF NOT EXISTS is_outdated BOOLEAN NOT NULL DEFAULT false,
ADD COLUMN IF NOT EXISTS outdated_at TIMESTAMPTZ NULL,
ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Индекс для эффективной фильтрации актуальных записей
-- Используем partial index только для актуальных записей
CREATE INDEX IF NOT EXISTS idx_listings_articulum_not_outdated
ON image_scraper.listings(articulum)
WHERE is_outdated = false;

-- Комментарии для документации
COMMENT ON COLUMN image_scraper.listings.is_outdated IS 'Запись устарела (удалена из zamer_sys или TTL истёк)';
COMMENT ON COLUMN image_scraper.listings.outdated_at IS 'Когда запись была помечена устаревшей';
COMMENT ON COLUMN image_scraper.listings.updated_at IS 'Когда запись была последний раз обновлена';

-- ============================================================================
-- Готово!
-- ============================================================================
