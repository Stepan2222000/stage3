"""History loading for Agent 2."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Dict, List, Optional

from src.stages.agent2.storage import Agent2Storage
from src.stages.agent2.types import HistoryRecord


@dataclass(frozen=True)
class HistoryBundle:
    records: List[HistoryRecord]
    median_records: List[HistoryRecord]
    warnings: List[str]


class Agent2BatchContext:
    """In-batch history cache with per-smart_article locks."""

    def __init__(self, history_limit: int) -> None:
        self._history_limit = history_limit
        self._cache: Dict[str, List[HistoryRecord]] = {}
        self._locks: Dict[str, asyncio.Lock] = {}
        self._lock_guard = asyncio.Lock()
        self._error_counts: Dict[str, int] = {}

    async def lock(self, smart_article: str) -> asyncio.Lock:
        async with self._lock_guard:
            if smart_article not in self._locks:
                self._locks[smart_article] = asyncio.Lock()
            return self._locks[smart_article]

    def get_history(self, smart_article: str) -> List[HistoryRecord]:
        return list(self._cache.get(smart_article, []))

    def add_record(self, smart_article: str, record: HistoryRecord) -> None:
        existing = self._cache.setdefault(smart_article, [])
        existing.append(record)
        existing.sort(key=lambda r: r.created_at, reverse=True)
        if len(existing) > self._history_limit:
            del existing[self._history_limit :]

    def record_error(self, error_type: str) -> None:
        if not error_type:
            return
        self._error_counts[error_type] = self._error_counts.get(error_type, 0) + 1

    def error_summary(self) -> Dict[str, int]:
        return dict(self._error_counts)


async def load_history(
    storage: Agent2Storage,
    smart_article: str,
    history_limit: int,
    include_reject_in_history: bool,
    include_clarify_in_history: bool,
    include_clarify_in_median: bool,
    batch_context: Optional[Agent2BatchContext] = None,
) -> HistoryBundle:
    """@alg: agent-2-load-history

    Load history from DB and merge in-batch decisions.
    """
    db_records = await storage.fetch_history_records(smart_article, history_limit)
    in_batch_records = batch_context.get_history(smart_article) if batch_context else []

    combined = list(db_records) + list(in_batch_records)
    combined.sort(key=lambda r: r.created_at, reverse=True)
    combined = combined[:history_limit]

    warnings: List[str] = []

    def _valid_price(record: HistoryRecord) -> bool:
        if record.ebay_price is None:
            warnings.append("history_missing_price")
            return False
        return True

    median_records: List[HistoryRecord] = []
    for record in combined:
        if record.decision == "BUY":
            if _valid_price(record):
                median_records.append(record)
        elif record.decision == "CLARIFY" and include_clarify_in_median:
            if _valid_price(record):
                median_records.append(record)

    filtered_for_prompt: List[HistoryRecord] = []
    for record in combined:
        if record.decision == "REJECT" and not include_reject_in_history:
            continue
        if record.decision == "CLARIFY" and not include_clarify_in_history:
            continue
        filtered_for_prompt.append(record)

    return HistoryBundle(records=filtered_for_prompt, median_records=median_records, warnings=warnings)
