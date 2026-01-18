-- ============================================================================
-- Migration: 001a_agent1_results.sql
-- Description: Базовая таблица agent1_results в VALIDATION_INFO
-- Date: 2026-01-18
-- ============================================================================

-- Таблица результатов Agent1 (PUBLIC schema)
CREATE TABLE IF NOT EXISTS agent1_results (
    -- Идентификация
    smart_article VARCHAR(50) PRIMARY KEY,

    -- Статусы и ошибки
    status VARCHAR(20),
    error_category VARCHAR(30),
    reject_reason VARCHAR(50),
    error_message TEXT,
    error_type VARCHAR(100),
    retry_count INTEGER DEFAULT 0,

    -- Основные метрики
    avito_count INTEGER,
    original_count INTEGER,
    duplicate_groups_count INTEGER,
    min_price_rub INTEGER,
    min_price_usd NUMERIC(12, 2),
    insufficient_originals BOOLEAN,

    -- Статистика фильтрации
    filtered_no_photo INTEGER DEFAULT 0,
    filtered_keyword_bu INTEGER DEFAULT 0,
    filtered_keyword_replica INTEGER DEFAULT 0,
    filtered_keyword_other INTEGER DEFAULT 0,
    filtered_hash_dedup INTEGER DEFAULT 0,

    -- Детали и сырой ответ
    details JSONB,
    duplicate_groups JSONB,
    raw_response JSONB,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE agent1_results IS 'Результаты классификации Agent1 (VALIDATION_INFO)';
COMMENT ON COLUMN agent1_results.smart_article IS 'Артикул товара (PK)';

-- ============================================================================
-- Готово!
-- ============================================================================
