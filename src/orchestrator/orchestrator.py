"""
Orchestrator — управление потоком batch-обработки.

Tasks волны W1:
- 1.1 orchestrator/start — точка входа
- 1.2 orchestrator/init-session — инициализация сессии
- 1.3 orchestrator/group-by-smart-article — группировка по smart_article

Task волны W2:
- 2.1 orchestrator/process-stage-kb-check — этап KB Check
"""
import asyncio
import logging
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from statistics import mean
from typing import Optional

from src.config import EBAY_PRICE_MODE
from src.db.connection import find_smart_by_article, close_smart_db_pool
from src.kb_check.checker import KBChecker
from src.kb_check.loader import KBDataLoader
from src.kb_check.models import KBCheckResult, NextStage
from src.models import (
    EbayListing,
    Session,
    SessionStatus,
    SmartArticleGroup,
    BatchResult,
)
from src.avito.local.models import GroupedAvitoResult
from src.orchestrator.stages.avito_parser import (
    expand_smart_articles,
    build_article_mapping,
    collect_articles_with_prices,
    call_avito_module,
    group_results_back,
    route_after_parsing,
    RouteResult,
)

logger = logging.getLogger(__name__)

# Счётчик сессий (in-memory, пока нет БД сессий)
_session_counter = 0

# История обработанных товаров (in-memory, пока нет БД истории)
# ebay_item_id -> True (был обработан)
_processed_history: dict[str, bool] = {}


async def run_validation_batch(items: list[EbayListing]) -> BatchResult:
    """@alg: orchestrator/start

    Главная точка входа системы валидации.

    Принимает пакет eBay объявлений и запускает batch-обработку.

    Режим работы: BATCH
    - Весь пакет обрабатывается поэтапно
    - Сначала ВСЕ артикулы проходят этап 1, потом ВСЕ переходят к этапу 2
    - Внутри этапа: обработка асинхронная
    - Между этапами: синхронный переход

    Изоляция пакета:
    - Пакет фиксируется в момент старта
    - Новые объявления во время обработки ИГНОРИРУЮТСЯ

    Args:
        items: Список eBay объявлений для валидации

    Returns:
        BatchResult с сессией, группами и пропущенными товарами
    """
    logger.info(f"Запуск валидации batch: {len(items)} товаров")

    # Граничный случай: пустой batch
    if not items:
        logger.warning("Пустой batch — валидация не требуется")
        session = Session(
            id=0,
            status=SessionStatus.COMPLETED,
            total_items=0,
            processed_items=0,
        )
        return BatchResult(session=session, groups=[], skipped_items=[])

    # Фиксируем пакет (копия на момент старта)
    batch_items = list(items)

    try:
        # Task 1.2: Инициализация сессии
        session, active_items = await init_session(batch_items)

        # Граничный случай: все товары уже обработаны
        if not active_items:
            logger.info("Все товары уже обработаны — сессия завершена")
            session.status = SessionStatus.COMPLETED
            session.finished_at = datetime.now()
            return BatchResult(session=session, groups=[], skipped_items=[])

        # Task 1.3: Группировка по smart_article
        groups, skipped = await group_by_smart_article(active_items)

        # Граничный случай: все товары без smart_article
        if not groups:
            logger.warning("Все товары без smart_article — пустой результат")
            session.status = SessionStatus.COMPLETED
            session.finished_at = datetime.now()
            session.skipped_items = len(skipped)
            return BatchResult(session=session, groups=[], skipped_items=skipped)

        logger.info(
            f"Волна W1 завершена: {len(groups)} групп, "
            f"{sum(g.count for g in groups)} товаров, "
            f"{len(skipped)} пропущено"
        )

        batch_result = BatchResult(session=session, groups=groups, skipped_items=skipped)

        # =====================================================================
        # ВОЛНА 2: KB Check
        # =====================================================================
        kb_results = await process_stage_kb_check(batch_result)

        # Логируем результаты по маршрутам
        rejected_count = len(kb_results[NextStage.REJECT])
        if rejected_count:
            logger.info(f"KB Check REJECT: {rejected_count} групп → TODO: results-storage (W7)")

        web_search_count = len(kb_results[NextStage.WEB_SEARCH])
        if web_search_count:
            logger.info(f"KB Check WEB_SEARCH: {web_search_count} групп → TODO: W5")

        agent2_count = len(kb_results[NextStage.AGENT2])
        if agent2_count:
            logger.info(f"KB Check AGENT2 (early exit): {agent2_count} групп → TODO: W6")

        # =====================================================================
        # ВОЛНА 3: Avito Parser (для групп с next_stage=AVITO_PARSER)
        # =====================================================================
        avito_groups = kb_results[NextStage.AVITO_PARSER]
        route_result: RouteResult | None = None

        if avito_groups:
            # Фильтруем оригинальные группы для вычисления min_ebay_price
            avito_smart_set = {r.smart_article for r in avito_groups}
            groups_for_avito = [g for g in groups if g.smart_article in avito_smart_set]

            # Tasks 3.1-3.5: Парсинг Avito
            avito_results = await process_stage_avito_parser(avito_groups, groups_for_avito)

            # Tasks 3.6-3.9: Маршрутизация после парсинга
            if avito_results:
                route_result = route_after_parsing(avito_results, avito_groups)

                # Логируем маршруты
                if route_result.to_agent1:
                    logger.info(f"Avito → Agent1: {len(route_result.to_agent1)} групп → TODO: W4")
                if route_result.to_web_search:
                    logger.info(f"Avito → WebSearch: {len(route_result.to_web_search)} групп → TODO: W5")
                if route_result.rejected:
                    logger.info(f"Avito REJECT: {len(route_result.rejected)} групп → TODO: W7")

        # =====================================================================
        # Завершение batch
        # =====================================================================
        session.status = SessionStatus.COMPLETED
        session.finished_at = datetime.now()

        logger.info(
            f"Pipeline завершён: сессия #{session.id}, "
            f"W2: {len(batch_result.groups)} групп, "
            f"W3: {len(avito_groups) if avito_groups else 0} групп на парсинг"
        )

        return batch_result

    except Exception as e:
        logger.error(f"Ошибка batch-обработки: {e}")
        raise

    finally:
        # Закрываем пул подключений
        await close_smart_db_pool()


async def init_session(items: list[EbayListing]) -> tuple[Session, list[EbayListing]]:
    """@alg: orchestrator/init-session

    Создание сессии и подготовка пакета к обработке.

    Действия:
    1. Создать запись сессии (время старта, статус, количество товаров)
    2. Дедупликация: проверить историю по ebay_item_id
    3. Подготовить оставшиеся товары

    Args:
        items: Список товаров для обработки

    Returns:
        Кортеж (сессия, активные товары после дедупликации)

    Граничные случаи:
    - Все товары уже обработаны → пустой список активных
    """
    global _session_counter

    # Создание сессии (пока in-memory)
    _session_counter += 1
    session = Session(
        id=_session_counter,
        started_at=datetime.now(),
        status=SessionStatus.RUNNING,
        total_items=len(items),
        processed_items=0,
    )

    logger.info(f"Сессия #{session.id} создана: {session.total_items} товаров")

    # Дедупликация по истории
    active_items: list[EbayListing] = []
    skipped_count = 0

    for item in items:
        ebay_id = item.number

        # Проверка истории (пока in-memory)
        if ebay_id in _processed_history:
            logger.debug(f"Товар {ebay_id} уже обработан — пропускаем")
            skipped_count += 1
            continue

        active_items.append(item)

    if skipped_count > 0:
        logger.info(f"Дедупликация: {skipped_count} товаров уже обработаны")

    session.skipped_items = skipped_count

    return session, active_items


async def group_by_smart_article(
    items: list[EbayListing],
) -> tuple[list[SmartArticleGroup], list[EbayListing]]:
    """@alg: orchestrator/group-by-smart-article

    Группировка eBay объявлений по smart_article.

    Оптимизация: несколько товаров с одним smart обрабатываются вместе.
    - KB_CHECK, AVITO_PARSER, AGENT_1, WEB_SEARCH — один раз на smart
    - AGENT_2 — для КАЖДОГО eBay товара

    Алгоритм:
    1. Для каждого товара взять ПЕРВЫЙ артикул из article_values
    2. Найти smart_article по артикулу в БД parts_info
    3. Добавить товар в группу

    Args:
        items: Товары для группировки

    Returns:
        Кортеж (список групп, пропущенные товары без smart_article)

    Граничные случаи:
    - smart не найден → пропустить товар (не REJECT)
    - Все товары без smart → пустой список групп
    """
    # Словарь: smart_article -> список товаров
    groups_dict: dict[str, list[EbayListing]] = defaultdict(list)
    skipped: list[EbayListing] = []

    for item in items:
        # Получить артикул для поиска
        article = _get_first_article(item)

        if not article:
            logger.warning(
                f"Товар {item.number}: нет артикулов — пропускаем"
            )
            skipped.append(item)
            continue

        # Поиск smart_article в БД
        smart = await find_smart_by_article(article)

        if smart is None:
            logger.warning(
                f"Товар {item.number}: smart не найден для артикула '{article}' — пропускаем"
            )
            skipped.append(item)
            continue

        # Добавляем в группу
        groups_dict[smart].append(item)
        logger.debug(f"Товар {item.number} → группа {smart}")

    # Преобразуем в список SmartArticleGroup
    groups = [
        SmartArticleGroup(smart_article=smart, items=items_list)
        for smart, items_list in groups_dict.items()
    ]

    logger.info(
        f"Группировка завершена: {len(groups)} групп, {len(skipped)} пропущено"
    )

    return groups, skipped


# =============================================================================
# Волна W2: KB Check
# =============================================================================


async def process_stage_kb_check(
    batch_result: BatchResult,
) -> dict[NextStage, list[KBCheckResult]]:
    """@alg: orchestrator/process-stage-kb-check

    Этап KB Check: пакетная загрузка + параллельная обработка.

    Режим: БЕЗ СЕМАФОРА (быстрые операции с БД).

    Шаги:
    1. Пакетная загрузка данных из БД (один запрос)
    2. Параллельная проверка всех групп
    3. Группировка результатов по next_stage

    Returns:
        Словарь: NextStage -> список KBCheckResult
    """
    groups = batch_result.groups

    if not groups:
        logger.info("KB Check: нет групп для проверки")
        return {stage: [] for stage in NextStage}

    logger.info(f"KB Check: обработка {len(groups)} групп...")

    # Шаг 1: Пакетная загрузка данных
    smart_articles = [g.smart_article for g in groups]
    loader = KBDataLoader()
    kb_data_map = await loader.load_batch(smart_articles)

    # Шаг 2: Параллельная проверка групп
    checker = KBChecker()

    async def safe_check(group: SmartArticleGroup) -> KBCheckResult:
        """Обёртка для безопасного вызова checker.check()."""
        kb_data = kb_data_map.get(group.smart_article)
        try:
            return await checker.check(group, kb_data)
        except Exception as e:
            logger.error(f"Ошибка проверки группы {group.smart_article}: {e}")
            # При ошибке — отправляем на Avito Parser для повторной обработки
            return KBCheckResult(
                smart_article=group.smart_article,
                next_stage=NextStage.AVITO_PARSER,
                kb_data=kb_data,
            )

    # Параллельный запуск всех проверок
    results = await asyncio.gather(*[safe_check(group) for group in groups])

    # Шаг 3: Группировка по next_stage
    grouped: dict[NextStage, list[KBCheckResult]] = {stage: [] for stage in NextStage}
    for result in results:
        grouped[result.next_stage].append(result)

    # Логирование результатов
    logger.info(
        f"KB Check завершён: "
        f"REJECT={len(grouped[NextStage.REJECT])}, "
        f"AVITO={len(grouped[NextStage.AVITO_PARSER])}, "
        f"WEB_SEARCH={len(grouped[NextStage.WEB_SEARCH])}, "
        f"AGENT2={len(grouped[NextStage.AGENT2])}"
    )

    return grouped


# =============================================================================
# Волна W3: Avito Parser
# =============================================================================


async def process_stage_avito_parser(
    kb_results: list[KBCheckResult],
    groups: list[SmartArticleGroup],
) -> dict[str, GroupedAvitoResult]:
    """
    Этап Avito Parser: подготовка + вызов модуля + группировка.

    Tasks: 3.1-3.5

    Args:
        kb_results: Результаты KB Check с next_stage=AVITO_PARSER
        groups: Группы SmartArticleGroup для получения min_ebay_price

    Returns:
        Dict[smart_article] → GroupedAvitoResult
    """
    if not kb_results:
        logger.info("Avito Parser: нет групп для обработки")
        return {}

    logger.info(f"Avito Parser: обработка {len(kb_results)} групп...")

    # 3.1 Развернуть smart_article в артикулы
    expanded = await expand_smart_articles(kb_results)

    if not expanded:
        logger.warning("Avito Parser: нет артикулов после развёртывания")
        return {}

    # 3.2 Построить обратный маппинг
    mapping = build_article_mapping(expanded)

    # Вычислить ebay_price для каждой группы (по режиму EBAY_PRICE_MODE)
    ebay_prices: dict[str, Decimal] = {}
    for group in groups:
        if group.items:
            prices = [item.price for item in group.items]
            if EBAY_PRICE_MODE == "avg":
                ebay_prices[group.smart_article] = Decimal(str(mean(prices)))
            else:  # "min" по умолчанию
                ebay_prices[group.smart_article] = min(prices)

    logger.info(f"EBAY_PRICE_MODE={EBAY_PRICE_MODE}, групп с ценами: {len(ebay_prices)}")

    # 3.3 Собрать данные для модуля
    articles = collect_articles_with_prices(kb_results, expanded, ebay_prices)

    if not articles:
        logger.warning("Avito Parser: нет артикулов после сбора")
        return {}

    # 3.4 Вызвать модуль Avito
    results = await call_avito_module(articles)

    # 3.5 Сгруппировать результаты обратно
    grouped = group_results_back(results, mapping)

    logger.info(
        f"Avito Parser завершён: {len(grouped)} групп, "
        f"{sum(g.total for g in grouped.values())} объявлений"
    )

    return grouped


def _get_first_article(item: EbayListing) -> Optional[str]:
    """
    Получить первый артикул товара для поиска smart_article.

    Приоритет:
    1. article_values[0] — извлечённые артикулы
    2. articles[0] — все варианты артикула (NEW система)
    3. query — артикул поиска
    """
    # article_values — основной источник
    if item.article_values and len(item.article_values) > 0:
        return item.article_values[0]

    # articles — NEW система
    if item.articles and len(item.articles) > 0:
        return item.articles[0]

    # query — fallback
    if item.query:
        return item.query

    return None


# =============================================================================
# Вспомогательные функции для работы с историей (пока in-memory)
# =============================================================================

def mark_as_processed(ebay_item_id: str) -> None:
    """Пометить товар как обработанный (добавить в историю)."""
    _processed_history[ebay_item_id] = True


def clear_history() -> None:
    """Очистить историю обработки (для тестов)."""
    _processed_history.clear()


def get_history_size() -> int:
    """Получить размер истории обработки."""
    return len(_processed_history)
