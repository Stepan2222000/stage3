-- ============================================================================
-- Migration: 001_image_scraper_schema.sql
-- Description: Полная схема image_scraper для Avito Parser
-- Date: 2025-01-04
-- ============================================================================

-- Удаляем существующие таблицы (порядок важен из-за FK)
DROP TABLE IF EXISTS image_scraper.images CASCADE;
DROP TABLE IF EXISTS image_scraper.listings CASCADE;
DROP TABLE IF EXISTS image_scraper.tasks CASCADE;
DROP TABLE IF EXISTS image_scraper.proxies CASCADE;

-- Создаём схему если не существует
CREATE SCHEMA IF NOT EXISTS image_scraper;

-- ============================================================================
-- 1. TASKS - Очередь задач на парсинг
-- ============================================================================
CREATE TABLE image_scraper.tasks (
    id SERIAL PRIMARY KEY,

    -- Идентификация
    articulum VARCHAR(50) NOT NULL,
    avito_item_id VARCHAR(50) NOT NULL,

    -- Статусы
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    validation_status VARCHAR(20) NOT NULL DEFAULT 'passed',

    -- Обработка
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,

    -- Воркер
    worker_id VARCHAR(100),
    heartbeat_at TIMESTAMPTZ,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Уникальное ограничение для ON CONFLICT
ALTER TABLE image_scraper.tasks ADD CONSTRAINT uq_tasks_avito_item_id UNIQUE (avito_item_id);

-- Индексы для tasks
CREATE INDEX idx_tasks_status ON image_scraper.tasks(status);
CREATE INDEX idx_tasks_articulum ON image_scraper.tasks(articulum);
CREATE INDEX idx_tasks_worker_heartbeat ON image_scraper.tasks(worker_id, heartbeat_at)
    WHERE worker_id IS NOT NULL;
CREATE INDEX idx_tasks_pending ON image_scraper.tasks(created_at)
    WHERE status = 'pending';

COMMENT ON TABLE image_scraper.tasks IS 'Очередь задач на парсинг объявлений Avito';
COMMENT ON COLUMN image_scraper.tasks.status IS 'pending, processing, completed, failed, removed';
COMMENT ON COLUMN image_scraper.tasks.validation_status IS 'passed или rejected (из zamer_sys)';

-- ============================================================================
-- 2. LISTINGS - Спарсенные объявления (КЭШ)
-- ============================================================================
CREATE TABLE image_scraper.listings (
    id SERIAL PRIMARY KEY,

    -- Связи
    task_id INTEGER NOT NULL REFERENCES image_scraper.tasks(id) ON DELETE CASCADE,

    -- Идентификация
    avito_item_id VARCHAR(50) NOT NULL,
    articulum VARCHAR(50) NOT NULL,

    -- Данные объявления
    title VARCHAR(500),
    price INTEGER,
    description TEXT,
    seller_name VARCHAR(200),
    characteristics JSONB DEFAULT '{}'::jsonb,

    -- Статус и кэш
    validation_status VARCHAR(20) NOT NULL DEFAULT 'passed',
    image_hashes TEXT[] DEFAULT ARRAY[]::TEXT[],

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Уникальность по avito_item_id
    CONSTRAINT uq_listings_avito_item_id UNIQUE (avito_item_id)
);

-- Индексы для listings
CREATE INDEX idx_listings_articulum ON image_scraper.listings(articulum);
CREATE INDEX idx_listings_task_id ON image_scraper.listings(task_id);
CREATE INDEX idx_listings_created_at ON image_scraper.listings(created_at DESC);

COMMENT ON TABLE image_scraper.listings IS 'Спарсенные данные объявлений Avito (кэш)';
COMMENT ON COLUMN image_scraper.listings.image_hashes IS 'SHA256 хеши изображений для быстрой проверки дубликатов';
COMMENT ON COLUMN image_scraper.listings.characteristics IS 'Характеристики товара в формате JSON';

-- ============================================================================
-- 3. IMAGES - Изображения объявлений
-- ============================================================================
CREATE TABLE image_scraper.images (
    id SERIAL PRIMARY KEY,

    -- Связь с listing
    listing_id INTEGER NOT NULL REFERENCES image_scraper.listings(id) ON DELETE CASCADE,

    -- Данные изображения
    image_order INTEGER NOT NULL DEFAULT 1,
    image_data BYTEA NOT NULL,
    image_hash VARCHAR(64) NOT NULL,
    file_size INTEGER NOT NULL,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Уникальное ограничение для дедупликации (ON CONFLICT)
ALTER TABLE image_scraper.images ADD CONSTRAINT uq_images_hash UNIQUE (image_hash);

-- Индексы для images
CREATE INDEX idx_images_listing_id ON image_scraper.images(listing_id);

COMMENT ON TABLE image_scraper.images IS 'Изображения объявлений с дедупликацией по SHA256';
COMMENT ON COLUMN image_scraper.images.image_hash IS 'SHA256 хеш для дедупликации';
COMMENT ON COLUMN image_scraper.images.image_order IS 'Порядковый номер изображения (1, 2, 3...)';

-- ============================================================================
-- 4. PROXIES - Пул прокси для парсинга
-- ============================================================================
CREATE TABLE image_scraper.proxies (
    id SERIAL PRIMARY KEY,

    -- Адрес прокси (ip:port:user:password)
    proxy_address VARCHAR(200) NOT NULL,

    -- Статусы
    is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
    is_in_use BOOLEAN NOT NULL DEFAULT FALSE,

    -- Воркер
    worker_id VARCHAR(100),

    -- Временные метки
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Уникальность
    CONSTRAINT uq_proxies_address UNIQUE (proxy_address)
);

-- Индексы для proxies
CREATE INDEX idx_proxies_available ON image_scraper.proxies(is_blocked, is_in_use)
    WHERE is_blocked = FALSE AND is_in_use = FALSE;
CREATE INDEX idx_proxies_worker ON image_scraper.proxies(worker_id)
    WHERE worker_id IS NOT NULL;

COMMENT ON TABLE image_scraper.proxies IS 'Пул прокси для парсинга Avito';
COMMENT ON COLUMN image_scraper.proxies.is_blocked IS 'Заблокирован навсегда (403/407)';
COMMENT ON COLUMN image_scraper.proxies.is_in_use IS 'Используется воркером прямо сейчас';

-- ============================================================================
-- Триггер для автообновления updated_at
-- ============================================================================
CREATE OR REPLACE FUNCTION image_scraper.update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_tasks_updated_at
    BEFORE UPDATE ON image_scraper.tasks
    FOR EACH ROW
    EXECUTE FUNCTION image_scraper.update_updated_at();

CREATE TRIGGER trigger_proxies_updated_at
    BEFORE UPDATE ON image_scraper.proxies
    FOR EACH ROW
    EXECUTE FUNCTION image_scraper.update_updated_at();

-- ============================================================================
-- Готово!
-- ============================================================================
