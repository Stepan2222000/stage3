"""
KB Check — быстрые проверки в базе знаний.

Волна 2: Fast Reject для отсеивания невыгодных товаров.
"""
from src.kb_check.models import KBData, KBCheckResult, RejectReason, NextStage
from src.kb_check.calculations import calculate_max_buy_price
from src.kb_check.checker import KBChecker
from src.kb_check.loader import KBDataLoader

__all__ = [
    "KBData",
    "KBCheckResult",
    "RejectReason",
    "NextStage",
    "calculate_max_buy_price",
    "KBChecker",
    "KBDataLoader",
]
