"""
Модуль Avito Parser — парсинг объявлений Avito.

Волна W3: Получение эталонных данных Avito для валидации eBay товаров.

Структура:
    container/  — код для Docker контейнеров (деплоится на серверы)
    local/      — код для локального управления (Controller, Deployer)

Container (деплоится отдельно):
    - Worker: основной цикл парсинга
    - Parser: сохранение данных в БД
    - Database: работа с PostgreSQL
    - BrowserManager: Playwright браузер
    - HeartbeatMonitor: восстановление зависших задач

Внешняя зависимость: avito_library для парсинга (parse_card)
"""

__version__ = "1.0.0"

# Container модуль импортируется отдельно:
# from src.avito.container.app import Database, Task, Listing, etc.
