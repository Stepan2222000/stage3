"""
Загрузчик данных для KB Check.

Пакетная загрузка из двух БД параллельно:
1. parts_info.smart — вес, объём
2. kb.* — статусы, лимиты, фото
"""
import asyncio
import logging
from decimal import Decimal
from typing import Optional

from src.db.connection import get_smart_db_pool, get_validation_db_pool
from src.kb_check.models import KBData

logger = logging.getLogger(__name__)


class KBDataLoader:
    """Загрузчик данных из Knowledge Base."""

    async def load_batch(self, smart_articles: list[str]) -> dict[str, KBData]:
        """Загрузить данные для списка артикулов.

        Два параллельных запроса:
        1. parts_info.smart — вес, объём
        2. kb.* — статусы, лимиты, фото
        """
        if not smart_articles:
            return {}

        logger.info(f"Загрузка KB данных для {len(smart_articles)} артикулов...")

        weights_task = self._load_weights_from_smart(smart_articles)
        kb_task = self._load_kb_data(smart_articles)

        weights, kb_data = await asyncio.gather(weights_task, kb_task)

        result = self._merge_data(smart_articles, weights, kb_data)
        logger.info(f"Загружено данных: {len(result)} артикулов")
        return result

    async def _load_weights_from_smart(
        self, smart_articles: list[str]
    ) -> dict[str, tuple[Optional[Decimal], Optional[Decimal]]]:
        """Загрузить вес и объём из parts_info.smart."""
        pool = await get_smart_db_pool()

        query = """
            SELECT smart, вес, объем
            FROM smart
            WHERE smart = ANY($1)
        """

        async with pool.acquire() as conn:
            rows = await conn.fetch(query, smart_articles)

        result = {}
        for row in rows:
            weight = Decimal(str(row["вес"])) if row["вес"] else None
            volume = Decimal(str(row["объем"])) if row["объем"] else None
            result[row["smart"]] = (weight, volume)

        logger.debug(f"Загружено весов из smart: {len(result)}")
        return result

    async def _load_kb_data(
        self, smart_articles: list[str]
    ) -> dict[str, dict]:
        """Загрузить данные из схемы kb.

        Один JOIN-запрос для всех таблиц.
        """
        try:
            pool = await get_validation_db_pool()
        except Exception as e:
            logger.warning(f"Не удалось подключиться к validation DB: {e}")
            return {}

        query = """
            SELECT
                a.smart_article,
                a.min_price_avito_usd,
                a.min_price_date,
                a.original_count,
                w.price_usa_usd,
                w.weight_kg as web_weight_kg,
                w.search_date as web_search_date,
                ag.limit_usd as agent2_limit_usd,
                ag.set_date as agent2_limit_set_at,
                ul.limit_usd as user_limit_usd,
                ul.override_mode as user_limit_override,
                (SELECT COUNT(*) FROM reference_photos rp WHERE rp.smart_article = a.smart_article) > 0 as has_photos
            FROM article_status a
            LEFT JOIN web_search_data w ON w.smart_article = a.smart_article
            LEFT JOIN agent2_limits ag ON ag.smart_article = a.smart_article
            LEFT JOIN user_limits ul ON ul.smart_article = a.smart_article
            WHERE a.smart_article = ANY($1)
        """

        async with pool.acquire() as conn:
            rows = await conn.fetch(query, smart_articles)

        result = {}
        for row in rows:
            result[row["smart_article"]] = {
                "min_price_avito_usd": row["min_price_avito_usd"],
                "min_price_updated_at": row["min_price_date"],
                "original_count": row["original_count"] or 0,
                "price_usa_usd": row["price_usa_usd"],
                "web_weight_kg": row["web_weight_kg"],
                "has_web_search_data": row["web_search_date"] is not None,
                "agent2_limit_usd": row["agent2_limit_usd"],
                "agent2_limit_set_at": row["agent2_limit_set_at"],
                "user_limit_usd": row["user_limit_usd"],
                "user_limit_override": row["user_limit_override"] or False,
                "has_reference_photos": row["has_photos"] or False,
            }

        logger.debug(f"Загружено из kb: {len(result)}")
        return result

    def _merge_data(
        self,
        smart_articles: list[str],
        weights: dict[str, tuple[Optional[Decimal], Optional[Decimal]]],
        kb_data: dict[str, dict],
    ) -> dict[str, KBData]:
        """Объединить данные из двух источников."""
        result = {}

        for smart in smart_articles:
            weight_from_smart, _ = weights.get(smart, (None, None))
            kb = kb_data.get(smart, {})

            # Приоритет веса: smart таблица → web_search
            if weight_from_smart is not None:
                weight_kg = weight_from_smart
                weight_source = "smart"
            elif kb.get("web_weight_kg") is not None:
                weight_kg = Decimal(str(kb["web_weight_kg"]))
                weight_source = "web_search"
            else:
                weight_kg = None
                weight_source = None

            result[smart] = KBData(
                smart_article=smart,
                min_price_avito_usd=Decimal(str(kb["min_price_avito_usd"])) if kb.get("min_price_avito_usd") else None,
                min_price_updated_at=kb.get("min_price_updated_at"),
                weight_kg=weight_kg,
                weight_source=weight_source,
                price_usa_usd=Decimal(str(kb["price_usa_usd"])) if kb.get("price_usa_usd") else None,
                agent2_limit_usd=Decimal(str(kb["agent2_limit_usd"])) if kb.get("agent2_limit_usd") else None,
                agent2_limit_set_at=kb.get("agent2_limit_set_at"),
                user_limit_usd=Decimal(str(kb["user_limit_usd"])) if kb.get("user_limit_usd") else None,
                user_limit_override=kb.get("user_limit_override", False),
                has_reference_photos=kb.get("has_reference_photos", False),
                has_web_search_data=kb.get("has_web_search_data", False),
                original_count=kb.get("original_count", 0),
            )

        return result
