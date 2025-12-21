"""
Session Manager для управления сессиями обработки.

@alg: orchestrator/init-session
"""
import uuid
import structlog
from datetime import datetime
from typing import Optional

import asyncpg

from ..db import get_pool
from ..models import SessionStatus

logger = structlog.get_logger(__name__)


class SessionManager:
    """Управление сессиями batch-обработки."""

    async def create_session(self, total_items: int, batch_id: Optional[str] = None) -> int:
        """
        Создать новую сессию обработки.

        @alg: orchestrator/init-session

        Returns:
            session_id
        """
        if batch_id is None:
            batch_id = str(uuid.uuid4())

        pool = await get_pool()
        async with pool.acquire() as conn:
            session_id = await conn.fetchval(
                """
                INSERT INTO sessions (batch_id, status, total_items)
                VALUES ($1, 'RUNNING', $2)
                RETURNING id
                """,
                batch_id,
                total_items,
            )

        logger.info("session_created", session_id=session_id, batch_id=batch_id, total_items=total_items)
        return session_id

    async def get_session(self, session_id: int) -> Optional[SessionStatus]:
        """Получить статус сессии."""
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM sessions WHERE id = $1",
                session_id,
            )

        if row is None:
            return None

        return SessionStatus(
            id=row["id"],
            batch_id=row["batch_id"],
            status=row["status"],
            total_items=row["total_items"],
            processed_items=row["processed_items"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
        )

    async def increment_processed(self, session_id: int) -> int:
        """
        Увеличить счётчик обработанных items.

        @alg: orchestrator/finalize-item

        Returns:
            Новое значение processed_items
        """
        pool = await get_pool()
        async with pool.acquire() as conn:
            processed = await conn.fetchval(
                """
                UPDATE sessions
                SET processed_items = processed_items + 1,
                    updated_at = NOW()
                WHERE id = $1
                RETURNING processed_items
                """,
                session_id,
            )
        return processed

    async def finalize_session(self, session_id: int, success: bool) -> None:
        """
        Завершить сессию.

        @alg: orchestrator/exit-batch-completed
        @alg: orchestrator/exit-batch-failed
        """
        status = "COMPLETED" if success else "FAILED"
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE sessions
                SET status = $1, completed_at = NOW()
                WHERE id = $2
                """,
                status,
                session_id,
            )
        logger.info("session_finalized", session_id=session_id, status=status)

    async def create_article_processing(
        self, session_id: int, smart_article: str
    ) -> int:
        """Создать запись обработки для группы."""
        pool = await get_pool()
        async with pool.acquire() as conn:
            article_id = await conn.fetchval(
                """
                INSERT INTO article_processing (session_id, smart_article)
                VALUES ($1, $2)
                RETURNING id
                """,
                session_id,
                smart_article,
            )
        return article_id

    async def update_article_stage(
        self,
        article_id: int,
        stage: str,
        status: str = "processing",
        result: Optional[dict] = None,
    ) -> None:
        """Обновить этап обработки группы."""
        pool = await get_pool()
        async with pool.acquire() as conn:
            if result:
                import json
                await conn.execute(
                    """
                    UPDATE article_processing
                    SET current_stage = $1, overall_status = $2, result = $3, updated_at = NOW()
                    WHERE id = $4
                    """,
                    stage,
                    status,
                    json.dumps(result),
                    article_id,
                )
            else:
                await conn.execute(
                    """
                    UPDATE article_processing
                    SET current_stage = $1, overall_status = $2, updated_at = NOW()
                    WHERE id = $3
                    """,
                    stage,
                    status,
                    article_id,
                )

    async def save_validation_result(
        self,
        session_id: int,
        ebay_item_id: str,
        smart_article: str,
        decision: str,
        reject_type: Optional[str] = None,
        reject_reason: Optional[str] = None,
        max_buy_price: Optional[float] = None,
        reasoning: Optional[str] = None,
    ) -> int:
        """
        Сохранить результат валидации в validation_history.

        @alg: orchestrator/handle-decision
        """
        pool = await get_pool()
        async with pool.acquire() as conn:
            history_id = await conn.fetchval(
                """
                INSERT INTO validation_history
                    (session_id, ebay_item_id, smart_article, decision,
                     reject_type, reject_reason, max_buy_price, reasoning)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                RETURNING id
                """,
                session_id,
                ebay_item_id,
                smart_article,
                decision,
                reject_type,
                reject_reason,
                max_buy_price,
                reasoning,
            )
        logger.info(
            "validation_saved",
            ebay_item_id=ebay_item_id,
            decision=decision,
            reject_type=reject_type,
        )
        return history_id
