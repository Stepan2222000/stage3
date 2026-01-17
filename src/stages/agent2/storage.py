"""Database storage for Agent 2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

import asyncpg

from src import config as global_config

from src.stages.agent2.settings import Agent2Config
from src.stages.agent2.types import HistoryRecord


@dataclass
class Agent2Database:
    validation_pool: asyncpg.Pool
    parts_pool: asyncpg.Pool


class Agent2Storage:
    def __init__(self, pool: asyncpg.Pool, config: Agent2Config) -> None:
        self._pool = pool
        self._config = config

    async def ensure_tables(self) -> None:
        if not self._config.auto_migrate:
            return
        schema_name = None
        if "." in self._config.results_table:
            schema_name = self._config.results_table.split(".")[0]
        results_table = self._config.results_table
        weight_log_table = self._config.weight_log_table
        async with self._pool.acquire() as conn:
            if schema_name:
                await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name}")
            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {results_table} (
                    id SERIAL PRIMARY KEY,
                    smart_article VARCHAR(100) NOT NULL,
                    ebay_item_id VARCHAR(50) NOT NULL,
                    decision VARCHAR(20),
                    reject_reason VARCHAR(20),
                    ebay_price DECIMAL(12,2),
                    max_price DECIMAL(12,2),
                    reasoning_summary TEXT,
                    reasoning_full TEXT,
                    message_to_seller TEXT,
                    weight_changed BOOLEAN,
                    weight_used DECIMAL(10,4),
                    weight_source_input VARCHAR(20),
                    smart_table_updated BOOLEAN DEFAULT FALSE,
                    status VARCHAR(20) NOT NULL,
                    error_category VARCHAR(30),
                    error_message TEXT,
                    error_type VARCHAR(100),
                    raw_response TEXT,
                    reputation_api_result JSONB,
                    warnings JSONB,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_agent2_results_smart_article
                ON {results_table}(smart_article);
                """
            )
            await conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_agent2_results_created_at
                ON {results_table}(created_at DESC);
                """
            )
            await conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {weight_log_table} (
                    id SERIAL PRIMARY KEY,
                    smart_article VARCHAR(100) NOT NULL,
                    ebay_item_id VARCHAR(50) NOT NULL,
                    weight_input DECIMAL(10,4),
                    weight_visual DECIMAL(10,4),
                    weight_changed BOOLEAN NOT NULL,
                    smart_table_updated BOOLEAN NOT NULL,
                    decision VARCHAR(20),
                    weight_source_input VARCHAR(20),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            await conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_agent2_weight_log_article
                ON {weight_log_table}(smart_article);
                """
            )

    async def fetch_history_records(self, smart_article: str, limit: int) -> List[HistoryRecord]:
        results_table = self._config.results_table
        query = (
            f"SELECT decision, ebay_price, reasoning_summary, created_at "
            f"FROM {results_table} "
            f"WHERE smart_article = $1 AND status IN ('success', 'rejected') "
            f"ORDER BY created_at DESC "
            f"LIMIT $2"
        )
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, smart_article, limit)

        records: List[HistoryRecord] = []
        for row in rows:
            records.append(
                HistoryRecord(
                    decision=row.get("decision") or "",
                    ebay_price=row.get("ebay_price"),
                    reasoning_summary=row.get("reasoning_summary"),
                    created_at=row.get("created_at"),
                )
            )
        return records

    async def insert_result(self, row: Dict[str, Any]) -> int:
        results_table = self._config.results_table
        columns = list(row.keys())
        values = [row[col] for col in columns]
        placeholders = ", ".join(f"${idx}" for idx in range(1, len(values) + 1))
        columns_sql = ", ".join(columns)
        query = (
            f"INSERT INTO {results_table} ({columns_sql}) "
            f"VALUES ({placeholders}) RETURNING id"
        )
        async with self._pool.acquire() as conn:
            result_id = await conn.fetchval(query, *values)
        return int(result_id)

    async def update_reputation_result(self, result_id: int, payload: Dict[str, Any]) -> None:
        results_table = self._config.results_table
        query = (
            f"UPDATE {results_table} "
            f"SET reputation_api_result = $1 "
            f"WHERE id = $2"
        )
        async with self._pool.acquire() as conn:
            await conn.execute(query, payload, result_id)

    async def update_smart_table_updated(self, result_id: int, updated: bool) -> None:
        results_table = self._config.results_table
        query = (
            f"UPDATE {results_table} "
            f"SET smart_table_updated = $1 "
            f"WHERE id = $2"
        )
        async with self._pool.acquire() as conn:
            await conn.execute(query, updated, result_id)

    async def update_warnings(self, result_id: int, warnings: List[str]) -> None:
        results_table = self._config.results_table
        query = (
            f"UPDATE {results_table} "
            f"SET warnings = $1 "
            f"WHERE id = $2"
        )
        async with self._pool.acquire() as conn:
            await conn.execute(query, warnings or None, result_id)

    async def insert_weight_log(self, row: Dict[str, Any]) -> None:
        weight_log_table = self._config.weight_log_table
        columns = list(row.keys())
        values = [row[col] for col in columns]
        placeholders = ", ".join(f"${idx}" for idx in range(1, len(values) + 1))
        columns_sql = ", ".join(columns)
        query = (
            f"INSERT INTO {weight_log_table} ({columns_sql}) "
            f"VALUES ({placeholders})"
        )
        async with self._pool.acquire() as conn:
            await conn.execute(query, *values)


async def create_agent2_database() -> Agent2Database:
    """Create asyncpg pools for Agent 2 databases."""
    validation_pool = await asyncpg.create_pool(**global_config.VALIDATION_INFO.to_dict())
    parts_pool = await asyncpg.create_pool(**global_config.PARTS_INFO.to_dict())
    return Agent2Database(validation_pool=validation_pool, parts_pool=parts_pool)
