-- ============================================================================
-- Migration: 006_ebay_photos.sql
-- Description: Add ebay_photos table for eBay photo parser
-- Date: 2026-01-17
-- ============================================================================

CREATE TABLE IF NOT EXISTS ebay_photos (
    id SERIAL PRIMARY KEY,
    item_id VARCHAR(50) NOT NULL,
    photo_number INTEGER NOT NULL,
    original_url TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    photo_data BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ebay_photos_item_id ON ebay_photos(item_id);

COMMENT ON TABLE ebay_photos IS 'eBay listing photos stored as raw bytes';
