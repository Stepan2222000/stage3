"""Shared types for Agent 2."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class HistoryRecord:
    decision: str
    ebay_price: Optional[Decimal]
    reasoning_summary: Optional[str]
    created_at: datetime
