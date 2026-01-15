-- ============================================================================
-- Migration: 004_scrapfly_results.sql
-- Description: Таблицы для Scrapfly результатов и итогов Web Search
-- Tasks: 3.14, 3.17, 3.20, 3.21
-- Date: 2026-01-15
-- ============================================================================

-- ============================================================================
-- SCRAPFLY_RESULTS - Сырые данные от Scrapfly AI extraction
-- ============================================================================
-- ПОЧЕМУ СЫРЫЕ ДАННЫЕ (без конвертации):
-- - Для аудита нужны оригинальные значения
-- - Правила валидации могут измениться
-- - Курсы валют меняются — пересчитаем актуальные
-- - Конвертация и валидация — на этапе АГРЕГАЦИИ (не при сохранении)
-- ============================================================================

DROP TABLE IF EXISTS image_scraper.scrapfly_results CASCADE;

CREATE TABLE image_scraper.scrapfly_results (
    id SERIAL PRIMARY KEY,

    -- Идентификация
    smart_article VARCHAR(100) NOT NULL,
    url TEXT NOT NULL,

    -- Данные о цене (сырые от AI)
    price DECIMAL(12,2),
    currency VARCHAR(10),
    is_oem BOOLEAN,
    brand VARCHAR(100),
    article_found VARCHAR(100),
    in_stock BOOLEAN,

    -- Данные о весе (сырые от AI)
    weight DECIMAL(10,4),
    weight_unit VARCHAR(10),

    -- Статус и ошибки
    error VARCHAR(255),
    raw_response TEXT,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Индексы
CREATE INDEX idx_scrapfly_results_article ON image_scraper.scrapfly_results(smart_article);
CREATE INDEX idx_scrapfly_results_created ON image_scraper.scrapfly_results(created_at);

-- Уникальность: один URL на артикул
ALTER TABLE image_scraper.scrapfly_results
    ADD CONSTRAINT uq_scrapfly_results_article_url UNIQUE (smart_article, url);

COMMENT ON TABLE image_scraper.scrapfly_results IS 'Сырые данные от Scrapfly AI extraction (task 3.14)';
COMMENT ON COLUMN image_scraper.scrapfly_results.price IS 'Цена в исходной валюте (сырая от AI)';
COMMENT ON COLUMN image_scraper.scrapfly_results.currency IS 'Исходная валюта (USD, EUR, GBP, etc)';
COMMENT ON COLUMN image_scraper.scrapfly_results.is_oem IS 'Флаг OEM от AI';
COMMENT ON COLUMN image_scraper.scrapfly_results.brand IS 'Бренд товара от AI';
COMMENT ON COLUMN image_scraper.scrapfly_results.article_found IS 'Артикул найденный AI на странице';
COMMENT ON COLUMN image_scraper.scrapfly_results.weight IS 'Вес в исходных единицах (сырой от AI)';
COMMENT ON COLUMN image_scraper.scrapfly_results.weight_unit IS 'Единица веса (kg, lb, oz, g)';
COMMENT ON COLUMN image_scraper.scrapfly_results.error IS 'Причина ошибки (invalid_json, timeout, etc)';
COMMENT ON COLUMN image_scraper.scrapfly_results.raw_response IS 'Сырой JSON от AI (для анализа ошибок)';


-- ============================================================================
-- WEB_SEARCH_RESULTS - Агрегированные результаты Web Search
-- ============================================================================
-- Статусы:
-- - NULL: работа НЕ завершена (credits кончились, API error)
-- - 'done': работа ЗАВЕРШЕНА (результаты могут быть null)
-- TTL: ВЕЧНЫЙ — повторный поиск НЕ выполняется
-- ============================================================================

DROP TABLE IF EXISTS image_scraper.web_search_results CASCADE;

CREATE TABLE image_scraper.web_search_results (
    id SERIAL PRIMARY KEY,

    -- Идентификация
    smart_article VARCHAR(100) NOT NULL,

    -- Статус обработки
    status VARCHAR(20),

    -- Агрегированные результаты
    min_price_usa DECIMAL(12,2),
    min_price_source_url TEXT,
    min_price_brand VARCHAR(100),
    weight_kg DECIMAL(10,4),
    weight_source VARCHAR(20),

    -- Полная история для аудита
    all_prices JSONB,
    search_stats JSONB,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Уникальность по артикулу
ALTER TABLE image_scraper.web_search_results
    ADD CONSTRAINT uq_web_search_results_article UNIQUE (smart_article);

-- Индексы
CREATE INDEX idx_web_search_results_status ON image_scraper.web_search_results(status);
CREATE INDEX idx_web_search_results_updated ON image_scraper.web_search_results(updated_at);

COMMENT ON TABLE image_scraper.web_search_results IS 'Агрегированные результаты Web Search (tasks 3.20, 3.21)';
COMMENT ON COLUMN image_scraper.web_search_results.status IS 'done = завершено, NULL = в процессе/ошибка';
COMMENT ON COLUMN image_scraper.web_search_results.min_price_usa IS 'Минимальная OEM цена в USD';
COMMENT ON COLUMN image_scraper.web_search_results.min_price_source_url IS 'URL источника минимальной цены';
COMMENT ON COLUMN image_scraper.web_search_results.min_price_brand IS 'Бренд минимальной цены';
COMMENT ON COLUMN image_scraper.web_search_results.weight_kg IS 'Вес в килограммах';
COMMENT ON COLUMN image_scraper.web_search_results.weight_source IS 'Источник веса: snippet или scrapfly';
COMMENT ON COLUMN image_scraper.web_search_results.all_prices IS 'Все цены с причинами валидации (JSONB)';
COMMENT ON COLUMN image_scraper.web_search_results.search_stats IS 'Статистика поиска (JSONB)';


-- ============================================================================
-- Добавить title и snippet в pending_urls (если не добавлены)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'image_scraper'
        AND table_name = 'pending_urls'
        AND column_name = 'title'
    ) THEN
        ALTER TABLE image_scraper.pending_urls ADD COLUMN title TEXT;
        ALTER TABLE image_scraper.pending_urls ADD COLUMN snippet TEXT;
    END IF;
END
$$;


-- ============================================================================
-- Готово!
-- ============================================================================
