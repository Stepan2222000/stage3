# Спецификация: Автоматический деплой воркеров

## Контекст проблемы

### Что происходит сейчас

1. **E2E тест зависает** на этапе Avito Parser
2. **Причина**: `Controller.process_articles_with_cache()` создаёт задачи в БД и ждёт их выполнения
3. **Воркеры НЕ запускаются автоматически** — они должны работать на удалённом сервере `64.188.67.76`
4. **Бесконечное ожидание**: `timeout_seconds=86400` (24 часа)

### Текущий flow (проблемный)

```
Orchestrator.process_batch()
  → _stage_avito_parser()
    → AvitoParser.parse(group)
      → Controller.process_articles_with_cache()
        → [1] Запрос к zamer_sys (какие avito_item_id нужны)
        → [2] Проверка кэша (что уже спарсено)
        → [3] Создание задач в БД (для новых)
        → [4] wait_for_tasks_completion() ← ЗАВИСАЕТ, воркеров нет
```

### Где воркеры

- Воркеры — это Docker контейнеры с Playwright браузерами
- Должны работать на сервере `64.188.67.76`
- Запускаются через `docker-compose up`
- Берут задачи из БД, парсят страницы Avito, сохраняют результаты

---

## Существующая инфраструктура деплоя

Уже реализовано в папке `src/stages/avito_data_scrape/`:

### Файлы в `local/`

| Файл | Назначение |
|------|------------|
| `deployer.py` | SSH деплой через sshpass + rsync + docker-compose |
| `deployment_controller.py` | Оркестрация: deploy → monitor → stop |
| `config_loader.py` | Загрузка серверов из YAML, конфигов БД |
| `progress_monitor.py` | Мониторинг прогресса с tqdm |

### Файлы конфигурации

| Файл | Назначение |
|------|------------|
| `servers.yaml` | Список серверов с credentials |
| `.env.example` | Переменные окружения для БД |

### Файлы в `container/`

| Файл | Назначение |
|------|------------|
| `Dockerfile` | Образ с Playwright + Xvfb |
| `docker-compose.yml` | Конфигурация контейнера |
| `app/main.py` | WorkerPool — управление N воркерами |
| `app/worker.py` | Основной цикл обработки задач |

### Текущий сервер

```yaml
# servers.yaml
servers:
  - host: 64.188.67.76
    user: root
    password: Samara2008
    workers_count: 3
```

### Алгоритм деплоя (уже реализован в Deployer)

1. `rsync` копирование `container/` на сервер
2. Генерация `.env` файла с credentials БД
3. `docker-compose build` — сборка образа
4. `docker-compose up -d` — запуск контейнера

---

## Принятые решения

### Вопрос 1: Когда запускать автодеплой?

**Решение**: Если есть группы с routing = NEED_AVITO

**Обоснование**:
- Мы узнаём про новые задачи уже внутри параллельных вызовов `parse()`
- Проще деплоить заранее, если есть группы для Avito Parser
- Если всё в кэше — воркеры просто не получат задач (не страшно)

### Вопрос 2: Делать docker build каждый раз?

**Решение**: Да, `docker-compose build` при каждом деплое

**Обоснование**:
- Docker кэширует слои — повторные сборки быстрые
- Гарантирует актуальный код на сервере
- Первая сборка ~5-10 минут (скачивание Playwright), последующие ~30 секунд

### Вопрос 3: Когда останавливать воркеры?

**Решение**: Остановить после завершения batch

**Обоснование**:
- Воркеры не нужны между запусками
- Освобождаем ресурсы сервера
- `docker-compose down` в конце batch

### Вопрос 4: Где размещать логику?

**Решение**: В папке `local/` (существующая инфраструктура)

**Что уже есть**:
- `DeploymentController` с методами `deploy()` и `stop_servers()`
- Нужно только интегрировать вызовы из Orchestrator

### Вопрос 5: Кто триггерит деплой?

**Решение**: Orchestrator вызывает `local/`

**Обоснование**:
- Orchestrator знает о routing групп (NEED_AVITO)
- Orchestrator управляет жизненным циклом batch
- Чистое разделение ответственности

### Вопрос 6: Как определять нужны ли воркеры?

**Решение**: Простая проверка — есть ли группы NEED_AVITO

**Альтернативы которые НЕ выбраны**:
- Проверка heartbeat в БД (сложнее)
- Двухфазная обработка (требует рефакторинга)

---

## Целевая архитектура

### Новый flow

```
Orchestrator.process_batch()
  │
  ├── _stage_kb_check()
  │     └── Группировка по routing: REJECT, EARLY_EXIT, NEED_WEB_SEARCH, NEED_AVITO
  │
  ├── [НОВОЕ] _ensure_workers_deployed()
  │     ├── Проверка: есть ли группы NEED_AVITO?
  │     ├── Если нет → пропустить
  │     └── Если да → DeploymentController.deploy()
  │
  ├── _stage_avito_parser()  ← теперь воркеры уже работают
  ├── _stage_agent_1()
  ├── _stage_web_search()
  ├── _stage_agent_2()
  │
  └── _exit_batch_completed()
        └── [НОВОЕ] _stop_workers()
              └── DeploymentController.stop_servers()
```

### Что нужно сделать

#### 1. В Orchestrator (`src/orchestrator/orchestrator.py`)

Добавить:
- Импорт `DeploymentController` из `local/`
- Поле `self._deployment_controller`
- Метод `_ensure_workers_deployed()` — вызывается перед `_stage_avito_parser()`
- Метод `_stop_workers()` — вызывается в `_exit_batch_completed()`

#### 2. Исправить пути в DeploymentController

Сейчас `DeploymentController` ожидает файлы относительно текущей директории:
- `servers.yaml`
- `container/`
- `.env`

Нужно сделать пути абсолютными или относительными от расположения модуля.

#### 3. Проверить зависимости

На машине должен быть установлен `sshpass` для SSH с паролем:
```bash
# macOS
brew install hudochenkov/sshpass/sshpass

# Linux
apt-get install sshpass
```

---

## Что НЕ меняется

- Логика `Controller.process_articles_with_cache()` — остаётся как есть
- Логика воркеров в `container/` — остаётся как есть
- Формат `servers.yaml` — остаётся как есть
- Алгоритм деплоя в `Deployer` — остаётся как есть

---

## Риски и ограничения

1. **Первый деплой медленный** — 5-10 минут на сборку образа
2. **Нужен sshpass** — дополнительная зависимость
3. **Пароли в открытом виде** — в `servers.yaml` (существующее ограничение)
4. **Один сервер** — сейчас только `64.188.67.76`, масштабирование не обсуждалось

---

## Чеклист реализации

- [ ] Исправить пути в `DeploymentController` (абсолютные от модуля)
- [ ] Добавить `_ensure_workers_deployed()` в Orchestrator
- [ ] Добавить `_stop_workers()` в Orchestrator
- [ ] Вызвать `_ensure_workers_deployed()` перед `_stage_avito_parser()`
- [ ] Вызвать `_stop_workers()` в `_exit_batch_completed()`
- [ ] Проверить что sshpass установлен
- [ ] Протестировать E2E

---

*Документ создан: 2025-12-24*
*Статус: Готово к реализации*
