"""
Mock Results Storage.

@alg: results-storage/start
"""
import structlog
from typing import Optional

from ..models import ValidationDecision, EbayListing
from ..orchestrator.session import SessionManager

logger = structlog.get_logger(__name__)


class MockResultsStorage:
    """
    Mock для Results Storage этапа.

    Сохраняет результаты в БД через SessionManager.
    """

    def __init__(self, session_manager: SessionManager):
        self.session_manager = session_manager

    async def save(
        self,
        session_id: int,
        item: EbayListing,
        decision: ValidationDecision,
    ) -> int:
        """
        Сохранить результат валидации.

        @alg: results-storage/start
        """
        history_id = await self.session_manager.save_validation_result(
            session_id=session_id,
            ebay_item_id=item.number,
            smart_article=item.smart or "",
            decision=decision.decision,
            reject_type=decision.reject_type,
            reject_reason=None,
            max_buy_price=decision.max_buy_price,
            reasoning=decision.reasoning,
        )

        logger.info(
            "result_saved",
            ebay_item_id=item.number,
            decision=decision.decision,
            history_id=history_id,
        )
        return history_id

    async def save_reject(
        self,
        session_id: int,
        item: EbayListing,
        reject_type: str,
        reject_reason: Optional[str] = None,
    ) -> int:
        """
        Сохранить REJECT результат.

        @alg: orchestrator/reject-*
        """
        history_id = await self.session_manager.save_validation_result(
            session_id=session_id,
            ebay_item_id=item.number,
            smart_article=item.smart or "",
            decision="reject",
            reject_type=reject_type,
            reject_reason=reject_reason,
            max_buy_price=None,
            reasoning=f"REJECT: {reject_type}",
        )

        logger.info(
            "reject_saved",
            ebay_item_id=item.number,
            reject_type=reject_type,
            history_id=history_id,
        )
        return history_id
