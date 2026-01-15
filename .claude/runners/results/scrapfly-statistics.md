# Статистика Scrapfly API

**Источник данных:** `.claude/runners/results/wave3-debug-20260115-223724.json`  
**Дата анализа:** 2026-01-15

---

## 📊 Общая статистика

| Метрика | Значение | Процент |
|---------|----------|---------|
| **Всего вызовов Scrapfly** | 38 | 100% |
| **✅ Успешных** | 32 | 84.2% |
| **❌ Неудачных** | 6 | 15.8% |

---

## 📈 Статистика по артикулам

### Артикул: LR000997

- **Всего вызовов:** 5
- **Успешных:** 4 (80.0%)
- **Неудачных:** 1 (20.0%)

**Ошибки:**

- `HTTP 500 (Internal Server Error)`
  - URL: https://livenaturallymagazine.com/Land-Rover-2-2-Diesel-EGR-Valve-LR000997-k-400...
  - Детали: HTTP 500 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected sta...

### Артикул: 860201000

- **Всего вызовов:** 11
- **Успешных:** 9 (81.8%)
- **Неудачных:** 2 (18.2%)

**Ошибки:**

- `HTTP 403 (Forbidden)`
  - URL: https://ski-doo-shop.brp.com/us/en/ski-doo-extra-high-one-piece-windshield-86020...
  - Детали: HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected sta...

- `HTTP 422 (Unprocessable Entity)`
  - URL: https://www.brp-world.com/content/dam/brp-world/shopping-tools/brochures/my25/en...
  - Детали: http_422...

### Артикул: A2760502416

- **Всего вызовов:** 9
- **Успешных:** 7 (77.8%)
- **Неудачных:** 2 (22.2%)

**Ошибки:**

- `HTTP 403 (Forbidden)`
  - URL: https://www.fcpeuro.com/products/mercedes-engine-timing-chain-right-mer-27605024...
  - Детали: HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected sta...

- `HTTP 422 (Unprocessable Entity)`
  - URL: https://japanautoparts.lv/parts/MERCEDES-BENZ/A2760502416/?source=related_produc...
  - Детали: http_422...

### Артикул: 8U0941329

- **Всего вызовов:** 10
- **Успешных:** 9 (90.0%)
- **Неудачных:** 1 (10.0%)

**Ошибки:**

- `HTTP 403 (Forbidden)`
  - URL: https://www.fcpeuro.com/products/audi-vw-headlight-control-module-genuine-audi-v...
  - Детали: HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected sta...

### Артикул: 538080710

- **Всего вызовов:** 3
- **Успешных:** 3 (100.0%)
- **Неудачных:** 0 (0.0%)

---

## 🔍 Распределение ошибок по типам

- **HTTP 403 (Forbidden)**: 3 (50.0% от всех ошибок)
- **HTTP 422 (Unprocessable Entity)**: 2 (33.3% от всех ошибок)
- **HTTP 500 (Internal Server Error)**: 1 (16.7% от всех ошибок)


---

## 📋 Детальный список всех ошибок

### Ошибка #1

- **Артикул:** `LR000997`
- **Тип ошибки:** `HTTP 500 (Internal Server Error)`
- **URL:** https://livenaturallymagazine.com/Land-Rover-2-2-Diesel-EGR-Valve-LR000997-k-400443
- **Сообщение об ошибке:** `HTTP 500 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected status code (>400) - The scrapped url: https://livenaturallymagazine.com/Land-Rover-2-2-Diesel-EGR-Valve-LR000997-k-400443 respond with 500 - Internal Server Error: `

- **Полный текст исключения:** `{'code': 'ERR::SCRAPE::BAD_UPSTREAM_RESPONSE', 'http_code': 500, 'links': {'Related Error Doc': 'https://scrapfly.io/docs/scrape-api/error/ERR::SCRAPE::BAD_UPSTREAM_RESPONSE'}, 'message': 'The website...`

### Ошибка #2

- **Артикул:** `860201000`
- **Тип ошибки:** `HTTP 403 (Forbidden)`
- **URL:** https://ski-doo-shop.brp.com/us/en/ski-doo-extra-high-one-piece-windshield-860201000.html
- **Сообщение об ошибке:** `HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected status code (>400) - The scrapped url: https://ski-doo-shop.brp.com/us/en/ski-doo-extra-high-one-piece-windshield-860201000.html respond with 403 - Forbidden: `

- **Полный текст исключения:** `{'code': 'ERR::SCRAPE::BAD_UPSTREAM_RESPONSE', 'http_code': 403, 'links': {'Related Error Doc': 'https://scrapfly.io/docs/scrape-api/error/ERR::SCRAPE::BAD_UPSTREAM_RESPONSE'}, 'message': 'The website...`

### Ошибка #3

- **Артикул:** `860201000`
- **Тип ошибки:** `HTTP 422 (Unprocessable Entity)`
- **URL:** https://www.brp-world.com/content/dam/brp-world/shopping-tools/brochures/my25/en/ski-doo/SKI-MY25-Spec-Book-ENEMEA-LR-ENEMEA.pdf
- **Сообщение об ошибке:** `http_422`


### Ошибка #4

- **Артикул:** `A2760502416`
- **Тип ошибки:** `HTTP 403 (Forbidden)`
- **URL:** https://www.fcpeuro.com/products/mercedes-engine-timing-chain-right-mer-2760502416
- **Сообщение об ошибке:** `HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected status code (>400) - The scrapped url: https://www.fcpeuro.com/products/mercedes-engine-timing-chain-right-mer-2760502416 respond with 403 - Forbidden: `

- **Полный текст исключения:** `{'code': 'ERR::SCRAPE::BAD_UPSTREAM_RESPONSE', 'http_code': 403, 'links': {'Related Error Doc': 'https://scrapfly.io/docs/scrape-api/error/ERR::SCRAPE::BAD_UPSTREAM_RESPONSE'}, 'message': 'The website...`

### Ошибка #5

- **Артикул:** `A2760502416`
- **Тип ошибки:** `HTTP 422 (Unprocessable Entity)`
- **URL:** https://japanautoparts.lv/parts/MERCEDES-BENZ/A2760502416/?source=related_products
- **Сообщение об ошибке:** `http_422`


### Ошибка #6

- **Артикул:** `8U0941329`
- **Тип ошибки:** `HTTP 403 (Forbidden)`
- **URL:** https://www.fcpeuro.com/products/audi-vw-headlight-control-module-genuine-audi-vw-8u0941329
- **Сообщение об ошибке:** `HTTP 403 - ERR::SCRAPE::BAD_UPSTREAM_RESPONSE: The website you target respond with an unexpected status code (>400) - The scrapped url: https://www.fcpeuro.com/products/audi-vw-headlight-control-module-genuine-audi-vw-8u0941329 respond with 403 - Forbidden: `

- **Полный текст исключения:** `{'code': 'ERR::SCRAPE::BAD_UPSTREAM_RESPONSE', 'http_code': 403, 'links': {'Related Error Doc': 'https://scrapfly.io/docs/scrape-api/error/ERR::SCRAPE::BAD_UPSTREAM_RESPONSE'}, 'message': 'The website...`

---

## 💡 Выводы и рекомендации

1. **Общая успешность:** 84.2% - хороший показатель
2. **Основная проблема:** HTTP 403 (Forbidden) составляет 50.0% всех ошибок
3. **Рекомендации:**
   - HTTP 403 (Forbidden): сайты блокируют запросы - возможно нужны прокси или другие заголовки
   - HTTP 422: проблемы с обработкой контента - возможно нужен JS render
   - HTTP 500: временные проблемы на стороне сайтов - можно повторить запрос

---

*Отчет сгенерирован автоматически на основе данных из wave3-debug-20260115-223724.json*
