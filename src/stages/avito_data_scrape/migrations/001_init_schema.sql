-- Avito Image Scraper: Создание схемы image_scraper
-- Дата: 2025-12-11
-- Validates: REQ-DB-001, REQ-DB-002, REQ-DB-003, REQ-DB-005

-- Создание схемы
CREATE SCHEMA IF NOT EXISTS image_scraper;

-- Установка search_path для удобства
SET search_path TO image_scraper, public;

-- ============================================
-- Таблица: tasks
-- Задачи для скрапинга объявлений с Avito
-- ============================================
CREATE TABLE IF NOT EXISTS image_scraper.tasks (
    id SERIAL PRIMARY KEY,
    articulum VARCHAR(100) NOT NULL,
    avito_item_id VARCHAR(100) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'completed', 'failed', 'removed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    worker_id VARCHAR(50),
    heartbeat_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Индексы для tasks
CREATE INDEX IF NOT EXISTS idx_tasks_status ON image_scraper.tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_heartbeat ON image_scraper.tasks(heartbeat_at)
    WHERE status = 'processing';
CREATE INDEX IF NOT EXISTS idx_tasks_articulum ON image_scraper.tasks(articulum);

-- ============================================
-- Таблица: listings
-- Спарсенные данные объявлений
-- ============================================
CREATE TABLE IF NOT EXISTS image_scraper.listings (
    id SERIAL PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES image_scraper.tasks(id) ON DELETE CASCADE,
    avito_item_id VARCHAR(100) NOT NULL,
    articulum VARCHAR(100) NOT NULL,
    title VARCHAR(500),
    price INTEGER,
    description TEXT,
    seller_name VARCHAR(200),
    characteristics JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Индексы для listings
CREATE INDEX IF NOT EXISTS idx_listings_task_id ON image_scraper.listings(task_id);
CREATE INDEX IF NOT EXISTS idx_listings_avito_item_id ON image_scraper.listings(avito_item_id);

-- ============================================
-- Таблица: images
-- Изображения объявлений (BYTEA + SHA256 дедупликация)
-- ============================================
CREATE TABLE IF NOT EXISTS image_scraper.images (
    id SERIAL PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES image_scraper.listings(id) ON DELETE CASCADE,
    image_order INTEGER NOT NULL DEFAULT 1,
    image_data BYTEA NOT NULL,
    image_hash VARCHAR(64) NOT NULL,
    file_size INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Индексы для images (включая дедупликацию по hash)
CREATE UNIQUE INDEX IF NOT EXISTS idx_images_hash ON image_scraper.images(image_hash);
CREATE INDEX IF NOT EXISTS idx_images_listing_id ON image_scraper.images(listing_id);

-- ============================================
-- Таблица: proxies
-- Пул прокси для воркеров
-- ============================================
CREATE TABLE IF NOT EXISTS image_scraper.proxies (
    id SERIAL PRIMARY KEY,
    proxy_address VARCHAR(200) NOT NULL,
    is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
    is_in_use BOOLEAN NOT NULL DEFAULT FALSE,
    worker_id VARCHAR(50),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Индексы для proxies (для атомарного захвата)
CREATE INDEX IF NOT EXISTS idx_proxies_available ON image_scraper.proxies(is_blocked, is_in_use)
    WHERE is_blocked = FALSE AND is_in_use = FALSE;

-- ============================================
-- Триггер: автообновление updated_at
-- ============================================
CREATE OR REPLACE FUNCTION image_scraper.update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Триггеры для tasks и proxies
DROP TRIGGER IF EXISTS update_tasks_updated_at ON image_scraper.tasks;
CREATE TRIGGER update_tasks_updated_at
    BEFORE UPDATE ON image_scraper.tasks
    FOR EACH ROW
    EXECUTE FUNCTION image_scraper.update_updated_at_column();

DROP TRIGGER IF EXISTS update_proxies_updated_at ON image_scraper.proxies;
CREATE TRIGGER update_proxies_updated_at
    BEFORE UPDATE ON image_scraper.proxies
    FOR EACH ROW
    EXECUTE FUNCTION image_scraper.update_updated_at_column();

-- ============================================
-- Комментарии к таблицам
-- ============================================
COMMENT ON SCHEMA image_scraper IS 'Avito Image Scraper - схема для хранения задач, листингов и изображений';
COMMENT ON TABLE image_scraper.tasks IS 'Задачи для скрапинга (REQ-DB-001, REQ-DB-002)';
COMMENT ON TABLE image_scraper.listings IS 'Спарсенные данные объявлений (REQ-PAR-002)';
COMMENT ON TABLE image_scraper.images IS 'Изображения с SHA256 дедупликацией (REQ-PAR-002)';
COMMENT ON TABLE image_scraper.proxies IS 'Пул прокси для воркеров (REQ-DB-003, REQ-DB-005)';
