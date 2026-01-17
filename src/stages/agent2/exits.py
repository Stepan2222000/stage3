"""Exit handlers for Agent 2 decisions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class ExitDecision:
    decision: Optional[str]
    reject_reason: Optional[str]
    max_price: Optional[Decimal]
    message_to_seller: Optional[str]
    status: str
    error_message: Optional[str]


def exit_buy(max_price: Decimal) -> ExitDecision:
    """@alg: agent-2-exit-buy"""
    return ExitDecision(
        decision="BUY",
        reject_reason=None,
        max_price=max_price,
        message_to_seller=None,
        status="success",
        error_message=None,
    )


def exit_reject_fake() -> ExitDecision:
    """@alg: agent-2-exit-reject-fake"""
    return ExitDecision(
        decision="REJECT",
        reject_reason="fake",
        max_price=None,
        message_to_seller=None,
        status="rejected",
        error_message=None,
    )


def exit_reject_quality() -> ExitDecision:
    """@alg: agent-2-exit-reject-quality"""
    return ExitDecision(
        decision="REJECT",
        reject_reason="quality",
        max_price=None,
        message_to_seller=None,
        status="rejected",
        error_message=None,
    )


def exit_reject_incomplete() -> ExitDecision:
    """@alg: agent-2-exit-reject-incomplete"""
    return ExitDecision(
        decision="REJECT",
        reject_reason="incomplete",
        max_price=None,
        message_to_seller=None,
        status="rejected",
        error_message=None,
    )


def exit_reject_price(max_price: Optional[Decimal]) -> ExitDecision:
    """@alg: agent-2-exit-reject-price"""
    return ExitDecision(
        decision="REJECT",
        reject_reason="price",
        max_price=max_price,
        message_to_seller=None,
        status="rejected",
        error_message=None,
    )


def exit_clarify(max_price: Decimal, message_to_seller: Optional[str]) -> ExitDecision:
    """@alg: agent-2-exit-clarify"""
    return ExitDecision(
        decision="CLARIFY",
        reject_reason=None,
        max_price=max_price,
        message_to_seller=message_to_seller,
        status="success",
        error_message=None,
    )


def exit_model_error(message: str) -> ExitDecision:
    """@alg: agent-2-exit-model-error"""
    return ExitDecision(
        decision=None,
        reject_reason=None,
        max_price=None,
        message_to_seller=None,
        status="error",
        error_message=message,
    )


def exit_unprocessed(message: str) -> ExitDecision:
    """@alg: agent-2-exit-unprocessed"""
    return ExitDecision(
        decision=None,
        reject_reason=None,
        max_price=None,
        message_to_seller=None,
        status="error",
        error_message=message,
    )
