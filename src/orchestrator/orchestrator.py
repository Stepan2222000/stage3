"""
Основной Orchestrator batch-обработки.

Validates: US-1
"""

import asyncio
import logging
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
import time

from ..config import (
    ORCHESTRATOR_CONFIG,
    ProcessingStage,
    OverallStatus,
    OrchestratorConfig,
    AvitoStatus,
    Decision,
)
from ..db.connection import get_kb_pool, get_smart_pool, ConnectionPool
from .session import SessionManager
from .ebay_input import EbayItem, EbayItemParser

# Импорт заглушек
from ..stages.kb_check import KBCheckStub, KBCheckResult
from ..stages.avito_parser import AvitoParserStub, AvitoParserResult
from ..stages.agent_1 import Agent1Stub, Agent1Result
from ..stages.web_search import WebSearchStub, WebSearchResult
from ..stages.agent_2 import Agent2Stub, Agent2Result

logger = logging.getLogger(__name__)


# @scenario:orchestration:batch-processing#stop-batch-invalid-json
# @scenario:agent2:final-decision#stop-batch-invalid-json
class InvalidAgent2JsonError(Exception):
    """Ошибка невалидного JSON от Agent 2 — STOP batch."""
    pass


@dataclass
class GroupContext:
    """
    Контекст группы (smart_article -> items).

    Хранит результаты всех этапов для группы.
    """

    smart_article: str
    items: List[EbayItem]

    # Результаты этапов
    kb_result: Optional[KBCheckResult] = None
    avito_result: Optional[AvitoParserResult] = None
    agent1_result: Optional[Agent1Result] = None
    web_result: Optional[WebSearchResult] = None

    # Статус
    rejected: bool = False
    reject_reason: Optional[str] = None
    error: Optional[str] = None

    # Мета из Smart таблицы
    weight_from_smart: Optional[float] = None
    volume_from_smart: Optional[float] = None


class Orchestrator:
    """
    Оркестратор batch-обработки eBay объявлений.

    Coordinates:
    - Группировка по smart_article
    - Поэтапная обработка с семафорами
    - Обработка ошибок и восстановление
    """

    def __init__(self, config: OrchestratorConfig = ORCHESTRATOR_CONFIG):
        """
        Инициализация Orchestrator.

        Args:
            config: Конфигурация (семафоры, таймауты)
        """
        self.config = config
        self.session_manager = SessionManager()

        # Заглушки этапов (заменятся реальными реализациями)
        self.kb_check = KBCheckStub()
        self.avito_parser = AvitoParserStub()
        self.agent_1 = Agent1Stub()
        self.web_search = WebSearchStub()
        self.agent_2 = Agent2Stub()

        # Семафоры
        self._agent1_semaphore = asyncio.Semaphore(config.agent1_semaphore)
        self._websearch_semaphore = asyncio.Semaphore(config.websearch_semaphore)
        self._agent2_semaphore = asyncio.Semaphore(config.agent2_semaphore)

        # Состояние
        self._session_id: Optional[int] = None

    # ========================================
    # Главная точка входа
    # ========================================

    # @scenario:orchestration:batch-processing#create-session-init-batch
    # @scenario:orchestration:batch-processing#batch-completed-success
    # @scenario:orchestration:batch-processing#stop-batch-invalid-json
    async def run(self, ebay_items: List[EbayItem]) -> Dict[str, Any]:
        """
        Главная точка входа для batch-обработки.

        Args:
            ebay_items: Список eBay объявлений

        Returns:
            Dict с результатами и статистикой
        """
        start_time = time.time()
        logger.info(f"Orchestrator.run() started with {len(ebay_items)} items")

        try:
            # 1. Дедупликация
            items = await self.session_manager.deduplicate_items(ebay_items)
            if not items:
                logger.info("All items already processed, nothing to do")
                return {"status": "no_new_items", "processed": 0}

            # 2. Создание сессии
            self._session_id = await self.session_manager.create_session(len(items))
            await self.session_manager.init_article_processing(self._session_id, items)

            # 3. Группировка по smart_article
            groups = await self._group_by_smart_article(items)
            if not groups:
                logger.warning("No items with valid smart_article")
                await self.session_manager.complete_session(self._session_id)
                return {"status": "no_valid_articles", "processed": 0}

            # 4. Поэтапная обработка
            await self._run_pipeline(groups)

            # 5. Завершение сессии
            await self.session_manager.complete_session(self._session_id)
            stats = await self.session_manager.get_session_stats(self._session_id)

            elapsed = time.time() - start_time
            logger.info(
                f"Orchestrator.run() completed in {elapsed:.2f}s: {stats}"
            )
            return {"status": "completed", "elapsed_seconds": elapsed, **stats}

        except InvalidAgent2JsonError as e:
            # STOP batch
            logger.error(f"STOP batch: Invalid JSON from Agent 2: {e}")
            if self._session_id:
                await self.session_manager.fail_session(self._session_id, str(e))
            raise

        except Exception as e:
            logger.exception(f"Orchestrator error: {e}")
            if self._session_id:
                await self.session_manager.fail_session(self._session_id, str(e))
            raise

        finally:
            await ConnectionPool.close_all()

    # ========================================
    # Группировка
    # ========================================

    # @scenario:orchestration:batch-processing#group-by-smart-article
    # @scenario:kb-check:fast-reject#smart-article-not-found
    async def _group_by_smart_article(
        self,
        items: List[EbayItem]
    ) -> Dict[str, GroupContext]:
        """
        Группировка eBay items по smart_article.

        Items без smart_article пропускаются с логированием.

        Args:
            items: Список EbayItem

        Returns:
            Dict[smart_article] -> GroupContext
        """
        groups: Dict[str, GroupContext] = {}
        skipped = 0

        for item in items:
            articles = item.get_articles_for_lookup()
            if not articles:
                logger.warning(f"Item {item.number}: no articles, skipping")
                await self.session_manager.mark_error(
                    item.number,
                    ProcessingStage.KB_CHECK,
                    "No articles for lookup"
                )
                skipped += 1
                continue

            # Lookup в Smart таблице
            smart_data = await self._lookup_smart_article(articles)
            if not smart_data:
                logger.warning(f"Item {item.number}: smart_article not found, skipping")
                await self.session_manager.mark_error(
                    item.number,
                    ProcessingStage.KB_CHECK,
                    "smart_article not found in parts_info.smart"
                )
                skipped += 1
                continue

            smart_article = smart_data["smart"]
            item.smart_article = smart_article

            # Добавляем в группу
            if smart_article not in groups:
                groups[smart_article] = GroupContext(
                    smart_article=smart_article,
                    items=[],
                    weight_from_smart=smart_data.get("weight"),
                    volume_from_smart=smart_data.get("volume"),
                )
            groups[smart_article].items.append(item)

        logger.info(
            f"Grouped into {len(groups)} smart_articles, skipped {skipped} items"
        )
        return groups

    # @scenario:kb-check:fast-reject#lookup-smart-article
    async def _lookup_smart_article(
        self,
        articles: List[str]
    ) -> Optional[Dict[str, Any]]:
        """
        Поиск smart_article в Smart таблице.

        SQL: SELECT smart, вес, объем FROM parts_info.smart
             WHERE артикул && ARRAY[...] LIMIT 1

        Args:
            articles: Список артикулов для поиска

        Returns:
            Dict с smart, weight, volume или None
        """
        pool = await get_smart_pool()

        row = await pool.fetchrow(
            """
            SELECT smart, вес, объем
            FROM public.smart
            WHERE артикул && $1::varchar[]
            LIMIT 1
            """,
            articles,
        )

        if row:
            return {
                "smart": row["smart"],
                "weight": float(row["вес"]) if row["вес"] else None,
                "volume": float(row["объем"]) if row["объем"] else None,
            }
        return None

    # ========================================
    # Pipeline
    # ========================================

    # @scenario:orchestration:batch-processing#sequential-stage-processing
    # @scenario:orchestration:batch-processing#group-error-handling
    # @scenario:orchestration:cache-validation#newly-parsed-run-agent1
    async def _run_pipeline(self, groups: Dict[str, GroupContext]) -> None:
        """
        Поэтапная обработка всех групп.

        Args:
            groups: Dict[smart_article] -> GroupContext
        """
        # ЭТАП 1: KB_CHECK — БЕЗ семафора
        logger.info(f"Stage 1: KB_CHECK for {len(groups)} groups")
        await self._run_stage_kb_check(groups)

        # Фильтрация отклонённых
        active_groups = {k: v for k, v in groups.items() if not v.rejected}
        logger.info(f"After KB_CHECK: {len(active_groups)} active groups")

        if not active_groups:
            logger.info("All groups rejected at KB_CHECK stage")
            return

        # ЭТАП 2: AVITO_PARSER — БЕЗ семафора
        logger.info(f"Stage 2: AVITO_PARSER for {len(active_groups)} groups")
        await self._run_stage_avito_parser(active_groups)

        # Фильтрация
        active_groups = {k: v for k, v in active_groups.items() if not v.rejected}

        if not active_groups:
            logger.info("All groups rejected at AVITO_PARSER stage")
            return

        # ЭТАП 3: AGENT_1 — С СЕМАФОРОМ
        # Только группы с newly_parsed > 0 или без данных в KB
        groups_need_agent1 = {
            k: v for k, v in active_groups.items()
            if v.avito_result and (
                v.avito_result.newly_parsed > 0
                or not (v.kb_result and v.kb_result.early_exit)
            )
        }
        if groups_need_agent1:
            logger.info(
                f"Stage 3: AGENT_1 for {len(groups_need_agent1)} groups "
                f"(semaphore={self.config.agent1_semaphore})"
            )
            await self._run_stage_agent_1(groups_need_agent1)

        # Обновить active после Agent 1
        active_groups = {k: v for k, v in active_groups.items() if not v.rejected}

        if not active_groups:
            logger.info("All groups rejected at AGENT_1 stage")
            return

        # ЭТАП 4: WEB_SEARCH — С СЕМАФОРОМ
        # Только группы без web_search_data в KB
        groups_need_websearch = {
            k: v for k, v in active_groups.items()
            if not (v.kb_result and v.kb_result.web_search_data_exist)
        }
        if groups_need_websearch:
            logger.info(
                f"Stage 4: WEB_SEARCH for {len(groups_need_websearch)} groups "
                f"(semaphore={self.config.websearch_semaphore})"
            )
            await self._run_stage_web_search(groups_need_websearch)

        # ЭТАП 5: AGENT_2 — С СЕМАФОРОМ, для КАЖДОГО item
        logger.info(
            f"Stage 5: AGENT_2 for items in {len(active_groups)} groups "
            f"(semaphore={self.config.agent2_semaphore})"
        )
        await self._run_stage_agent_2(active_groups)

    # ========================================
    # Этапы
    # ========================================

    # @scenario:kb-check:fast-reject#check-cached-status
    # @scenario:kb-check:fast-reject#compare-min-rejected-price
    # @scenario:kb-check:early-exit#full-kb-data
    async def _run_stage_kb_check(self, groups: Dict[str, GroupContext]) -> None:
        """
        ЭТАП 1: KB_CHECK — БЕЗ семафора.

        Проверяет:
        - Быстрый отказ по min_rejected_price
        - Early exit если все данные уже в KB
        """
        async def check_group(ctx: GroupContext):
            try:
                max_price = max(item.price for item in ctx.items)
                ctx.kb_result = await self.kb_check.check(ctx.smart_article, max_price)

                if ctx.kb_result.fast_reject:
                    ctx.rejected = True
                    ctx.reject_reason = ctx.kb_result.fast_reject_reason

                    # Помечаем все items как отклонённые
                    for item in ctx.items:
                        await self.session_manager.mark_completed(item.number)
                        await self.session_manager.save_validation_result(
                            ebay_item_id=item.number,
                            smart_article=ctx.smart_article,
                            decision=Decision.REJECT,
                            reject_type=ctx.kb_result.fast_reject_reason,
                            ebay_price=item.price,
                        )
                else:
                    # Обновить статус items
                    for item in ctx.items:
                        await self.session_manager.update_stage(
                            item.number,
                            ProcessingStage.AVITO_PARSER
                        )
                        await self.session_manager.record_stage_history(
                            item.number,
                            ProcessingStage.KB_CHECK,
                            "COMPLETED"
                        )

            except Exception as e:
                ctx.error = str(e)
                logger.error(f"KB_CHECK error for {ctx.smart_article}: {e}")
                for item in ctx.items:
                    await self.session_manager.mark_error(
                        item.number,
                        ProcessingStage.KB_CHECK,
                        str(e)
                    )

        # Параллельно БЕЗ семафора
        await asyncio.gather(*[
            check_group(ctx) for ctx in groups.values()
        ], return_exceptions=True)

    # @scenario:orchestration:cache-validation#no-listings-reject
    async def _run_stage_avito_parser(self, groups: Dict[str, GroupContext]) -> None:
        """
        ЭТАП 2: AVITO_PARSER — БЕЗ семафора.

        Парсит/получает из кэша объявления Avito.
        """
        async def parse_group(ctx: GroupContext):
            try:
                ctx.avito_result = await self.avito_parser.parse(ctx.smart_article)

                # Проверка что есть объявления
                if not ctx.avito_result.listings:
                    ctx.rejected = True
                    ctx.reject_reason = "no_avito_listings"

                    for item in ctx.items:
                        await self.session_manager.mark_completed(item.number)
                        await self.session_manager.save_validation_result(
                            ebay_item_id=item.number,
                            smart_article=ctx.smart_article,
                            decision=Decision.REJECT,
                            reject_type="no_avito_listings",
                            ebay_price=item.price,
                        )
                else:
                    for item in ctx.items:
                        await self.session_manager.update_stage(
                            item.number,
                            ProcessingStage.AGENT_1
                        )
                        await self.session_manager.record_stage_history(
                            item.number,
                            ProcessingStage.AVITO_PARSER,
                            "COMPLETED"
                        )

            except Exception as e:
                ctx.error = str(e)
                logger.error(f"AVITO_PARSER error for {ctx.smart_article}: {e}")
                for item in ctx.items:
                    await self.session_manager.mark_error(
                        item.number,
                        ProcessingStage.AVITO_PARSER,
                        str(e)
                    )

        await asyncio.gather(*[
            parse_group(ctx) for ctx in groups.values()
        ], return_exceptions=True)

    # @scenario:agent1:filter-originals#process-listings
    # @scenario:agent1:filter-originals#insufficient-originals-reject
    async def _run_stage_agent_1(self, groups: Dict[str, GroupContext]) -> None:
        """
        ЭТАП 3: AGENT_1 — С СЕМАФОРОМ.

        Фильтрует оригиналы, определяет эталонные фото.
        """
        async def filter_group(ctx: GroupContext):
            async with self._agent1_semaphore:
                try:
                    listings = ctx.avito_result.listings if ctx.avito_result else []
                    ctx.agent1_result = await self.agent_1.filter(
                        ctx.smart_article,
                        listings
                    )

                    # Проверка статуса
                    if ctx.agent1_result.avito_status != AvitoStatus.OK:
                        ctx.rejected = True
                        ctx.reject_reason = ctx.agent1_result.avito_status

                        for item in ctx.items:
                            await self.session_manager.mark_completed(item.number)
                            await self.session_manager.save_validation_result(
                                ebay_item_id=item.number,
                                smart_article=ctx.smart_article,
                                decision=Decision.REJECT,
                                reject_type=ctx.agent1_result.avito_status,
                                ebay_price=item.price,
                                min_price_avito=float(ctx.agent1_result.min_price_avito_rub),
                            )
                    else:
                        for item in ctx.items:
                            await self.session_manager.update_stage(
                                item.number,
                                ProcessingStage.WEB_SEARCH
                            )
                            await self.session_manager.record_stage_history(
                                item.number,
                                ProcessingStage.AGENT_1,
                                "COMPLETED"
                            )

                except Exception as e:
                    ctx.error = str(e)
                    logger.error(f"AGENT_1 error for {ctx.smart_article}: {e}")
                    for item in ctx.items:
                        await self.session_manager.mark_error(
                            item.number,
                            ProcessingStage.AGENT_1,
                            str(e)
                        )

        await asyncio.gather(*[
            filter_group(ctx) for ctx in groups.values()
        ], return_exceptions=True)

    # @scenario:web-search:data-collection#search-usa-price
    # @scenario:web-search:data-collection#search-weight
    async def _run_stage_web_search(self, groups: Dict[str, GroupContext]) -> None:
        """
        ЭТАП 4: WEB_SEARCH — С СЕМАФОРОМ.

        Поиск цены USA, веса, объёма.
        """
        async def search_group(ctx: GroupContext):
            async with self._websearch_semaphore:
                try:
                    ctx.web_result = await self.web_search.search(ctx.smart_article)

                    for item in ctx.items:
                        await self.session_manager.update_stage(
                            item.number,
                            ProcessingStage.AGENT_2
                        )
                        await self.session_manager.record_stage_history(
                            item.number,
                            ProcessingStage.WEB_SEARCH,
                            "COMPLETED"
                        )

                except Exception as e:
                    ctx.error = str(e)
                    logger.error(f"WEB_SEARCH error for {ctx.smart_article}: {e}")
                    for item in ctx.items:
                        await self.session_manager.mark_error(
                            item.number,
                            ProcessingStage.WEB_SEARCH,
                            str(e)
                        )

        await asyncio.gather(*[
            search_group(ctx) for ctx in groups.values()
        ], return_exceptions=True)

    # @scenario:agent2:final-decision#analyze-item
    # @scenario:orchestration:batch-processing#continue-on-timeout
    async def _run_stage_agent_2(self, groups: Dict[str, GroupContext]) -> None:
        """
        ЭТАП 5: AGENT_2 — С СЕМАФОРОМ, для КАЖДОГО item.

        Финальный анализ и решение.
        """
        async def analyze_item(item: EbayItem, ctx: GroupContext):
            async with self._agent2_semaphore:
                start_time = time.time()
                try:
                    # Подготовка контекста
                    reference_photos = (
                        ctx.agent1_result.reference_photos
                        if ctx.agent1_result
                        else []
                    )

                    economics = {
                        "min_price_avito_rub": (
                            float(ctx.agent1_result.min_price_avito_rub)
                            if ctx.agent1_result
                            else None
                        ),
                        "min_price_usa": (
                            float(ctx.web_result.min_price_usa)
                            if ctx.web_result and ctx.web_result.min_price_usa
                            else None
                        ),
                        "weight_kg": (
                            float(ctx.web_result.weight_kg)
                            if ctx.web_result and ctx.web_result.weight_kg
                            else ctx.weight_from_smart
                        ),
                        "volume_cm3": (
                            float(ctx.web_result.volume_cm3)
                            if ctx.web_result and ctx.web_result.volume_cm3
                            else ctx.volume_from_smart
                        ),
                    }

                    # Анализ
                    result = await asyncio.wait_for(
                        self.agent_2.analyze(
                            item,
                            ctx.smart_article,
                            reference_photos,
                            economics
                        ),
                        timeout=self.config.agent2_timeout
                    )

                    processing_time_ms = int((time.time() - start_time) * 1000)

                    # Сохранение результата
                    await self.session_manager.save_validation_result(
                        ebay_item_id=item.number,
                        smart_article=ctx.smart_article,
                        decision=result.decision,
                        reject_type=result.reject_type,
                        ebay_price=item.price,
                        max_buy_price=result.max_buy_price,
                        min_price_avito=economics.get("min_price_avito_rub"),
                        min_price_usa=economics.get("min_price_usa"),
                        weight_used=economics.get("weight_kg"),
                        reasoning_full=result.reasoning_full,
                        clarify_message=result.clarify_message,
                        seller_id=item.seller_id,
                        seller_name=item.seller,
                        processing_time_ms=processing_time_ms,
                    )

                    await self.session_manager.mark_completed(item.number)
                    await self.session_manager.record_stage_history(
                        item.number,
                        ProcessingStage.AGENT_2,
                        "COMPLETED"
                    )

                    logger.info(
                        f"Item {item.number}: decision={result.decision}, "
                        f"time={processing_time_ms}ms"
                    )

                except InvalidAgent2JsonError:
                    raise  # STOP batch

                except asyncio.TimeoutError:
                    await self.session_manager.mark_error(
                        item.number,
                        ProcessingStage.AGENT_2,
                        f"Timeout after {self.config.agent2_timeout}s"
                    )
                    logger.warning(f"Item {item.number}: Agent 2 timeout")

                except Exception as e:
                    await self.session_manager.mark_error(
                        item.number,
                        ProcessingStage.AGENT_2,
                        str(e)
                    )
                    logger.error(f"AGENT_2 error for item {item.number}: {e}")

        # Собираем все items из всех групп
        tasks = []
        for ctx in groups.values():
            for item in ctx.items:
                if not ctx.rejected:
                    tasks.append(analyze_item(item, ctx))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ========================================
    # Восстановление
    # ========================================

    # @scenario:orchestration:batch-processing#resume-after-restart
    async def resume(self) -> Dict[str, Any]:
        """
        Продолжение обработки с места остановки.

        Ищет незавершённую сессию и возвращает информацию о pending items.

        Returns:
            Dict с информацией о сессии и pending items по этапам
        """
        session_id = await self.session_manager.find_running_session()
        if not session_id:
            logger.info("No running session to resume")
            return {"status": "nothing_to_resume"}

        logger.info(f"Resuming session {session_id}")
        self._session_id = session_id

        pending = await self.session_manager.get_pending_items(session_id)
        if not pending:
            logger.info("No pending items to resume")
            await self.session_manager.complete_session(session_id)
            return {"status": "session_completed", "session_id": session_id}

        # Группируем pending items по current_stage
        stage_groups: Dict[str, List[str]] = {}
        for item_info in pending:
            stage = item_info['current_stage']
            ebay_id = item_info['ebay_item_id']
            if stage not in stage_groups:
                stage_groups[stage] = []
            stage_groups[stage].append(ebay_id)

        logger.info(f"Resume: {len(pending)} items across stages: {list(stage_groups.keys())}")

        # NOTE: Для полной реализации resume нужно:
        # 1. Загрузить EbayItem из внешнего источника (eBay API/DB) по ebay_item_id
        # 2. Пересоздать GroupContext для каждой группы smart_article
        # 3. Продолжить pipeline с соответствующего этапа
        #
        # Текущая реализация возвращает информацию о pending items,
        # что позволяет оператору принять решение о продолжении

        return {
            "status": "resume_info",
            "session_id": session_id,
            "pending_count": len(pending),
            "stages": {stage: len(ids) for stage, ids in stage_groups.items()},
            "pending_items": stage_groups,
            "note": "Full resume requires EbayItem source integration"
        }
