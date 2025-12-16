---
id: "@scenario:avito-parser:cached-parsing"
domain: avito-parser
name: cached-parsing
title: "Avito Parser — получение данных объявлений"
status: implemented
source: brownfield
validates:
  - US-3
implemented_by:
  - path: avito_data_scrape/container/app/controller.py
    class: Controller
  - path: avito_data_scrape/container/app/models.py
    class: ArticleResult
navigation:
  previous: "@scenario:kb-check:early-exit"
  next: "@scenario:orchestration:cache-validation"
---

# Avito Parser — получение данных объявлений

> **Реализация:** `avito_data_scrape/`
> **Статус:** Полностью реализован и работает

## Что делает парсер

Avito Parser получает данные объявлений Avito по списку артикулов. Возвращает всё что нужно для Agent 1: текст, цены, фото.

**Ключевая особенность:** парсер сам управляет кэшированием. Если объявление уже было спарсено раньше — берёт из кэша. Парсит только новые.

---

## Как вызвать

```python
from avito_data_scrape.container.app.controller import Controller

controller = Controller()
results = await controller.process_articles_with_cache(
    articles=['90915-YZZD3', '04152-YZZA1'],  # OEM артикулы
    timeout_seconds=300,
)
# results: Dict[articulum, ArticleResult]
```

| Параметр | Описание |
|----------|----------|
| `articles` | Список артикулов |
| `timeout_seconds` | Максимальное время ожидания парсинга (по умолчанию 300 сек) |

---

## Что возвращает

Для каждого артикула возвращается `ArticleResult`:

| Поле | Описание |
|------|----------|
| `articulum` | Артикул |
| `listings` | Список объявлений (все: из кэша + новые) |
| `from_cache` | Сколько взято из кэша |
| `newly_parsed` | Сколько новых спарсено |
| `failed` | Сколько не удалось спарсить |

Каждый `Listing` содержит:

| Поле | Описание |
|------|----------|
| `avito_item_id` | ID объявления на Avito |
| `title` | Заголовок |
| `price` | Цена в рублях |
| `description` | Описание |
| `seller_name` | Имя продавца |
| `characteristics` | Характеристики товара |
| `photos` | Фотографии (бинарные данные) |
| `image_hashes` | SHA256 хеши фото (для быстрого сравнения) |

---

## Как работает под капотом

```
┌─────────────────────────────────────────────────────────────┐
│              process_articles_with_cache()                  │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1. Получить из источника все PASSED объявления             │
│     для каждого артикула                                    │
│                                                             │
│  2. Сравнить с кэшем:                                       │
│     - Какие объявления уже спарсены?                        │
│     - Какие новые (появились с момента последнего запуска)? │
│                                                             │
│  3. Новые объявления → отправить на парсинг                 │
│     Из кэша → вернуть сразу                                 │
│                                                             │
│  4. Дождаться завершения парсинга новых                     │
│                                                             │
│  5. Объединить: кэш + новые → вернуть всё                   │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

**Важно:**
- Парсер работает только с объявлениями со статусом PASSED (прошедшими валидацию)
- Если в источнике появилось новое PASSED объявление — оно будет спарсено
- Если объявление уже есть в кэше — повторно не парсится

---

## Пример использования

```python
results = await controller.process_articles_with_cache(
    articles=['90915-YZZD3', '04152-YZZA1']
)

for articulum, result in results.items():
    # Нет объявлений — артикул нужно отклонить
    if not result.listings:
        print(f"{articulum}: нет объявлений на Avito")
        continue

    # Есть объявления — передаём дальше
    print(f"{articulum}: {len(result.listings)} объявлений")
    print(f"  - из кэша: {result.from_cache}")
    print(f"  - новых: {result.newly_parsed}")

    # Данные для Agent 1
    for listing in result.listings:
        print(f"  {listing.avito_item_id}: {listing.title}, {listing.price} руб.")
        print(f"    фото: {len(listing.photos)} шт.")
```

---

## Особые случаи

| Ситуация | Результат |
|----------|-----------|
| Нет PASSED объявлений для артикула | `listings = []`, артикул нужно отклонить |
| Часть объявлений не спарсилась (удалены с Avito) | В `listings` только успешные, в `failed` — количество ошибок |
| Таймаут парсинга | Возвращается то, что успели спарсить |
| Все объявления уже в кэше | `newly_parsed = 0`, всё берётся из кэша |

---

## Навигация

| Предыдущий | Текущий | Следующий |
|------------|---------|-----------|
| [Early Exit](../kb-check/early-exit.md) | Avito Parser | [Cache Validation](../orchestration/cache-validation.md) |
