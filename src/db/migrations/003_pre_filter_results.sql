-- Таблица для результатов pre-filtering (task 3.12)
-- Сохраняет отфильтрованные объявления с причиной

CREATE TABLE IF NOT EXISTS kb.pre_filter_results (
    id SERIAL PRIMARY KEY,
    avito_item_id VARCHAR(50) NOT NULL,
    articulum VARCHAR(100) NOT NULL,
    reason VARCHAR(50) NOT NULL DEFAULT 'price_too_low',
    ebay_price_usd NUMERIC(10, 2),
    avito_price_rub INTEGER,
    calculated_max_buy NUMERIC(10, 2),
    filtered_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    CONSTRAINT unique_pre_filter UNIQUE (avito_item_id, articulum)
);

CREATE INDEX IF NOT EXISTS idx_pre_filter_articulum
    ON kb.pre_filter_results(articulum);
CREATE INDEX IF NOT EXISTS idx_pre_filter_filtered_at
    ON kb.pre_filter_results(filtered_at);

COMMENT ON TABLE kb.pre_filter_results IS 'Результаты pre-filtering (task 3.12): отфильтрованные по экономике объявления';
