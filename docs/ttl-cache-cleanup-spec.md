# Спецификация: TTL с очисткой при появлении новых данных

> **Дата обсуждения:** 2026-01-18
> **Статус:** Согласовано, готово к реализации

---

## Оглавление

1. [Контекст проблемы](#контекст-проблемы)
2. [Предлагаемое решение](#предлагаемое-решение)
3. [Вопросы и ответы: TTL](#вопросы-и-ответы-ttl)
4. [Вопросы и ответы: Референсные фото](#вопросы-и-ответы-референсные-фото)
5. [Финальная логика](#финальная-логика)
6. [Изменения в коде](#изменения-в-коде)
7. [Важные уточнения](#важные-уточнения)

---

## Контекст проблемы

### Проблема 1: Накопление устаревших данных

**Текущее состояние:**
- Данные в `image_scraper.listings` накапливаются без удаления
- Agent1 пересчитывается только при появлении новых `avito_item_id`
- Если объявления удалены или изменились (цена, описание), но ID те же — Agent1 не запускается
- Система использует устаревшие данные из кэша

**Как работает сравнение сейчас (controller.py:919-920):**
```python
new_avito_ids = all_avito_ids - cached_avito_ids
```
- Сравнение идёт только по наличию новых ID
- Если новых ID нет — парсинг и Agent1 не запускаются, даже если данные устарели

**Что отсутствует:**
- В таблице `image_scraper.listings` есть только `created_at`, поля `updated_at` НЕТ
- Механизма TTL не существует — данные накапливаются бесконечно
- Нет способа пометить запись как "устаревшую"
- Нет фильтрации устаревших данных при загрузке

### Проблема 2: Потеря референсных фото

**Текущее состояние:**
- Референсные фото (эталонные) выбираются Agent1 из оригинальных объявлений
- Хранятся только в памяти как `List[bytes]` в `Agent1Result.reference_photos`
- **НЕ сохраняются в БД** — теряются при перезапуске системы
- В `agent1_results` сохраняются только метаданные (details JSON), без ссылок на фото

**Связь с TTL:**
- При пометке listings как `is_outdated = true` — фото остаются в `image_scraper.images`
- Но связь между `agent1_results` и конкретными эталонными фото **теряется**
- При пересчёте Agent1 выберет новые reference_photos (возможно другие)
- Нет механизма восстановления эталонных фото для артикула

### Источники данных

| База данных | Роль | Изменяемость |
|-------------|------|--------------|
| `zamer_sys` (порт 5419) | Источник правды (исходные объявления Avito) | **НЕ МЕНЯЕТСЯ** — данные только читаются |
| `VALIDATION_INFO` (порт 5422) | Локальный кэш: listings, images, reference_photos | Меняется — добавляются/помечаются записи |
| `agent1_results` (в VALIDATION_INFO) | Результаты AI-классификации | Меняется — перезаписываются при пересчёте |

**Важно:** Данные в `zamer_sys` мы никак не трогаем и не модифицируем. Это read-only источник.

---

## Предлагаемое решение

### Часть 1: TTL с мягким удалением

Проверять TTL при появлении новых данных и помечать устаревшие записи перед пересчётом.

**Ключевой принцип — "ленивая очистка":**
- Проверка TTL и пометка устаревших происходит **ТОЛЬКО** при появлении новых объявлений
- Если новых объявлений нет — система "спит", даже если TTL давно истёк
- Записи **НЕ удаляются** из БД, а помечаются как устаревшие (`is_outdated = true`)
- Agent1 игнорирует записи с `is_outdated = true`

### Часть 2: Сохранение референсных фото

Копировать эталонные фото в отдельную таблицу при сохранении результата Agent1.

**Ключевой принцип — "независимость от TTL":**
- Референсные фото хранятся в отдельной таблице `image_scraper.reference_photos`
- Связаны с артикулом (`smart_article`), а не с listings
- При пометке listings устаревшими — референсные фото **НЕ затрагиваются**
- При пересчёте Agent1 — старые референсные фото удаляются, записываются новые

### Алгоритм (кратко)

1. При обнаружении новых объявлений проверять TTL для артикула
2. Если TTL истёк — помечать старые записи как устаревшие
3. Объявления, удалённые из `zamer_sys` — помечать устаревшими сразу
4. Парсить новые объявления
5. Пересчитать Agent1 на актуальных данных (где `is_outdated = false`)
6. Сохранить референсные фото в отдельную таблицу

### Преимущества

**TTL:**
- Автоматическая пометка устаревших данных при появлении новых
- Пересчёт Agent1 на актуальных данных
- Данные не удаляются физически — можно отследить историю

**Референсные фото:**
- Фото не теряются при перезапуске системы
- Независимость от TTL — фото живут столько же, сколько agent1_results
- Можно восстановить reference_photos для любого артикула
- Дедупликация по hash (одинаковые фото не дублируются для артикула)

---

## Вопросы и ответы: TTL

### Вопрос 1: Что является "источником правды"?

**Контекст:** В системе есть две БД с объявлениями — `zamer_sys` (исходные) и `image_scraper.listings` (кэш).

**Ответ:** Источник правды — `zamer_sys`. Если объявления там нет — оно "удалено" (неактуально). Данные в `zamer_sys` не меняются — если объявление там есть, оно валидно.

**Следствие:** "Устаревшие" данные — это те, которых больше нет в `zamer_sys`, но они остались в кэше.

---

### Вопрос 2: Может ли объявление "вернуться"?

**Контекст:** Если объявление исчезло из `zamer_sys`, может ли оно появиться снова позже?

**Ответ:** Скорее всего нет. Avito использует уникальные ID, которые не переиспользуются.

**Следствие:** Можно безопасно помечать как устаревшие объявления, которых нет в `zamer_sys`.

---

### Вопрос 3: Зачем мягкое удаление, а не сразу удалять?

**Контекст:** Почему помечать `is_outdated = true`, а не удалять записи?

**Ответ:** Сразу удалять ни в коем случае нельзя, потому что:
- Объявления итак не удаляются в текущей системе
- Если сразу удалять — можно случайно удалить всё раньше времени
- Значение TTL в конфиге будет "нормализовать" — защитит от преждевременного удаления
- Можно отслеживать когда объявление стало устаревшим

---

### Вопрос 4: Что именно помечаем как "устаревшее"?

**Контекст:** Какие записи получают `is_outdated = true`?

**Ответ:** Два сценария:

| Сценарий | Когда срабатывает | Пример |
|----------|-------------------|--------|
| **A: Удалённые из zamer_sys** | Сразу при обнаружении (если есть новые объявления) | Было A,B,C → стало A,B → C помечается устаревшим |
| **B: Все старые при истечении TTL** | При появлении новых + TTL истёк | TTL истёк → все старые A,B,C помечаются |

**Уточнение:** Очень редко `zamer_sys` будут удалять объявления, поэтому основной сценарий — это TTL.

---

### Вопрос 5: Когда УДАЛЯТЬ помеченные записи из БД?

**Контекст:** Записи помечены `is_outdated = true` — когда их физически удалять?

**Ответ:** **НИКОГДА.** Записи остаются в БД навсегда. Agent1 просто игнорирует их при загрузке данных (фильтрует по `is_outdated = false`).

---

### Вопрос 6: Один TTL или два разных?

**Контекст:** Нужен ли отдельный TTL для "пометки" и для "удаления"?

**Ответ:** Один TTL. Он используется только для проверки "нужно ли помечать старые записи устаревшими".

---

### Вопрос 7: Когда помечать removed_ids (удалённые из zamer_sys)?

**Контекст:** Объявление было в кэше, но исчезло из `zamer_sys`.

**Ответ:** Сразу при обнаружении (в момент когда обнаружили что есть новые объявления). Независимо от TTL.

```python
removed_ids = cached_avito_ids - all_avito_ids
# Помечаем сразу, не ждём TTL
```

---

### Вопрос 8: Значение TTL по умолчанию?

**Контекст:** Какой TTL использовать?

**Ответ:** 30 дней. Значение указывается в конфиге (`src/config.py`).

---

### Вопрос 9: Что происходит с Agent1 результатами при пометке?

**Контекст:** Как связаны `image_scraper.listings` и `agent1_results`?

**Ответ:**
- `agent1_results` хранит итоги классификации по `smart_article`
- При пометке устаревших листингов — Agent1 пересчитывается
- Результат учитывает только актуальные данные (`is_outdated = false`)
- Данные в кэше остаются такими же до пересчёта. При пересчёте они меняются, а пересчёт — только когда появляется новое объявление.

---

### Вопрос 10: Нужно ли отслеживать изменение цены/описания?

**Контекст:** Если цена изменилась в `zamer_sys`, но ID тот же — как обнаружить?

**Ответ:** Это **НЕ проблема**. Если система не обнаружит изменение — это нормально. Данные остаются такими же до пересчёта по TTL.

---

### Вопрос 11: Что происходит при перепарсинге того же avito_item_id?

**Контекст:** Если TTL истёк и нужно перепарсить объявление — будет ли конфликт по UNIQUE?

**Ответ:** **Дубликата не будет.** При TTL истёк мы помечаем старые записи устаревшими, но не перепарсиваем их заново. Парсим только новые объявления (new_avito_ids).

---

### Вопрос 12: Нужно ли добавить updated_at в listings?

**Контекст:** Сейчас есть только `created_at`.

**Ответ:** **Да**, нужно добавить `updated_at`. Это позволит отслеживать когда запись была обновлена.

---

### Вопрос 13: Что делать с текущими данными в image_scraper.listings?

**Контекст:** Уже есть накопленные данные.

**Ответ:** Текущие данные — пробные, их можно удалить. Важно: сами данные в `zamer_sys` мы точно никак трогать не должны.

---

### Вопрос 14: Если agent1_results для артикула НЕТ?

**Контекст:** Новый артикул, первый запуск. Как проверять TTL?

**Ответ:** Если записи нет — это первый запуск, TTL не применяется. Парсим только новые (которые и есть все объявления для нового артикула).

---

## Вопросы и ответы: Референсные фото

### Вопрос 15: Сколько референсных фото на артикул?

**Контекст:** Модель выбирает несколько эталонных фото из разных объявлений-оригиналов.

**Ответ:** Примерно 3-5 фото на артикул.

**Следствие:** Дублирование данных минимально (~3-5 фото × ~100KB = ~500KB на артикул).

---

### Вопрос 16: Куда сохранять референсные фото?

**Контекст:**
- `agent1_results` хранится в `VALIDATION_INFO` (порт 5422)
- `image_scraper` хранится в `VALIDATION_INFO` (порт 5422)

**Ответ:** В `VALIDATION_INFO` (порт 5422), рядом с `image_scraper`. Новая таблица `image_scraper.reference_photos`.

---

### Вопрос 17: Нужно ли сохранять source информацию?

**Контекст:** Откуда взяли эталонное фото — `avito_item_id` и `image_order`.

**Ответ:** **Да**, сохранять. Поля `source_avito_item_id` и `source_image_order` полезны для отладки и аудита.

---

### Вопрос 18: Как Agent2 будет получать reference_photos?

**Контекст:** Сейчас Agent2 получает reference_photos через `Agent1Result` в памяти.

**Ответ:** Agent1 возвращает результат (включая reference_photos) оркестратору. Оркестратор передаёт их Agent2. Данные также сохраняются в БД для восстановления при перезапуске.

**Схема:**
```
Agent1 → Agent1Result (с reference_photos в памяти)
      → Сохранение в БД (reference_photos копируются в таблицу)
      → Оркестратор получает Agent1Result
      → Оркестратор передаёт Agent2
```

---

### Вопрос 19: Что делать если reference_photos пусты?

**Контекст:** Если `insufficient_originals = true` — reference_photos не выбираются.

**Ответ:** **Не сохранять ничего.** Пустой результат = нет записей в таблице для этого артикула.

---

### Вопрос 20: Транзакционность между двумя БД?

**Контекст:**
- `agent1_results` → VALIDATION_INFO (порт 5422)
- `reference_photos` → VALIDATION_INFO (порт 5422)

Это **одна БД**, транзакция между ними возможна, но не обязательна.

**Ответ:** Сохранять последовательно:
1. Сначала `agent1_results` (в VALIDATION_INFO)
2. Потом `reference_photos` (в VALIDATION_INFO)

Если reference_photos не сохранились — логировать ошибку, но не падать. Agent1Result всё равно вернёт фото в памяти для текущей сессии.

---

### Вопрос 21: Нужна ли история референсных фото?

**Контекст:** При пересчёте Agent1 выбираются новые эталонные фото.

**Ответ:** **Не нужна.** При пересчёте — удалить старые, записать новые. Без версионирования.

---

### Вопрос 22: Что делать с существующими agent1_results?

**Контекст:** Для уже обработанных артикулов reference_photos НЕ сохранены в БД.

**Ответ:** Ничего не делать. При следующем пересчёте (по TTL или при появлении новых объявлений) они сохранятся. Постепенная миграция.

---

## Финальная логика

### Схема потока данных

```
┌─────────────────────────────────────────────────────────────┐
│  ВХОД: process_with_cache() для артикула X                  │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  all_avito_ids     = объявления из zamer_sys (источник)     │
│  cached_avito_ids  = объявления из image_scraper.listings   │
│                      WHERE is_outdated = false              │
│  new_avito_ids     = all_avito_ids - cached_avito_ids       │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐    │
│  │  ЕСЛИ new_avito_ids ПУСТО → СТОП, используем кэш    │    │
│  │  (TTL НЕ проверяется, ничего не помечается)         │    │
│  └─────────────────────────────────────────────────────┘    │
│                                                             │
│  ═══════════════════════════════════════════════════════    │
│  ШАГ 1: Обработка removed_ids (СРАЗУ при обнаружении)       │
│  ═══════════════════════════════════════════════════════    │
│                                                             │
│  removed_ids = cached_avito_ids - all_avito_ids             │
│                                                             │
│  ЕСЛИ removed_ids НЕ ПУСТО:                                 │
│     UPDATE image_scraper.listings                           │
│     SET is_outdated = true, outdated_at = NOW()             │
│     WHERE avito_item_id = ANY(removed_ids)                  │
│                                                             │
│  ═══════════════════════════════════════════════════════    │
│  ШАГ 2: Проверка TTL                                        │
│  ═══════════════════════════════════════════════════════    │
│                                                             │
│  Загружаем agent1_results.updated_at для артикула X         │
│  ttl_expired = (NOW() - updated_at) > TTL_DAYS              │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐    │
│  │  ЕСЛИ TTL ИСТЁК:                                    │    │
│  │                                                     │    │
│  │  Пометить ВСЕ старые listings как устаревшие:       │    │
│  │  UPDATE image_scraper.listings                      │    │
│  │  SET is_outdated = true, outdated_at = NOW()        │    │
│  │  WHERE articulum = X AND is_outdated = false        │    │
│  │                                                     │    │
│  └─────────────────────────────────────────────────────┘    │
│                                                             │
│  ═══════════════════════════════════════════════════════    │
│  ШАГ 3: Парсинг новых объявлений                            │
│  ═══════════════════════════════════════════════════════    │
│                                                             │
│  Создаём задачи на парсинг для new_avito_ids                │
│  Парсим → сохраняем в image_scraper.listings                │
│  Новые записи: is_outdated = false                          │
│                                                             │
│  ═══════════════════════════════════════════════════════    │
│  ШАГ 4: Пересчёт Agent1                                     │
│  ═══════════════════════════════════════════════════════    │
│                                                             │
│  Загрузка данных:                                           │
│  SELECT * FROM image_scraper.listings                       │
│  WHERE articulum = X AND is_outdated = false  ← ФИЛЬТР!     │
│                                                             │
│  Классификация → Выбор reference_photos                     │
│                                                             │
│  ═══════════════════════════════════════════════════════    │
│  ШАГ 5: Сохранение результатов                              │
│  ═══════════════════════════════════════════════════════    │
│                                                             │
│  5a. Сохранить в agent1_results (VALIDATION_INFO)           │
│      → updated_at = NOW()                                   │
│                                                             │
│  5b. Сохранить reference_photos (VALIDATION_INFO)           │
│      → DELETE старые для артикула                           │
│      → INSERT новые (если есть)                             │
│                                                             │
│  5c. Вернуть Agent1Result оркестратору                      │
│      → Оркестратор передаёт Agent2                          │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### Жизненный цикл записи listings

```
┌──────────────┐    парсинг     ┌──────────────────────────────┐
│  zamer_sys   │ ─────────────> │  image_scraper.listings      │
│  (источник)  │                │  is_outdated = false         │
└──────────────┘                └──────────────────────────────┘
                                           │
                    ┌──────────────────────┴───────────────────────┐
                    │                                              │
            удалено из zamer_sys                           TTL истёк
            (removed_ids)                              (при новых объявлениях)
                    │                                              │
                    ▼                                              ▼
       ┌────────────────────────┐                    ┌────────────────────────┐
       │  is_outdated = true    │                    │  is_outdated = true    │
       │  outdated_at = NOW()   │                    │  outdated_at = NOW()   │
       └────────────────────────┘                    └────────────────────────┘
                    │                                              │
                    │                                              │
                    ▼                                              ▼
       ┌────────────────────────────────────────────────────────────────────┐
       │                                                                    │
       │   Запись ОСТАЁТСЯ в БД навсегда (не удаляется физически)           │
       │   Agent1 ИГНОРИРУЕТ записи с is_outdated = true                    │
       │                                                                    │
       └────────────────────────────────────────────────────────────────────┘
```

### Жизненный цикл референсных фото

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    РЕФЕРЕНСНЫЕ ФОТО — НЕЗАВИСИМЫ ОТ TTL                 │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  image_scraper.images                image_scraper.reference_photos     │
│  ┌─────────────────────┐             ┌────────────────────────────────┐ │
│  │ listing_id (FK)     │             │ smart_article                  │ │
│  │ image_data (BYTEA)  │──КОПИЯ────>│ image_data (BYTEA)             │ │
│  │ image_hash          │             │ image_hash                     │ │
│  │ image_order         │             │ source_avito_item_id           │ │
│  └─────────────────────┘             │ source_image_order             │ │
│           │                          └────────────────────────────────┘ │
│           │ TTL/is_outdated                        │                    │
│           ▼                                        │                    │
│  ┌─────────────────────┐                           │                    │
│  │ Listing помечен     │                           │                    │
│  │ устаревшим          │◄──────────────────────────┘                    │
│  │ НЕ влияет на        │     Reference_photos НЕЗАВИСИМЫ!               │
│  │ reference_photos!   │     Удаляются только при пересчёте Agent1      │
│  └─────────────────────┘                                                │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### Таблица состояний listings

| Состояние | is_outdated | Видимость для Agent1 | Как попадает |
|-----------|-------------|----------------------|--------------|
| Актуальное | `false` | Видимо, учитывается | Новый парсинг |
| Устаревшее (removed) | `true` | Игнорируется | Удалено из zamer_sys |
| Устаревшее (TTL) | `true` | Игнорируется | TTL истёк при появлении новых |

---

## Изменения в коде

### 1. Миграция: TTL поля для listings

**Файл:** `src/db/migrations/007_ttl_outdated_fields.sql`

```sql
-- Добавить поля для отслеживания устаревших записей
ALTER TABLE image_scraper.listings
ADD COLUMN is_outdated BOOLEAN NOT NULL DEFAULT false,
ADD COLUMN outdated_at TIMESTAMPTZ NULL,
ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- Индекс для эффективной фильтрации актуальных записей
CREATE INDEX idx_listings_articulum_not_outdated
ON image_scraper.listings(articulum)
WHERE is_outdated = false;

-- Комментарии для документации
COMMENT ON COLUMN image_scraper.listings.is_outdated IS 'Запись устарела (удалена из zamer_sys или TTL истёк)';
COMMENT ON COLUMN image_scraper.listings.outdated_at IS 'Когда запись была помечена устаревшей';
COMMENT ON COLUMN image_scraper.listings.updated_at IS 'Когда запись была последний раз обновлена';
```

### 2. Миграция: Таблица референсных фото

**Файл:** `src/db/migrations/008_reference_photos.sql`

```sql
-- Таблица для эталонных фото Agent1
-- Хранит копии бинарных данных, независимые от TTL listings
CREATE TABLE image_scraper.reference_photos (
    id SERIAL PRIMARY KEY,

    -- Связь с артикулом (НЕ с listing!)
    smart_article VARCHAR(50) NOT NULL,

    -- Источник фото (для отладки и аудита)
    source_avito_item_id VARCHAR(50),
    source_image_order INTEGER,

    -- Бинарные данные (КОПИЯ из image_scraper.images)
    image_data BYTEA NOT NULL,
    image_hash VARCHAR(64) NOT NULL,

    -- Временные метки
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Уникальность: одно фото не дублируется для артикула
    CONSTRAINT uq_reference_photos UNIQUE (smart_article, image_hash)
);

-- Индекс для быстрой загрузки по артикулу
CREATE INDEX idx_reference_photos_article
ON image_scraper.reference_photos(smart_article);

-- Комментарии
COMMENT ON TABLE image_scraper.reference_photos
IS 'Эталонные фото для сравнения с eBay. Независимы от TTL listings. Удаляются только при пересчёте Agent1.';

COMMENT ON COLUMN image_scraper.reference_photos.smart_article
IS 'Артикул товара. Связь с agent1_results.smart_article';

COMMENT ON COLUMN image_scraper.reference_photos.source_avito_item_id
IS 'ID объявления-источника фото (для аудита)';

COMMENT ON COLUMN image_scraper.reference_photos.source_image_order
IS 'Номер фото в объявлении (для аудита)';

COMMENT ON COLUMN image_scraper.reference_photos.image_hash
IS 'SHA256 хеш для дедупликации в рамках артикула';
```

### 3. Конфигурация

**Файл:** `src/config.py`

```python
# TTL кэша Agent1 в днях
# Если результат agent1_results старше этого значения —
# при появлении новых объявлений все старые помечаются устаревшими
AGENT1_CACHE_TTL_DAYS = 30
```

### 4. Controller — логика TTL

**Файл:** `src/stages/avito_data_scrape/local/controller.py`

Добавить после вычисления `new_avito_ids` и `cached_avito_ids`:

```python
# 1. Пометить removed_ids (сразу при обнаружении)
removed_ids = cached_avito_ids - all_avito_ids
if removed_ids:
    await Database.mark_listings_outdated(list(removed_ids))

# 2. Проверить TTL (только если есть новые объявления)
if new_avito_ids:
    ttl_expired = await Database.check_ttl_expired(
        articulum,
        ttl_days=config.AGENT1_CACHE_TTL_DAYS
    )

    if ttl_expired:
        # Пометить все старые как устаревшие
        await Database.mark_all_listings_outdated(articulum)
```

### 5. Controller — новые методы Database

**Файл:** `src/stages/avito_data_scrape/local/controller.py` (класс Database)

```python
@classmethod
async def mark_listings_outdated(cls, avito_item_ids: List[str]) -> int:
    """Пометить записи как устаревшие по списку avito_item_id."""
    async with cls.get_pool().acquire() as conn:
        result = await conn.execute("""
            UPDATE image_scraper.listings
            SET is_outdated = true, outdated_at = NOW()
            WHERE avito_item_id = ANY($1)
              AND is_outdated = false
        """, avito_item_ids)
        return int(result.split()[-1])

@classmethod
async def mark_all_listings_outdated(cls, articulum: str) -> int:
    """Пометить все записи артикула как устаревшие."""
    async with cls.get_pool().acquire() as conn:
        result = await conn.execute("""
            UPDATE image_scraper.listings
            SET is_outdated = true, outdated_at = NOW()
            WHERE articulum = $1
              AND is_outdated = false
        """, articulum)
        return int(result.split()[-1])

@classmethod
async def check_ttl_expired(cls, articulum: str, ttl_days: int) -> bool:
    """Проверить истёк ли TTL для артикула."""
    async with cls.get_pool().acquire() as conn:
        row = await conn.fetchrow("""
            SELECT updated_at
            FROM agent1_results
            WHERE smart_article = $1
        """, articulum)

        if row is None:
            # Нет результата — первый запуск, TTL не применяется
            return False

        from datetime import datetime, timedelta, timezone
        ttl_threshold = datetime.now(timezone.utc) - timedelta(days=ttl_days)
        return row['updated_at'] < ttl_threshold
```

### 6. Controller — фильтрация is_outdated

**Файл:** `src/stages/avito_data_scrape/local/controller.py`

Модифицировать `get_cached_listings_batch`:

```sql
-- БЫЛО:
SELECT ... FROM image_scraper.listings
WHERE articulum = ANY($1)

-- СТАЛО:
SELECT ... FROM image_scraper.listings
WHERE articulum = ANY($1)
  AND is_outdated = false
```

### 7. Storage — сохранение референсных фото

**Файл:** `src/stages/agent1/storage.py`

Добавить после сохранения в `agent1_results`:

```python
# Сохранить reference_photos в VALIDATION_INFO
if processing_result.reference_photos:
    try:
        await _save_reference_photos(
            smart_article=smart_article,
            reference_photos=processing_result.reference_photos,
            reference_photo_sources=processing_result.reference_photo_sources,
        )
    except Exception as e:
        logger.error(f"Failed to save reference_photos for {smart_article}: {e}")
        # НЕ падаем — фото уже есть в памяти Agent1Result
```

Новая функция:

```python
async def _save_reference_photos(
    smart_article: str,
    reference_photos: List[bytes],
    reference_photo_sources: List[Tuple[str, int]],  # (avito_item_id, image_order)
) -> None:
    """Сохранить референсные фото в VALIDATION_INFO."""
    import hashlib

    conn = await asyncpg.connect(
        host=VALIDATION_INFO.host,
        port=VALIDATION_INFO.port,
        database=VALIDATION_INFO.database,
        user=VALIDATION_INFO.user,
        password=VALIDATION_INFO.password,
    )

    try:
        # Удалить старые
        await conn.execute("""
            DELETE FROM image_scraper.reference_photos
            WHERE smart_article = $1
        """, smart_article)

        # Вставить новые
        for i, photo_data in enumerate(reference_photos):
            source_avito_id, source_order = reference_photo_sources[i] if i < len(reference_photo_sources) else (None, None)
            image_hash = hashlib.sha256(photo_data).hexdigest()

            await conn.execute("""
                INSERT INTO image_scraper.reference_photos
                (smart_article, source_avito_item_id, source_image_order, image_data, image_hash)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (smart_article, image_hash) DO NOTHING
            """, smart_article, source_avito_id, source_order, photo_data, image_hash)

        logger.info(f"Saved {len(reference_photos)} reference photos for {smart_article}")
    finally:
        await conn.close()
```

### 8. Processor — добавить source информацию

**Файл:** `src/stages/agent1/processor.py`

В `ProcessingResult` добавить:

```python
@dataclass
class ProcessingResult:
    # ... существующие поля ...
    reference_photos: List[bytes] = field(default_factory=list)
    reference_photo_sources: List[Tuple[str, int]] = field(default_factory=list)  # НОВОЕ: (avito_item_id, image_order)
```

В `select_reference_photos()` возвращать также sources:

```python
def select_reference_photos(...) -> Tuple[List[bytes], List[Tuple[str, int]]]:
    """Возвращает (фото, источники)."""
    reference_photos: List[bytes] = []
    reference_sources: List[Tuple[str, int]] = []

    for ref in model_response.reference_photos:
        # ... проверки ...
        reference_photos.append(photo_index[key])
        reference_sources.append((ref.avito_item_id, ref.image_order))

    return reference_photos, reference_sources
```

### 9. Функция загрузки референсных фото

**Файл:** `src/stages/agent1/storage.py`

```python
async def load_reference_photos(smart_article: str) -> List[bytes]:
    """Загрузить эталонные фото из БД для артикула."""
    conn = await asyncpg.connect(
        host=VALIDATION_INFO.host,
        port=VALIDATION_INFO.port,
        database=VALIDATION_INFO.database,
        user=VALIDATION_INFO.user,
        password=VALIDATION_INFO.password,
    )

    try:
        rows = await conn.fetch("""
            SELECT image_data
            FROM image_scraper.reference_photos
            WHERE smart_article = $1
            ORDER BY created_at
        """, smart_article)
        return [row['image_data'] for row in rows]
    finally:
        await conn.close()
```

### 10. Места в коде (ссылки)

| Место | Файл | Что делать |
|-------|------|------------|
| Сравнение с кэшем | `controller.py:910-980` | Добавить логику removed_ids и TTL |
| Загрузка кэша | `controller.py:get_cached_listings_batch` | Добавить фильтр `is_outdated = false` |
| Сохранение Agent1 | `storage.py:save_results` | Добавить сохранение reference_photos |
| Выбор reference_photos | `processor.py:select_reference_photos` | Добавить возврат sources |
| ProcessingResult | `processor.py` | Добавить поле `reference_photo_sources` |
| Конфиг | `config.py` | Добавить `AGENT1_CACHE_TTL_DAYS = 30` |

---

## Важные уточнения

### Что НЕ меняется

1. **Данные в zamer_sys** — только читаем, никогда не модифицируем
2. **Логика Agent1** — классификация работает как раньше, только на отфильтрованных данных
3. **Физическое удаление listings** — записи никогда не удаляются из БД (только помечаются)
4. **Передача данных Agent2** — Agent1 возвращает результат оркестратору, оркестратор передаёт Agent2

### Триггер для всей логики

**Единственный триггер:** `new_avito_ids НЕ ПУСТО`

Если новых объявлений нет:
- TTL не проверяется
- Ничего не помечается устаревшим
- Используется существующий кэш как есть
- Agent1 не пересчитывается
- Reference_photos не обновляются

### Порядок операций

1. Вычислить `new_avito_ids` и `removed_ids`
2. Если `new_avito_ids` пусто → СТОП
3. Пометить `removed_ids` устаревшими (сразу)
4. Проверить TTL
5. Если TTL истёк → пометить все старые устаревшими
6. Парсить `new_avito_ids`
7. Пересчитать Agent1 (только `is_outdated = false`)
8. Сохранить agent1_results (VALIDATION_INFO)
9. Сохранить reference_photos (VALIDATION_INFO)
10. Вернуть Agent1Result оркестратору

### Обратная совместимость

**При первом запуске после миграции:**
- Все существующие listings получат `is_outdated = false` (DEFAULT)
- Таблица `reference_photos` будет пустой
- При следующем пересчёте Agent1 — reference_photos начнут сохраняться
- Система продолжит работать как раньше

### Обработка ошибок

**Если не удалось сохранить reference_photos:**
- Логируем ошибку
- НЕ падаем — Agent1Result уже содержит фото в памяти
- Оркестратор получит фото для текущей сессии
- При следующем пересчёте попробуем снова

---

## Итоговая таблица решений

| Вопрос | Решение |
|--------|---------|
| **TTL** | |
| Что помечаем устаревшим? | removed_ids (сразу) + все старые при TTL |
| Когда удаляем listings из БД? | НИКОГДА |
| Сколько значений TTL? | Одно (30 дней по умолчанию) |
| Где хранится TTL? | В конфиге (`AGENT1_CACHE_TTL_DAYS`) |
| Перепарсинг старых ID? | Нет, дубликатов не будет |
| Добавить updated_at в listings? | Да |
| Фильтрация где? | На уровне SQL (`is_outdated = false`) |
| **Reference photos** | |
| Куда сохранять? | VALIDATION_INFO, таблица `reference_photos` |
| Сколько фото на артикул? | 3-5 |
| Сохранять source информацию? | Да (avito_item_id, image_order) |
| Когда удалять из БД? | При пересчёте Agent1 (DELETE → INSERT) |
| История/версионирование? | Не нужно |
| Если фото пусты? | Не сохранять ничего |
| Кто передаёт Agent2? | Оркестратор (получает от Agent1) |
| Транзакционность? | Последовательно, ошибки логировать |


---

