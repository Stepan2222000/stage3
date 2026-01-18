# W6 (KB Check) + W7 (Orchestrator): что уже реализовано в `src/` (и что НЕ нужно делать заново)

**Дата анализа:** 2026-01-18  
**Источник требований:** `our/algorithms.yaml` (KB Check: `task 6.*`, Orchestrator: `task 7.*`)  
**Что я реально просмотрела:** весь каталог `src/` и все файлы с кодом/SQL миграциями внутри него.

Этот файл отвечает на твой запрос:

> “KB Check и Orchestrator ещё не сделаны — покажи, какая их логика уже реализована в `src/` и не требует реализации”.

Я постаралась написать так, чтобы было понятно без “прыжков” между YAML и кодом: сначала объясняю смысл модулей, потом — доказательства, потом — по шагам W6/W7.

---

## 0) Контекст: кто за что отвечает в пайплайне (простыми словами)

### W7 Orchestrator (волна 7)
Orchestrator — это **дирижёр**, который:
1) получает пакет eBay объявлений,
2) создаёт “сессию” и очередь (статусы элементов),
3) дедупает объявления, которые уже обрабатывались,
4) группирует объявления по `smart_article` (чтобы дорогие этапы делать 1 раз на группу),
5) запускает стадии (KB Check → Avito → Agent1 → WebSearch → Photo Parser → Agent2),
6) сохраняет итоговые результаты и финализирует batch.

Важно: Orchestrator почти не содержит “ML логики” — он **склеивает** готовые стадии и маршрутизирует.

### W6 KB Check (волна 6)
KB Check — это **быстрый фильтр + роутер** на входе каждой группы `smart_article`:
1) проверяет, есть ли обязательные данные (цены/фото/эталоны),
2) делает fast reject по экономике (формула, dynamic_max, USA price если уже известна),
3) решает маршрут:
   - `REJECT` (останавливаем и сохраняем причину),
   - `EARLY_EXIT → Agent2` (самый быстрый путь, если всё уже в базе),
   - `NEED_WEB_SEARCH`,
   - `NEED_AVITO` (надо обновить Avito/Agent1).

Ключевое правило из YAML: **KB Check сам не ходит в БД**. Он должен работать на данных, которые заранее загрузил Orchestrator.

---

## 1) Самый прямой вывод (коротко и без воды)

### 1.1. В `src/` НЕТ готовых модулей KB Check и Orchestrator
То есть: нет entrypoint/runner-а Orchestrator (который делает `task 7.*`) и нет KB Check (который делает `task 6.*`).

Доказательства:
- `src/stages/__init__.py:1` и `src/stages/__init__.py:3` — там явно сказано “Stages for orchestrator” и перечислены будущие пакеты, среди них `kb_check`, но это пока только комментарий; экспортируется только Avito controller.
- Поиск “orchestrator” почти ничего не даёт кроме текста/комментариев (например `src/models/agent1.py:116`).

### 1.2. Но большая часть “внутренней логики” W6/W7 уже сделана как готовые стадии
Это значит: Orchestrator/KB Check не должны “изобретать заново” экономику, web_search, photo parser, agent1/agent2 — всё это уже реализовано.

Готовые крупные модули (кирпичи):
- Avito Parser: `src/stages/avito_data_scrape/local/controller.py:776` (`process_articles_with_cache()`).
- Agent1: `src/stages/agent1/classifier.py:43` (`classify_article()`).
- Web Search: `src/stages/web_search/search.py:96` (`search_web()`).
- eBay Photo Parser: `src/stages/parser_ebay/local/controller.py:64` (`EbayPhotoController.start()`).
- Agent2: `src/stages/agent2/analyzer.py:55` (`Agent2Analyzer.analyze()`).

---

## 2) Какие куски логики из W6/W7 уже реализованы “внутри кирпичей” (и их НЕ надо писать в KB Check/Orchestrator)

Здесь перечисляю конкретные “правила из YAML” и показываю, где они уже реализованы в коде.

### 2.1. Экономика: `delivery`, `margin`, `formula_max` (ядро для fast reject)
YAML W6/W7 опирается на формулу:
- `delivery = weight_kg * delivery_per_kg`
- `margin = max(min_price_avito * margin_percent, margin_min_usd)`
- `formula_max = min_price_avito - delivery - margin`

Это уже реализовано как чистая функция:
- `src/stages/agent2/price_calculator.py:32` — `calculate_formula_max()`.

Почему это важно именно для W6/W7:
- KB Check должен быстро понять “цена eBay > допустимого потолка?”.
- Orchestrator в “Точке 2” тоже делает быстрый расчёт (иногда без доставки).


### НАДО БУДЕТ ВЫНЕСТИ ФОРМУЛЫ В ОДНО МЕСТО ЧТОБЫ В СЛУЧАЕ ИХ ПРАВКИ НЕ НАДО БЫЛО ИХ ИЗМЕНЯТЬ В РАЗНЫХ МЕСТАХ



Практический вывод:
- **математику не писать** в KB Check и Orchestrator — просто переиспользовать `calculate_formula_max()`.

### 2.2. Dynamic max (`dynamic_max`) по истории решений Agent2
YAML W6 (`kb-check-check-agent2-limit`) хочет: “если цена сильно выше истории BUY (и, возможно, CLARIFY) — fast reject”.

В коде это уже есть:
- расчёт `dynamic_max`: `src/stages/agent2/price_calculator.py:46` — `calculate_dynamic_max()`.
- загрузка/отбор истории для медианы и для промпта: `src/stages/agent2/history.py:50` — `load_history()`.

Практический вывод:
- KB Check должен только “взять историю” и “сравнить цену”.
- **сам алгоритм dynamic_max не писать**.

### НАДО БУДЕТ ВЫНЕСТИ ФОРМУЛЫ В ОДНО МЕСТО ЧТОБЫ В СЛУЧАЕ ИХ ПРАВКИ НЕ НАДО БЫЛО ИХ ИЗМЕНЯТЬ В РАЗНЫХ МЕСТАХ
В KB Check одлжна быть проверка dynamic_max



### 2.3. Web Search: статусная машина `processing/done/NULL` + recovery (есть нюансы!)
В YAML (W7 `orchestrator-check-web-search-data`, task `7.22`) описана машина состояний:
- `done` → больше никогда не искать (TTL вечный),
- `processing` → прошлый запуск мог прерваться, нужно “восстановление”,
- `NULL/нет` → запуск поиска.

В `src` модуль Web Search действительно реализован, но важно понимать, **как именно он устроен**:

#### 2.3.1. Что считать “точкой входа” Web Search в коде
Есть три уровня функций:
1) `search_web()` — делает только Serper → фильтрацию → формирование `pending_urls` (это НЕ финальный результат).  
   Доказательство: `src/stages/web_search/search.py:96` (функция `search_web()` возвращает `pending_urls`, а финальные результаты не вычисляет).
2) `run_scrapfly_pipeline()` — берёт `pending_urls` и делает Scrapfly → валидацию → агрегацию → сохранение финального результата.  
   Доказательство: `src/stages/web_search/search.py:424`.
3) `full_web_search()` — “полный цикл” Serper → Scrapfly в одном вызове (то, что чаще всего нужно Orchestrator).  
   Доказательство: `src/stages/web_search/search.py:598`.

То есть, если Orchestrator реализуется по YAML (`orchestrator-process-stage-web-search`, task `7.24`), то **скорее всего** он должен вызывать именно `full_web_search()`, а не `search_web()`.

#### 2.3.2. Где реализованы статусы `done/processing/NULL`
1) Таблица хранения статуса/результата:
- `src/db/migrations/004_scrapfly_results.sql:78` — `CREATE TABLE image_scraper.web_search_results`.

2) “Если уже done — верни сохранённый результат и ничего не делай”:
- `src/stages/web_search/search.py:96` (ветка `existing.get("status") == "done"`).

3) “Атомарно захватить обработку, чтобы два процесса не работали одновременно”:
- `src/stages/web_search/results_storage.py:240` — `try_acquire_processing()` (пытается выставить `status='processing'`).

4) “Сохранить итог как done (даже если результата фактически нет)”:
- `src/stages/web_search/results_storage.py:121` — `save_web_search_result(..., status="done")`.

5) “Пометить как незавершённый (status NULL), если случилась критическая проблема (credits, Exchange API и т.д.)”:
- `src/stages/web_search/results_storage.py:177` — `mark_web_search_incomplete(...)`.
- см. также `src/stages/web_search/search.py:562` (ветка credits exhausted делает `mark_web_search_incomplete`).

#### 2.3.3. Recovery: что реально реализовано и где возможное расхождение с YAML
В коде recovery сделан **через `pending_urls`**:
- если в БД есть записи `image_scraper.pending_urls` → `search_web()` не делает Serper, а возвращает эти pending URL (режим восстановления).  
  Доказательство: `src/stages/web_search/search.py:141` (ветка `check_pending_urls` → `is_recovery_mode=True`).

Но! Есть важный нюанс по `status='processing'`:
- `search_web()` сначала пытается захватить `status='processing'` (через `try_acquire_processing`), и если захват не удался — возвращает `already_processing`.  
  Доказательство: `src/stages/web_search/search.py:130`.

Это означает: если система упала так, что в таблице остался `status='processing'`, то следующий запуск **может не суметь восстановиться** (будет возвращаться `already_processing`).  
В YAML (task `7.22`) написано наоборот: `processing` трактуется как “предыдущий запуск прервался → восстановить”.

Я не вижу в `src/` механизма “сброса зависшего processing” по таймауту/TTL, поэтому это надо учитывать при реализации Orchestrator:
- либо менять семантику `try_acquire_processing()` под YAML,
- либо вводить очистку “старых processing” статусов (по `updated_at`).

Практический вывод:
- Web Search как модуль готов (Serper/Scrapfly/хранилище/агрегация), и его **не нужно писать заново**.
- Но “processing как признак crash recovery” в YAML и текущая реализация `try_acquire_processing()` выглядят **неполностью согласованными** — это нужно решить при финальной склейке W7.


###Важно уточнить то, что при запуске надо будет использовать метод full_web_search потому что он автоматически подбирает, что нужно в серпер отрать, что скрепи флай. Ну, сам думает.



### 2.4. eBay Photo Parser: догрузка фото и статусы blocked/deleted
YAML (W7 `orchestrator-ensure-ebay-photos` и `orchestrator-handle-ebay-photo-results`) требует:
- проверить, есть ли фото,
- если нет — загрузить,
- получить “blocked/deleted/ready”.

В `src` это уже реализовано:
- `src/stages/parser_ebay/local/controller.py:64` — `EbayPhotoController.start()` (он сам делает фильтрацию существующих, создание задач, ожидание, сбор результата).

Хранилище фото:
- `src/db/migrations/006_ebay_photos.sql:7` — `CREATE TABLE ebay_photos`,
- `src/db/migrations/006_ebay_photos.sql:13` — `photo_data BYTEA` (реальные байты фото).

Практический вывод:
- Orchestrator **не пишет** загрузчик фото и воркеров.
- Он вызывает `EbayPhotoController.start()` и получает `blocked_item_ids/deleted_item_ids`.


###ВЕРНО


### 2.5. Ограничение параллельности (семафоры) тяжёлых вызовов
YAML говорит: Agent1/Agent2/WebSearch — тяжёлые, надо ограничивать.

В `src` семафоры уже встроены:
- Agent1 API calls: `src/stages/agent1/api_client.py:58` (Semaphore).
- Agent2 VLM calls: `src/stages/agent2/api_client.py:38` (Semaphore).
- WebSearch Serper/Scrapfly: `src/stages/web_search/serper_client.py:35` и `src/stages/web_search/scrapfly_client.py:43`.

Практический вывод:
- Orchestrator может запускать эти функции параллельно, но базовые лимиты уже соблюдаются внутри модулей.

### НЕТ, ОРКЕСТРАТОР РАБОТАЕТ С ОТДЕЛЬНЫМИ МОДУЛЯМИ ПОСЛЕДОВАТЕЛЬНО
---

## 3) W6 KB Check: что он должен делать по YAML и что под это уже готово в коде

Ниже — по шагам W6. Я объясняю смысл шага и “что уже есть в `src`”, чтобы не было ощущения “таблица ради таблицы”.

### 3.1. `kb-check-start` (`our/algorithms.yaml:799`)
**Смысл:** entrypoint KB Check для одного `smart_article` (одной группы).  
**Факт:** модуля KB Check в `src` нет (см. `src/stages/__init__.py:3`).  
**Вывод:** этот entrypoint действительно надо реализовать.

### 3.2. `kb-check-validate-input` (`our/algorithms.yaml:812`)
**Смысл:** быстрые reject’ы по отсутствующим обязательным данным:
- нет `ebay_price` → reject,
- нет `min_price_avito` (если require=true) → reject,
- нет фото eBay → reject,
- нет эталонных фото → reject.


###важно уточнитЬ, что ebay_price точно будет всегда (првоерять смысла нет)
наличие фото ебей самом по себе проверяется в парсере ебей
эталонные фото проверяются в модуле авито и agent2 (Мы вроде как частично логику эту прописали.)
min_price_avito Это аналогично с фотографиями и талонами.

Что уже есть (частично):
- флаг require min price Avito используется в Agent2: `src/config.py:479` и проверка `min_price_avito_usd` есть в Agent2Analyzer: `src/stages/agent2/analyzer.py:79`.

Что НЕ закрыто:
- это проверка в Agent2, а не fast reject на уровне KB Check,
- нет проверки “есть ли фото eBay” и “есть ли reference photos” как fast reject.

Техническая деталь, которая часто путает:
- тип `Agent2Dossier` действительно содержит `ebay_photos` и `reference_photos` (см. `src/models/agent2.py:32` + `src/models/agent2.py:34` и `src/models/agent2.py:35`), но это просто структура данных.
- она не гарантирует, что эти фото вообще откуда-то можно загрузить “из KB” между запусками.

### 3.3. `kb-check-check-price-limits` (`our/algorithms.yaml:840`)
**Смысл:** “первый стоп-кран по цене”.

Внутри реально 3 части:
1) посчитать `formula_max`,
2) учесть user limit (если он есть),
3) сравнить `ebay_price` с эффективным лимитом (и reject если выше).

Что уже есть:
- математика `formula_max`: `src/stages/agent2/price_calculator.py:32` (`calculate_formula_max()`).

Чего нет:
- где взять user limit (в `src` нет сущности “user limit per smart_article”).
 
### По важному уточнению, мы не должны ни в коем случае импортировать что-либо из модулей самих. Допустим, Agent2, Agent1 и так далее. Мы можем некоторую логику выносить из этих модулей, чтобы переиспользовать ее в общем. Stages.

Вывод: **формулу не писать**, но источник/правило user limit — нужно определить и реализовать.

### 3.4. `kb-check-check-agent2-limit` (`our/algorithms.yaml:868`)
**Смысл:** fast reject по “рынку” из истории Agent2.

Что уже есть:
- расчёт: `src/stages/agent2/price_calculator.py:46`,
- загрузка истории: `src/stages/agent2/history.py:50`.

Вывод: KB Check должен просто переиспользовать это.

### По важному уточнению, мы не должны ни в коем случае импортировать что-либо из модулей самих. Допустим, Agent2, Agent1 и так далее. Мы можем некоторую логику выносить из этих модулей, чтобы переиспользовать ее в общем. Stages.


### 3.5. `kb-check-check-usa-price-early` (`our/algorithms.yaml:893`)
**Смысл:** если USA price уже известна (web_search уже делался) → fast reject “в США дешевле”.

Что уже есть:
- web_search умеет сохранять `min_price_usa` в `image_scraper.web_search_results`: `src/db/migrations/004_scrapfly_results.sql:78` и сохранение `src/stages/web_search/results_storage.py:121`.

Доп. контекст:
- в Agent2 prompt есть правило “final_max не должен превышать min_price_usa”: `src/stages/agent2/prompt.py:44`.

Вывод: инфраструктура данных есть, но fast reject на уровне KB Check всё равно нужно сделать.

### 3.6. `kb-check-check-all-data-in-kb` (`our/algorithms.yaml:1014`)
**Смысл:** главный роутер KB Check.

Он решает:
- хватает ли оригиналов (значит Agent1 уже успешен и есть эталоны),
- есть ли web_search data,
- и куда вести группу: Agent2 / WebSearch / Avito.

Что уже есть “вокруг”:
- Agent1 умеет считать оригиналы и проверять порог:
  - `src/stages/agent1/processor.py:269` — `count_unique_originals()`,
  - порог берётся из конфигурации (импортируется в Agent1): `src/stages/agent1/classifier.py:6`.
- Agent1 сохраняет `original_count` в `agent1_results`: видно по `INSERT INTO agent1_results (...) original_count`: `src/stages/agent1/storage.py:97`.
- WebSearch результат можно читать из БД: `src/stages/web_search/results_storage.py:209` — `get_web_search_result()`.

Что отсутствует:
- Orchestrator пока не умеет batch-ом загрузить всё и передать в KB Check как входной объект.

### 3.7. `kb-check-exit-early-to-agent2` (`our/algorithms.yaml:1068`) — сейчас блокируется отсутствием хранилища эталонов
**Смысл:** “всё уже есть в KB → сразу Agent2”.

Почему это сейчас не взлетит:
- Agent2 требует `reference_photos` как bytes: `src/models/agent2.py:35`.
- Agent1 умеет выбрать reference photos в памяти: `src/stages/agent1/processor.py:200`.
- Но Agent1 не сохраняет reference photos в БД (в `agent1_results` нет таких полей/таблиц): это видно по набору колонок в `INSERT INTO agent1_results`: `src/stages/agent1/storage.py:97`.

Вывод: ветка early exit “как в YAML” **не реализуема**, пока не появится storage reference photos между запусками.

---

## 4) W7 Orchestrator: что он должен делать по YAML и что уже закрывается готовыми модулями

### 4.1. Orchestrator entrypoint + session/queue/statuses — в `src` этого нет
Шаги:
- `orchestrator-start` (`our/algorithms.yaml:153`)
- `orchestrator-init-session` (`our/algorithms.yaml:165`)
- финализация/циклы: `our/algorithms.yaml:738..783`

Что должно быть:
- таблицы “сессия”, “элементы сессии”, “статусы этапов/история”,
- дедуп по истории,
- прогресс по batch.

Факт: в `src/db/migrations/` нет миграций на такие таблицы; в `src/` нет storage кода.

Вывод: это “ядро” Orchestrator нужно писать с нуля.

### 4.2. Группировка по `smart_article` (articulum→smart) — в `src` нет готового маппинга
Шаг:
- `orchestrator-group-by-smart-article` (`our/algorithms.yaml:197`)

Что требуется:
- взять артикул (первый из списка),
- получить `smart_article` через `parts_info`,
- сгруппировать eBay items.

Что есть:
- `parts_info` конфиг: `src/config.py:91`,
- Agent2 создаёт `parts_pool` к `parts_info`: `src/stages/agent2/storage.py:186`.

Что нет:
- явной функции/SQL “articulum → smart_article”.

Вывод: группировку/маппинг надо писать.

### 4.3. `orchestrator-batch-load-kb-data` — нет общего batch loader-а
Шаг:
- `orchestrator-batch-load-kb-data` (`our/algorithms.yaml:235`)

По YAML надо загрузить на каждую группу:
- min_price_avito,
- original_count,
- web_search (min_price_usa/weight/status),
- наличие ebay photos,
- наличие reference photos,
- user limit,
- историю Agent2 (для dynamic price).

Что в `src` уже есть кусками:
- web_search result storage: `src/stages/web_search/results_storage.py:209`,
- Agent2 history storage: `src/stages/agent2/storage.py:101`,
- Agent1 результат в `agent1_results`: `src/stages/agent1/storage.py:97`,
- ebay_photos таблица: `src/db/migrations/006_ebay_photos.sql:7`.

Чего нет:
- batch loader, который это всё собирает в один структурированный объект.

Вывод: это нужно реализовать в Orchestrator.

### 4.4. Вызов Avito/Agent1/WebSearch/PhotoParser/Agent2 — эти модули уже реализованы
Это самое важное, потому что именно это отвечает на твоё “что уже сделано”.

1) Avito Parser (батч на все артикулы):
- `src/stages/avito_data_scrape/local/controller.py:776`.

2) Agent1:
- `src/stages/agent1/classifier.py:43`.

3) Web Search:
- `src/stages/web_search/search.py:96`.

4) eBay Photo Parser:
- `src/stages/parser_ebay/local/controller.py:64`.

5) Agent2:
- `src/stages/agent2/analyzer.py:55`.

Вывод: Orchestrator должен быть “glue-кодом”, не переписывая эти стадии.

### 4.5. Важный момент: Reputation API уже вызывается внутри Agent2
YAML описывает отправку в reputation как часть orchestration.

Факт в коде:
- Agent2 сам вызывает reputation при `REJECT` с причиной `fake/quality`: `src/stages/agent2/analyzer.py:228`.

Вывод:
- Orchestrator не должен второй раз вызывать reputation (иначе будут дубли).

---

## 5) Самые крупные “дыры” (чего сейчас нет, поэтому W6/W7 невозможно просто “склеить”)

### 5.1. Нет персистентного хранилища reference photos (блокирует early exit)
Reference photos сейчас:
- выбираются в Agent1: `src/stages/agent1/processor.py:200`,
- но не сохраняются в БД: структура `INSERT INTO agent1_results` не содержит никаких бинарных фото: `src/stages/agent1/storage.py:97`.

Следствие:
- KB Check не может честно решить “reference_photos в KB есть → можно early exit”.

### 5.2. Нет Orchestrator session/queue/results-storage
То, что описано в YAML как “сессии, статусы, цикл, финализация”, отсутствует.

### 5.3. Нет eBay dossier loader и fetch фото байт для Agent2
Agent2 требует `Agent2Dossier` с множеством полей: `src/models/agent2.py:32`.

Сейчас в `src` нет:
- компонента, который берёт title/description/item_specifics/seller data из источника,
- готовой функции “достать из `ebay_photos` байты фото по `item_id`”, чтобы заполнить `Agent2Dossier.ebay_photos`.

---

## 6) Вопросы, которые нужно уточнить (и мои предварительные ответы)

Я пишу эти вопросы с объяснением “зачем”, потому что от них зависит, как именно делать Orchestrator/KB Check.

### Вопрос 1 — Где хранить reference photos для early exit?
**Почему важно:** иначе `kb-check-exit-early-to-agent2` не из чего собрать `reference_photos`.  
Agent2 требует `reference_photos: List[bytes]`: `src/models/agent2.py:35`.

**Предварительные варианты:**
1) хранить bytes в новой таблице в `validation_info` (по аналогии с `ebay_photos`);
2) хранить ссылки `(avito_item_id, image_order)` и гарантировать, что Avito фото тоже доступны как bytes в БД (в текущем `src` такого явного storage нет — это может быть дороже по изменениям).

### Вопрос 2 — Что считать “обработанным” при дедупе в `orchestrator-init-session`?
**Почему важно:** определяет поведение повторных запусков batch.

**Предварительный ответ:**
- логично считать “обработан”, если есть запись по `ebay_item_id` в таблице результатов Agent2 со статусом `success/rejected`;
- `error` лучше НЕ считать обработанным, чтобы оставлять элемент на retry.

Доказательство, что Agent2 хранит статусы и уже фильтрует историю по `success/rejected`:
- создание таблицы результатов: `src/stages/agent2/storage.py:40`,
- выборка истории с фильтром по статусам: `src/stages/agent2/storage.py:106`.

### Вопрос 3 — Где хранить user price limit (per smart_article)?
**Почему важно:** этот лимит может override формулу в KB Check.

**Предварительный ответ:**
- сейчас в `src` есть только глобальные параметры формулы, а “user limit per smart_article” нигде не реализован,
- значит нужен новый источник (таблица в `validation_info` или поле в session).

### Вопрос 4 — Откуда Orchestrator берёт “полное eBay досье” для Agent2?
**Почему важно:** без этого нельзя собрать `Agent2Dossier` (title/description/item_specifics/brand/article values и т.п.): `src/models/agent2.py:32`.

**Предварительный ответ (варианты):**
1) Orchestrator получает эти данные во входном payload (лучше всего для простоты),
2) Orchestrator сам запрашивает в `ebay_the_newestt` (подключение есть в `src/config.py`, но запросов/DAO в `src` пока нет),
3) Orchestrator предварительно сохраняет “сырой eBay dossier” в `validation_info` и потом читает оттуда.

---

## 7) Конкретный список: что точно НЕ надо реализовывать заново в W6/W7

Если кратко, то готовые “кирпичи”, которые Orchestrator/KB Check должны использовать как чёрные ящики:
- Экономика + dynamic_max: `src/stages/agent2/price_calculator.py:32` и `src/stages/agent2/price_calculator.py:46`.
- Web Search (полный цикл Serper→Scrapfly): `src/stages/web_search/search.py:598` (см. нюансы `status='processing'` в разделе 2.3).
- eBay Photo Parser: `src/stages/parser_ebay/local/controller.py:64`.
- Avito Parser: `src/stages/avito_data_scrape/local/controller.py:776`.
- Agent1: `src/stages/agent1/classifier.py:43`.
- Agent2: `src/stages/agent2/analyzer.py:55`.

---

## 8) Что мне нужно от тебя (2 ответа), чтобы дальше сделать ещё более точное “что делать/не делать”

Ответь, пожалуйста, на 2 вопроса (коротко):
1) Reference photos будем хранить как bytes в `validation_info` (новая таблица), или как ссылки на Avito фото?
2) eBay dossier источник: входной JSON в Orchestrator или запрос в `ebay_the_newestt`?

После этого я могу:
- предложить минимальную схему таблиц для session/queue/results Orchestrator,
- описать точный интерфейс входных данных KB Check (какие поля должен дать batch-loader).

---

## 9) Дубли / почти-дубли и “похожие проверки”: что реально одинаково, а что специально отличается

Ты правильно заметила: иногда в YAML кажется “дубль”, но на деле это:
- один и тот же бизнес-правил в разных точках пайплайна (раньше/позже),
- или одно правило, но **с другой строгостью** (`>` vs `>=`) и это может быть специально,
- или правило перенесено в другой модуль в текущей реализации (и тогда при реализации W7 важно не сделать double-call).

Ниже — те места, которые я проверила повторно и разложила “одинаково/различается/почему”.

### 9.1. “В США дешевле” (USA price): W6 vs W7 — это не 100% дубль, там разная строгость

**Где в YAML:**
- W6 ранняя проверка: `kb-check-check-usa-price-early` (task `6.5`)  
  Условие REJECT: “цена eBay строго выше цены США” → то есть `ebay_price > min_price_usa`.  
  См. `our/algorithms.yaml:893` и формулировку в описании.
- W7 проверка после Web Search: `orchestrator-point-3-usa-price` (task `7.25`)  
  Условие STOP: “цена eBay больше или равна минимальной цене США” → `ebay_price >= min_price_usa`.  
  См. `our/algorithms.yaml:598` и формулировку в описании.
- W6 “полный расчёт для early exit”: `kb-check-point-1-full-calculation` (task `6.12`)  
  Там снова фигурирует сравнение с США (“Цена eBay выше цены США — REJECT”).  
  См. `our/algorithms.yaml:1042`.

**Что это значит логически:**
- W6 (6.5) — это fast reject **только если USA price уже известна**, чтобы экономить ресурсы (не запускать лишнее).
- W7 (7.25) — это проверка **после того как мы явно сделали Web Search**, то есть правило применяется “на свежих данных”.
- Разница `>` vs `>=` реально меняет решение на границе “равно”. Это может быть специально (например, “в США не дороже” → значит смысла нет), а может быть просто несогласованность формулировок.

**Как это выглядит в текущем коде:**
- Данные `min_price_usa` действительно сохраняются в БД: `src/stages/web_search/results_storage.py:121` + таблица `image_scraper.web_search_results` создаётся миграцией `src/db/migrations/004_scrapfly_results.sql:78`.
- Но **жёсткой проверки “usa cheaper → REJECT” в коде нет** как детерминированной логики.
  Сейчас это только “правило в промпте” для модели Agent2: `src/stages/agent2/prompt.py:44` (“final_max must NOT exceed min_price_usa”).  
  Это **не равно** детерминированному `REJECT`, потому что модель всё равно может ошибиться/нарушить правило.

**Вывод по “дублю”:**
- Это “повтор одного бизнес-правила в разных точках пайплайна”, а не случайная копипаста.
- При реализации W6/W7 надо явно решить: сравнение `>` или `>=` (и одинаково ли оно в W6/W7).

---

### 9.2. Reputation API: в YAML ответственность у Orchestrator, в коде — уже у Agent2 (это потенциальный будущий double-call)

**Где в YAML:**
- `orchestrator-handle-agent2-decision` (task `7.28`) говорит:  
  “При отклонении за подделку/качество → отправка в Seller Reputation API”.  
  См. `our/algorithms.yaml:709`.

**Где в коде:**
- Agent2 уже делает это сам: `src/stages/agent2/analyzer.py:227` (вызов `report_invalid(...)` при `REJECT` и `reject_reason in {"fake","quality"}`).
- Вызов репутации НЕ выполняется для reject_reason `price`/`incomplete` — это соответствует здравому смыслу и соответствует YAML (например, для “в США дешевле” отдельно указано “Reputation API НЕ вызывается”: `our/algorithms.yaml:615`).

**Вывод:**
- Сейчас это не “runtime дубль” (Orchestrator ещё не написан), но это **опасный дубль требований**: если Orchestrator реализовать строго по YAML и ещё раз дергать репутацию, будет два одинаковых запроса.
- Здесь нужно принять архитектурное решение:
  1) “Репутацию вызывает Agent2” (как сейчас), Orchestrator не трогает;
  2) или “Репутацию вызывает Orchestrator”, а из Agent2 убрать/выключить.

---

### 9.3. Экономика (формула/доставка): это не дубль, а две разные “точки отсечения”

**Где в YAML:**
- W6 `kb-check-check-price-limits` (task `6.3`) явно говорит:
  - если вес известен → считать с доставкой,
  - если вес не известен → без доставки,
  - плюс отдельно учитывается user limit (override).  
  См. `our/algorithms.yaml:840`.
- W7 `orchestrator-point-2-economics` (task `7.20`) явно говорит:
  - “без доставки (delivery = 0)”,
  - это “предварительный фильтр” после Agent1.  
  См. `our/algorithms.yaml:483`.

**Что уже есть в коде (и это важно не переписать):**
- Математика формулы реализована в одном месте: `src/stages/agent2/price_calculator.py:32` (`calculate_formula_max`).
  Она автоматически делает `delivery=0`, если `weight_kg=None` (или `0`), см. `src/stages/agent2/price_calculator.py:37`.

**Тонкий момент про “различие должно быть различием”:**
- Если реализовать `orchestrator-point-2-economics` через `calculate_formula_max()` и случайно передать туда вес (который уже известен из Smart/WebSearch), то получится расчёт **с доставкой**, а YAML для точки 2 говорит “delivery=0”.
- То есть это место, где “одни и те же формулы” могут дать разный результат, и это НЕ баг, а часто специально:
  - точка 2 — грубый фильтр “на глаз”,
  - а полный расчёт с доставкой — позже (в W6 full-calculation / Agent2).

---

### 9.4. Dynamic max (history): повтор вычисления возможен, но это не бизнес-дубль

**Где в YAML:**
- W6 `kb-check-check-agent2-limit` (task `6.4`) — fast reject по истории.

**Где в коде:**
- Agent2 сам загружает историю и считает dynamic_max для промпта: `src/stages/agent2/analyzer.py:85` → `calculate_dynamic_max()` `src/stages/agent2/price_calculator.py:46`.

**Вывод:**
- Даже если KB Check посчитает dynamic_max на уровне Orchestrator (из заранее загруженной истории), Agent2 сейчас всё равно пересчитает его из БД, потому что интерфейса “передать готовую историю” в Agent2Analyzer нет.
- Это не “дубль бизнес-логики” (решение BUY/REJECT), а скорее потенциальный дубль вычислений/запросов (оптимизация).

---

### 9.5. Web Search `processing`: в YAML это “восстановление после падения”, в коде это “лок на конкурентный запуск”

**YAML ожидание:**
- В `orchestrator-check-web-search-data` (task `7.22`) сказано: если статус `processing`, это может означать падение системы, и нужно “восстановление”.  
  См. `our/algorithms.yaml:518`.

**Код сейчас:**
- `search_web()` пытается “захватить processing” через `try_acquire_processing()` и если не получилось — возвращает `already_processing`: `src/stages/web_search/search.py:130`.
- Очистки/TTL “старого processing” в `src` я не нашла.

**Вывод:**
- Это не дубль, это **расхождение семантики**. Его обязательно нужно учесть при финальной реализации W7, иначе возможна ситуация “processing навсегда”.

---

### 9.6. Orchestrator → Avito Parser: в YAML “передаём цену eBay и вес”, в коде Avito модуль этого не принимает

**Где в YAML:**
- `orchestrator-call-avito-module` (task `7.11`) говорит:  
  “Передаём: список артикулов, для каждого цена eBay (USD), вес (кг или None)”.  
  См. `our/algorithms.yaml:326`.

**Как в коде Avito модуля:**
- `process_articles_with_cache()` принимает просто `articles: List[str]` (без структур “цена/вес на артикул”): `src/stages/avito_data_scrape/local/controller.py:776`.
- Внутри Avito модуль сам грузит eBay цены из `ebay_the_newestt` и считает стратегией: `src/stages/avito_data_scrape/local/controller.py:790` (описание алгоритма) + код по месту.

**Вывод:**
- Это не дубль; это **несовпадение интерфейса** между YAML и текущей реализацией Avito стадии.
- Для реализации W7 придётся решить: адаптировать Orchestrator под текущий интерфейс Avito модуля, или менять Avito модуль под YAML.

---

### 9.7. “Вес и источник веса”: это место, где различия должны быть и они уже учтены в коде

**Где в YAML:**
- `orchestrator-prepare-web-search-params` (task `7.23`) говорит: `search_weight=true`, если веса нет в Smart таблице.  
  См. `our/algorithms.yaml:555`.

**Что в коде Agent2:**
- В Agent2 есть политика источника веса:
  - если `weight_source='smart'`, модель не имеет права менять вес (иначе модельный ERROR),
  - если `weight_source='websearch'` или `None`, модель может предложить новый вес, и тогда возможно обновление smart таблицы.  
  Доказательство: `src/stages/agent2/weight_handler.py:40` (apply_weight_policy) и `src/stages/agent2/weight_handler.py:67` (update_smart_weight).

**Вывод:**
- Это не дубль, это важное “согласование ответственности”: Orchestrator должен корректно проставлять `weight_source` (smart/websearch/None), иначе Agent2 может отвергать ответы модели.

---

## 10) Перепроверка (что я проверила повторно, чтобы убедиться, что ничего не упущено)

Чтобы выполнить твою просьбу “перепроверь ещё раз”, я сделала повторную проверку по двум направлениям:

1) **YAML W6/W7 перечитан выборочно по всем ключевым decision/exit узлам**:
   - Orchestrator: `our/algorithms.yaml:153`…`our/algorithms.yaml:783` (включая `7.22` про Web Search статусы и `7.28` про Reputation).
   - KB Check: `our/algorithms.yaml:799`…`our/algorithms.yaml:1137` (включая `6.3`, `6.5`, `6.12`).
   Я отдельно сверила формулировки сравнения (`>` vs `>=`) и “где именно” должны происходить проверки.

2) **Повторно просканирован `src/` на предмет скрытой реализации KB Check/Orchestrator и на предмет “похожих” проверок**:
   - Проверила, что нет entrypoint/пакета orchestrator/kb_check (в `src` это действительно отсутствует; есть только комментарии в `src/stages/__init__.py:1`).
   - Нашла важный нюанс по Web Search: кроме `search_web()` есть `full_web_search()` (`src/stages/web_search/search.py:598`), и именно он соответствует “полноценному этапу” из W7.
   - Перепроверила, что в коде нет детерминированного `REJECT usa_cheaper`/`REJECT price_limit` на уровне Agent2 — это сейчас только правило промпта (`src/stages/agent2/prompt.py:33`), а парсер ответа этого не валидирует (`src/stages/agent2/parser.py:95`).
   - Подтвердила, что fetch “байтов ebay_photos для dossier” отсутствует (в `src` есть insert/existence, но нет select на `photo_data`).

Если хочешь, я могу сделать следующий шаг ещё глубже: собрать “чек-лист” из 6–8 конкретных реализационных решений (таблицы/интерфейсы/строгости сравнений), которые нужно выбрать, чтобы W6/W7 можно было реализовать без противоречий.
