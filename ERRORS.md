# Обнаруженные ошибки Agent 1

Дата: 2025-12-22
Обновлено: 2025-12-22

---

## 1. Парсинг JSON ответа модели ✅ ИСПРАВЛЕНО

**Файл:** `src/stages/agent_1/__init__.py`, метод `_parse_response` (строка 247)

**Проблема:** Модель возвращает JSON в markdown-обёртке:
```
```json
{"listings": [...], "reference_photos": [...]}
```
```

Код делает `json.loads(raw_response)` напрямую — получает ошибку парсинга.

**Причина:** Несмотря на инструкцию в промпте "без markdown-разметки", модель Qwen игнорирует это и оборачивает ответ в markdown.

**Решение:** ✅ Добавлена очистка markdown-обёртки перед `json.loads()`:
```python
# Очистка markdown-обёртки от модели Qwen
cleaned = raw_response.strip()

# Убираем открывающий ```json или ``` (первая строка)
if cleaned.startswith("```"):
    first_newline = cleaned.find("\n")
    if first_newline != -1:
        cleaned = cleaned[first_newline + 1:]

# Убираем закрывающий ``` (последняя строка)
if cleaned.rstrip().endswith("```"):
    cleaned = cleaned.rstrip()[:-3].rstrip()

data = json.loads(cleaned)
```

---

## 2. Циклические импорты Playwright ✅ ИСПРАВЛЕНО

**Файл:** `src/stages/avito_data_scrape/container/app/__init__.py`

**Проблема:** Импорт `from .avito_parser import ...` тянет:
- `avito_parser.py` → `avito_data_scrape/container/app/controller.py`
- `controller.py` → `__init__.py` → `worker.py` → `browser_manager.py`
- `browser_manager.py` → `from playwright.async_api import ...`

При отсутствии Playwright (тестирование, другие окружения) — `ModuleNotFoundError`.

**Решение:** ✅ Добавлен ленивый импорт через `__getattr__()`:
```python
def __getattr__(name: str):
    """
    Ленивый импорт модулей, требующих Playwright.
    Позволяет использовать Controller и Database без установки Playwright.
    """
    if name == "WorkerPool":
        from .main import WorkerPool
        return WorkerPool
    if name == "Worker":
        from .worker import Worker
        return Worker
    # ... остальные Playwright-зависимые модули
```

Теперь Controller и Database импортируются без Playwright, а Worker/BrowserManager загружаются только при обращении.

---

## 3. Pool.close() timeout ✅ ИСПРАВЛЕНО

**Файл:** `src/db/connection.py`, функция `close_pool`

**Проблема:** При закрытии asyncpg пула — таймаут 60+ секунд:
```
Pool.close() is taking over 60 seconds to complete.
Check if you have any unreleased connections left.
```

**Причина:** Функция `close_pool()` не имела таймаута — просто `await _pool.close()`.

**Решение:** ✅ Добавлен таймаут 5 секунд с fallback на `terminate()`:
```python
async def close_pool(timeout: float = 5.0) -> None:
    import asyncio
    global _pool
    if _pool is not None:
        try:
            await asyncio.wait_for(_pool.close(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("database_pool_close_timeout", timeout=timeout)
            _pool.terminate()  # Принудительное завершение
        _pool = None
```

---

## 4. API URL endpoint ℹ️ ИНФОРМАЦИОННЫЙ

**Файл:** `src/config.py` (строка 28)

**Текущее значение:** `SILICONFLOW_BASE_URL: str = "https://api.siliconflow.com/v1"`

**Статус:** Корректно (`.com` работает с предоставленным API ключом).

**Примечание:** Endpoint `.cn` не работает с этим ключом (401 Unauthorized).

---

## Результаты тестирования

При тестовом запуске с 3 объявлениями модель **правильно классифицировала**:
- `test_orig_1`: ОРИГИНАЛ (новый)
- `test_orig_2`: ОРИГИНАЛ (новый)
- `test_fake_1`: ПОДДЕЛКА (б/у)

Логика классификации работает корректно.

---

## Итог исправлений

| # | Ошибка | Статус | Файл |
|---|--------|--------|------|
| 1 | JSON parsing (markdown) | ✅ ИСПРАВЛЕНО | `src/stages/agent_1/__init__.py` |
| 2 | Playwright imports | ✅ ИСПРАВЛЕНО | `avito_data_scrape/.../app/__init__.py` |
| 3 | Pool.close() timeout | ✅ ИСПРАВЛЕНО | `src/db/connection.py` |
| 4 | API URL | ℹ️ OK | `src/config.py` |

**Все критические ошибки исправлены.**
