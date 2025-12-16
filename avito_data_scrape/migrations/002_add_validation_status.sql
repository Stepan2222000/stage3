-- Migration: Add validation_status field for caching
-- Version: 2.0.0
-- Date: 2024-12-15
-- Description: Adds validation_status field to tasks and listings tables
--              to support caching of both passed and rejected listings

-- ========================================
-- Add validation_status to tasks table
-- ========================================

-- Add column with default value
ALTER TABLE image_scraper.tasks
ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) DEFAULT 'passed';

-- Comment
COMMENT ON COLUMN image_scraper.tasks.validation_status IS
    'Validation status from zamer_sys: passed (final_passed=true) or rejected (final_passed=false)';

-- Index for filtering by validation_status
CREATE INDEX IF NOT EXISTS idx_tasks_validation_status
ON image_scraper.tasks(validation_status);

-- ========================================
-- Add validation_status to listings table
-- ========================================

-- Add column with default value
ALTER TABLE image_scraper.listings
ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) DEFAULT 'passed';

-- Comment
COMMENT ON COLUMN image_scraper.listings.validation_status IS
    'Validation status from zamer_sys: passed (final_passed=true) or rejected (final_passed=false)';

-- Index for filtering cached listings by validation_status
CREATE INDEX IF NOT EXISTS idx_listings_validation_status
ON image_scraper.listings(validation_status);

-- Index for efficient cache lookup by articulum
CREATE INDEX IF NOT EXISTS idx_listings_articulum
ON image_scraper.listings(articulum);

-- Composite index for cache queries (articulum + avito_item_id)
CREATE INDEX IF NOT EXISTS idx_listings_articulum_avito_id
ON image_scraper.listings(articulum, avito_item_id);

-- ========================================
-- Verification
-- ========================================

-- Verify columns exist
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'image_scraper'
        AND table_name = 'tasks'
        AND column_name = 'validation_status'
    ) THEN
        RAISE EXCEPTION 'Column tasks.validation_status not created';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'image_scraper'
        AND table_name = 'listings'
        AND column_name = 'validation_status'
    ) THEN
        RAISE EXCEPTION 'Column listings.validation_status not created';
    END IF;

    RAISE NOTICE 'Migration 002_add_validation_status completed successfully';
END $$;
