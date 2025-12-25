"""
Orchestrator — центральный контроллер системы валидации.

Batch обрабатывается ПОЭТАПНО:
1. ВСЕ группы → KB Check (параллельно)
2. ВСЕ группы → Avito Parser (параллельно)
3. ВСЕ группы → Agent 1 (параллельно, семафор=3)
4. ВСЕ группы → Web Search (параллельно, семафор=5)
5. КАЖДЫЙ item → Agent 2 (параллельно, семафор=2)
"""
import asyncio
import json
import structlog
from decimal import Decimal
from typing import Optional, Union
from pathlib import Path
from datetime import datetime

from collections import defaultdict

from ..config import config, Config
from ..models import (
    EbayListing,
    ArticleGroup,
    ValidationDecision,
    RejectType,
    RoutingDecision,
    Agent1Result,
)
from ..stages import (
    MockKBCheck,
    AvitoParser,
    MockAvitoParser,
    Agent1,
    MockAgent1,
    MockWebSearch,
    MockAgent2,
)
from ..stages.results_storage import MockResultsStorage
from ..stages.avito_data_scrape.local import DeploymentController, Controller as AvitoController
from .session import SessionManager
from .ebay_input import EbayInputProcessor

logger = structlog.get_logger(__name__)


class Orchestrator:
    """
    Центральный контроллер batch-обработки eBay объявлений.
    """

    def __init__(
        self,
        session_manager: Optional[SessionManager] = None,
        kb_check: Optional[MockKBCheck] = None,
        avito_parser: Optional[Union[AvitoParser, MockAvitoParser]] = None,
        agent_1: Optional[Union[Agent1, MockAgent1]] = None,
        web_search: Optional[MockWebSearch] = None,
        agent_2: Optional[MockAgent2] = None,
        use_real_avito_parser: bool = False,
        use_real_agent1: bool = False,
        db_pool=None,
        custom_config: Optional[Config] = None,
    ):
        # Используем переданный config или глобальный
        self._config = custom_config or config

        self.session_manager = session_manager or SessionManager()
        self.input_processor = EbayInputProcessor()
        self.db_pool = db_pool

        # Stages
        self.kb_check = kb_check or MockKBCheck()

        # Avito Parser: реальный или mock
        if avito_parser is not None:
            self.avito_parser = avito_parser
        elif use_real_avito_parser:
            self.avito_parser = AvitoParser()
        else:
            self.avito_parser = MockAvitoParser()

        # Agent 1: реальный или mock
        if agent_1 is not None:
            self.agent_1 = agent_1
        elif use_real_agent1 and db_pool is not None:
            self.agent_1 = Agent1(self._config, db_pool)
        else:
            self.agent_1 = MockAgent1()

        self.web_search = web_search or MockWebSearch()
        self.agent_2 = agent_2 or MockAgent2()
        self.results_storage = MockResultsStorage(self.session_manager)

        # Семафоры для ограничения параллелизма
        self._agent1_sem = asyncio.Semaphore(self._config.AGENT1_SEMAPHORE)
        self._agent2_sem = asyncio.Semaphore(self._config.AGENT2_SEMAPHORE)
        self._websearch_sem = asyncio.Semaphore(self._config.WEBSEARCH_SEMAPHORE)

        # Автодеплой воркеров
        self._deployment_controller: Optional[DeploymentController] = None

    # ========== START ==========

    async def process_batch(self, listings: list[EbayListing]) -> int:
        """
        Главная точка входа batch-обработки.

        @alg: orchestrator/start
        """
        logger.info("batch_start", total_listings=len(listings))

        # Пустой batch
        if not listings:
            session_id = await self.session_manager.create_session(total_items=0)
            await self.session_manager.finalize_session(session_id, success=True)
            return session_id

        # Init session
        groups = await self._init_session(listings)
        total_items = sum(len(g.items) for g in groups)
        session_id = await self.session_manager.create_session(total_items=total_items)

        try:
            # ===== ЭТАП 1: KB CHECK с маршрутизацией =====
            routed = await self._stage_kb_check(session_id, groups)

            # Обработка REJECT групп
            reject_groups = routed.get(RoutingDecision.REJECT, [])
            for group in reject_groups:
                reject_type = "price"  # default
                if group.routing_decision == RoutingDecision.REJECT:
                    reject_type = RejectType.PRICE_TOO_HIGH
                await self._reject_group(session_id, group, reject_type)

            # EARLY_EXIT_AGENT2 — пропускаем Avito, Agent 1, Web Search
            early_exit_groups = routed.get(RoutingDecision.EARLY_EXIT_AGENT2, [])

            # NEED_WEB_SEARCH — пропускаем Avito, Agent 1
            need_web_search_groups = routed.get(RoutingDecision.NEED_WEB_SEARCH, [])

            # NEED_AVITO — стандартный flow
            need_avito_groups = routed.get(RoutingDecision.NEED_AVITO, [])

            # ===== ЭТАП 2: AVITO PARSER (только для NEED_AVITO) =====
            if need_avito_groups:
                # Деплоим воркеры только для реального AvitoParser (не mock)
                if isinstance(self.avito_parser, AvitoParser):
                    if not await self._ensure_workers_deployed():
                        raise RuntimeError("Failed to deploy workers")
                need_avito_groups = await self._stage_avito_parser(session_id, need_avito_groups)

            # ===== ЭТАП 3: AGENT 1 (только для NEED_AVITO) =====
            if need_avito_groups:
                need_avito_groups = await self._stage_agent_1(session_id, need_avito_groups)

            # ===== ЭТАП 4: WEB SEARCH (NEED_AVITO + NEED_WEB_SEARCH) =====
            web_search_groups = need_avito_groups + need_web_search_groups
            if web_search_groups:
                web_search_groups = await self._stage_web_search(session_id, web_search_groups)

            # ===== ЭТАП 5: AGENT 2 (все группы после обработки) =====
            agent2_groups = web_search_groups + early_exit_groups
            if agent2_groups:
                await self._stage_agent_2(session_id, agent2_groups)

            # Останавливаем воркеры после завершения
            await self._stop_workers()

            # Успех
            await self._exit_batch_completed(session_id)

        except Exception as e:
            logger.exception("batch_failed", session_id=session_id, error=str(e))
            # Останавливаем воркеры при ошибке
            await self._stop_workers()
            await self._exit_batch_failed(session_id)
            raise

        return session_id

    # ========== INIT ==========

    async def _init_session(self, listings: list[EbayListing]) -> list[ArticleGroup]:
        """Подготовка listings: дедупликация и группировка."""
        groups = self.input_processor.process(listings)
        logger.info("session_initialized", groups=len(groups))
        return groups

    # ========== STAGE 1: KB CHECK ==========

    async def _stage_kb_check(
        self, session_id: int, groups: list[ArticleGroup]
    ) -> dict[RoutingDecision, list[ArticleGroup]]:
        """
        Этап 1: KB Check для ВСЕХ групп с маршрутизацией.

        @alg: orchestrator/process-stage-kb-check

        Returns:
            dict: routing_decision → список групп
        """
        logger.info("stage_kb_check_start", groups=len(groups))

        routed: dict[RoutingDecision, list[ArticleGroup]] = defaultdict(list)

        # ШАГ 1: Пакетная загрузка данных
        smart_articles = [g.smart for g in groups]
        batch_data = await self.kb_check.load_batch_data(smart_articles)

        # ШАГ 2: Проверка каждой группы
        async def process_one(group: ArticleGroup) -> tuple[ArticleGroup, RoutingDecision]:
            """Обработка одной группы. Возвращает (group, routing)."""
            data = batch_data.get(group.smart)
            result = await self.kb_check.check(group, data)

            # Обновляем группу данными из KB
            group.avito_status = result.avito_status
            group.original_count = result.original_count
            group.min_price_avito = result.min_price_avito
            group.weight = result.weight
            group.reference_photos_exist = result.reference_photos_exist
            group.routing_decision = result.routing_decision

            return group, result.routing_decision or RoutingDecision.NEED_AVITO

        results = await asyncio.gather(
            *[process_one(g) for g in groups],
            return_exceptions=True,
        )

        # Группируем по routing
        for r in results:
            if isinstance(r, Exception):
                logger.exception("kb_check_failed", error=str(r))
            else:
                group, routing = r
                routed[routing].append(group)

        logger.info(
            "stage_kb_check_complete",
            reject=len(routed.get(RoutingDecision.REJECT, [])),
            early_exit=len(routed.get(RoutingDecision.EARLY_EXIT_AGENT2, [])),
            need_web_search=len(routed.get(RoutingDecision.NEED_WEB_SEARCH, [])),
            need_avito=len(routed.get(RoutingDecision.NEED_AVITO, [])),
        )

        return routed

    # ========== STAGE 2: AVITO PARSER ==========

    async def _stage_avito_parser(
        self, session_id: int, groups: list[ArticleGroup]
    ) -> list[ArticleGroup]:
        """
        Этап 2: Avito Parser для ВСЕХ групп ПОСЛЕДОВАТЕЛЬНО.

        ВАЖНО: Группы обрабатываются последовательно (не параллельно),
        чтобы избежать конфликта нескольких progress bar на одной позиции.

        Pre-filtering: использует минимальную цену eBay из группы для
        фильтрации объявлений Avito ДО парсинга.

        После этого этапа решается: нужен Agent 1 или используем кэш.

        @alg: orchestrator/process-stage-avito-parser
        """
        from tqdm import tqdm

        logger.info("stage_avito_parser_start", groups=len(groups))

        # Progress bar включаем только для реального AvitoParser
        use_progress = isinstance(self.avito_parser, AvitoParser)

        kept = []

        # ОДИН progress bar для всех групп (последовательная обработка)
        pbar = None
        if use_progress and len(groups) > 1:
            pbar = tqdm(
                total=len(groups),
                desc="Avito Parser",
                unit="groups",
                position=0,
                leave=True,
            )

        for group in groups:
            try:
                # Вычисляем минимальную eBay цену для pre-filtering
                min_ebay_price = min(item.price for item in group.items)

                result = await self.avito_parser.parse(
                    group,
                    min_ebay_price=min_ebay_price,
                    margin_percent=config.MARGIN_PERCENT,
                    margin_min=config.MARGIN_MIN_USD,
                    enable_progress_bar=False,  # НЕ создаём вложенные pbar
                    log_callback=tqdm.write if pbar else None,
                )

                group.avito_listings = result.listings
                group._newly_parsed = result.newly_parsed
                kept.append(group)

                if pbar:
                    pbar.update(1)
                    pbar.set_postfix(
                        newly=result.newly_parsed,
                        cache=result.from_cache,
                    )

            except Exception as e:
                logger.exception("avito_parser_failed", smart=group.smart, error=str(e))

        if pbar:
            pbar.close()

        logger.info("stage_avito_parser_complete", kept=len(kept))
        return kept

    # ========== STAGE 3: AGENT 1 ==========

    async def _stage_agent_1(
        self, session_id: int, groups: list[ArticleGroup]
    ) -> list[ArticleGroup]:
        """
        Этап 3: Agent 1 для групп где newly_parsed > 0.

        Группы с newly_parsed = 0 проверяются через check-cache-valid.

        @alg: orchestrator/process-stage-agent-1
        """
        from tqdm import tqdm
        from datetime import datetime

        logger.info("stage_agent_1_start", groups=len(groups))

        # Разделитель этапов
        print("─" * 60)

        # Progress bar для групп (только если > 1)
        pbar = None
        if len(groups) > 1:
            pbar = tqdm(
                total=len(groups),
                desc="Agent1",
                unit="groups",
                position=0,
                leave=True,
            )

        kept = []

        async def process_one(group: ArticleGroup) -> tuple[ArticleGroup, bool, str]:
            """Возвращает (group, keep, reason). БЕЗ обновления progress bar!"""
            newly_parsed = getattr(group, "_newly_parsed", 0)

            # Decision: check-need-agent1
            if newly_parsed > 0:
                # Лог: API запрос
                timestamp = datetime.now().strftime("%H:%M:%S")
                photos_count = len(getattr(group, 'avito_listings', []))
                if pbar:
                    tqdm.write(f"[{timestamp}] [AGENT1] {group.smart}: API request ({photos_count} photos)...")
                else:
                    logger.info(f"agent1_api_request", smart_article=group.smart, photos=photos_count)

                # Нужен Agent 1
                async with self._agent1_sem:
                    result = await self.agent_1.filter_originals(group)
                    group.original_count = result.original_count
                    group.reference_photos = result.reference_photos
                    group.min_price_avito_rub = result.min_price_avito_rub

                    # Лог: результат
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    min_price = result.min_price_avito_rub or 0
                    if pbar:
                        tqdm.write(f"[{timestamp}] [AGENT1] {group.smart}: {result.original_count} originals, min={min_price} RUB")
                    else:
                        logger.info(f"agent1_result", smart_article=group.smart, originals=result.original_count)

                    # === ВРЕМЕННО: сохранение результатов Agent 1 в JSON ===
                    self._save_agent1_results(group, result)
            else:
                # Decision: check-cache-valid
                cache_route = self._check_cache_valid(group)
                if cache_route != "continue":
                    return group, False, cache_route

            # Decision: check-original-count
            if group.original_count < config.MIN_ORIGINAL_COUNT:
                return group, False, RejectType.INSUFFICIENT_ORIGINALS

            return group, True, "ok"

        results = await asyncio.gather(
            *[process_one(g) for g in groups],
            return_exceptions=True,
        )

        # Обновление progress bar ПОСЛЕ gather (атомарно, без race condition)
        for r in results:
            if isinstance(r, Exception):
                logger.exception("agent_1_failed", error=str(r))
                if pbar:
                    pbar.update(1)  # Считаем даже ошибки
                continue

            group, keep, reason = r
            if pbar:
                pbar.update(1)  # Обновляем ЗДЕСЬ, не в корутине
            if keep:
                kept.append(group)
            else:
                # REJECT всей группы
                await self._reject_group(session_id, group, reason)

        # Закрытие progress bar и финальный отчёт
        if pbar:
            pbar.close()
            timestamp = datetime.now().strftime("%H:%M:%S")
            tqdm.write(f"[{timestamp}] [AGENT1] Complete: {len(groups)} groups")
            tqdm.write(f"  Kept: {len(kept)}")
            tqdm.write(f"  Rejected: {len(groups) - len(kept)}")

        logger.info("stage_agent_1_complete", kept=len(kept))
        return kept

    # ========== STAGE 4: WEB SEARCH ==========

    async def _stage_web_search(
        self, session_id: int, groups: list[ArticleGroup]
    ) -> list[ArticleGroup]:
        """
        Этап 4: Web Search для групп без web_search_data.

        @alg: orchestrator/process-stage-web-search
        """
        logger.info("stage_web_search_start", groups=len(groups))

        kept = []

        async def process_one(group: ArticleGroup) -> tuple[ArticleGroup, bool, str]:
            # Decision: check-web-search-data
            if group.web_search_data is None:
                async with self._websearch_sem:
                    result = await self.web_search.search(group)
                    group.min_price_usa = result.min_price_usa
                    group.web_search_data = {
                        "min_price_usa": float(result.min_price_usa) if result.min_price_usa else None,
                        "weight": result.weight,
                    }

            return group, True, "ok"

        results = await asyncio.gather(
            *[process_one(g) for g in groups],
            return_exceptions=True,
        )

        for r in results:
            if isinstance(r, Exception):
                logger.exception("web_search_failed", error=str(r))
                continue

            group, keep, reason = r
            kept.append(group)

        logger.info("stage_web_search_complete", kept=len(kept))
        return kept

    # ========== STAGE 5: AGENT 2 (per item) ==========

    async def _stage_agent_2(
        self, session_id: int, groups: list[ArticleGroup]
    ) -> None:
        """
        Этап 5: Agent 2 для КАЖДОГО item отдельно.

        @alg: orchestrator/process-stage-agent-2
        """
        # Собираем все items со своими группами
        items_with_groups = [
            (item, group)
            for group in groups
            for item in group.items
        ]

        logger.info("stage_agent_2_start", items=len(items_with_groups))

        async def process_item(item: EbayListing, group: ArticleGroup) -> None:
            # Decision: calc-point-2
            if not self._calc_point_2(item, group):
                await self._reject_item(session_id, item, RejectType.PRICE_TOO_HIGH)
                await self._finalize_item(session_id)
                return

            # Decision: calc-point-3
            if not self._calc_point_3(item, group):
                await self._reject_item(session_id, item, RejectType.USA_CHEAPER)
                await self._finalize_item(session_id)
                return

            # Agent 2
            async with self._agent2_sem:
                decision = await self.agent_2.analyze(item, group)

            # Handle decision
            await self._handle_decision(session_id, item, decision)
            await self._finalize_item(session_id)

        await asyncio.gather(
            *[process_item(item, group) for item, group in items_with_groups],
            return_exceptions=True,
        )

        logger.info("stage_agent_2_complete")

    # ========== ВРЕМЕННО: СОХРАНЕНИЕ РЕЗУЛЬТАТОВ AGENT 1 ==========

    def _save_agent1_results(self, group: "ArticleGroup", result: "Agent1Result") -> None:
        """
        ВРЕМЕННО: Сохраняет результаты Agent 1 в JSON файл для отладки.

        Файл: src/test_data/agent1_results.json
        """
        try:
            # Путь к файлу результатов
            results_file = Path(__file__).parent.parent / "test_data" / "agent1_results.json"

            # Загружаем существующие результаты или создаём новые
            if results_file.exists():
                with open(results_file, 'r', encoding='utf-8') as f:
                    all_results = json.load(f)
            else:
                all_results = {"results": [], "updated_at": None}

            # Формируем результат для текущей группы
            group_result = {
                "smart_article": group.smart,
                "timestamp": datetime.now().isoformat(),
                "original_count": result.original_count,
                "min_price_avito_rub": str(result.min_price_avito_rub) if result.min_price_avito_rub else None,
                "reference_photos_count": len(result.reference_photos),
                "avito_listings_count": len(group.avito_listings) if group.avito_listings else 0,
                "ebay_items_count": len(group.items),
            }

            # Добавляем в список
            all_results["results"].append(group_result)
            all_results["updated_at"] = datetime.now().isoformat()

            # Сохраняем
            with open(results_file, 'w', encoding='utf-8') as f:
                json.dump(all_results, f, ensure_ascii=False, indent=2)

            logger.info(
                "agent1_results_saved_to_json",
                smart_article=group.smart,
                original_count=result.original_count,
                file=str(results_file),
            )
        except Exception as e:
            logger.warning("agent1_results_save_failed", error=str(e))

    # ========== DECISION NODES ==========

    def _check_cache_valid(self, group: ArticleGroup) -> str:
        """
        @alg: orchestrator/check-cache-valid
        """
        if group.avito_status is None:
            return RejectType.NO_AVITO_DATA

        if group.avito_status != "ok" or group.original_count < config.MIN_ORIGINAL_COUNT:
            return RejectType.CACHED_INSUFFICIENT

        return "continue"

    def _calc_point_2(self, item: EbayListing, group: ArticleGroup) -> bool:
        """
        @alg: orchestrator/calc-point-2
        """
        if group.max_buy_price is None:
            return False
        return item.price <= group.max_buy_price

    def _calc_point_3(self, item: EbayListing, group: ArticleGroup) -> bool:
        """
        @alg: orchestrator/calc-point-3
        """
        if group.min_price_usa is None:
            return True  # Пропускаем сравнение
        return item.price < group.min_price_usa

    # ========== REJECT ==========

    async def _reject_group(
        self, session_id: int, group: ArticleGroup, reject_type: str
    ) -> None:
        """REJECT всей группы."""
        logger.info("group_rejected", smart=group.smart, reject_type=reject_type)
        for item in group.items:
            await self._reject_item(session_id, item, reject_type)
            await self._finalize_item(session_id)

    async def _reject_item(
        self, session_id: int, item: EbayListing, reject_type: str
    ) -> None:
        """REJECT одного item."""
        await self.results_storage.save_reject(
            session_id=session_id,
            item=item,
            reject_type=reject_type,
        )

    # ========== HANDLE DECISION ==========

    async def _handle_decision(
        self, session_id: int, item: EbayListing, decision: ValidationDecision
    ) -> None:
        """Делегирует сохранение в results_storage."""
        await self.results_storage.save(session_id=session_id, item=item, decision=decision)

    # ========== FINALIZE ==========

    async def _finalize_item(self, session_id: int) -> None:
        """Делегирует в session_manager."""
        await self.session_manager.increment_processed(session_id)

    async def _exit_batch_completed(self, session_id: int) -> None:
        """Делегирует в session_manager."""
        await self.session_manager.finalize_session(session_id, success=True)
        logger.info("batch_completed", session_id=session_id)

    async def _exit_batch_failed(self, session_id: int) -> None:
        """Делегирует в session_manager."""
        await self.session_manager.finalize_session(session_id, success=False)
        logger.error("batch_failed", session_id=session_id)

    # ========== WORKER DEPLOYMENT ==========

    async def _ensure_workers_deployed(self) -> bool:
        """
        Деплой воркеров на серверы если ещё не сделано.

        Включает загрузку прокси в БД перед деплоем.

        Returns:
            True если деплой успешен, False если нет
        """
        if self._deployment_controller is not None:
            return True  # Уже задеплоено

        logger.info("deploying_workers")

        # Определяем пути относительно модуля
        base_path = Path(__file__).parent.parent / "stages" / "avito_data_scrape"

        # Загрузка прокси в БД (полная замена — сбрасывает зависшие прокси)
        proxies_path = base_path / "proxies.txt"
        if proxies_path.exists():
            try:
                avito_controller = AvitoController()
                loaded_count = await avito_controller.load_proxies(str(proxies_path))
                await avito_controller.close()
                logger.info("proxies_loaded", count=loaded_count, path=str(proxies_path))
            except Exception as e:
                logger.error("proxies_load_failed", error=str(e), path=str(proxies_path))
                return False
        else:
            logger.error("proxies_file_not_found", path=str(proxies_path))
            return False

        self._deployment_controller = DeploymentController(
            servers_yaml_path=str(base_path / "servers.yaml"),
            env_path=str(base_path / ".env"),
            local_container_path=str(base_path / "container"),
            remote_path="/root/avito-scraper",
        )

        self._deployment_controller.load_config()
        results = await self._deployment_controller.deploy()

        success_count = sum(1 for r in results if r.success)
        if success_count == 0:
            logger.error("workers_deploy_failed", results=[r.__dict__ for r in results])
            return False

        logger.info("workers_deployed", success=success_count, total=len(results))
        return True

    async def _stop_workers(self) -> None:
        """Остановить воркеры на серверах."""
        if self._deployment_controller is None:
            return

        try:
            await self._deployment_controller.stop_servers()
            logger.info("workers_stopped")
        except Exception as e:
            logger.warning("workers_stop_failed", error=str(e))
        finally:
            self._deployment_controller = None
