# Спецификация: Перенос Controller в local/

---

## Проблема

Сейчас `Controller` находится в папке `container/app/controller.py`, но:
- Controller используется **ТОЛЬКО локально** — в `avito_parser.py`, который вызывается из Orchestrator
- Воркеры на сервере (worker.py, main.py) **НЕ импортируют и НЕ используют Controller**
- При деплое на сервер Controller **зря копируется** — это лишний код

---

## Текущая структура (проблемная)

```
avito_data_scrape/
├── local/                    ← локальная логика
│   ├── deployer.py
│   ├── deployment_controller.py
│   └── ...
│
└── container/                ← деплоится на сервер
    └── app/
        ├── main.py           ← WorkerPool (нужен на сервере)
        ├── worker.py         ← воркер (нужен на сервере)
        ├── database.py       ← БД (нужен на сервере)
        ├── models.py         ← модели (нужны на сервере)
        └── controller.py     ← ПРОБЛЕМА! НЕ используется на сервере
```

---

## Целевая структура

```
avito_data_scrape/
├── local/                    ← локальная логика
│   ├── deployer.py
│   ├── deployment_controller.py
│   ├── controller.py         ← СЮДА переносим
│   └── ...
│
└── container/                ← деплоится на сервер
    └── app/
        ├── main.py           ← WorkerPool
        ├── worker.py         ← воркер
        ├── database.py       ← БД
        ├── models.py         ← модели
        └── (controller.py удалён)
```

---

## Что делает Controller

Controller — это класс который управляет процессом парсинга Avito **с локальной машины**:

1. **Подключается к zamer_sys** (внешняя БД, порт 5419)
   - Получает список avito_item_id которые нужно спарсить
   - Фильтр: только с `final_passed=true`

2. **Проверяет кэш** (image_scraper БД)
   - Какие объявления уже спарсены и сохранены в `listings`
   - Новые = те которых нет в кэше

3. **Pre-filtering по цене** (`_filter_listings_by_price`)
   - Сравнивает цену Avito (RUB) с минимальной ценой eBay (USD)
   - Фильтрует экономически невыгодные объявления ДО парсинга
   - Формула: `ebay_price <= avito_price - margin`

4. **Создаёт задачи в БД** для новых объявлений
   - Таблица `image_scraper.tasks`
   - Воркеры на сервере берут задачи отсюда

5. **Ждёт завершения** (`wait_for_tasks_completion`)
   - Поллинг каждые 5 секунд
   - Проверяет статусы задач: completed, failed, removed, timeout

6. **Возвращает результаты**
   - Кэшированные + новые спарсенные объявления

---

## Реально используемые методы

Controller содержит 22 метода, но из `AvitoParser` вызываются только:
- `process_articles_with_cache()` — основной метод
- `close()` — закрытие соединений

Остальные методы используются внутри `process_articles_with_cache()`:
- `query_zamer_sys_batch()` / `query_zamer_sys_batch_with_prices()`
- `_filter_listings_by_price()`
- `_calculate_max_buy_price()`
- `wait_for_tasks_completion()`

---

## Функции которые удаляем

В controller.py есть standalone функции которые **НИГДЕ не используются**:
- `run_scraping_workflow()`
- `run_scraping_workflow_with_cache()`

Эти функции удаляем при переносе.

---

## Зависимости Controller

Controller зависит от модулей в `container/app/`:
- `database.py` — Database singleton для работы с image_scraper БД
- `models.py` — dataclasses: TaskData, ZamerSysItems, ArticleResult, Listing

После переноса Controller будет импортировать их из `container/app/`:
```python
# В local/controller.py после переноса:
from ..container.app.database import Database
from ..container.app.models import TaskData, ZamerSysItems, ArticleResult, Listing
```

Это нормально — database.py и models.py нужны и локально и на сервере.

---

## Credentials для zamer_sys

В Controller захардкожены credentials для zamer_sys:
```python
ZAMER_SYS_CONFIG = {
    "host": "81.30.105.134",
    "port": 5419,
    "database": "zamer_sys",
    "user": "admin",
    "password": "Password123",
}
```

Эти значения используются как **значения по умолчанию**. Они могут быть переопределены через environment variables (ZAMER_HOST, ZAMER_PORT, etc). Оставляем как есть — это стандартный паттерн.

---

## Шаги переноса

1. **Скопировать** `container/app/controller.py` → `local/controller.py`

2. **Удалить** функции `run_scraping_workflow()` и `run_scraping_workflow_with_cache()`

3. **Исправить импорты** в `local/controller.py`:
   ```python
   # Было:
   from .models import TaskData, ZamerSysItems, ArticleResult, Listing
   from .database import Database

   # Стало:
   from ..container.app.models import TaskData, ZamerSysItems, ArticleResult, Listing
   from ..container.app.database import Database
   ```

4. **Исправить импорт currency** (относительный путь изменится):
   ```python
   # Было:
   from ....currency import get_usd_rate, rub_to_usd

   # Стало (проверить путь!):
   from ....currency import get_usd_rate, rub_to_usd
   ```

5. **Обновить** `local/__init__.py` — добавить экспорт Controller

6. **Исправить импорт** в `avito_parser.py`:
   ```python
   # Было:
   from .avito_data_scrape.container.app.controller import Controller

   # Стало:
   from .avito_data_scrape.local.controller import Controller
   ```

7. **Убрать экспорт** из `container/app/__init__.py`:
   - Удалить строку с импортом Controller
   - Удалить из `__all__`

8. **Удалить** старый `container/app/controller.py`

---

## Чеклист

- [ ] Скопировать controller.py → local/controller.py
- [ ] Удалить run_scraping_workflow функции
- [ ] Исправить импорты в local/controller.py
- [ ] Обновить local/__init__.py
- [ ] Исправить импорт в avito_parser.py
- [ ] Убрать экспорт из container/app/__init__.py
- [ ] Удалить container/app/controller.py
- [ ] Проверить что всё работает

---

*Документ создан: 2025-12-24*
*Статус: Готово к реализации*
