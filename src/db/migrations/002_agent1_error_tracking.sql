-- ============================================================================
-- Migration: 002_agent1_error_tracking.sql
-- Description: Расширение agent1_results для хранения всех типов результатов
-- Date: 2025-01-09
-- ============================================================================

-- Добавляем новые поля для классификации результатов
-- Статус: success, rejected, error
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS status VARCHAR(20);

-- Категория ошибки: data_quality, model_error, external_service, business_rule
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS error_category VARCHAR(30);

-- Причина reject: no_photos, all_filtered_out, api_error, empty_model_response,
--                 invalid_model_response, insufficient_originals, db_error
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS reject_reason VARCHAR(50);

-- Человекочитаемое описание ошибки
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS error_message TEXT;

-- Статистика фильтрации
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS filtered_no_photo INTEGER DEFAULT 0;
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS filtered_keyword_bu INTEGER DEFAULT 0;
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS filtered_keyword_replica INTEGER DEFAULT 0;
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS filtered_keyword_other INTEGER DEFAULT 0;
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS filtered_hash_dedup INTEGER DEFAULT 0;

-- Технические детали ошибок
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS error_type VARCHAR(100);
ALTER TABLE agent1_results ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0;

-- ============================================================================
-- Обновление существующих записей
-- ============================================================================

-- Все существующие записи — успешные (insufficient_originals тоже пока success)
UPDATE agent1_results
SET status = 'success'
WHERE status IS NULL;

-- Записи с insufficient_originals=true → rejected
UPDATE agent1_results
SET status = 'rejected',
    error_category = 'business_rule',
    reject_reason = 'insufficient_originals',
    error_message = 'Найдено ' || original_count || ' оригиналов, минимум 5'
WHERE insufficient_originals = true;

-- ============================================================================
-- Индексы для аналитики
-- ============================================================================

-- Индекс по статусу (частый фильтр)
CREATE INDEX IF NOT EXISTS idx_agent1_status ON agent1_results(status);

-- Индекс по причине reject (частый фильтр в аналитике)
CREATE INDEX IF NOT EXISTS idx_agent1_reject_reason ON agent1_results(reject_reason)
WHERE reject_reason IS NOT NULL;

-- Индекс по категории ошибки
CREATE INDEX IF NOT EXISTS idx_agent1_error_category ON agent1_results(error_category)
WHERE error_category IS NOT NULL;

-- ============================================================================
-- Готово!
-- ============================================================================
