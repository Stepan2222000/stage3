# FLOWCHART

```mermaid
%%{init: {'flowchart': {'wrappingWidth': 530, 'padding': 25}} }%%
flowchart TD

    %% === КООРДИНАТОР BATCH-ОБРАБОТКИ ===

    ORCHESTRATOR_START[["🔵 1.1 | **Точка входа**<br>Точка входа в систему валидации (run_validation_batch).<br>Принимает пакет объявлений eBay для проверки. Пакет<br>фиксируется в момент вызова — все объявления, поступившие<br>после старта, попадут в следующий пакет."]]
    ORCHESTRATOR_CREATE_SESSION["🔵 1.2 | **Создание сессии**<br>Создание сессии для отслеживания пакета.<br>Сессия содержит:<br>• Время старта<br>• Статус (в работе)<br>• Общее количество товаров<br>• Счётчик обработанных (изначально 0)<br>Сессия используется для отслеживания прогресса и<br>формирования итоговой статистики."]
    ORCHESTRATOR_DEDUPLICATE_ITEMS{"🔵 1.3 | **Дедупликация товаров**<br>Проверка истории по ebay_item_id.<br>Если товар уже проверялся ранее — пропускаем, чтобы не<br>тратить ресурсы на повторную проверку.<br>Граничные случаи:<br>• Все товары уже проверены  -  пустой пакет<br>• Часть товаров новых  -  продолжаем с ними"}
    ORCHESTRATOR_CHECK_EMPTY_BATCH{"🔵 1.4 | **Проверка пустого пакета**<br>Проверка наличия товаров для обработки.<br>Пустой пакет возможен если:<br>• Изначально пришёл пустой список<br>• Все товары отфильтрованы дедупликацией"}
    ORCHESTRATOR_GROUP_BY_SMART_ARTICLE["🔵 1.5 | **Группировка по smart_article**<br>Группировка товаров по smart_article для<br>оптимизации проверок.<br>smart_article — идентификатор, объединяющий разные варианты<br>написания одного артикула (например,<br>90919-01253 и 9091901253).<br>Алгоритм:<br>• Извлечь первый артикул из каждого объявления eBay<br>• Найти smart_article в справочнике<br>• Сгруппировать товары по smart_article<br>Граничные случаи:<br>• smart_article не найден  -  товар пропускается, логируется<br>• Все товары без smart_article  -  пустой результат"]
    ORCHESTRATOR_CHECK_GROUPS_EXIST{"🔵 1.6 | **Проверка наличия групп**<br>Проверка что после группировки есть хотя бы одна группа.<br>Если все товары пропущены (не найден smart_article), пакет<br>завершается без обработки."}
    ORCHESTRATOR_DISPATCH_TO_KB_CHECK["🔵 1.7 | **Передача в KB Check**<br>Запуск этапа KB Check для всех групп.<br>Группы обрабатываются параллельно внутри этапа. Этап<br>завершается когда все группы проверены."]
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK{"🔵 1.8 | **Маршрутизация после KB Check**<br>Обработка результатов KB Check и распределение групп<br>по следующим этапам.<br>Возможные маршруты:<br>• REJECT  -  сразу в Results Storage<br>• AVITO_PARSER  -  нужен парсинг<br>• WEB_SEARCH  -  нужен поиск данных<br>• AGENT2  -  early exit, все данные есть"}
    ORCHESTRATOR_COLLECT_REJECTS["🔵 1.9 | **Сбор отклонённых групп**<br>Передача отклонённых групп в Results Storage.<br>Группы отклоняются на этапе KB Check по причинам:<br>• Цена выше формулы<br>• Превышен лимит пользователя<br>• Превышен лимит Agent 2<br>• Цена США ниже eBay"]
    ORCHESTRATOR_DISPATCH_TO_AVITO["🔵 1.10 | **Передача в Avito Parser**<br>Запуск парсинга Avito для групп, которым<br>нужны эталонные данные.<br>Передаётся список артикулов (не smart_article), так как<br>Avito Parser изолирован от бизнес-логики."]
    ORCHESTRATOR_AFTER_AVITO_PARSER{"🔵 1.11 | **Обработка результатов парсинга**<br>Обработка результатов Avito Parser.<br>Результаты группируются обратно по smart_article с<br>использованием маппинга артикул  -  smart_article.<br>Граничные случаи:<br>• Все задачи успешны  -  к Agent 1<br>• Часть задач провалена  -  продолжаем с тем что есть<br>• Все задачи провалены  -  критическая ошибка"}
    ORCHESTRATOR_DISPATCH_TO_AGENT_1["🔵 1.12 | **Передача в Agent 1**<br>Запуск классификации объявлений Avito.<br>Agent 1 определяет оригинальность каждого объявления и<br>формирует эталонный набор фото."]
    ORCHESTRATOR_AFTER_AGENT_1{"🔵 1.13 | **Обработка результатов Agent 1**<br>Обработка результатов классификации.<br>Проверяется достаточность оригиналов (минимум 5) и результат<br>проверки цены (Точка 2).<br>Граничные случаи:<br>• Достаточно оригиналов, цена ОК  -  к Web Search или Agent 2<br>• Мало оригиналов  -  отклонение группы<br>• Цена выше формулы  -  отклонение группы"}
    ORCHESTRATOR_CHECK_NEED_WEB_SEARCH{"🔵 1.14 | **Проверка необходимости Web Search**<br>Определение нужен ли Web Search.<br>Web Search не нужен если:<br>• Данные уже есть в кэше (поиск выполнялся ранее)<br>• Вес известен из Smart таблицы и цена США не требуется"}
    ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH["🔵 1.15 | **Передача в Web Search**<br>Запуск поиска данных в интернете.<br>Ищем: цену в США, вес товара, объём."]
    ORCHESTRATOR_AFTER_WEB_SEARCH{"🔵 1.16 | **Обработка результатов Web Search**<br>Обработка результатов поиска.<br>Точка 3: сравнение с ценой США. Если цена eBay  ≥ <br>цена США  -  отклонение.<br>Граничные случаи:<br>• Цена США не найдена  -  пропускаем проверку, идём к Agent 2<br>• Цена США ниже  -  отклонение (usa_cheaper)"}
    ORCHESTRATOR_COLLECT_USA_REJECT["🔵 1.17 | **Сбор отклонений по цене США**<br>Передача товаров, отклонённых из-за цены<br>США, в Results Storage."]
    ORCHESTRATOR_COLLECT_INSUFFICIENT["🔵 1.18 | **Сбор отклонений по количеству оригиналов**<br>Передача групп с недостаточным количеством<br>оригиналов в Results Storage."]
    ORCHESTRATOR_COLLECT_PRICE_REJECT["🔵 1.19 | **Сбор отклонений по цене**<br>Передача товаров, отклонённых по формуле<br>цены, в Results Storage."]
    ORCHESTRATOR_DISPATCH_TO_AGENT_2["🔵 1.20 | **Передача в Agent 2**<br>Запуск финального анализа для каждого товара eBay.<br>Agent 2 вызывается для каждого товара отдельно, так как<br>разные цены eBay  -  разные решения."]
    ORCHESTRATOR_HANDLE_PARSER_FAILURE["🔵 1.21 | **Обработка критической ошибки парсера**<br>Критическая ошибка: все серверы парсинга недоступны.<br>Пакет останавливается, сессия помечается как failed."]
    ORCHESTRATOR_HANDLE_AGENT_ERROR["🔵 1.22 | **Обработка ошибки агента**<br>Обработка ошибок Agent 1 или Agent 2.<br>При ошибке модели (невалидный JSON):<br>• Agent 1 — группа пропускается<br>• Agent 2 — пакет останавливается"]
    ORCHESTRATOR_CHECK_ERROR_SEVERITY{"🔵 1.23 | **Проверка критичности ошибки**<br>Определение критичности ошибки.<br>Критические ошибки (останавливают пакет):<br>• Все серверы парсинга недоступны<br>• Невалидный JSON от Agent 2<br>Некритические (продолжаем):<br>• Ошибка одной группы в KB Check<br>• Ошибка группы в Agent 1<br>• Часть задач парсинга провалена"}
    ORCHESTRATOR_CHECK_ALL_PROCESSED{"🔵 1.24 | **Проверка завершения обработки**<br>Проверка что все товары пакета обработаны.<br>Товар считается обработанным когда его решение<br>сохранено в Results Storage."}
    ORCHESTRATOR_FINALIZE_BATCH["🔵 1.25 | **Финализация пакета**<br>Завершение обработки пакета.<br>Действия:<br>• Обновление статуса сессии  -  завершён<br>• Запись времени завершения<br>• Подсчёт итоговой статистики (buy/reject/clarify)"]
    ORCHESTRATOR_EXIT_BATCH_SUCCESS(["🔵 1.26 | **Успешное завершение пакета**<br>Пакет успешно обработан. Все товары получили решения<br>(BUY/REJECT/CLARIFY)."])
    ORCHESTRATOR_EXIT_BATCH_FAILED(["🔵 1.27 | **Критическая ошибка пакета**<br>Пакет завершён с критической ошибкой. Сессия<br>помечается статусом ошибка."])
    ORCHESTRATOR_EXIT_EMPTY_BATCH(["🔵 1.28 | **Пустой пакет**<br>Пакет пуст — нет товаров для обработки.<br>Сессия завершается сразу."])
    ORCHESTRATOR_EXIT_ALL_DUPLICATES(["🔵 1.29 | **Все товары уже проверены**<br>Все товары в пакете уже были проверены ранее. Повторная<br>проверка не требуется."])
    ORCHESTRATOR_EXIT_NO_GROUPS(["🔵 1.30 | **Нет групп для обработки**<br>После группировки не осталось групп. Все товары пропущены<br>(не найден smart_article)."])

    %% === БЫСТРЫЕ ПРОВЕРКИ KNOWLEDGE BASE ===

    KB_CHECK_START[["🟢 2.1 | **Начало проверок группы**<br>Начало проверок для одной группы (smart_article).<br>Входные данные:<br>• smart_article группы<br>• Список товаров eBay с ценами<br>• Данные из Knowledge Base (загружены заранее)"]]
    KB_CHECK_VALIDATE_INPUT{"🟢 2.2 | **Валидация входных данных**<br>Проверка корректности входных данных.<br>Проверяется:<br>• Наличие цены eBay<br>• Корректность smart_article<br>• Наличие данных в KB<br>Граничные случаи:<br>• Цена договорная  -  пропуск товара<br>• Данных в KB нет  -  нужен полный путь (Avito Parser)"}
    KB_CHECK_CHECK_FORMULA{"🟢 2.3 | 📚 **Расчёт по формуле маржи**<br>Точка 1: Расчёт максимальной цены покупки.<br>Формула (см. docs: margin-formula): max_buy =<br>min_avito - delivery - margin<br>Если цена eBay  больше  max_buy  -  отклонение.<br>Граничные случаи:<br>• min_avito неизвестна  -  нужен Avito Parser<br>• Вес неизвестен  -  delivery = 0 (предварительный расчёт)"}
    KB_CHECK_CHECK_USER_LIMITS{"🟢 2.4 | **Проверка лимитов пользователя**<br>Проверка пользовательских лимитов на артикул.<br>Пользователь может установить максимальную цену покупки для<br>конкретного артикула. Если лимит установлен и цена<br>eBay выше — отклоняем.<br>Граничные случаи:<br>• Лимит не установлен  -  пропускаем проверку"}
    KB_CHECK_CHECK_AGENT2_LIMIT{"🟢 2.5 | 📚 **Проверка лимита Agent 2**<br>Проверка лимита, установленного Agent 2 ранее.<br>Agent 2 при анализе может установить максимальную цену для<br>артикула. Лимит имеет TTL (60 дней по умолчанию).<br>Лимит ИГНОРИРУЕТСЯ если:<br>• Не существует (первое объявление)<br>• Старше TTL дней<br>• Выше расчётной формулы (устарел)<br>Параметры:<br>• TTL: 60 дней (в конфиге)"}
    KB_CHECK_CHECK_USA_PRICE{"🟢 2.6 | **Проверка цены США**<br>Проверка цены в США если она известна из предыдущих поисков.<br>Если цена eBay  ≥  цена США  -  отклоняем, нет смысла<br>покупать дороже чем в США.<br>Граничные случаи:<br>• Цена США неизвестна  -  пропускаем проверку"}
    KB_CHECK_CHECK_REFERENCE_PHOTOS{"🟢 2.7 | **Проверка эталонных фото**<br>Проверка наличия эталонных фото для артикула.<br>Эталонные фото — фото оригинальных товаров, выбранные Agent<br>1 при предыдущих проверках.<br>Если фото нет  -  нужен Avito Parser для сбора объявлений."}
    KB_CHECK_CHECK_ORIGINALS_COUNT{"🟢 2.8 | 📚 **Проверка количества оригиналов**<br>Проверка достаточности оригиналов для сравнения.<br>Минимум: 5 уникальных оригиналов (в конфиге).<br>Если оригиналов мало и есть новые объявления на Avito  - <br>нужен парсинг для проверки новых.<br>Если оригиналов мало и новых объявлений нет  -  ситуация не<br>изменится, отклоняем."}
    KB_CHECK_CHECK_WEB_SEARCH_DATA{"🟢 2.9 | **Проверка данных Web Search**<br>Проверка наличия данных из Web Search.<br>Данные Web Search: цена США, вес, объём. TTL данных: ВЕЧНЫЙ<br>(даже пустой результат сохраняется).<br>Если поиск уже выполнялся — данные есть<br>(даже если не найдены)."}
    KB_CHECK_EXIT_REJECT_INVALID(["🟢 2.10 | **Отклонение: невалидные данные**<br>Отклонение из-за невалидных входных данных.<br>Причина: invalid_data"])
    KB_CHECK_EXIT_REJECT_PRICE(["🟢 2.11 | **Отклонение: цена выше формулы**<br>Отклонение по экономической формуле. Цена eBay выше<br>максимальной цены покупки. Причина: price"])
    KB_CHECK_EXIT_REJECT_USER_LIMIT(["🟢 2.12 | **Отклонение: лимит пользователя**<br>Отклонение из-за превышения пользовательского<br>лимита. Причина: user_limit"])
    KB_CHECK_EXIT_REJECT_AGENT2_LIMIT(["🟢 2.13 | **Отклонение: лимит Agent 2**<br>Отклонение из-за превышения лимита от Agent 2.<br>Причина: agent2_limit"])
    KB_CHECK_EXIT_REJECT_USA(["🟢 2.14 | **Отклонение: США дешевле**<br>Отклонение: цена в США ниже или равна цене eBay.<br>Причина: usa_cheaper"])
    KB_CHECK_EXIT_REJECT_INSUFFICIENT(["🟢 2.15 | **Отклонение: недостаточно оригиналов**<br>Отклонение: недостаточно оригиналов для сравнения и новых<br>объявлений на Avito нет. Причина: insufficient_originals"])
    KB_CHECK_EXIT_NEED_AVITO(["🟢 2.16 | **Нужен Avito Parser**<br>Маршрут: нужен парсинг Avito.<br>Причины:<br>• Нет эталонных фото<br>• Мало оригиналов, есть новые объявления<br>• Нет данных min_avito"])
    KB_CHECK_EXIT_NEED_WEB_SEARCH(["🟢 2.17 | **Нужен Web Search**<br>Маршрут: нужен поиск данных в интернете.<br>Причины:<br>• Нет данных о весе<br>• Нет данных о цене США<br>• Поиск не выполнялся ранее"])
    KB_CHECK_EXIT_EARLY_EXIT(["🟢 2.18 | **Ускоренный путь к Agent 2**<br>Early exit: все данные есть, можно сразу к Agent 2.<br>Условия early exit:<br>• Эталонные фото есть<br>• Оригиналов достаточно ( ≥ 5)<br>• Данные Web Search есть<br>• Цена в пределах формулы<br>Пропускаются: Avito Parser, Agent 1, Web Search."])

    %% === ПАРСИНГ ОБЪЯВЛЕНИЙ AVITO ===

    AVITO_PARSER_START[["🟠 3.1 | **Начало парсинга**<br>Начало процесса парсинга Avito.<br>Входные данные:<br>• Список артикулов (из всех групп, требующих парсинг)<br>• Цены eBay для каждого артикула<br>• Веса товаров (если известны)"]]
    AVITO_PARSER_PREPARE_ARTICUL_LIST["🟠 3.2 | **Подготовка списка артикулов**<br>Формирование списка артикулов для парсинга.<br>Один smart_article может соответствовать нескольким<br>артикулам. Создаём маппинг артикул  -  smart_article для<br>обратной группировки."]
    AVITO_PARSER_APPLY_PRE_FILTER["🟠 3.3 | **Pre-filtering**<br>Предварительная фильтрация артикулов.<br>Отсекаем артикулы с заведомо невыгодной ценой<br>(price_too_low) ДО запуска парсинга для экономии ресурсов.<br>Результаты сохраняются в таблицу kb.pre_filter_results:<br>• avito_item_id<br>• articulum<br>• reason (price_too_low)<br>• ebay_price_usd<br>• avito_price_rub<br>• calculated_max_buy"]
    AVITO_PARSER_CHECK_AFTER_PREFILTER{"🟠 3.4 | **Проверка после фильтрации**<br>Проверка остались ли артикулы после pre-filtering.<br>Если все отфильтрованы — парсинг не нужен."}
    AVITO_PARSER_LOAD_SERVERS_CONFIG{"🟠 3.5 | **Загрузка конфигурации серверов**<br>Загрузка конфигурации из servers.yaml.<br>Параметры сервера:<br>• name: имя сервера<br>• host: IP-адрес<br>• ssh_port: порт SSH<br>• user: пользователь<br>• password: пароль<br>• workers: количество воркеров<br>Граничные случаи:<br>• Файл не найден  -  критическая ошибка<br>• Файл пустой  -  критическая ошибка"}
    AVITO_PARSER_DEPLOY_CONTAINERS{"🟠 3.6 | **Деплой Docker контейнеров**<br>Развёртывание контейнеров на удалённых серверах.<br>Алгоритм:<br>• Подключение по SSH<br>• Копирование container/ на сервер<br>• Сборка Docker образа<br>• Запуск docker-compose<br>Граничные случаи:<br>• Один сервер недоступен  -  продолжаем на остальных<br>• Все серверы недоступны  -  критическая ошибка"}
    AVITO_PARSER_CREATE_TASKS["🟠 3.7 | **Создание задач**<br>Создание задач парсинга в БД.<br>Для каждого артикула создаётся задача со статусом PENDING.<br>Воркеры на серверах захватывают задачи из очереди.<br>Поля задачи:<br>• articulum<br>• status (PENDING)<br>• created_at<br>• attempts (0)"]
    AVITO_PARSER_WAIT_COMPLETION["🟠 3.8 | 📚 **Ожидание завершения**<br>Ожидание завершения всех задач парсинга.<br>Механизм: polling таблицы tasks. Условие завершения: все<br>задачи в статусе COMPLETED или FAILED.<br>Без таймаута — ждём сколько нужно. Heartbeat<br>воркеров каждые 30 секунд.<br>Параметры:<br>• Интервал polling: 5 сек (в конфиге)<br>• Heartbeat timeout: 5 минут (в конфиге)"]
    AVITO_PARSER_CHECK_TASKS_RESULT{"🟠 3.9 | **Проверка результатов**<br>Анализ результатов задач парсинга.<br>Статусы задач:<br>• COMPLETED — успешно<br>• FAILED — все попытки исчерпаны<br>• REMOVED — объявление удалено с Avito<br>Граничные случаи:<br>• Все COMPLETED  -  успех<br>• Часть FAILED  -  продолжаем с успешными<br>• Все FAILED  -  критическая ошибка"}
    AVITO_PARSER_COLLECT_RESULTS["🟠 3.10 | **Сбор результатов**<br>Сбор результатов парсинга со всех серверов.<br>Результаты агрегируются в единый список."]
    AVITO_PARSER_GROUP_BY_SMART_ARTICLE["🟠 3.11 | **Группировка по smart_article**<br>Группировка результатов обратно по smart_article.<br>Используется маппинг артикул  -  smart_article, созданный на<br>этапе prepare-articul-list."]
    AVITO_PARSER_DEDUPLICATE_AVITO_IDS["🟠 3.12 | **Дедупликация avito_item_id**<br>Удаление дубликатов объявлений.<br>Один avito_item_id может прийти от разных артикулов (если<br>артикулы пересекаются). Добавляем в группу только один раз."]
    AVITO_PARSER_CLEANUP_SERVERS["🟠 3.13 | **Остановка контейнеров**<br>Очистка ресурсов на серверах.<br>Действия:<br>• docker-compose down на каждом сервере<br>• Закрытие SSH соединений<br>Ошибки при cleanup логируются, но не прерывают процесс."]
    AVITO_PARSER_CHECK_PARTIAL_SUCCESS{"🟠 3.14 | **Проверка частичного успеха**<br>Определение типа завершения: полный или частичный успех."}
    AVITO_PARSER_EXIT_SUCCESS(["🟠 3.15 | **Успешное завершение парсинга**<br>Все задачи парсинга выполнены успешно.<br>Результаты готовы для Agent 1."])
    AVITO_PARSER_EXIT_PARTIAL(["🟠 3.16 | **Частичный успех парсинга**<br>Часть задач провалена, но есть успешные результаты.<br>Продолжаем с тем что есть."])
    AVITO_PARSER_EXIT_ALL_FAILED(["🟠 3.17 | **Все задачи провалены**<br>Критическая ошибка: все задачи парсинга провалены.<br>Пакет останавливается."])
    AVITO_PARSER_EXIT_PREFILTER_EMPTY(["🟠 3.18 | **Все артикулы отфильтрованы**<br>Все артикулы отсечены pre-filtering. Результат: пустой<br>список  -  группы получают REJECT."])
    AVITO_PARSER_EXIT_CONFIG_ERROR(["🟠 3.19 | **Ошибка конфигурации**<br>Критическая ошибка: не удалось загрузить servers.yaml."])
    AVITO_PARSER_EXIT_ALL_SERVERS_FAILED(["🟠 3.20 | **Все серверы недоступны**<br>Критическая ошибка: не удалось подключиться<br>ни к одному серверу."])

    %% === КЛАССИФИКАЦИЯ ОБЪЯВЛЕНИЙ AVITO ===

    AGENT_1_START[["🟡 4.1 | **Начало классификации**<br>Начало классификации объявлений группы.<br>Входные данные:<br>• Список объявлений Avito с фото<br>• smart_article группы"]]
    AGENT_1_CHECK_NEW_LISTINGS{"🟡 4.2 | **Проверка новых объявлений**<br>Проверка появились ли новые объявления после<br>последнего запуска Agent 1.<br>Если все объявления из кэша и Agent 1 уже запускался — можно<br>пропустить повторную классификацию.<br>Но если оригиналов было мало и новых нет — ситуация не<br>изменится, отклоняем."}
    AGENT_1_CHECK_CACHED_SUFFICIENT{"🟡 4.3 | **Проверка достаточности кэша**<br>Проверка достаточно ли оригиналов в кэше.<br>Если оригиналов  ≥ 5 и Agent 1 запускался — используем кэш.<br>Если оригиналов  меньше 5 и новых нет — отклоняем."}
    AGENT_1_COMPUTE_PHOTO_HASHES["🟡 4.4 | **Вычисление хешей фото**<br>Вычисление perceptual hash для каждого фото.<br>Хеш используется для программной дедупликации ДО вызова<br>модели. Одинаковый хеш = визуально идентичные фото."]
    AGENT_1_DEDUPLICATE_BY_HASH["🟡 4.5 | **Дедупликация по хешу**<br>Первый уровень дедупликации: по хешу.<br>Если у двух объявлений одинаковый хеш фото — это дубликаты,<br>берём одно с минимальной ценой.<br>Выполняется ДО вызова модели для экономии токенов."]
    AGENT_1_SELECT_PHOTOS["🟡 4.6 | 📚 **Выборка фото для модели**<br>Равномерная выборка фото для модели.<br>Алгоритм:<br>• Сортировка объявлений (новые в приоритете)<br>• Берём по 1 фото от каждого объявления<br>• Если осталось место до лимита — добиваем вторыми фото<br>Лимит: 100 фото (в конфиге).<br>Параметры:<br>• MAX_PHOTOS: 100 (в конфиге)"]
    AGENT_1_PREPARE_PROMPT["🟡 4.7 | 📚 **Подготовка промпта**<br>Формирование промпта для модели.<br>Содержит:<br>• Инструкции по классификации<br>• Критерии OEM (см. docs: oem-criteria)<br>• Критерии подделки (см. docs: fake-criteria)<br>• Структура ожидаемого JSON ответа"]
    AGENT_1_CALL_MODEL{"🟡 4.8 | 📚 **Вызов модели**<br>Вызов Qwen VL через SiliconFlow API.<br>Параметры:<br>• model: Qwen2.5-VL-7B-Instruct<br>• response_format: (type: json_object)<br>• detail: high для качественного анализа<br>Семафор: 3 параллельных вызова (в конфиге).<br>Граничные случаи:<br>• Таймаут  -  retry 3 раза<br>• Rate limit  -  exponential backoff<br>• Невалидный JSON  -  ошибка модели"}
    AGENT_1_HANDLE_API_ERROR["🟡 4.9 | **Обработка ошибки API**<br>Обработка ошибок SiliconFlow API.<br>Стратегия retry:<br>• Таймаут: 3 попытки с backoff<br>• Rate limit: ожидание указанного времени<br>• Другие ошибки: 3 попытки"]
    AGENT_1_PARSE_RESPONSE{"🟡 4.10 | **Парсинг ответа**<br>Парсинг JSON ответа от модели.<br>Ожидаемая структура: ( listings: [ ( avito_item_id:<br>..., is_original: true/false, is_new: true/false,<br>reason: ..., duplicate_of: null<br>или avito_item_id ) ] )<br>Граничные случаи:<br>• Невалидный JSON  -  ошибка модели<br>• Не все объявления обработаны  -  WARNING, продолжаем"}
    AGENT_1_VALIDATE_RESPONSE{"🟡 4.11 | **Валидация структуры ответа**<br>Валидация структуры через Pydantic.<br>Проверяется:<br>• Наличие всех обязательных полей<br>• Корректность типов данных<br>• Соответствие avito_item_id входным данным<br>Incomplete response (не все объявления):<br>• Логируем WARNING<br>• Необработанные  -  статус не обработано<br>• Продолжаем с тем что есть"}
    AGENT_1_PROCESS_CLASSIFICATIONS["🟡 4.12 | **Обработка классификаций**<br>Обработка результатов классификации.<br>Для каждого объявления:<br>• Сохраняем is_original, is_new, reason<br>• Отмечаем duplicate_of если указан"]
    AGENT_1_DEDUPLICATE_VISUAL["🟡 4.13 | **Визуальная дедупликация**<br>Второй уровень дедупликации: визуально моделью.<br>Если модель указала duplicate_of — группируем объявления. Из<br>группы дубликатов берём одно с минимальной ценой.<br>Важно: разные цены сохраняются для расчёта min_price."]
    AGENT_1_CALCULATE_MIN_PRICE["🟡 4.14 | **Расчёт min_price_avito**<br>Расчёт минимальной цены оригинала на Avito.<br>Берём минимум из всех оригиналов (включая<br>дубликаты с разными ценами).<br>Важно: min_price вычисляется ПРОГРАММНО, не моделью!"]
    AGENT_1_CONVERT_TO_USD{"🟡 4.15 | 📚 **Конвертация в USD**<br>Конвертация min_price_avito из рублей в USD.<br>Используется Exchange API (см. docs: api-endpoints). Курс<br>кэшируется на весь batch.<br>Граничные случаи:<br>• API недоступен  -  fallback URL<br>• Оба недоступны  -  критическая ошибка"}
    AGENT_1_CHECK_ORIGINALS_COUNT{"🟡 4.16 | 📚 **Проверка количества оригиналов**<br>Проверка достаточности оригиналов.<br>Минимум: 5 УНИКАЛЬНЫХ оригиналов после дедупликации.<br>Пример: 10 объявлений, 6 оригиналов, но 2 группы дубликатов<br>по 3 — уникальных только 2  -  недостаточно."}
    AGENT_1_CHECK_PRICE_FORMULA{"🟡 4.17 | 📚 **Точка 2: проверка цены**<br>Точка 2: проверка цены по формуле БЕЗ доставки.<br>Формула без доставки используется потому что вес может быть<br>ещё неизвестен (Web Search не выполнялся).<br>max_buy_no_delivery = min_avito - margin<br>Если ebay_price  больше  max_buy_no_delivery  -  отклонение."}
    AGENT_1_EXIT_SUCCESS(["🟡 4.18 | **Классификация успешна**<br>Классификация завершена успешно. Эталонные<br>фото и min_price готовы."])
    AGENT_1_EXIT_USE_CACHE(["🟡 4.19 | **Использование кэша**<br>Используются кэшированные результаты предыдущего запуска.<br>Новых объявлений нет, оригиналов достаточно."])
    AGENT_1_EXIT_INSUFFICIENT(["🟡 4.20 | **Недостаточно оригиналов**<br>Недостаточно оригиналов для формирования эталона. Минимум 5<br>уникальных не набралось. Причина: insufficient_originals"])
    AGENT_1_EXIT_PRICE_REJECT(["🟡 4.21 | **Отклонение по цене**<br>Точка 2: цена eBay выше формулы (без учёта<br>доставки). Причина: price"])
    AGENT_1_EXIT_MODEL_ERROR(["🟡 4.22 | **Ошибка модели**<br>Ошибка при работе с моделью. Причины: невалидный JSON,<br>все retry исчерпаны.<br>Группа пропускается, пакет продолжается."])
    AGENT_1_EXIT_EXCHANGE_ERROR(["🟡 4.23 | **Ошибка Exchange API**<br>Не удалось получить курс валют. Оба URL (основной и<br>fallback) недоступны."])

    %% === ПОИСК ДАННЫХ В ИНТЕРНЕТЕ ===

    WEB_SEARCH_START[["🔴 5.1 | **Начало поиска**<br>Начало поиска данных для группы.<br>Входные данные:<br>• smart_article<br>• Список артикулов для поиска"]]
    WEB_SEARCH_CHECK_CACHE{"🔴 5.2 | **Проверка кэша**<br>Проверка есть ли результаты предыдущего поиска.<br>TTL: ВЕЧНЫЙ. Если поиск выполнялся — используем результат,<br>даже если ничего не нашли.<br>Это предотвращает повторные поиски по одному артикулу."}
    WEB_SEARCH_SEARCH_SERPER{"🔴 5.3 | 📚 **Поиск через Serper**<br>Поиск через Serper.dev (Google Search API).<br>Запросы:<br>• (articulum) price USA OEM<br>• (articulum) weight specifications<br>Семафор: 5 параллельных вызовов (в конфиге). Retry: 3<br>попытки по умолчанию."}
    WEB_SEARCH_HANDLE_SERPER_ERROR["🔴 5.4 | **Обработка ошибки Serper**<br>Обработка ошибок Serper API.<br>Retry: 3 попытки с exponential backoff."]
    WEB_SEARCH_EXTRACT_SCRAPFLY{"🔴 5.5 | 📚 **Извлечение данных через Scrapfly**<br>Извлечение структурированных данных со<br>страниц через Scrapfly.<br>Используется AI extraction для получения:<br>• Цены в USD<br>• Бренда<br>• Веса<br>• Состояния (новое/б.у.)<br>Фильтры: только OEM бренды, только новое состояние."}
    WEB_SEARCH_HANDLE_SCRAPFLY_OVERLOAD["🔴 5.6 | **Обработка перегрузки Scrapfly**<br>Обработка перегрузки сервиса Scrapfly.<br>При перегрузке: бесконечно ждём с интервалом 10 секунд.<br>Другие ошибки: логируем, пропускаем страницу."]
    WEB_SEARCH_HANDLE_SCRAPFLY_ERROR["🔴 5.7 | **Обработка ошибки Scrapfly**<br>Обработка ошибок Scrapfly (кроме перегрузки).<br>Логируем ошибку, пропускаем страницу,<br>продолжаем с остальными."]
    WEB_SEARCH_AGGREGATE_PRICES["🔴 5.8 | **Агрегация цен**<br>Агрегация найденных цен США.<br>Стратегия: минимум из найденных цен. Сохраняется источник и<br>бренд минимальной цены.<br>Все найденные цены сохраняются для аудита."]
    WEB_SEARCH_AGGREGATE_WEIGHT["🔴 5.9 | **Агрегация веса**<br>Агрегация найденного веса.<br>Стратегия: среднее из найденных значений.<br>Приоритет: Smart таблица  больше  Web Search. Если вес есть в Smart<br>таблице — Web Search не используется."]
    WEB_SEARCH_CHECK_SMART_TABLE{"🔴 5.10 | **Проверка Smart таблицы**<br>Проверка наличия веса в Smart таблице (справочник).<br>Smart таблица — приоритетный источник веса. Данные из Smart<br>таблицы Agent 2 НЕ может переопределить."}
    WEB_SEARCH_SAVE_RESULTS["🔴 5.11 | **Сохранение результатов**<br>Сохранение результатов поиска в БД.<br>Сохраняется:<br>• smart_article<br>• min_price_usa (может быть null)<br>• source и brand минимальной цены<br>• Все найденные цены (для аудита)<br>• weight, volume, dimensions<br>• Метаданные поиска (timestamp, источники)<br>Даже пустой результат сохраняется (поиск<br>выполнен, ничего не найдено)."]
    WEB_SEARCH_COMPARE_USA_PRICE{"🔴 5.12 | **Точка 3: сравнение с ценой США**<br>Точка 3: сравнение цены eBay с ценой США.<br>Если ebay_price  ≥  usa_price  -  отклонение (usa_cheaper).<br>Если цена США не найдена — пропускаем<br>проверку, идём к Agent 2."}
    WEB_SEARCH_EXIT_SUCCESS(["🔴 5.13 | **Поиск завершён успешно**<br>Поиск завершён. Данные сохранены. Цена в пределах или<br>цена США не найдена."])
    WEB_SEARCH_EXIT_USE_CACHE(["🔴 5.14 | **Использование кэша**<br>Используются кэшированные результаты предыдущего поиска."])
    WEB_SEARCH_EXIT_USA_CHEAPER(["🔴 5.15 | **США дешевле**<br>Точка 3: цена в США ниже или равна цене eBay. Нет смысла<br>покупать. Причина: usa_cheaper"])
    WEB_SEARCH_EXIT_SEARCH_FAILED(["🔴 5.16 | **Поиск не удался**<br>Все попытки поиска исчерпаны. Логируем,<br>продолжаем без данных США."])

    %% === ФИНАЛЬНЫЙ АНАЛИЗ И РЕШЕНИЕ ===

    AGENT_2_START[["🟣 6.1 | **Начало анализа товара**<br>Начало финального анализа одного товара eBay.<br>Входные данные:<br>• Фото товара eBay<br>• Эталонные фото (от Agent 1)<br>• min_price_avito<br>• Данные Web Search (вес, цена США)<br>• ebay_price"]]
    AGENT_2_PREPARE_IMAGES["🟣 6.2 | **Подготовка изображений**<br>Подготовка изображений для модели.<br>Формат: Base64 inline в content. detail: high для<br>качественного анализа.<br>Порядок: сначала фото eBay (eBay photos), потом эталонные<br>(Reference photos)."]
    AGENT_2_LOAD_HISTORY["🟣 6.3 | **Загрузка истории решений**<br>Загрузка истории решений Agent 2 для этого артикула.<br>История используется для:<br>• Формирования контекста (предыдущие решения)<br>• Проверки лимита (установленная максимальная цена)"]
    AGENT_2_PREPARE_PROMPT["🟣 6.4 | **Подготовка промпта**<br>Формирование промпта для модели.<br>Содержит:<br>• Инструкции по анализу (5 шагов)<br>• Критерии решений<br>• Структура JSON ответа<br>• Контекст из истории (если есть)"]
    AGENT_2_CALL_MODEL{"🟣 6.5 | 📚 **Вызов модели**<br>Вызов Qwen через SiliconFlow API.<br>Семафор: 2 параллельных вызова (в конфиге).<br>Параметры:<br>• response_format: (type: json_object)<br>• detail: high<br>Граничные случаи:<br>• Таймаут  -  retry<br>• Rate limit  -  ожидание<br>• Невалидный JSON  -  критическая ошибка<br>  (пакет останавливается)"}
    AGENT_2_HANDLE_API_ERROR["🟣 6.6 | **Обработка ошибки API**<br>Обработка ошибок SiliconFlow API.<br>Retry стратегия аналогична Agent 1."]
    AGENT_2_PARSE_RESPONSE{"🟣 6.7 | **Парсинг ответа**<br>Парсинг JSON ответа от модели.<br>Ожидаемая структура: ( decision: BUY | REJECT |<br>CLARIFY, reason: ..., reject_type: fake | price<br>| quality | incomplete | usa_cheaper,<br>weight_override: null | number, weight_source: smart |<br>web_search | visual, max_price: number,<br>seller_message: ... (только для CLARIFY),<br>originality_score: 0-100, completeness_score: 0-100,<br>confidence: 0-100 )"}
    AGENT_2_VALIDATE_RESPONSE{"🟣 6.8 | **Валидация ответа**<br>Валидация структуры ответа через Pydantic.<br>Проверяется:<br>• Наличие decision<br>• Корректность reject_type для REJECT<br>• Наличие seller_message для CLARIFY"}
    AGENT_2_EVALUATE_WEIGHT{"🟣 6.9 | **Оценка веса**<br>Обработка возможного переопределения веса моделью.<br>Модель может визуально оценить вес и переопределить его, НО<br>только если источник — Web Search.<br>Если вес из Smart таблицы — модель НЕ может переопределить."}
    AGENT_2_RECALCULATE_ECONOMICS["🟣 6.10 | 📚 **Точка 4: пересчёт экономики**<br>Точка 4: финальный пересчёт экономики с учётом нового веса.<br>Формула пересчитывается с новым весом: delivery = new_weight<br>x $18/кг max_buy = min_avito - delivery - margin<br>Если после пересчёта цена выше  -  решение меняется на REJECT."]
    AGENT_2_CHECK_DECISION{"🟣 6.11 | **Проверка решения**<br>Маршрутизация по типу решения."}
    AGENT_2_PROCESS_BUY["🟣 6.12 | **Обработка решения BUY**<br>Обработка решения о покупке.<br>Условия BUY:<br>• Товар оригинальный (сравнение с эталонами)<br>• Комплект полный<br>• Цена выгодная (ниже max_buy)<br>Сохраняется:<br>• max_price для будущих проверок<br>• Обоснование решения"]
    AGENT_2_PROCESS_REJECT["🟣 6.13 | **Обработка решения REJECT**<br>Обработка решения об отклонении.<br>Причины отклонения (reject_type):<br>• fake: подделка<br>• price: цена выше формулы<br>• quality: низкое качество<br>• incomplete: некомплект<br>• usa_cheaper: США дешевле<br>При отклонении по подделке  -  отправляем в Seller Reputation<br>API. При отклонении по цене/США  -  НЕ отправляем (товар<br>ОК, просто невыгодно)."]
    AGENT_2_CHECK_REPORT_SELLER{"🟣 6.14 | **Проверка необходимости репорта**<br>Проверка нужно ли отправлять в Seller Reputation API.<br>Отправляем только при:<br>• reject_type = fake<br>• reject_type = quality<br>• reject_type = incomplete<br>НЕ отправляем при:<br>• reject_type = price<br>• reject_type = usa_cheaper"}
    AGENT_2_REPORT_SELLER["🟣 6.15 | **Отправка в Seller Reputation**<br>Отправка данных о недобросовестном продавце.<br>POST /api/v1/report/invalid ( validations: [(<br>ebay_number: ..., seller_name: ... )] )"]
    AGENT_2_PROCESS_CLARIFY["🟣 6.16 | **Обработка решения CLARIFY**<br>Обработка решения о необходимости уточнения.<br>Причины CLARIFY:<br>• Фото размытые<br>• Не видно маркировку<br>• Непонятна комплектность<br>Сохраняется:<br>• seller_message: сообщение для продавца<br>• max_price: расчётная максимальная цена"]
    AGENT_2_UPDATE_LIMIT["🟣 6.17 | **Обновление лимита**<br>Обновление максимальной цены (лимита) для артикула.<br>При batch: берётся минимальная цена из всех решений. Лимит<br>используется в будущих проверках (KB Check)."]
    AGENT_2_SAVE_HISTORY["🟣 6.18 | **Сохранение в историю**<br>Сохранение решения в историю Agent 2.<br>Сохраняется:<br>• decision<br>• max_price<br>• Причины изменения цены (если вес переопределён)<br>• Краткое обоснование<br>• timestamp"]
    AGENT_2_ROUTE_TO_EXIT{"🟣 6.19 | **Маршрутизация к exit**<br>Маршрутизация к соответствующему exit-узлу."}
    AGENT_2_EXIT_BUY(["🟣 6.20 | **Решение BUY**<br>Финальное решение: ПОКУПАТЬ. Товар оригинальный,<br>комплектный, цена выгодная."])
    AGENT_2_EXIT_REJECT(["🟣 6.21 | **Решение REJECT**<br>Финальное решение: ОТКЛОНИТЬ. Причина указана в reject_type."])
    AGENT_2_EXIT_CLARIFY(["🟣 6.22 | **Решение CLARIFY**<br>Финальное решение: УТОЧНИТЬ. Нужна дополнительная<br>информация от продавца."])
    AGENT_2_EXIT_MODEL_ERROR(["🟣 6.23 | **Ошибка модели**<br>Критическая ошибка: невалидный JSON от Agent 2.<br>Пакет останавливается."])

    %% === СОХРАНЕНИЕ РЕЗУЛЬТАТОВ ===

    RESULTS_STORAGE_START[["⚪ 7.1 | **Начало сохранения**<br>Начало сохранения решения.<br>Входные данные:<br>• ebay_item_id<br>• decision (BUY/REJECT/CLARIFY)<br>• Все метаданные решения"]]
    RESULTS_STORAGE_DETERMINE_SOURCE{"⚪ 7.2 | **Определение источника решения**<br>Определение откуда пришло решение для<br>корректного сохранения.<br>Источники:<br>• KB Check (fast reject)<br>• Agent 1 (insufficient originals)<br>• Web Search (usa cheaper)<br>• Agent 2 (финальное решение)"}
    RESULTS_STORAGE_SAVE_REJECT["⚪ 7.3 | **Сохранение отклонения**<br>Сохранение решения REJECT.<br>Поля:<br>• ebay_item_id<br>• smart_article<br>• decision: REJECT<br>• reject_type: причина<br>• source: этап, на котором отклонено<br>• timestamp"]
    RESULTS_STORAGE_SAVE_DECISION["⚪ 7.4 | **Сохранение решения Agent 2**<br>Сохранение полного решения от Agent 2.<br>Поля:<br>• ebay_item_id<br>• smart_article<br>• decision: BUY/REJECT/CLARIFY<br>• reject_type (для REJECT)<br>• max_price<br>• seller_message (для CLARIFY)<br>• originality_score<br>• completeness_score<br>• confidence<br>• weight_source<br>• processing_time"]
    RESULTS_STORAGE_SAVE_METADATA["⚪ 7.5 | **Сохранение метаданных**<br>Сохранение дополнительных метаданных.<br>• Время обработки товара<br>• Пройденные этапы<br>• Использованные модели<br>• raw_response (если SAVE_RAW_RESPONSE = true)"]
    RESULTS_STORAGE_UPDATE_SESSION_STATS["⚪ 7.6 | **Обновление статистики сессии**<br>Инкремент счётчиков сессии.<br>Счётчики:<br>• processed_count += 1<br>• buy_count (если BUY)<br>• reject_count (если REJECT)<br>• clarify_count (если CLARIFY)"]
    RESULTS_STORAGE_CHECK_BATCH_COMPLETE{"⚪ 7.7 | **Проверка завершения пакета**<br>Проверка обработаны ли все товары пакета.<br>Условие: processed_count == total_count"}
    RESULTS_STORAGE_EXIT_SAVED(["⚪ 7.8 | **Решение сохранено**<br>Решение успешно сохранено. Продолжаем<br>обработку оставшихся товаров."])
    RESULTS_STORAGE_EXIT_BATCH_COMPLETE(["⚪ 7.9 | **Пакет завершён**<br>Все товары пакета обработаны. Переход к финализации сессии."])

    %% === СВЯЗИ ===

    ORCHESTRATOR_START --> ORCHESTRATOR_CREATE_SESSION
    ORCHESTRATOR_CREATE_SESSION --> ORCHESTRATOR_DEDUPLICATE_ITEMS
    ORCHESTRATOR_DEDUPLICATE_ITEMS -->|"есть новые товары"| ORCHESTRATOR_CHECK_EMPTY_BATCH
    ORCHESTRATOR_DEDUPLICATE_ITEMS -->|"все уже проверены"| ORCHESTRATOR_EXIT_ALL_DUPLICATES
    ORCHESTRATOR_CHECK_EMPTY_BATCH -->|"есть товары"| ORCHESTRATOR_GROUP_BY_SMART_ARTICLE
    ORCHESTRATOR_CHECK_EMPTY_BATCH -->|"пакет пуст"| ORCHESTRATOR_EXIT_EMPTY_BATCH
    ORCHESTRATOR_GROUP_BY_SMART_ARTICLE --> ORCHESTRATOR_CHECK_GROUPS_EXIST
    ORCHESTRATOR_CHECK_GROUPS_EXIST -->|"есть группы"| ORCHESTRATOR_DISPATCH_TO_KB_CHECK
    ORCHESTRATOR_CHECK_GROUPS_EXIST -->|"нет групп"| ORCHESTRATOR_EXIT_NO_GROUPS
    ORCHESTRATOR_DISPATCH_TO_KB_CHECK --> KB_CHECK_START
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK -->|"есть отклонённые"| ORCHESTRATOR_COLLECT_REJECTS
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK -->|"нужен парсинг"| ORCHESTRATOR_DISPATCH_TO_AVITO
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK -->|"нужен Web Search"| ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK -->|"early exit"| ORCHESTRATOR_DISPATCH_TO_AGENT_2
    ORCHESTRATOR_ROUTE_AFTER_KB_CHECK -->|"все обработаны"| ORCHESTRATOR_CHECK_ALL_PROCESSED
    ORCHESTRATOR_COLLECT_REJECTS --> RESULTS_STORAGE_START
    ORCHESTRATOR_DISPATCH_TO_AVITO --> AVITO_PARSER_START
    ORCHESTRATOR_AFTER_AVITO_PARSER -->|"есть результаты"| ORCHESTRATOR_DISPATCH_TO_AGENT_1
    ORCHESTRATOR_AFTER_AVITO_PARSER -->|"все провалены"| ORCHESTRATOR_HANDLE_PARSER_FAILURE
    ORCHESTRATOR_DISPATCH_TO_AGENT_1 --> AGENT_1_START
    ORCHESTRATOR_AFTER_AGENT_1 -->|"классификация успешна"| ORCHESTRATOR_CHECK_NEED_WEB_SEARCH
    ORCHESTRATOR_AFTER_AGENT_1 -->|"недостаточно оригиналов"| ORCHESTRATOR_COLLECT_INSUFFICIENT
    ORCHESTRATOR_AFTER_AGENT_1 -->|"отклонение по цене"| ORCHESTRATOR_COLLECT_PRICE_REJECT
    ORCHESTRATOR_CHECK_NEED_WEB_SEARCH -->|"нужен поиск"| ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH
    ORCHESTRATOR_CHECK_NEED_WEB_SEARCH -->|"данные есть"| ORCHESTRATOR_DISPATCH_TO_AGENT_2
    ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH --> WEB_SEARCH_START
    ORCHESTRATOR_AFTER_WEB_SEARCH -->|"цена ОК или не найдена"| ORCHESTRATOR_DISPATCH_TO_AGENT_2
    ORCHESTRATOR_AFTER_WEB_SEARCH -->|"США дешевле"| ORCHESTRATOR_COLLECT_USA_REJECT
    ORCHESTRATOR_COLLECT_USA_REJECT --> RESULTS_STORAGE_START
    ORCHESTRATOR_COLLECT_INSUFFICIENT --> RESULTS_STORAGE_START
    ORCHESTRATOR_COLLECT_PRICE_REJECT --> RESULTS_STORAGE_START
    ORCHESTRATOR_DISPATCH_TO_AGENT_2 --> AGENT_2_START
    ORCHESTRATOR_HANDLE_PARSER_FAILURE --> ORCHESTRATOR_EXIT_BATCH_FAILED
    ORCHESTRATOR_HANDLE_AGENT_ERROR --> ORCHESTRATOR_CHECK_ERROR_SEVERITY
    ORCHESTRATOR_CHECK_ERROR_SEVERITY -->|"критическая"| ORCHESTRATOR_EXIT_BATCH_FAILED
    ORCHESTRATOR_CHECK_ERROR_SEVERITY -->|"некритическая"| ORCHESTRATOR_CHECK_ALL_PROCESSED
    ORCHESTRATOR_CHECK_ALL_PROCESSED -->|"все обработаны"| ORCHESTRATOR_FINALIZE_BATCH
    ORCHESTRATOR_CHECK_ALL_PROCESSED -->|"есть необработанные"| ORCHESTRATOR_ROUTE_AFTER_KB_CHECK
    ORCHESTRATOR_FINALIZE_BATCH --> ORCHESTRATOR_EXIT_BATCH_SUCCESS
    KB_CHECK_START --> KB_CHECK_VALIDATE_INPUT
    KB_CHECK_VALIDATE_INPUT -->|"данные валидны"| KB_CHECK_CHECK_FORMULA
    KB_CHECK_VALIDATE_INPUT -->|"невалидные данные"| KB_CHECK_EXIT_REJECT_INVALID
    KB_CHECK_VALIDATE_INPUT -->|"нет данных в KB"| KB_CHECK_EXIT_NEED_AVITO
    KB_CHECK_CHECK_FORMULA -->|"цена в пределах"| KB_CHECK_CHECK_USER_LIMITS
    KB_CHECK_CHECK_FORMULA -->|"цена выше формулы"| KB_CHECK_EXIT_REJECT_PRICE
    KB_CHECK_CHECK_FORMULA -->|"min_avito неизвестна"| KB_CHECK_EXIT_NEED_AVITO
    KB_CHECK_CHECK_USER_LIMITS -->|"лимит не превышен"| KB_CHECK_CHECK_AGENT2_LIMIT
    KB_CHECK_CHECK_USER_LIMITS -->|"превышен лимит пользователя"| KB_CHECK_EXIT_REJECT_USER_LIMIT
    KB_CHECK_CHECK_AGENT2_LIMIT -->|"лимит не превышен или игнорируется"| KB_CHECK_CHECK_USA_PRICE
    KB_CHECK_CHECK_AGENT2_LIMIT -->|"превышен лимит Agent 2"| KB_CHECK_EXIT_REJECT_AGENT2_LIMIT
    KB_CHECK_CHECK_USA_PRICE -->|"цена ОК или неизвестна"| KB_CHECK_CHECK_REFERENCE_PHOTOS
    KB_CHECK_CHECK_USA_PRICE -->|"США дешевле"| KB_CHECK_EXIT_REJECT_USA
    KB_CHECK_CHECK_REFERENCE_PHOTOS -->|"фото есть"| KB_CHECK_CHECK_ORIGINALS_COUNT
    KB_CHECK_CHECK_REFERENCE_PHOTOS -->|"фото нет"| KB_CHECK_EXIT_NEED_AVITO
    KB_CHECK_CHECK_ORIGINALS_COUNT -->|"достаточно оригиналов"| KB_CHECK_CHECK_WEB_SEARCH_DATA
    KB_CHECK_CHECK_ORIGINALS_COUNT -->|"мало оригиналов, есть новые"| KB_CHECK_EXIT_NEED_AVITO
    KB_CHECK_CHECK_ORIGINALS_COUNT -->|"мало оригиналов, новых нет"| KB_CHECK_EXIT_REJECT_INSUFFICIENT
    KB_CHECK_CHECK_WEB_SEARCH_DATA -->|"все данные есть"| KB_CHECK_EXIT_EARLY_EXIT
    KB_CHECK_CHECK_WEB_SEARCH_DATA -->|"нужен поиск"| KB_CHECK_EXIT_NEED_WEB_SEARCH
    KB_CHECK_EXIT_REJECT_INVALID --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_REJECT_PRICE --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_REJECT_USER_LIMIT --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_REJECT_AGENT2_LIMIT --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_REJECT_USA --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_REJECT_INSUFFICIENT --> ORCHESTRATOR_COLLECT_REJECTS
    KB_CHECK_EXIT_NEED_AVITO --> ORCHESTRATOR_DISPATCH_TO_AVITO
    KB_CHECK_EXIT_NEED_WEB_SEARCH --> ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH
    KB_CHECK_EXIT_EARLY_EXIT --> ORCHESTRATOR_DISPATCH_TO_AGENT_2
    AVITO_PARSER_START --> AVITO_PARSER_PREPARE_ARTICUL_LIST
    AVITO_PARSER_PREPARE_ARTICUL_LIST --> AVITO_PARSER_APPLY_PRE_FILTER
    AVITO_PARSER_APPLY_PRE_FILTER --> AVITO_PARSER_CHECK_AFTER_PREFILTER
    AVITO_PARSER_CHECK_AFTER_PREFILTER -->|"есть артикулы"| AVITO_PARSER_LOAD_SERVERS_CONFIG
    AVITO_PARSER_CHECK_AFTER_PREFILTER -->|"все отфильтрованы"| AVITO_PARSER_EXIT_PREFILTER_EMPTY
    AVITO_PARSER_LOAD_SERVERS_CONFIG -->|"конфигурация загружена"| AVITO_PARSER_DEPLOY_CONTAINERS
    AVITO_PARSER_LOAD_SERVERS_CONFIG -->|"ошибка конфигурации"| AVITO_PARSER_EXIT_CONFIG_ERROR
    AVITO_PARSER_DEPLOY_CONTAINERS -->|"хотя бы один сервер запущен"| AVITO_PARSER_CREATE_TASKS
    AVITO_PARSER_DEPLOY_CONTAINERS -->|"все серверы недоступны"| AVITO_PARSER_EXIT_ALL_SERVERS_FAILED
    AVITO_PARSER_CREATE_TASKS --> AVITO_PARSER_WAIT_COMPLETION
    AVITO_PARSER_WAIT_COMPLETION --> AVITO_PARSER_CHECK_TASKS_RESULT
    AVITO_PARSER_CHECK_TASKS_RESULT -->|"есть успешные"| AVITO_PARSER_COLLECT_RESULTS
    AVITO_PARSER_CHECK_TASKS_RESULT -->|"все провалены"| AVITO_PARSER_EXIT_ALL_FAILED
    AVITO_PARSER_COLLECT_RESULTS --> AVITO_PARSER_GROUP_BY_SMART_ARTICLE
    AVITO_PARSER_GROUP_BY_SMART_ARTICLE --> AVITO_PARSER_DEDUPLICATE_AVITO_IDS
    AVITO_PARSER_DEDUPLICATE_AVITO_IDS --> AVITO_PARSER_CLEANUP_SERVERS
    AVITO_PARSER_CLEANUP_SERVERS --> AVITO_PARSER_CHECK_PARTIAL_SUCCESS
    AVITO_PARSER_CHECK_PARTIAL_SUCCESS -->|"все задачи успешны"| AVITO_PARSER_EXIT_SUCCESS
    AVITO_PARSER_CHECK_PARTIAL_SUCCESS -->|"часть задач провалена"| AVITO_PARSER_EXIT_PARTIAL
    AVITO_PARSER_EXIT_SUCCESS --> ORCHESTRATOR_AFTER_AVITO_PARSER
    AVITO_PARSER_EXIT_PARTIAL --> ORCHESTRATOR_AFTER_AVITO_PARSER
    AVITO_PARSER_EXIT_ALL_FAILED --> ORCHESTRATOR_HANDLE_PARSER_FAILURE
    AVITO_PARSER_EXIT_PREFILTER_EMPTY --> ORCHESTRATOR_COLLECT_REJECTS
    AVITO_PARSER_EXIT_CONFIG_ERROR --> ORCHESTRATOR_HANDLE_PARSER_FAILURE
    AVITO_PARSER_EXIT_ALL_SERVERS_FAILED --> ORCHESTRATOR_HANDLE_PARSER_FAILURE
    AGENT_1_START --> AGENT_1_CHECK_NEW_LISTINGS
    AGENT_1_CHECK_NEW_LISTINGS -->|"есть новые объявления"| AGENT_1_COMPUTE_PHOTO_HASHES
    AGENT_1_CHECK_NEW_LISTINGS -->|"все из кэша"| AGENT_1_CHECK_CACHED_SUFFICIENT
    AGENT_1_CHECK_CACHED_SUFFICIENT -->|"достаточно в кэше"| AGENT_1_EXIT_USE_CACHE
    AGENT_1_CHECK_CACHED_SUFFICIENT -->|"недостаточно, новых нет"| AGENT_1_EXIT_INSUFFICIENT
    AGENT_1_COMPUTE_PHOTO_HASHES --> AGENT_1_DEDUPLICATE_BY_HASH
    AGENT_1_DEDUPLICATE_BY_HASH --> AGENT_1_SELECT_PHOTOS
    AGENT_1_SELECT_PHOTOS --> AGENT_1_PREPARE_PROMPT
    AGENT_1_PREPARE_PROMPT --> AGENT_1_CALL_MODEL
    AGENT_1_CALL_MODEL -->|"ответ получен"| AGENT_1_PARSE_RESPONSE
    AGENT_1_CALL_MODEL -->|"ошибка API"| AGENT_1_HANDLE_API_ERROR
    AGENT_1_HANDLE_API_ERROR -->|"retry"| AGENT_1_CALL_MODEL
    AGENT_1_HANDLE_API_ERROR -->|"все попытки исчерпаны"| AGENT_1_EXIT_MODEL_ERROR
    AGENT_1_PARSE_RESPONSE -->|"JSON валиден"| AGENT_1_VALIDATE_RESPONSE
    AGENT_1_PARSE_RESPONSE -->|"невалидный JSON"| AGENT_1_EXIT_MODEL_ERROR
    AGENT_1_VALIDATE_RESPONSE -->|"структура валидна"| AGENT_1_PROCESS_CLASSIFICATIONS
    AGENT_1_VALIDATE_RESPONSE -->|"невалидная структура"| AGENT_1_EXIT_MODEL_ERROR
    AGENT_1_PROCESS_CLASSIFICATIONS --> AGENT_1_DEDUPLICATE_VISUAL
    AGENT_1_DEDUPLICATE_VISUAL --> AGENT_1_CALCULATE_MIN_PRICE
    AGENT_1_CALCULATE_MIN_PRICE --> AGENT_1_CONVERT_TO_USD
    AGENT_1_CONVERT_TO_USD -->|"конвертация успешна"| AGENT_1_CHECK_ORIGINALS_COUNT
    AGENT_1_CONVERT_TO_USD -->|"ошибка Exchange API"| AGENT_1_EXIT_EXCHANGE_ERROR
    AGENT_1_CHECK_ORIGINALS_COUNT -->|"достаточно оригиналов"| AGENT_1_CHECK_PRICE_FORMULA
    AGENT_1_CHECK_ORIGINALS_COUNT -->|"недостаточно оригиналов"| AGENT_1_EXIT_INSUFFICIENT
    AGENT_1_CHECK_PRICE_FORMULA -->|"цена в пределах"| AGENT_1_EXIT_SUCCESS
    AGENT_1_CHECK_PRICE_FORMULA -->|"цена выше формулы"| AGENT_1_EXIT_PRICE_REJECT
    AGENT_1_EXIT_SUCCESS --> ORCHESTRATOR_AFTER_AGENT_1
    AGENT_1_EXIT_USE_CACHE --> ORCHESTRATOR_AFTER_AGENT_1
    AGENT_1_EXIT_INSUFFICIENT --> ORCHESTRATOR_COLLECT_INSUFFICIENT
    AGENT_1_EXIT_PRICE_REJECT --> ORCHESTRATOR_COLLECT_PRICE_REJECT
    AGENT_1_EXIT_MODEL_ERROR --> ORCHESTRATOR_HANDLE_AGENT_ERROR
    AGENT_1_EXIT_EXCHANGE_ERROR --> ORCHESTRATOR_HANDLE_AGENT_ERROR
    WEB_SEARCH_START --> WEB_SEARCH_CHECK_CACHE
    WEB_SEARCH_CHECK_CACHE -->|"есть в кэше"| WEB_SEARCH_EXIT_USE_CACHE
    WEB_SEARCH_CHECK_CACHE -->|"кэш пуст"| WEB_SEARCH_SEARCH_SERPER
    WEB_SEARCH_SEARCH_SERPER -->|"результаты получены"| WEB_SEARCH_EXTRACT_SCRAPFLY
    WEB_SEARCH_SEARCH_SERPER -->|"ошибка Serper"| WEB_SEARCH_HANDLE_SERPER_ERROR
    WEB_SEARCH_HANDLE_SERPER_ERROR -->|"retry"| WEB_SEARCH_SEARCH_SERPER
    WEB_SEARCH_HANDLE_SERPER_ERROR -->|"все попытки исчерпаны"| WEB_SEARCH_EXIT_SEARCH_FAILED
    WEB_SEARCH_EXTRACT_SCRAPFLY -->|"данные извлечены"| WEB_SEARCH_AGGREGATE_PRICES
    WEB_SEARCH_EXTRACT_SCRAPFLY -->|"перегрузка сервиса"| WEB_SEARCH_HANDLE_SCRAPFLY_OVERLOAD
    WEB_SEARCH_EXTRACT_SCRAPFLY -->|"другая ошибка"| WEB_SEARCH_HANDLE_SCRAPFLY_ERROR
    WEB_SEARCH_HANDLE_SCRAPFLY_OVERLOAD -->|"повторная попытка"| WEB_SEARCH_EXTRACT_SCRAPFLY
    WEB_SEARCH_HANDLE_SCRAPFLY_ERROR --> WEB_SEARCH_AGGREGATE_PRICES
    WEB_SEARCH_AGGREGATE_PRICES --> WEB_SEARCH_AGGREGATE_WEIGHT
    WEB_SEARCH_AGGREGATE_WEIGHT --> WEB_SEARCH_CHECK_SMART_TABLE
    WEB_SEARCH_CHECK_SMART_TABLE -->|"вес из Smart или Web Search"| WEB_SEARCH_SAVE_RESULTS
    WEB_SEARCH_SAVE_RESULTS --> WEB_SEARCH_COMPARE_USA_PRICE
    WEB_SEARCH_COMPARE_USA_PRICE -->|"цена ОК или не найдена"| WEB_SEARCH_EXIT_SUCCESS
    WEB_SEARCH_COMPARE_USA_PRICE -->|"США дешевле"| WEB_SEARCH_EXIT_USA_CHEAPER
    WEB_SEARCH_EXIT_SUCCESS --> ORCHESTRATOR_AFTER_WEB_SEARCH
    WEB_SEARCH_EXIT_USE_CACHE --> ORCHESTRATOR_AFTER_WEB_SEARCH
    WEB_SEARCH_EXIT_USA_CHEAPER --> ORCHESTRATOR_COLLECT_USA_REJECT
    WEB_SEARCH_EXIT_SEARCH_FAILED --> ORCHESTRATOR_AFTER_WEB_SEARCH
    AGENT_2_START --> AGENT_2_PREPARE_IMAGES
    AGENT_2_PREPARE_IMAGES --> AGENT_2_LOAD_HISTORY
    AGENT_2_LOAD_HISTORY --> AGENT_2_PREPARE_PROMPT
    AGENT_2_PREPARE_PROMPT --> AGENT_2_CALL_MODEL
    AGENT_2_CALL_MODEL -->|"ответ получен"| AGENT_2_PARSE_RESPONSE
    AGENT_2_CALL_MODEL -->|"ошибка API"| AGENT_2_HANDLE_API_ERROR
    AGENT_2_HANDLE_API_ERROR -->|"retry"| AGENT_2_CALL_MODEL
    AGENT_2_HANDLE_API_ERROR -->|"все попытки исчерпаны"| AGENT_2_EXIT_MODEL_ERROR
    AGENT_2_PARSE_RESPONSE -->|"JSON валиден"| AGENT_2_VALIDATE_RESPONSE
    AGENT_2_PARSE_RESPONSE -->|"невалидный JSON"| AGENT_2_EXIT_MODEL_ERROR
    AGENT_2_VALIDATE_RESPONSE -->|"структура валидна"| AGENT_2_EVALUATE_WEIGHT
    AGENT_2_VALIDATE_RESPONSE -->|"невалидная структура"| AGENT_2_EXIT_MODEL_ERROR
    AGENT_2_EVALUATE_WEIGHT -->|"вес изменился"| AGENT_2_RECALCULATE_ECONOMICS
    AGENT_2_EVALUATE_WEIGHT -->|"вес не изменился"| AGENT_2_CHECK_DECISION
    AGENT_2_RECALCULATE_ECONOMICS --> AGENT_2_CHECK_DECISION
    AGENT_2_CHECK_DECISION -->|"решение BUY"| AGENT_2_PROCESS_BUY
    AGENT_2_CHECK_DECISION -->|"решение REJECT"| AGENT_2_PROCESS_REJECT
    AGENT_2_CHECK_DECISION -->|"решение CLARIFY"| AGENT_2_PROCESS_CLARIFY
    AGENT_2_PROCESS_BUY --> AGENT_2_UPDATE_LIMIT
    AGENT_2_PROCESS_REJECT --> AGENT_2_CHECK_REPORT_SELLER
    AGENT_2_CHECK_REPORT_SELLER -->|"нужен репорт"| AGENT_2_REPORT_SELLER
    AGENT_2_CHECK_REPORT_SELLER -->|"репорт не нужен"| AGENT_2_UPDATE_LIMIT
    AGENT_2_REPORT_SELLER --> AGENT_2_UPDATE_LIMIT
    AGENT_2_PROCESS_CLARIFY --> AGENT_2_UPDATE_LIMIT
    AGENT_2_UPDATE_LIMIT --> AGENT_2_SAVE_HISTORY
    AGENT_2_SAVE_HISTORY --> AGENT_2_ROUTE_TO_EXIT
    AGENT_2_ROUTE_TO_EXIT -->|"решение BUY"| AGENT_2_EXIT_BUY
    AGENT_2_ROUTE_TO_EXIT -->|"решение REJECT"| AGENT_2_EXIT_REJECT
    AGENT_2_ROUTE_TO_EXIT -->|"решение CLARIFY"| AGENT_2_EXIT_CLARIFY
    AGENT_2_EXIT_BUY --> RESULTS_STORAGE_START
    AGENT_2_EXIT_REJECT --> RESULTS_STORAGE_START
    AGENT_2_EXIT_CLARIFY --> RESULTS_STORAGE_START
    AGENT_2_EXIT_MODEL_ERROR --> ORCHESTRATOR_HANDLE_AGENT_ERROR
    RESULTS_STORAGE_START --> RESULTS_STORAGE_DETERMINE_SOURCE
    RESULTS_STORAGE_DETERMINE_SOURCE -->|"REJECT от KB Check/Agent 1/Web Search"| RESULTS_STORAGE_SAVE_REJECT
    RESULTS_STORAGE_DETERMINE_SOURCE -->|"решение от Agent 2"| RESULTS_STORAGE_SAVE_DECISION
    RESULTS_STORAGE_SAVE_REJECT --> RESULTS_STORAGE_SAVE_METADATA
    RESULTS_STORAGE_SAVE_DECISION --> RESULTS_STORAGE_SAVE_METADATA
    RESULTS_STORAGE_SAVE_METADATA --> RESULTS_STORAGE_UPDATE_SESSION_STATS
    RESULTS_STORAGE_UPDATE_SESSION_STATS --> RESULTS_STORAGE_CHECK_BATCH_COMPLETE
    RESULTS_STORAGE_CHECK_BATCH_COMPLETE -->|"все обработаны"| RESULTS_STORAGE_EXIT_BATCH_COMPLETE
    RESULTS_STORAGE_CHECK_BATCH_COMPLETE -->|"есть ещё товары"| RESULTS_STORAGE_EXIT_SAVED
    RESULTS_STORAGE_EXIT_SAVED --> ORCHESTRATOR_CHECK_ALL_PROCESSED
    RESULTS_STORAGE_EXIT_BATCH_COMPLETE --> ORCHESTRATOR_FINALIZE_BATCH

    %% === СТИЛИ ===

    classDef startNode fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left
    classDef processNode fill:#1a202c,color:#e2e8f0,stroke:#e07020,stroke-width:1px,text-align:left
    classDef decisionNode fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left
    classDef errorNode fill:#4a2020,color:#feb2b2,stroke:#e07020,stroke-width:2px,text-align:left
    classDef exitNode fill:#1a202c,color:#a0aec0,stroke:#e07020,stroke-width:1px,text-align:left
    classDef warningNode fill:#3d3d20,color:#ecc94b,stroke:#e07020,stroke-width:2px,text-align:left
    classDef boundaryNode fill:#1a365d,color:#90cdf4,stroke:#4299e1,stroke-width:2px,stroke-dasharray:5 5

    class ORCHESTRATOR_START,KB_CHECK_START,AVITO_PARSER_START,AGENT_1_START,WEB_SEARCH_START,AGENT_2_START,RESULTS_STORAGE_START startNode
    class ORCHESTRATOR_CREATE_SESSION,ORCHESTRATOR_GROUP_BY_SMART_ARTICLE,ORCHESTRATOR_DISPATCH_TO_KB_CHECK,ORCHESTRATOR_COLLECT_REJECTS,ORCHESTRATOR_DISPATCH_TO_AVITO,ORCHESTRATOR_DISPATCH_TO_AGENT_1,ORCHESTRATOR_DISPATCH_TO_WEB_SEARCH,ORCHESTRATOR_COLLECT_USA_REJECT,ORCHESTRATOR_COLLECT_INSUFFICIENT,ORCHESTRATOR_COLLECT_PRICE_REJECT,ORCHESTRATOR_DISPATCH_TO_AGENT_2,ORCHESTRATOR_FINALIZE_BATCH,AVITO_PARSER_PREPARE_ARTICUL_LIST,AVITO_PARSER_APPLY_PRE_FILTER,AVITO_PARSER_CREATE_TASKS,AVITO_PARSER_COLLECT_RESULTS,AVITO_PARSER_GROUP_BY_SMART_ARTICLE,AVITO_PARSER_DEDUPLICATE_AVITO_IDS,AVITO_PARSER_CLEANUP_SERVERS,AGENT_1_COMPUTE_PHOTO_HASHES,AGENT_1_DEDUPLICATE_BY_HASH,AGENT_1_SELECT_PHOTOS,AGENT_1_PREPARE_PROMPT,AGENT_1_PROCESS_CLASSIFICATIONS,AGENT_1_DEDUPLICATE_VISUAL,AGENT_1_CALCULATE_MIN_PRICE,WEB_SEARCH_HANDLE_SCRAPFLY_ERROR,WEB_SEARCH_AGGREGATE_PRICES,WEB_SEARCH_AGGREGATE_WEIGHT,WEB_SEARCH_SAVE_RESULTS,AGENT_2_PREPARE_IMAGES,AGENT_2_LOAD_HISTORY,AGENT_2_PREPARE_PROMPT,AGENT_2_RECALCULATE_ECONOMICS,AGENT_2_PROCESS_BUY,AGENT_2_PROCESS_REJECT,AGENT_2_REPORT_SELLER,AGENT_2_PROCESS_CLARIFY,AGENT_2_UPDATE_LIMIT,AGENT_2_SAVE_HISTORY,RESULTS_STORAGE_SAVE_REJECT,RESULTS_STORAGE_SAVE_DECISION,RESULTS_STORAGE_SAVE_METADATA,RESULTS_STORAGE_UPDATE_SESSION_STATS processNode
    class ORCHESTRATOR_DEDUPLICATE_ITEMS,ORCHESTRATOR_CHECK_EMPTY_BATCH,ORCHESTRATOR_CHECK_GROUPS_EXIST,ORCHESTRATOR_ROUTE_AFTER_KB_CHECK,ORCHESTRATOR_AFTER_AVITO_PARSER,ORCHESTRATOR_AFTER_AGENT_1,ORCHESTRATOR_CHECK_NEED_WEB_SEARCH,ORCHESTRATOR_AFTER_WEB_SEARCH,ORCHESTRATOR_CHECK_ERROR_SEVERITY,ORCHESTRATOR_CHECK_ALL_PROCESSED,KB_CHECK_VALIDATE_INPUT,KB_CHECK_CHECK_FORMULA,KB_CHECK_CHECK_USER_LIMITS,KB_CHECK_CHECK_AGENT2_LIMIT,KB_CHECK_CHECK_USA_PRICE,KB_CHECK_CHECK_REFERENCE_PHOTOS,KB_CHECK_CHECK_ORIGINALS_COUNT,KB_CHECK_CHECK_WEB_SEARCH_DATA,AVITO_PARSER_CHECK_AFTER_PREFILTER,AVITO_PARSER_LOAD_SERVERS_CONFIG,AVITO_PARSER_DEPLOY_CONTAINERS,AVITO_PARSER_CHECK_TASKS_RESULT,AVITO_PARSER_CHECK_PARTIAL_SUCCESS,AGENT_1_CHECK_NEW_LISTINGS,AGENT_1_CHECK_CACHED_SUFFICIENT,AGENT_1_CALL_MODEL,AGENT_1_PARSE_RESPONSE,AGENT_1_VALIDATE_RESPONSE,AGENT_1_CONVERT_TO_USD,AGENT_1_CHECK_ORIGINALS_COUNT,AGENT_1_CHECK_PRICE_FORMULA,WEB_SEARCH_CHECK_CACHE,WEB_SEARCH_SEARCH_SERPER,WEB_SEARCH_EXTRACT_SCRAPFLY,WEB_SEARCH_CHECK_SMART_TABLE,WEB_SEARCH_COMPARE_USA_PRICE,AGENT_2_CALL_MODEL,AGENT_2_PARSE_RESPONSE,AGENT_2_VALIDATE_RESPONSE,AGENT_2_EVALUATE_WEIGHT,AGENT_2_CHECK_DECISION,AGENT_2_CHECK_REPORT_SELLER,AGENT_2_ROUTE_TO_EXIT,RESULTS_STORAGE_DETERMINE_SOURCE,RESULTS_STORAGE_CHECK_BATCH_COMPLETE decisionNode
    class ORCHESTRATOR_HANDLE_PARSER_FAILURE,ORCHESTRATOR_HANDLE_AGENT_ERROR errorNode
    class ORCHESTRATOR_EXIT_BATCH_SUCCESS,ORCHESTRATOR_EXIT_BATCH_FAILED,ORCHESTRATOR_EXIT_EMPTY_BATCH,ORCHESTRATOR_EXIT_ALL_DUPLICATES,ORCHESTRATOR_EXIT_NO_GROUPS,KB_CHECK_EXIT_REJECT_INVALID,KB_CHECK_EXIT_REJECT_PRICE,KB_CHECK_EXIT_REJECT_USER_LIMIT,KB_CHECK_EXIT_REJECT_AGENT2_LIMIT,KB_CHECK_EXIT_REJECT_USA,KB_CHECK_EXIT_REJECT_INSUFFICIENT,KB_CHECK_EXIT_NEED_AVITO,KB_CHECK_EXIT_NEED_WEB_SEARCH,KB_CHECK_EXIT_EARLY_EXIT,AVITO_PARSER_EXIT_SUCCESS,AVITO_PARSER_EXIT_PARTIAL,AVITO_PARSER_EXIT_ALL_FAILED,AVITO_PARSER_EXIT_PREFILTER_EMPTY,AVITO_PARSER_EXIT_CONFIG_ERROR,AVITO_PARSER_EXIT_ALL_SERVERS_FAILED,AGENT_1_EXIT_SUCCESS,AGENT_1_EXIT_USE_CACHE,AGENT_1_EXIT_INSUFFICIENT,AGENT_1_EXIT_PRICE_REJECT,AGENT_1_EXIT_MODEL_ERROR,AGENT_1_EXIT_EXCHANGE_ERROR,WEB_SEARCH_EXIT_SUCCESS,WEB_SEARCH_EXIT_USE_CACHE,WEB_SEARCH_EXIT_USA_CHEAPER,WEB_SEARCH_EXIT_SEARCH_FAILED,AGENT_2_EXIT_BUY,AGENT_2_EXIT_REJECT,AGENT_2_EXIT_CLARIFY,AGENT_2_EXIT_MODEL_ERROR,RESULTS_STORAGE_EXIT_SAVED,RESULTS_STORAGE_EXIT_BATCH_COMPLETE exitNode
    class AVITO_PARSER_WAIT_COMPLETION,AGENT_1_HANDLE_API_ERROR,WEB_SEARCH_HANDLE_SERPER_ERROR,WEB_SEARCH_HANDLE_SCRAPFLY_OVERLOAD,AGENT_2_HANDLE_API_ERROR warningNode
```