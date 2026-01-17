"""Weight policy and Smart table updates for Agent 2."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

import asyncpg

from src.stages.agent2.settings import Agent2Config
from src.stages.agent2.storage import Agent2Storage


_ALLOWED_WEIGHT_SOURCES = {"smart", "websearch", None}


@dataclass(frozen=True)
class WeightPolicyResult:
    allowed: bool
    error_message: Optional[str]
    should_update: bool


@dataclass(frozen=True)
class SmartUpdateResult:
    updated: bool
    skipped_reason: Optional[str]


def normalize_weight_source(source: Optional[str]) -> Optional[str]:
    if source is None:
        return None
    value = str(source).strip().lower()
    if not value or value == "null":
        return None
    return value


def apply_weight_policy(weight_source: Optional[str], weight_changed: bool) -> WeightPolicyResult:
    """@alg: agent-2-apply-weight-policy

    Apply rules for weight changes based on input source.
    """
    source = normalize_weight_source(weight_source)
    if source not in _ALLOWED_WEIGHT_SOURCES:
        return WeightPolicyResult(
            allowed=False,
            error_message=f"Invalid weight_source: {source}",
            should_update=False,
        )

    if weight_changed and source == "smart":
        return WeightPolicyResult(
            allowed=False,
            error_message="Model changed weight despite smart source",
            should_update=False,
        )

    if not weight_changed:
        return WeightPolicyResult(allowed=True, error_message=None, should_update=False)

    # weight_changed and source is websearch or None
    return WeightPolicyResult(allowed=True, error_message=None, should_update=True)


async def update_smart_weight(
    pool: asyncpg.Pool,
    config: Agent2Config,
    smart_article: str,
    weight_used: Decimal,
    volume_cm3: Optional[Decimal],
    weight_input: Optional[Decimal],
    weight_source_input: Optional[str],
) -> SmartUpdateResult:
    """@alg: agent-2-update-smart-weight

    Update smart table with new weight if allowed.
    """
    table = config.smart_table
    key_col = config.smart_table_key
    weight_col = config.smart_table_weight_col
    volume_col = config.smart_table_volume_col

    source = normalize_weight_source(weight_source_input)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT {weight_col}, {volume_col} FROM {table} WHERE {key_col} = $1",
            smart_article,
        )

        if row is None:
            try:
                await conn.execute(
                    f"INSERT INTO {table} ({key_col}, {weight_col}, {volume_col}) "
                    f"VALUES ($1, $2, $3)",
                    smart_article,
                    weight_used,
                    volume_cm3,
                )
                return SmartUpdateResult(updated=True, skipped_reason=None)
            except Exception as exc:  # pragma: no cover - depends on schema
                return SmartUpdateResult(updated=False, skipped_reason=f"insert_failed: {exc}")

        existing_weight = row.get(weight_col)
        if existing_weight is not None:
            if source == "websearch":
                # Allow overwrite only if existing weight matches input websearch weight.
                if weight_input is None or existing_weight != weight_input:
                    return SmartUpdateResult(updated=False, skipped_reason="existing_weight_conflict")
            else:
                return SmartUpdateResult(updated=False, skipped_reason="existing_weight")

        await conn.execute(
            f"UPDATE {table} SET {weight_col} = $1 WHERE {key_col} = $2",
            weight_used,
            smart_article,
        )
        return SmartUpdateResult(updated=True, skipped_reason=None)


async def log_weight_action(
    storage: Agent2Storage,
    smart_article: str,
    ebay_item_id: str,
    decision: Optional[str],
    weight_input: Optional[Decimal],
    weight_visual: Optional[Decimal],
    weight_changed: bool,
    smart_table_updated: bool,
    weight_source_input: Optional[str],
) -> None:
    """@alg: agent-2-log-weight-action"""
    row = {
        "smart_article": smart_article,
        "ebay_item_id": ebay_item_id,
        "weight_input": weight_input,
        "weight_visual": weight_visual,
        "weight_changed": weight_changed,
        "smart_table_updated": smart_table_updated,
        "decision": decision,
        "weight_source_input": weight_source_input,
    }
    await storage.insert_weight_log(row)
