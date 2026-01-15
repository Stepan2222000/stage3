-- ============================================================================
-- Migration: 005_fix_error_type.sql
-- Description: Исправление типа error на TEXT, удаление raw_response
-- Date: 2026-01-15
-- ============================================================================

-- Изменить тип error с VARCHAR(255) на TEXT
ALTER TABLE image_scraper.scrapfly_results
    ALTER COLUMN error TYPE TEXT;

-- Удалить колонку raw_response (больше не нужна)
ALTER TABLE image_scraper.scrapfly_results
    DROP COLUMN IF EXISTS raw_response;

-- Обновить комментарий
COMMENT ON COLUMN image_scraper.scrapfly_results.error IS 'Текст ошибки (может быть длинным)';

-- ============================================================================
-- Готово!
-- ============================================================================
