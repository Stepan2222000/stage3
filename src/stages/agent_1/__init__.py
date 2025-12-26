"""
Agent 1 — классификация объявлений Avito на оригиналы и подделки.

Использует модель Qwen2.5-VL-7B через SiliconFlow API.

@alg: agent-1/start
"""
import json
from decimal import Decimal
from typing import TYPE_CHECKING, Dict, List, Optional, Any

import structlog
from pydantic import ValidationError

from .schema import Agent1Response, ListingResult, ModelResponseError
from .model import SiliconFlowClient, ResponseTruncatedError
from .prompt import build_messages
from .utils import prepare_images, get_image_by_order
from .dedup import (
    deduplicate_by_hash,
    apply_visual_duplicates,
    deduplicate_by_seller,
    count_unique_originals,
)
from ..currency import convert_price_rub_to_usd
from ...models import Agent1Result, ReferencePhoto

if TYPE_CHECKING:
    import asyncpg
    from ...config import Config
    from ...models import ArticleGroup

log = structlog.get_logger(__name__)


class Agent1:
    """
    Agent 1 — фильтрация объявлений Avito.

    Классифицирует объявления как OEM (оригинал) или FAKE (подделка),
    выполняет 4-уровневую дедупликацию, выбирает эталонные фото.

    @alg: agent-1/start
    """

    def __init__(self, config: "Config", db_pool: "asyncpg.Pool"):
        self.config = config
        self.db = db_pool
        self.client = SiliconFlowClient(config)

    async def filter_originals(self, group: "ArticleGroup") -> Agent1Result:
        """
        Фильтрация оригиналов в группе.

        Args:
            group: ArticleGroup с объявлениями Avito

        Returns:
            Agent1Result с original_count, reference_photos, min_price_avito_rub
        """
        smart_article = group.smart

        log.info("agent1_start", smart_article=smart_article)

        # Получаем listings от Avito Parser
        # Они приходят через AvitoParserResult, который сохранён в group
        listings = self._get_listings_from_group(group)

        if not listings:
            log.warning("agent1_no_listings", smart_article=smart_article)
            return Agent1Result(
                original_count=0,
                reference_photos=[],
                min_price_avito_rub=None,
            )

        # 1. Подготовка изображений
        prepared, no_photo_listings = prepare_images(listings, self.config)

        # Объявления без фото — автоматически FAKE
        classification: Dict[str, ListingResult] = {}
        for listing in no_photo_listings:
            classification[listing.avito_item_id] = ListingResult(
                avito_item_id=listing.avito_item_id,
                is_original=False,
                is_new=False,
                reason="невозможно проверить без фото",
                duplicate_of=None,
            )

        if not prepared:
            log.warning("agent1_no_photos", smart_article=smart_article)
            return Agent1Result(
                original_count=0,
                reference_photos=[],
                min_price_avito_rub=None,
            )

        # 2. Дедупликация по хешу (уровень 1) — ДО модели
        unique_listings = [item["_listing"] for item in prepared]
        unique_listings, hash_groups = deduplicate_by_hash(unique_listings)

        # Пересоздаём prepared для уникальных
        prepared = [
            item for item in prepared
            if item["_listing"] in unique_listings
        ]

        # Проверка: если после дедупликации ничего не осталось
        if not prepared:
            log.warning(
                "agent1_all_duplicates",
                smart_article=smart_article,
                hash_groups_count=len(hash_groups),
            )
            return Agent1Result(
                original_count=0,
                reference_photos=[],
                min_price_avito_rub=None,
            )

        # 3. Вызов модели
        try:
            messages = build_messages(prepared)
            raw_response = await self.client.classify(messages)

            # 4. Парсинг ответа
            response = self._parse_response(raw_response, prepared)

        except ResponseTruncatedError as e:
            log.error(
                "agent1_response_truncated",
                smart_article=smart_article,
                error=str(e),
            )
            await self._save_error(smart_article, str(e), e.raw_response)
            return Agent1Result(
                original_count=0,
                reference_photos=[],
                min_price_avito_rub=None,
            )

        except ModelResponseError as e:
            log.error(
                "agent1_model_error",
                smart_article=smart_article,
                error=str(e),
            )
            await self._save_error(smart_article, str(e), e.raw_response)
            return Agent1Result(
                original_count=0,
                reference_photos=[],
                min_price_avito_rub=None,
            )

        # 5. Классификация объявлений
        received_ids = set()
        for lr in response.listings:
            classification[lr.avito_item_id] = lr
            received_ids.add(lr.avito_item_id)

        # Логируем пропущенные объявления (модель не вернула)
        expected_ids = {item["avito_item_id"] for item in prepared}
        missing_ids = expected_ids - received_ids
        if missing_ids:
            log.warning(
                "agent1_missing_listings",
                smart_article=smart_article,
                missing_count=len(missing_ids),
                missing_ids=list(missing_ids)[:10],  # Первые 10 для отладки
            )

        # 6. Визуальная дедупликация (уровень 2) + по продавцу (уровень 3)
        visual_duplicates = apply_visual_duplicates(response)
        seller_groups = deduplicate_by_seller(unique_listings, classification)

        # 7. Собираем все ID дубликатов для единообразного исключения
        all_duplicates: set[str] = set()
        # hash-дубликаты
        for duplicates in hash_groups.values():
            all_duplicates.update(duplicates)
        # визуальные дубликаты
        all_duplicates.update(visual_duplicates.keys())
        # seller-дубликаты
        for duplicates in seller_groups.values():
            all_duplicates.update(duplicates)

        # 8. Подсчёт уникальных оригиналов
        original_count = count_unique_originals(
            classification,
            hash_groups,
            visual_duplicates,
            seller_groups,
        )

        # 9. Вычисление min_price (ПРОГРАММНО) — исключаем дубликаты
        min_price_rub = self._calc_min_price(
            unique_listings, classification, all_duplicates
        )

        # 10. Выбор эталонных фото
        reference_photos = self._select_reference_photos(
            response, unique_listings
        )

        # 10. Сохранение результатов в БД
        await self._save_results(
            smart_article=smart_article,
            original_count=original_count,
            min_price_rub=min_price_rub,
            reference_photos=reference_photos,
            raw_response=raw_response if self.config.AGENT1_SAVE_RAW_RESPONSE else None,
            incomplete=len(response.listings) < len(prepared),
        )

        log.info(
            "agent1_done",
            smart_article=smart_article,
            original_count=original_count,
            min_price_rub=float(min_price_rub) if min_price_rub else None,
            reference_photos_count=len(reference_photos),
        )

        return Agent1Result(
            original_count=original_count,
            reference_photos=reference_photos,
            min_price_avito_rub=min_price_rub,
        )

    def _get_listings_from_group(self, group: "ArticleGroup") -> List[Any]:
        """Извлекает listings из группы."""
        # Listings приходят от AvitoParser через orchestrator
        if hasattr(group, "avito_listings"):
            return group.avito_listings
        return []

    def _parse_response(
        self,
        raw_response: str,
        prepared: List[dict],
    ) -> Agent1Response:
        """
        Парсит и валидирует JSON ответ модели.

        @alg: agent-1/parse-response
        """
        try:
            # =================================================================
            # Очистка markdown-обёртки от модели Qwen
            # Формат ответа модели: ```json\n{"listings":...}\n```
            # Несмотря на инструкцию в промпте "без markdown", модель
            # всё равно оборачивает JSON в markdown code block
            # =================================================================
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
            response = Agent1Response.model_validate(data)

            # Проверяем на частичный ответ
            if len(response.listings) < len(prepared):
                log.warning(
                    "agent1_incomplete_response",
                    expected=len(prepared),
                    received=len(response.listings),
                )

            return response

        except json.JSONDecodeError as e:
            raise ModelResponseError(
                f"Invalid JSON: {e}",
                raw_response=raw_response,
            )
        except ValidationError as e:
            raise ModelResponseError(
                f"Pydantic validation error: {e}",
                raw_response=raw_response,
            )

    def _calc_min_price(
        self,
        listings: List[Any],
        classification: Dict[str, ListingResult],
        all_duplicates: set[str],
    ) -> Optional[Decimal]:
        """
        Вычисляет минимальную цену из УНИКАЛЬНЫХ оригиналов.

        Исключает дубликаты (hash, visual, seller) из расчёта,
        чтобы min_price соответствовала тем же объявлениям,
        что учитываются в original_count.

        Если config.AGENT1_TOP_CHEAPEST задан — берёт только N самых
        дешёвых объявлений для расчёта min_price.

        @alg: agent-1/calc-min-price
        """
        prices = []
        for listing in listings:
            avito_id = listing.avito_item_id
            # Исключаем дубликаты из расчёта min_price
            if avito_id in all_duplicates:
                continue
            if avito_id in classification and classification[avito_id].is_original:
                if listing.price is not None:
                    prices.append(listing.price)

        if not prices:
            return None

        # Фильтрация топ N самых дешёвых (если задано)
        top_n = self.config.AGENT1_TOP_CHEAPEST
        if top_n is not None and len(prices) > top_n:
            original_count = len(prices)
            # Сортируем по возрастанию и берём N самых дешёвых
            prices = sorted(prices)[:top_n]
            log.info(
                "top_cheapest_filter_applied",
                top_n=top_n,
                original_count=original_count,
                filtered_count=len(prices),
            )

        return Decimal(str(min(prices)))

    def _select_reference_photos(
        self,
        response: Agent1Response,
        listings: List[Any],
    ) -> List[ReferencePhoto]:
        """
        Выбирает эталонные фото по ответу модели.

        @alg: agent-1/select-reference-photos
        """
        # Создаём маппинг avito_item_id -> listing
        listing_map = {l.avito_item_id: l for l in listings}

        reference_photos = []
        for ref in response.reference_photos:
            listing = listing_map.get(ref.avito_item_id)
            if not listing:
                log.warning(
                    "agent1_reference_photo_not_found",
                    avito_item_id=ref.avito_item_id,
                )
                continue

            image_data = get_image_by_order(listing, ref.image_order)
            if not image_data:
                log.warning(
                    "agent1_reference_image_not_found",
                    avito_item_id=ref.avito_item_id,
                    image_order=ref.image_order,
                )
                continue

            reference_photos.append(ReferencePhoto(
                photo_index=len(reference_photos),
                photo_data=image_data,
            ))

            if len(reference_photos) >= self.config.AGENT1_MAX_REFERENCE_PHOTOS:
                break

        # Проверка на минимум эталонных фото
        if len(reference_photos) < self.config.AGENT1_MIN_REFERENCE_PHOTOS:
            log.warning(
                "agent1_few_reference_photos",
                count=len(reference_photos),
                min_required=self.config.AGENT1_MIN_REFERENCE_PHOTOS,
            )

        return reference_photos

    async def _save_results(
        self,
        smart_article: str,
        original_count: int,
        min_price_rub: Optional[Decimal],
        reference_photos: List[ReferencePhoto],
        raw_response: Optional[str],
        incomplete: bool,
    ) -> None:
        """
        Сохраняет результаты Agent 1 в БД.

        @alg: agent-1/save-results
        """
        # Конвертация RUB → USD
        min_price_usd = await convert_price_rub_to_usd(min_price_rub)

        # Определяем статус
        avito_status = (
            "ok" if original_count >= self.config.MIN_ORIGINAL_COUNT
            else "insufficient_originals"
        )

        async with self.db.acquire() as conn:
            async with conn.transaction():
                # UPDATE smart_article_status
                await conn.execute("""
                    INSERT INTO smart_article_status (
                        smart_article, min_price_avito_usd, original_count,
                        avito_status, reference_photos_exist,
                        incomplete_response, raw_response
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                    ON CONFLICT (smart_article) DO UPDATE SET
                        min_price_avito_usd = EXCLUDED.min_price_avito_usd,
                        original_count = EXCLUDED.original_count,
                        avito_status = EXCLUDED.avito_status,
                        reference_photos_exist = EXCLUDED.reference_photos_exist,
                        incomplete_response = EXCLUDED.incomplete_response,
                        raw_response = EXCLUDED.raw_response,
                        updated_at = NOW()
                """, smart_article, min_price_usd, original_count,
                    avito_status, len(reference_photos) > 0,
                    incomplete, raw_response)

                # DELETE + INSERT reference_photos_data
                await conn.execute(
                    "DELETE FROM reference_photos_data WHERE smart_article = $1",
                    smart_article,
                )

                for photo in reference_photos:
                    await conn.execute("""
                        INSERT INTO reference_photos_data
                            (smart_article, photo_index, photo_data)
                        VALUES ($1, $2, $3)
                    """, smart_article, photo.photo_index, photo.photo_data)

        log.info(
            "agent1_results_saved",
            smart_article=smart_article,
            avito_status=avito_status,
            reference_photos_count=len(reference_photos),
        )

    async def _save_error(
        self,
        smart_article: str,
        error: str,
        raw_response: Optional[str],
    ) -> None:
        """Сохраняет ошибку в БД."""
        try:
            async with self.db.acquire() as conn:
                await conn.execute("""
                    INSERT INTO smart_article_status (
                        smart_article, avito_status, raw_response
                    ) VALUES ($1, 'model_error', $2)
                    ON CONFLICT (smart_article) DO UPDATE SET
                        avito_status = 'model_error',
                        raw_response = EXCLUDED.raw_response,
                        updated_at = NOW()
                """, smart_article, raw_response)
        except Exception as db_error:
            log.error(
                "agent1_save_error_failed",
                smart_article=smart_article,
                original_error=error,
                db_error=str(db_error),
                raw_response_preview=raw_response[:500] if raw_response else None,
            )
