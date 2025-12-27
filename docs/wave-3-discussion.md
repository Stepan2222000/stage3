# Волна 3: Аспекты для обсуждения

**Дата:** 2025-12-27
**Статус:** Ожидает решений

---

## Аспект 1: PASSED_LISTINGS_CTE

**Суть проблемы:**

Файл `src/db/queries.py` не существует, но controller.py его импортирует:
```python
from src.db.queries import PASSED_LISTINGS_CTE
```

**Что это должно быть:**

SQL CTE для выборки "прошедших валидацию" объявлений из zamer_sys.
Комментарий в коде: "AI приоритет над mechanical".

**Вопросы:**

1. Какие таблицы в zamer_sys содержат данные о валидации?
   - validation_results?
   - catalog_listings?
   - articulums?
   - другие?

2. Что значит "AI приоритет над mechanical"?
   - AI passed → берём всегда?
   - AI не запускался + mechanical passed → берём?
   - AI rejected > mechanical passed?

3. Какой SQL нужен?

**Мой предварительный ответ:**

Нужно создать файл с примерно такой структурой:
```python
# src/db/queries.py
PASSED_LISTINGS_CTE = """
WITH ai_passed AS (
    SELECT avito_item_id, articulum
    FROM validation_results
    WHERE ai_status = 'passed'
),
mechanical_passed AS (
    SELECT avito_item_id, articulum
    FROM validation_results
    WHERE mechanical_status = 'passed'
    AND avito_item_id NOT IN (SELECT avito_item_id FROM ai_passed)
),
all_passed AS (
    SELECT * FROM ai_passed
    UNION ALL
    SELECT * FROM mechanical_passed
)
"""
```

Но мне нужна реальная схема zamer_sys.

**Твоё решение:** _________________

---

## Аспект 2: Структура проекта

**Суть проблемы:**

avito_data_scrape лежит вне src/:
```
stage3/
├── src/                  ← W1, W2 здесь
└── avito_data_scrape/    ← W3 отдельно
```

Это нарушает консистентность и создаёт проблемы с импортами.

**Варианты:**

| Вариант | Что делаем |
|---------|------------|
| A | Перенести в `src/avito_parser/` |
| B | Оставить снаружи, исправить импорты |
| C | Создать общий пакет `shared/` |

**Мой предварительный ответ:**

Вариант A — перенести в `src/avito_parser/`.

Структура после переноса:
```
stage3/src/
├── orchestrator/      ← W1
├── kb_check/          ← W2
├── avito_parser/      ← W3 (сюда)
│   ├── container/
│   ├── local/
│   └── migrations/
├── db/
└── currency/
```

**Твоё решение:** _________________

---

## Аспект 3: auto_deploy параметр

**Суть проблемы:**

В detail-wave-3.md решено:
> "Автоматический деплой при запуске парсинга"

Но в текущем controller.py параметра `auto_deploy` нет.

**Вопросы:**

1. Добавлять параметр `auto_deploy=True`?
2. Как проверять "есть ли активные воркеры"?
3. Что делать если деплой не удался?

**Мой предварительный ответ:**

Добавить параметр:
```python
async def process_articles_with_cache(
    ...
    auto_deploy: bool = True,
):
    if auto_deploy:
        active = await self._check_active_workers()
        if active == 0:
            await self._auto_deploy()
```

**Твоё решение:** _________________

---

## Аспект 4: timeout_seconds

**Суть проблемы:**

detail-wave-3.md (приоритет):
> "Убрать таймаут. Ждём пока ВСЕ задачи завершатся"

Текущий код:
```python
timeout_seconds: int = 300  # 5 минут по дефолту
```

**Варианты:**

| Вариант | Поведение |
|---------|-----------|
| A | `timeout_seconds=None` по дефолту (ждём бесконечно) |
| B | Оставить 300 как safeguard |
| C | Убрать параметр совсем |

**Мой предварительный ответ:**

Вариант A — изменить дефолт на `None`, но оставить параметр:
```python
timeout_seconds: Optional[int] = None
```

Логика: если None — ждём бесконечно, если число — ограничиваем.

**Твоё решение:** _________________

---

## Аспект 5: Маршрутизация после парсинга

**Суть проблемы:**

После парсинга нужно определить куда направить результат.

**Варианты маршрутов:**

| Условие | Следующий этап |
|---------|---------------|
| `newly_parsed > 0` | Agent 1 (новые данные) |
| `newly_parsed == 0` и `from_cache > 0` | check_cache_valid |
| `len(listings) == 0` | REJECT (нет данных Avito) |
| `failed > 0` и `listings > 0` | Partial success → Agent 1 |

**Вопросы:**

1. Эта логика правильная?
2. Что делать если ВСЕ задачи failed?
3. Partial success (5 из 20 спарсились) — куда?

**Мой предварительный ответ:**

Логика из detail-wave-3.md:
> "Использовать что есть. Даже 5 объявлений лучше чем 0."

Значит: если хоть что-то есть → продолжаем. Только если 0 → REJECT.

**Твоё решение:** _________________

---

## Аспект 6: Интеграция Orchestrator → Controller

**Суть проблемы:**

Нужно понять точный интерфейс вызова.

**Текущий API Controller:**
```python
async def process_articles_with_cache(
    articles: List[str],           # Артикулы (не smart!)
    timeout_seconds: int = 300,
    min_ebay_price: Optional[Decimal] = None,
    enable_progress_bar: bool = False,
    log_callback: Optional[Any] = None,
) -> Dict[str, ArticleResult]
```

**Вопросы:**

1. Orchestrator работает с группами по smart_article
2. Нужно развернуть smart → артикулы (из parts_info)
3. Вызывать Controller один раз на ВСЕ артикулы или по группам?

**Мой предварительный ответ:**

Вызывать один раз на ВСЕ артикулы (эффективнее):
```python
all_articles = []
for result in results_for_parsing:
    smart = result.smart_article
    articles = await get_articles_from_smart(smart)
    all_articles.extend(articles)

# Один вызов
parsed = await controller.process_articles_with_cache(
    articles=all_articles,
    ...
)

# Потом группировать результаты обратно по smart
```

**Твоё решение:** _________________

---

## Аспект 7: Обновление algorithms.yaml

**Суть проблемы:**

YAML не соответствует реальности:
- Порты БД неправильные
- Архитектура описана абстрактно
- Нет описания flow Orchestrator → Controller

**Что нужно обновить:**

| Task | Что исправить |
|------|---------------|
| 3.1 | Добавить описание вызова Controller |
| 3.6 | Исправить порты (5404, 5419, 5401) |
| 3.7 | Обновить структуру результата |
| + | Добавить реальную архитектуру container/local |

**Мой предварительный ответ:**

Обновлять YAML после закрытия всех аспектов выше.

**Твоё решение:** _________________

---

## Аспект 8: HeartbeatUpdater

**Суть проблемы:**

worker.py импортирует:
```python
from .heartbeat_monitor import HeartbeatUpdater
```

Но в heartbeat_monitor.py определён только `HeartbeatMonitor`.

**Вопросы:**

1. HeartbeatUpdater существует где-то ещё?
2. Это должен быть async context manager?
3. Нужно реализовать?

**Мой предварительный ответ:**

Нужно проверить файл heartbeat_monitor.py полностью. Возможно HeartbeatUpdater там есть как отдельный класс.

**Твоё решение:** _________________

---

## Порядок решения

Рекомендую обсуждать в таком порядке:

1. **Аспект 1** (PASSED_LISTINGS_CTE) — без этого код не работает
2. **Аспект 2** (Структура) — определяет все пути импортов
3. **Аспект 6** (Интеграция) — как именно вызывать
4. **Аспект 3, 4, 5** (Параметры) — детали реализации
5. **Аспект 7** (YAML) — после всех решений
6. **Аспект 8** (HeartbeatUpdater) — минорная проблема

---

## Чеклист решений

- [ ] Аспект 1: PASSED_LISTINGS_CTE
- [ ] Аспект 2: Структура проекта
- [ ] Аспект 3: auto_deploy
- [ ] Аспект 4: timeout_seconds
- [ ] Аспект 5: Маршрутизация
- [ ] Аспект 6: Интеграция
- [ ] Аспект 7: algorithms.yaml
- [ ] Аспект 8: HeartbeatUpdater
