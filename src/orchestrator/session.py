"""
Управление сессиями и состоянием обработки.

Validates: US-1, US-8
"""

import asyncio
import logging
from functools import wraps
from typing import Optional, List, Dict, Any
from datetime import datetime

from ..db.connection import get_kb_pool
from ..config import (
    ProcessingStage,
    OverallStatus,
    SessionStatus,
    StageHistoryStatus,
    Decision,
    RejectType,
)
from .ebay_input import EbayItem

logger = logging.getLogger(__name__)


def retry_on_db_error(max_attempts: int = 3, delay: float = 1.0):
    """
    Декоратор для retry при ошибках БД.

    Args:
        max_attempts: Максимальное количество попыток
        delay: Базовая задержка между попытками (увеличивается экспоненциально)
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            last_error = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    last_error = e
                    if attempt < max_attempts:
                        logger.warning(
                            f"{func.__name__} attempt {attempt}/{max_attempts} failed: {e}, "
                            f"retrying in {delay * attempt}s..."
                        )
                        await asyncio.sleep(delay * attempt)
                    else:
                        logger.error(
                            f"{func.__name__} failed after {max_attempts} attempts: {e}"
                        )
            raise last_error
        return wrapper
    return decorator


class SessionManager:
    """
    Менеджер сессий для batch-обработки.

    Responsibilities:
    - Создание и управление сессиями
    - Дедупликация eBay items
    - Обновление статусов обработки
    - Восстановление после падения
    """

    SCHEMA = "import_validation"

    def __init__(self):
        """Инициализация менеджера."""
        self._pool = None

    async def _get_pool(self):
        """Ленивое получение пула."""
        if self._pool is None:
            self._pool = await get_kb_pool()
        return self._pool

    # ========================================
    # Создание сессии
    # ========================================

    # @scenario:orchestration:session-management#create-new-session
    async def create_session(self, total_items: int) -> int:
        """
        Создание новой сессии.

        Args:
            total_items: Общее количество items в batch

        Returns:
            session_id
        """
        pool = await self._get_pool()

        row = await pool.fetchrow(
            f"""
            INSERT INTO {self.SCHEMA}.sessions
                (started_at, total_items, processed_items, status)
            VALUES (NOW(), $1, 0, $2)
            RETURNING id
            """,
            total_items,
            SessionStatus.RUNNING,
        )

        session_id = row['id']
        logger.info(f"Session {session_id} created with {total_items} items")
        return session_id

    # @scenario:orchestration:session-management#init-article-processing
    async def init_article_processing(
        self,
        session_id: int,
        ebay_items: List[EbayItem]
    ) -> int:
        """
        Инициализация записей article_processing для batch.

        Args:
            session_id: ID сессии
            ebay_items: Список eBay items

        Returns:
            Количество созданных записей
        """
        if not ebay_items:
            return 0

        pool = await self._get_pool()

        # asyncpg Pool не имеет executemany, используем транзакцию с циклом
        async with pool.acquire() as conn:
            async with conn.transaction():
                inserted = 0
                for item in ebay_items:
                    result = await conn.execute(
                        f"""
                        INSERT INTO {self.SCHEMA}.article_processing
                            (ebay_item_id, session_id, current_stage, overall_status, created_at, updated_at)
                        VALUES ($1, $2, $3, $4, NOW(), NOW())
                        ON CONFLICT (ebay_item_id) DO NOTHING
                        """,
                        item.number,
                        session_id,
                        ProcessingStage.KB_CHECK,
                        OverallStatus.PENDING,
                    )
                    # asyncpg возвращает "INSERT 0 1" при успешной вставке
                    if result and "INSERT 0 1" in result:
                        inserted += 1

                logger.info(f"Initialized {inserted}/{len(ebay_items)} items for session {session_id}")
                return inserted

    # ========================================
    # Дедупликация
    # ========================================

    # @scenario:orchestration:session-management#dedup-already-processed
    # @scenario:orchestration:session-management#dedup-new-item
    async def deduplicate_items(self, ebay_items: List[EbayItem]) -> List[EbayItem]:
        """
        Фильтрация уже обработанных items по validation_history.

        Args:
            ebay_items: Список eBay items

        Returns:
            Список items, которые ещё НЕ обрабатывались
        """
        if not ebay_items:
            return []

        pool = await self._get_pool()

        # Получить все ebay_item_id которые уже есть в истории с решением
        item_ids = [item.number for item in ebay_items]

        rows = await pool.fetch(
            f"""
            SELECT DISTINCT ebay_item_id
            FROM {self.SCHEMA}.validation_history
            WHERE ebay_item_id = ANY($1)
            AND decision IS NOT NULL
            """,
            item_ids,
        )

        processed_ids = {row['ebay_item_id'] for row in rows}

        # Фильтрация
        result = [item for item in ebay_items if item.number not in processed_ids]

        skipped = len(ebay_items) - len(result)
        if skipped > 0:
            logger.info(
                f"Deduplicated: {skipped} items already processed, "
                f"{len(result)} to process"
            )

        return result

    # ========================================
    # Обновление статусов
    # ========================================

    # @scenario:orchestration:session-management#update-stage-next
    @retry_on_db_error(max_attempts=3, delay=1.0)
    async def update_stage(
        self,
        ebay_item_id: str,
        stage: str,
        status: str = OverallStatus.IN_PROGRESS
    ) -> None:
        """
        Обновление текущего этапа item.

        Args:
            ebay_item_id: ID eBay item
            stage: Новый этап (ProcessingStage)
            status: Статус (OverallStatus)
        """
        pool = await self._get_pool()

        await pool.execute(
            f"""
            UPDATE {self.SCHEMA}.article_processing
            SET current_stage = $1, overall_status = $2, updated_at = NOW()
            WHERE ebay_item_id = $3
            """,
            stage,
            status,
            ebay_item_id,
        )

    # @scenario:orchestration:session-management#stage-skipped
    async def record_stage_history(
        self,
        ebay_item_id: str,
        stage: str,
        status: str,
        error: Optional[str] = None
    ) -> None:
        """
        Запись в историю этапов.

        Args:
            ebay_item_id: ID eBay item
            stage: Этап
            status: Статус ('STARTED', 'COMPLETED', 'SKIPPED', 'ERROR')
            error: Сообщение об ошибке (опционально)
        """
        pool = await self._get_pool()

        # Используем SQL NOW() вместо Python datetime для консистентности
        needs_completed = status in (
            StageHistoryStatus.COMPLETED,
            StageHistoryStatus.SKIPPED,
            StageHistoryStatus.ERROR
        )

        if needs_completed:
            await pool.execute(
                f"""
                INSERT INTO {self.SCHEMA}.stage_history
                    (ebay_item_id, stage, status, error_message, started_at, completed_at)
                VALUES ($1, $2, $3, $4, NOW(), NOW())
                """,
                ebay_item_id,
                stage,
                status,
                error,
            )
        else:
            await pool.execute(
                f"""
                INSERT INTO {self.SCHEMA}.stage_history
                    (ebay_item_id, stage, status, error_message, started_at, completed_at)
                VALUES ($1, $2, $3, $4, NOW(), NULL)
                """,
                ebay_item_id,
                stage,
                status,
                error,
            )

    # @scenario:orchestration:session-management#item-completed-success
    # @scenario:orchestration:session-management#item-rejected
    # @scenario:results:save-decision#update-session-progress
    @retry_on_db_error(max_attempts=3, delay=1.0)
    async def mark_completed(self, ebay_item_id: str) -> None:
        """
        Завершение обработки item.

        Args:
            ebay_item_id: ID eBay item
        """
        pool = await self._get_pool()

        # Оба UPDATE в одной транзакции для консистентности
        async with pool.acquire() as conn:
            async with conn.transaction():
                # Обновить article_processing
                await conn.execute(
                    f"""
                    UPDATE {self.SCHEMA}.article_processing
                    SET current_stage = $1, overall_status = $2, updated_at = NOW()
                    WHERE ebay_item_id = $3
                    """,
                    ProcessingStage.DONE,
                    OverallStatus.COMPLETED,
                    ebay_item_id,
                )

                # Увеличить processed_items в сессии
                await conn.execute(
                    f"""
                    UPDATE {self.SCHEMA}.sessions s
                    SET processed_items = processed_items + 1
                    FROM {self.SCHEMA}.article_processing ap
                    WHERE ap.session_id = s.id AND ap.ebay_item_id = $1
                    """,
                    ebay_item_id,
                )

        logger.debug(f"Item {ebay_item_id} marked as completed")

    # @scenario:orchestration:session-management#stage-error
    @retry_on_db_error(max_attempts=3, delay=1.0)
    async def mark_error(
        self,
        ebay_item_id: str,
        stage: str,
        error: str
    ) -> None:
        """
        Запись ошибки для item.

        Args:
            ebay_item_id: ID eBay item
            stage: Этап где произошла ошибка
            error: Сообщение об ошибке
        """
        pool = await self._get_pool()

        # UPDATE + INSERT в одной транзакции для консистентности
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    f"""
                    UPDATE {self.SCHEMA}.article_processing
                    SET overall_status = $1,
                        error_stage = $2,
                        error_message = $3,
                        retry_count = retry_count + 1,
                        updated_at = NOW()
                    WHERE ebay_item_id = $4
                    """,
                    OverallStatus.ERROR,
                    stage,
                    error,
                    ebay_item_id,
                )

                # Записать в историю (внутри транзакции)
                await conn.execute(
                    f"""
                    INSERT INTO {self.SCHEMA}.stage_history
                        (ebay_item_id, stage, status, error_message, started_at, completed_at)
                    VALUES ($1, $2, $3, $4, NOW(), NOW())
                    """,
                    ebay_item_id,
                    stage,
                    StageHistoryStatus.ERROR,
                    error,
                )

        logger.warning(f"Item {ebay_item_id} error at {stage}: {error}")

    # ========================================
    # Восстановление после падения
    # ========================================

    # @scenario:orchestration:session-management#resume-from-stop
    async def find_running_session(self) -> Optional[int]:
        """
        Поиск незавершённой сессии.

        Returns:
            session_id или None
        """
        pool = await self._get_pool()

        row = await pool.fetchrow(
            f"""
            SELECT id FROM {self.SCHEMA}.sessions
            WHERE status = $1
            ORDER BY started_at DESC
            LIMIT 1
            """,
            SessionStatus.RUNNING,
        )

        if row:
            logger.info(f"Found running session: {row['id']}")
            return row['id']
        return None

    # @scenario:orchestration:session-management#determine-resume-stage
    async def get_pending_items(self, session_id: int) -> List[Dict[str, Any]]:
        """
        Получение незавершённых items для продолжения.

        Args:
            session_id: ID сессии

        Returns:
            Список dict с ebay_item_id, current_stage, overall_status
        """
        pool = await self._get_pool()

        rows = await pool.fetch(
            f"""
            SELECT ebay_item_id, current_stage, overall_status, retry_count
            FROM {self.SCHEMA}.article_processing
            WHERE session_id = $1
            AND overall_status IN ($2, $3, $4)
            ORDER BY created_at
            """,
            session_id,
            OverallStatus.PENDING,
            OverallStatus.IN_PROGRESS,
            OverallStatus.ERROR,
        )

        result = [dict(row) for row in rows]
        logger.info(f"Found {len(result)} pending items for session {session_id}")
        return result

    # ========================================
    # Завершение сессии
    # ========================================

    # @scenario:orchestration:session-management#session-completed-success
    # @scenario:orchestration:session-management#session-completed-with-errors
    # @scenario:results:save-decision#complete-session
    async def complete_session(self, session_id: int) -> None:
        """
        Завершение сессии.

        Args:
            session_id: ID сессии
        """
        pool = await self._get_pool()

        await pool.execute(
            f"""
            UPDATE {self.SCHEMA}.sessions
            SET status = $1, completed_at = NOW()
            WHERE id = $2
            """,
            SessionStatus.COMPLETED,
            session_id,
        )

        logger.info(f"Session {session_id} completed")

    # @scenario:orchestration:session-management#critical-error-stop-batch
    async def fail_session(self, session_id: int, reason: str) -> None:
        """
        Завершение сессии с ошибкой (STOP batch).

        Args:
            session_id: ID сессии
            reason: Причина ошибки
        """
        pool = await self._get_pool()

        await pool.execute(
            f"""
            UPDATE {self.SCHEMA}.sessions
            SET status = $1, completed_at = NOW(), error_reason = $2
            WHERE id = $3
            """,
            SessionStatus.FAILED,
            reason,
            session_id,
        )

        logger.error(f"Session {session_id} FAILED: {reason}")

    async def get_session_stats(self, session_id: int) -> Dict[str, Any]:
        """
        Получение статистики сессии.

        Args:
            session_id: ID сессии

        Returns:
            Dict с total, processed, pending, errors, completed
        """
        pool = await self._get_pool()

        row = await pool.fetchrow(
            f"""
            SELECT
                s.total_items,
                s.processed_items,
                s.status,
                s.started_at,
                s.completed_at,
                COUNT(*) FILTER (WHERE ap.overall_status = 'PENDING') as pending,
                COUNT(*) FILTER (WHERE ap.overall_status = 'IN_PROGRESS') as in_progress,
                COUNT(*) FILTER (WHERE ap.overall_status = 'COMPLETED') as completed,
                COUNT(*) FILTER (WHERE ap.overall_status = 'ERROR') as errors
            FROM {self.SCHEMA}.sessions s
            LEFT JOIN {self.SCHEMA}.article_processing ap ON ap.session_id = s.id
            WHERE s.id = $1
            GROUP BY s.id
            """,
            session_id,
        )

        if row:
            return dict(row)
        return {}

    # ========================================
    # Сохранение результатов
    # ========================================

    # @scenario:results:save-decision#save-buy-decision
    # @scenario:results:save-decision#save-reject-decision
    # @scenario:results:save-decision#save-clarify-decision
    # @scenario:results:save-decision#update-min-rejected-price-on-reject
    # @scenario:kb-check:fast-reject#update-min-rejected-price
    @retry_on_db_error(max_attempts=3, delay=1.0)
    async def save_validation_result(
        self,
        ebay_item_id: str,
        smart_article: Optional[str],
        decision: str,
        reject_type: Optional[str] = None,
        ebay_price: Optional[float] = None,
        max_buy_price: Optional[float] = None,
        min_price_avito: Optional[float] = None,
        min_price_usa: Optional[float] = None,
        weight_used: Optional[float] = None,
        reasoning_full: Optional[str] = None,
        clarify_message: Optional[str] = None,
        seller_id: Optional[int] = None,
        seller_name: Optional[str] = None,
        processing_time_ms: Optional[int] = None,
    ) -> int:
        """
        Сохранение результата валидации в validation_history.

        Args:
            ebay_item_id: ID eBay item
            smart_article: Артикул
            decision: Решение ('buy', 'reject', 'clarify')
            reject_type: Тип отказа (при reject)
            и другие параметры...

        Returns:
            ID записи в validation_history
        """
        pool = await self._get_pool()

        # INSERT + UPDATE min_rejected_price в одной транзакции
        async with pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO {self.SCHEMA}.validation_history (
                        ebay_item_id, smart_article, seller_id, seller_name,
                        decision, reject_type,
                        ebay_price, max_buy_price, min_price_avito, min_price_usa,
                        weight_used, reasoning_full, clarify_message, processing_time_ms,
                        created_at
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, NOW()
                    )
                    RETURNING id
                    """,
                    ebay_item_id,
                    smart_article,
                    seller_id,
                    seller_name,
                    decision,
                    reject_type,
                    ebay_price,
                    max_buy_price,
                    min_price_avito,
                    min_price_usa,
                    weight_used,
                    reasoning_full,
                    clarify_message,
                    processing_time_ms,
                )

                # Обновить min_rejected_price при REJECT(price) для Fast Reject
                if (decision == Decision.REJECT and
                    reject_type == RejectType.PRICE and
                    smart_article and
                    ebay_price is not None):
                    await conn.execute(
                        f"""
                        UPDATE {self.SCHEMA}.smart_article_status
                        SET min_rejected_price = LEAST(
                            COALESCE(min_rejected_price, $1),
                            $1
                        ),
                        updated_at = NOW()
                        WHERE smart_article = $2
                        """,
                        ebay_price,
                        smart_article,
                    )
                    logger.info(f"Updated min_rejected_price for {smart_article} to {ebay_price}")

                logger.info(
                    f"Saved validation result for {ebay_item_id}: "
                    f"decision={decision}, reject_type={reject_type}"
                )
                return row['id']
