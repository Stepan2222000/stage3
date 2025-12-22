# Tasks: Implement KB Check

## 1. База данных

- [x] 1.1 Создать миграцию `migrations/002_add_smart_article_status.sql`
  - Таблица `smart_article_status` с полями:
    - smart_article (PK)
    - min_price_avito_usd, original_count, avito_status
    - reference_photos_exist (BOOLEAN)
    - web_search_data_exist, min_price_usa, weight, volume
    - user_max_price, agent_max_price, agent_max_price_date
    - created_at, updated_at
  - Таблица `reference_photos_data` с полями:
    - smart_article (FK), photo_index (0-9)
    - photo_data (BYTEA), source_url, content_type
    - UNIQUE(smart_article, photo_index)
  - Индексы на updated_at и smart_article
  - Триггер для auto-update updated_at

- [x] 1.2 Обновить `src/db/schema.sql`
  - Добавить CREATE TABLE smart_article_status
  - Добавить CREATE TABLE reference_photos_data
  - Добавить индексы и триггеры

- [ ] 1.3 Тест: проверить что таблица создаётся (требует БД)
  - `psql` → проверить структуру

## 2. Модели данных

- [ ] 2.1 Создать dataclass `SmartArticleData` в `src/models.py`
  ```python
  @dataclass
  class SmartArticleData:
      smart_article: str
      min_price_avito_usd: Optional[Decimal]
      original_count: int
      avito_status: Optional[str]
      reference_photos_exist: bool
      web_search_data_exist: bool
      min_price_usa: Optional[Decimal]
      weight: Optional[float]
      user_max_price: Optional[Decimal]
      agent_max_price: Optional[Decimal]
      agent_max_price_date: Optional[datetime]
  ```

- [ ] 2.2 Создать dataclass `ReferencePhoto` в `src/models.py`
  ```python
  @dataclass
  class ReferencePhoto:
      photo_index: int
      photo_data: bytes
      source_url: Optional[str]
      content_type: str = "image/jpeg"
  ```

- [ ] 2.3 Создать enum `RoutingDecision` в `src/models.py`
  ```python
  class RoutingDecision(Enum):
      REJECT = "reject"
      EARLY_EXIT_AGENT2 = "early_exit"
      NEED_WEB_SEARCH = "need_web_search"
      NEED_AVITO = "need_avito"
  ```

- [ ] 2.4 Расширить `KBCheckResult` в `src/models.py`
  - Добавить поля: min_price_usa, weight, user_max_price, agent_max_price
  - Добавить поле: reference_photos_exist (bool)
  - Добавить поле: routing_decision (RoutingDecision)
  - Добавить поле: reject_result (Optional[RejectResult])

- [ ] 2.5 Создать dataclass `RejectResult` в `src/models.py`
  ```python
  @dataclass
  class RejectResult:
      type: str  # 'price', 'user_limit', 'agent_limit', 'usa_cheaper', 'error'
      reason: str
  ```

## 3. Формула расчёта

- [ ] 3.1 Создать функцию `calculate_max_buy_price()` в `src/stages/kb_check.py`
  - Параметры: min_price_avito_usd, weight_kg
  - Использовать константы из config.py
  - Формула: `max = min_price - delivery - margin`
  - delivery = weight × $18 (или 0 если weight=None)
  - margin = MAX(min_price × 10%, $20)

- [ ] 3.2 Тест формулы
  - min_price=$100, weight=0.5 → max_buy_price=$71
  - min_price=$100, weight=None → max_buy_price=$80
  - min_price=$50, weight=0.5 → max_buy_price=$21

## 4. Пакетная загрузка данных

- [ ] 4.1 Реализовать метод `load_batch_data()` в `src/stages/kb_check.py`
  ```python
  async def load_batch_data(
      self, smart_articles: list[str]
  ) -> dict[str, SmartArticleData]:
      """
      @alg: orchestrator/process-stage-kb-check (ШАГ 1)
      """
  ```
  - Один SQL запрос: `SELECT * FROM smart_article_status WHERE smart_article = ANY($1)`
  - Возвращает dict: smart_article → SmartArticleData
  - Для отсутствующих smart_article → None (или пустой SmartArticleData)

- [ ] 4.2 Реализовать метод `load_reference_photos()` в `src/stages/kb_check.py`
  ```python
  async def load_reference_photos(
      self, smart_article: str
  ) -> list[ReferencePhoto]:
      """
      Загрузка бинарных данных эталонных фото для Agent 2.

      SQL: SELECT * FROM reference_photos_data
           WHERE smart_article = $1
           ORDER BY photo_index
      """
  ```

- [ ] 4.3 Тест пакетной загрузки
  - Вставить тестовые данные в smart_article_status
  - Проверить что load_batch_data() возвращает их корректно

- [ ] 4.4 Тест загрузки фото
  - Вставить тестовые фото в reference_photos_data
  - Проверить что load_reference_photos() возвращает bytes корректно

## 5. Fast Reject проверки

- [ ] 5.1 Реализовать `_validate_input_data()` в `src/stages/kb_check.py`
  - Проверка: min_price_avito не null
  - Если null → RejectResult(type='error')
  - Маркер: `@alg: kb-check/validate-input-data`

- [ ] 5.2 Реализовать `_check_formula()` в `src/stages/kb_check.py`
  - ebay_price > max_buy_price → RejectResult(type='price')
  - Маркер: `@alg: kb-check/check-formula`

- [ ] 5.3 Реализовать `_check_user_max()` в `src/stages/kb_check.py`
  - ebay_price > user_max_price → RejectResult(type='user_limit')
  - Если user_max_price=None → пропуск
  - Маркер: `@alg: kb-check/check-user-max`

- [ ] 5.4 Реализовать `_check_agent_max()` в `src/stages/kb_check.py`
  - Пропуск если: agent_max=None, agent_max > formula, TTL > 60 дней
  - ebay_price > agent_max_price → RejectResult(type='agent_limit')
  - Маркер: `@alg: kb-check/check-agent-max`

- [ ] 5.5 Реализовать `_check_usa_early()` в `src/stages/kb_check.py`
  - ebay_price >= min_price_usa → RejectResult(type='usa_cheaper')
  - Если min_price_usa=None → пропуск
  - Маркер: `@alg: kb-check/check-usa-early`

- [ ] 5.6 Тест каждой проверки
  - test_check_formula: ebay=$100, max=$71 → reject
  - test_check_user_max: ebay=$100, user=$80 → reject
  - test_check_agent_max: ebay=$100, agent=$90, TTL=30 → reject
  - test_check_usa_early: ebay=$100, usa=$95 → reject

## 6. Маршрутизация

- [ ] 6.1 Реализовать `_determine_routing()` в `src/stages/kb_check.py`
  - has_photos AND has_web_search AND enough_originals → EARLY_EXIT_AGENT2
  - has_photos AND NOT has_web_search → NEED_WEB_SEARCH
  - else → NEED_AVITO
  - Маркер: `@alg: kb-check/check-all-data-in-kb`

- [ ] 6.2 Тест маршрутизации
  - Все данные есть → EARLY_EXIT_AGENT2
  - Фото есть, Web Search нет → NEED_WEB_SEARCH
  - Фото нет → NEED_AVITO

## 7. Основной метод check()

- [ ] 7.1 Реализовать `check()` в `src/stages/kb_check.py`
  ```python
  async def check(
      self, group: ArticleGroup, data: Optional[SmartArticleData]
  ) -> KBCheckResult:
      """
      @alg: kb-check/start
      """
  ```
  - Порядок проверок: validate → formula → user → agent → usa → routing
  - При первом reject → возврат с routing=REJECT
  - Иначе → routing по _determine_routing()

- [ ] 7.2 Заменить MockKBCheck на KBCheck в `src/stages/kb_check.py`
  - Удалить класс MockKBCheck
  - Переименовать новый класс в KBCheck

## 8. Интеграция с Orchestrator

- [ ] 8.1 Обновить `_stage_kb_check()` в `src/orchestrator/orchestrator.py`
  - Вызов `load_batch_data()` для пакетной загрузки
  - Обработка routing_decision для каждой группы
  - Возврат групп по routing: dict[RoutingDecision, list[ArticleGroup]]

- [ ] 8.2 Обновить `process_batch()` в Orchestrator
  - Использовать routing_decision для направления групп:
    - REJECT → results_storage
    - EARLY_EXIT_AGENT2 → agent_2 (пропуск avito, agent1, web_search)
    - NEED_WEB_SEARCH → web_search (пропуск avito, agent1)
    - NEED_AVITO → avito_parser (стандартный flow)

- [ ] 8.3 Обновить `ArticleGroup` в `src/models.py`
  - Добавить поле: min_price_avito (Decimal)
  - Добавить поле: weight (float)
  - Добавить поле: routing_decision (RoutingDecision)

## 9. Тестирование

- [ ] 9.1 Интеграционный тест: happy path
  - Batch → KB Check → маршрутизация → правильные группы в правильных этапах

- [ ] 9.2 Интеграционный тест: fast reject
  - Группа с ebay_price > formula_max → REJECT
  - Проверить что группа НЕ попадает в Avito Parser

- [ ] 9.3 Интеграционный тест: early exit
  - Группа со всеми данными в KB → EARLY_EXIT_AGENT2
  - Проверить что пропущены Avito Parser, Agent 1, Web Search

- [ ] 9.4 Тест TTL agent_max_price
  - agent_max_price_date = 70 дней назад → игнорировать лимит
  - agent_max_price_date = 30 дней назад → использовать лимит

## 10. Документация

- [ ] 10.1 Обновить маркеры `@alg:` в коде
  - kb-check/start
  - kb-check/validate-input-data
  - kb-check/check-formula
  - kb-check/check-user-max
  - kb-check/check-agent-max
  - kb-check/check-usa-early
  - kb-check/check-all-data-in-kb

- [ ] 10.2 Обновить `algorithms.yaml`
  - Добавить `impl_status: full` для реализованных шагов
  - Добавить `verified: true`
  - Добавить `file:` ссылки

---

## Зависимости между задачами

```
1.1 → 1.2 → 1.3 (БД должна быть готова)
2.1-2.4 (модели можно параллельно)
3.1 → 3.2 (формула нужна для проверок)
4.1 → 4.2 (загрузка нужна для check)
5.1-5.5 (проверки можно параллельно после 3.1)
5.6 (тесты после 5.1-5.5)
6.1 → 6.2 (маршрутизация после проверок)
7.1 (после 5.x и 6.1)
7.2 (замена mock после 7.1)
8.1-8.3 (интеграция после 7.2)
9.1-9.4 (тесты после 8.x)
10.1-10.2 (документация после 9.x)
```

## Критические пути

1. **БД → Модели → Загрузка → Check → Интеграция**
2. **Формула → Проверки → Маршрутизация**
