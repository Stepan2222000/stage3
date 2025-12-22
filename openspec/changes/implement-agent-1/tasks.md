# Tasks: Implement Agent 1

## 1. Подготовка инфраструктуры

- [x] 1.1 Создать директорию `src/stages/agent_1/`
- [x] 1.2 Обновить `src/config.py` с параметрами Agent 1:
  - SILICONFLOW_API_KEY, SILICONFLOW_BASE_URL
  - AGENT1_MODEL, AGENT1_MODEL_TIMEOUT
  - AGENT1_MAX_IMAGES_PER_CALL, AGENT1_MAX_LISTINGS_PER_CALL
  - AGENT1_TEMPERATURE, AGENT1_MAX_TOKENS, AGENT1_TOP_P
  - AGENT1_RETRY_COUNT, AGENT1_RETRY_BASE_DELAY
  - AGENT1_MIN_REFERENCE_PHOTOS, AGENT1_MAX_REFERENCE_PHOTOS
  - AGENT1_MIN_ORIGINAL_COUNT (= 5)
  - AGENT1_SEMAPHORE (= 3)
  - AGENT1_SAVE_RAW_RESPONSE
- [ ] 1.3 Добавить зависимости в requirements.txt:
  - `openai>=1.0.0`
  - `tenacity>=8.0.0`
- [x] 1.4 Создать миграцию БД для новых полей в smart_article_status:
  - `incomplete_response BOOLEAN DEFAULT false` — частичный ответ модели
  - `raw_response TEXT` — сырой JSON ответ для отладки

## 2. Pydantic Schema (schema.py)

- [ ] 2.1 Создать `src/stages/agent_1/schema.py`
- [ ] 2.2 Реализовать `ListingResult` модель:
  - avito_item_id: str
  - is_original: bool
  - is_new: bool
  - reason: str
  - duplicate_of: Optional[str]
- [ ] 2.3 Реализовать `ReferencePhoto` модель:
  - avito_item_id: str (модель возвращает avito_item_id, не database ID)
  - image_order: int
- [ ] 2.4 Реализовать `Agent1Response` модель:
  - listings: List[ListingResult]
  - reference_photos: List[ReferencePhoto]
  - (min_price_rub вычисляется программно в Agent 1, НЕ модель)
- [ ] 2.5 Добавить валидаторы (avito_item_id существует)

**Валидация**: Импортировать модели, создать тестовый JSON, проверить парсинг.

## 3. SiliconFlow Client (model.py)

- [ ] 3.1 Создать `src/stages/agent_1/model.py`
- [ ] 3.2 Реализовать `SiliconFlowClient` класс:
  - Инициализация AsyncOpenAI с base_url
  - Метод `classify(messages) -> str`
- [ ] 3.3 Добавить retry декоратор (tenacity):
  - stop_after_attempt(3)
  - wait_exponential_jitter(initial=5, max=30)
  - retry_if_exception_type(RateLimitError, APIConnectionError)
- [ ] 3.4 Добавить timeout (300 сек)
- [ ] 3.5 Добавить логирование вызовов и ответов

**Валидация**: Тестовый вызов API с простым промптом, проверить response.

## 4. Prompt Builder (prompt.py)

- [ ] 4.1 Создать `src/stages/agent_1/prompt.py`
- [ ] 4.2 Реализовать `build_system_prompt() -> str`:
  - JSON mode инструкция
  - Роль эксперта
- [ ] 4.3 Реализовать `build_user_prompt(listings, images) -> list`:
  - Критерии OEM/FAKE
  - Инструкции по эталонам
  - Формат ответа
  - Список объявлений с фото (Base64)
- [ ] 4.4 Добавить helper для форматирования image_url:
  - `{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,...", "detail": "high"}}`

**Валидация**: Сгенерировать промпт, проверить структуру messages.

## 5. Image Utils (utils.py)

- [ ] 5.1 Создать `src/stages/agent_1/utils.py`
- [ ] 5.2 Реализовать `encode_base64(image_data: bytes) -> str`
- [ ] 5.3 Реализовать `prepare_images(listings, config) -> tuple[list, list]`:
  - Фильтрация объявлений без фото → FAKE
  - Сортировка: новые в приоритете
  - Равномерная выборка до MAX_IMAGES_PER_CALL
  - Лимит объявлений MAX_LISTINGS_PER_CALL
  - Возвращает (listings_with_images, no_photo_listings)
- [ ] 5.4 Добавить подсчёт токенов (опционально)

**Валидация**: Тест с mock listings, проверить выборку и лимиты.

## 6. Deduplication (dedup.py)

- [ ] 6.1 Создать `src/stages/agent_1/dedup.py`
- [ ] 6.2 Реализовать `deduplicate_by_hash(listings) -> list`:
  - Группировка по image_hash
  - Выбор представителя с min ценой
  - @alg: agent-1/deduplicate-by-hash
- [ ] 6.3 Реализовать `apply_visual_duplicates(listings, response) -> list`:
  - Применение duplicate_of от модели
  - @alg: agent-1/detect-duplicates-visual
- [ ] 6.4 Реализовать `deduplicate_by_seller(listings) -> list`:
  - Группировка по seller_name
  - Выбор с min ценой
- [ ] 6.5 Реализовать `count_unique_originals(listings) -> int`:
  - Подсчёт is_original=true после всех уровней

**Валидация**: Тест с mock данными для каждого уровня.

## 7. Agent1 Main Class (__init__.py)

- [ ] 7.1 Создать `src/stages/agent_1/__init__.py`
- [ ] 7.2 Реализовать `Agent1` класс:
  - __init__(config, db_pool)
  - @alg: agent-1/start
- [ ] 7.3 Реализовать `filter_originals(group) -> Agent1Result`:
  - Основной flow обработки
  - Интеграция всех компонентов
- [ ] 7.4 Реализовать `_parse_response(json_str) -> Agent1Response`:
  - Pydantic валидация
  - Обработка ошибок
  - @alg: agent-1/parse-response
- [ ] 7.5 Реализовать `_classify_listings(listings, response)`:
  - Применение is_original, is_new, reason
  - @alg: agent-1/classify-listings
- [ ] 7.6 Реализовать `_select_reference_photos(response, listings) -> list`:
  - Извлечение бинарных данных по avito_item_id + image_order
  - @alg: agent-1/select-reference-photos
- [ ] 7.7 Реализовать `_calc_min_price(originals) -> int`:
  - Минимальная цена из оригиналов (RUB)
  - @alg: agent-1/calc-min-price
- [ ] 7.8 Реализовать `_save_results(smart_article, results)`:
  - UPDATE smart_article_status
  - DELETE + INSERT reference_photos_data
  - Конвертация RUB → USD
  - @alg: agent-1/save-results

**Валидация**: End-to-end тест с реальными данными из БД.

## 8. Error Handling

- [ ] 8.1 Реализовать `Agent1Error` базовый exception
- [ ] 8.2 Реализовать `ModelResponseError` для невалидного JSON
- [ ] 8.3 Добавить сохранение raw_response при ошибках
- [ ] 8.4 Реализовать `_handle_model_error()`:
  - Логирование
  - Сохранение для отладки
  - @alg: agent-1/exit-model-error
- [ ] 8.5 Добавить обработку частичного ответа:
  - WARNING в лог
  - Продолжение с тем что есть

## 9. Integration

- [ ] 9.1 Обновить `src/stages/__init__.py`:
  - Экспорт Agent1 класса
- [ ] 9.2 Обновить `src/orchestrator/orchestrator.py`:
  - Замена MockAgent1 на Agent1
  - Инициализация с config и db_pool
- [ ] 9.3 Проверить семафор agent1_semaphore (3 параллельных)
- [ ] 9.4 Удалить или переименовать `src/stages/agent_1.py` (старый mock)

## 10. Testing & Validation

- [ ] 10.1 Тест: SiliconFlow API доступен, ключ валиден
  ```bash
  python -c "from src.stages.agent_1 import Agent1; print('OK')"
  ```
- [ ] 10.2 Тест: Простой вызов модели с одним фото
- [ ] 10.3 Тест: Полный flow с реальным артикулом из БД
- [ ] 10.4 Тест: Дедупликация по хешу (mock данные)
- [ ] 10.5 Тест: Дедупликация по продавцу (mock данные)
- [ ] 10.6 Тест: Обработка объявления без фото → FAKE
- [ ] 10.7 Тест: Невалидный JSON от модели → ModelResponseError
- [ ] 10.8 Тест: Retry при 429 ошибке (mock)
- [ ] 10.9 Тест: Сохранение reference_photos в БД
- [ ] 10.10 Тест: Конвертация RUB → USD (Exchange API)

## 11. Documentation

- [ ] 11.1 Обновить algorithms.yaml:
  - impl_status: full для всех шагов agent-1
  - verified: true
  - file: src/stages/agent_1/module.py
- [ ] 11.2 Запустить `python generate_flowchart.py`
- [ ] 11.3 Проверить FLOWCHART.md рендерится

## 12. Cleanup

- [ ] 12.1 Удалить или архивировать `src/stages/agent_1.py` (MockAgent1)
- [ ] 12.2 Проверить нет ли импортов MockAgent1 в других файлах
- [ ] 12.3 Финальный тест: orchestrator batch обработка

---

## Dependencies

```
1.* → независимые, можно параллельно
2.* → 1.1 (нужна директория)
3.* → 1.2 (нужны параметры config)
4.* → 5.2 (нужен encode_base64)
5.* → 1.1
6.* → 2.* (нужны модели)
7.* → 2.*, 3.*, 4.*, 5.*, 6.* (интеграция всех компонентов)
8.* → 7.* (обработка ошибок в main class)
9.* → 7.* (интеграция с orchestrator)
10.* → 9.* (тестирование после интеграции)
11.* → 10.* (документация после тестов)
12.* → 11.* (cleanup в конце)
```

## Parallelization

**Можно делать параллельно**:
- 2.* (schema) + 3.* (model) + 5.* (utils) — независимые модули
- 4.* (prompt) после 5.2

**Строго последовательно**:
- 7.* (main class) после всех модулей
- 9.* (integration) после main class
- 10.* (testing) после integration
