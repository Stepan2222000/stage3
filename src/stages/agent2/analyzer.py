"""Main pipeline for Agent 2."""

from __future__ import annotations

import logging
import traceback
from datetime import datetime
from typing import List, Optional

from src.models.agent2 import Agent2Dossier, Agent2Result
from src.stages.agent2.api_client import Agent2VLMClient, VLMCallError
from src.stages.agent2.exits import (
    exit_buy,
    exit_clarify,
    exit_model_error,
    exit_reject_fake,
    exit_reject_incomplete,
    exit_reject_price,
    exit_reject_quality,
    exit_unprocessed,
)
from src.stages.agent2.history import Agent2BatchContext, load_history
from src.stages.agent2.parser import ResponseParseError, parse_vlm_response
from src.stages.agent2.price_calculator import PriceInputs, calculate_dynamic_max, calculate_formula_max
from src.stages.agent2.prompt import build_prompt
from src.stages.agent2.reputation import report_invalid
from src.stages.agent2.settings import Agent2Config, load_agent2_config
from src.stages.agent2.storage import Agent2Database, Agent2Storage
from src.stages.agent2.types import HistoryRecord
from src.stages.agent2.weight_handler import (
    apply_weight_policy,
    log_weight_action,
    normalize_weight_source,
    update_smart_weight,
)

logger = logging.getLogger(__name__)


class Agent2Analyzer:
    def __init__(
        self,
        db: Agent2Database,
        config: Optional[Agent2Config] = None,
        context: Optional[Agent2BatchContext] = None,
        vlm_client: Optional[Agent2VLMClient] = None,
    ) -> None:
        self._config = config or load_agent2_config()
        self._db = db
        self._storage = Agent2Storage(db.validation_pool, self._config)
        self._context = context or Agent2BatchContext(self._config.history_limit)
        self._vlm_client = vlm_client or Agent2VLMClient(self._config)
        self._tables_ready = False

    async def analyze(self, dossier: Agent2Dossier) -> Agent2Result:
        """@alg: agent-2-start

        Entry point for Agent 2 analysis.
        """
        if not self._tables_ready:
            await self._storage.ensure_tables()
            self._tables_ready = True

        lock = await self._context.lock(dossier.smart_article) if self._context else None
        if lock:
            async with lock:
                return await self._analyze_locked(dossier)
        return await self._analyze_locked(dossier)

    def error_summary(self) -> dict[str, int]:
        """Return aggregated error counts for the current batch context."""
        return self._context.error_summary() if self._context else {}

    async def _analyze_locked(self, dossier: Agent2Dossier) -> Agent2Result:
        warnings: List[str] = []
        weight_source = normalize_weight_source(dossier.weight_source)

        # Input validation
        if self._config.require_min_price_avito and dossier.min_price_avito_usd is None:
            return await self._save_error(dossier, "Missing min_price_avito", "data_quality")

        logger.info("Agent2 start: %s", dossier.ebay_item_id)

        try:
            history = await load_history(
                storage=self._storage,
                smart_article=dossier.smart_article,
                history_limit=self._config.history_limit,
                include_reject_in_history=self._config.include_reject_in_history,
                include_clarify_in_history=self._config.include_clarify_in_history,
                include_clarify_in_median=self._config.include_clarify_in_median,
                batch_context=self._context,
            )
            warnings.extend(history.warnings)

            dynamic_max = calculate_dynamic_max(
                buy_prices=[record.ebay_price for record in history.median_records],
                tolerance_min=self._config.tolerance_min,
                tolerance_max=self._config.tolerance_max,
                ignore_history=self._config.ignore_history,
            )

            price_outputs = calculate_formula_max(
                PriceInputs(
                    min_price_avito=dossier.min_price_avito_usd,
                    weight_kg=dossier.weight_kg,
                    delivery_per_kg=self._config.delivery_per_kg,
                    margin_percent=self._config.margin_percent,
                    margin_min_usd=self._config.margin_min_usd,
                )
            )

            history_lines = _build_history_lines(history.records)
            prompt_payload = build_prompt(
                dossier=dossier,
                config=self._config,
                formula_max=price_outputs.formula_max,
                dynamic_max=dynamic_max,
                delivery=price_outputs.delivery,
                history_lines=history_lines,
            )

            logger.info("Agent2 VLM call: %s", dossier.ebay_item_id)
            raw_response = await self._vlm_client.call_vlm(
                prompt_payload.system_prompt,
                prompt_payload.user_content,
            )

        except VLMCallError as exc:
            decision = exit_unprocessed(str(exc))
            return await self._save_exit(
                dossier,
                decision,
                warnings=warnings,
                raw_response=None,
                error_category="external_service",
                error_type="vlm_unprocessed",
            )
        except Exception as exc:  # noqa: BLE001
            details = f"Pipeline error: {exc}\n{traceback.format_exc()}"
            return await self._save_error(dossier, details, "internal_error", error_type="internal_error")

        try:
            parsed = parse_vlm_response(raw_response, dossier.ebay_price)
            warnings.extend(parsed.warnings)
        except ResponseParseError as exc:
            decision = exit_model_error(str(exc))
            return await self._save_exit(
                dossier,
                decision,
                warnings=warnings,
                raw_response=raw_response,
                error_category="model_error",
                error_type="invalid_response",
            )

        policy = apply_weight_policy(weight_source, parsed.response.weight.changed)
        if not policy.allowed:
            decision = exit_model_error(policy.error_message or "Weight policy error")
            error_category = "model_error" if weight_source == "smart" else "data_quality"
            return await self._save_exit(
                dossier,
                decision,
                warnings=warnings,
                raw_response=raw_response,
                error_category=error_category,
                error_type="weight_policy",
            )

        decision = _route_decision(parsed)

        result_id, result = await self._save_success_exit(
            dossier=dossier,
            decision=decision,
            parsed=parsed,
            warnings=warnings,
            raw_response=raw_response,
        )

        if decision.status == "error" or result_id is None:
            return result

        # Weight update after successful save
        smart_table_updated = False
        if policy.should_update and parsed.response.weight.used is not None:
            update_result = await update_smart_weight(
                pool=self._db.parts_pool,
                config=self._config,
                smart_article=dossier.smart_article,
                weight_used=parsed.response.weight.used,
                volume_cm3=dossier.volume_cm3,
                weight_input=dossier.weight_kg,
                weight_source_input=weight_source,
            )
            smart_table_updated = update_result.updated
            if update_result.skipped_reason:
                warnings.append(f"smart_update_skipped:{update_result.skipped_reason}")
            await self._storage.update_smart_table_updated(result_id, smart_table_updated)
            await self._storage.update_warnings(result_id, warnings)

        try:
            await log_weight_action(
                storage=self._storage,
                smart_article=dossier.smart_article,
                ebay_item_id=dossier.ebay_item_id,
                decision=decision.decision,
                weight_input=dossier.weight_kg,
                weight_visual=parsed.response.weight.used if parsed.response.weight.changed else None,
                weight_changed=parsed.response.weight.changed,
                smart_table_updated=smart_table_updated,
                weight_source_input=weight_source,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to save weight log: %s", exc)

        # In-batch history update
        self._context.add_record(
            dossier.smart_article,
            HistoryRecord(
                decision=decision.decision or "",
                ebay_price=dossier.ebay_price,
                reasoning_summary=parsed.response.reasoning_summary,
                created_at=datetime.utcnow(),
            ),
        )

        # Reputation API for fake/quality rejects
        if decision.decision == "REJECT" and decision.reject_reason in {"fake", "quality"}:
            rep_result = await report_invalid(
                config=self._config,
                ebay_item_id=dossier.ebay_item_id,
                seller_name=dossier.seller_name,
            )
            rep_payload = rep_result.__dict__
            result.reputation_api_result = rep_payload
            await self._storage.update_reputation_result(result_id, rep_payload)

        result.smart_table_updated = smart_table_updated
        result.warnings = warnings
        return result

    async def _save_error(
        self,
        dossier: Agent2Dossier,
        message: str,
        category: str,
        error_type: str = "input_validation",
    ) -> Agent2Result:
        decision = exit_model_error(message)
        return await self._save_exit(
            dossier,
            decision,
            warnings=[],
            raw_response=None,
            error_category=category,
            error_type=error_type,
        )

    async def _save_exit(
        self,
        dossier: Agent2Dossier,
        decision,
        warnings: List[str],
        raw_response: Optional[str],
        error_category: str,
        error_type: str,
    ) -> Agent2Result:
        if self._context and decision.status == "error":
            self._context.record_error(error_type)
        row = {
            "smart_article": dossier.smart_article,
            "ebay_item_id": dossier.ebay_item_id,
            "decision": decision.decision,
            "reject_reason": decision.reject_reason,
            "ebay_price": dossier.ebay_price,
            "max_price": decision.max_price,
            "reasoning_summary": None,
            "reasoning_full": None,
            "message_to_seller": None,
            "weight_changed": False,
            "weight_used": None,
            "weight_source_input": normalize_weight_source(dossier.weight_source),
            "smart_table_updated": False,
            "status": decision.status,
            "error_category": error_category,
            "error_message": decision.error_message,
            "error_type": error_type,
            "raw_response": raw_response if self._config.save_raw_response else None,
            "reputation_api_result": None,
            "warnings": warnings or None,
        }
        try:
            await self._storage.insert_result(row)
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to save Agent2 error: %s", exc)

        return Agent2Result(
            success=False,
            decision=decision.decision,
            reject_reason=decision.reject_reason,
            max_price=decision.max_price,
            reasoning_summary=None,
            message_to_seller=None,
            weight_changed=False,
            weight_used=None,
            smart_table_updated=False,
            raw_response=raw_response,
            error_message=decision.error_message,
            warnings=warnings,
        )

    async def _save_success_exit(
        self,
        dossier: Agent2Dossier,
        decision,
        parsed,
        warnings: List[str],
        raw_response: str,
    ) -> tuple[Optional[int], Agent2Result]:
        row = {
            "smart_article": dossier.smart_article,
            "ebay_item_id": dossier.ebay_item_id,
            "decision": decision.decision,
            "reject_reason": decision.reject_reason,
            "ebay_price": dossier.ebay_price,
            "max_price": decision.max_price,
            "reasoning_summary": parsed.response.reasoning_summary,
            "reasoning_full": parsed.reasoning_full,
            "message_to_seller": decision.message_to_seller,
            "weight_changed": parsed.response.weight.changed,
            "weight_used": parsed.response.weight.used,
            "weight_source_input": normalize_weight_source(dossier.weight_source),
            "smart_table_updated": False,
            "status": decision.status,
            "error_category": None,
            "error_message": None,
            "error_type": None,
            "raw_response": raw_response if self._config.save_raw_response else None,
            "reputation_api_result": None,
            "warnings": warnings or None,
        }
        try:
            result_id = await self._storage.insert_result(row)
        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to save Agent2 result: %s", exc)
            return None, Agent2Result(
                success=False,
                decision=decision.decision,
                reject_reason=decision.reject_reason,
                max_price=decision.max_price,
                reasoning_summary=parsed.response.reasoning_summary,
                message_to_seller=decision.message_to_seller,
                weight_changed=parsed.response.weight.changed,
                weight_used=parsed.response.weight.used,
                smart_table_updated=False,
                raw_response=raw_response,
                error_message="db_save_failed",
                warnings=warnings,
            )

        return result_id, Agent2Result(
            success=decision.status != "error",
            decision=decision.decision,
            reject_reason=decision.reject_reason,
            max_price=decision.max_price,
            reasoning_summary=parsed.response.reasoning_summary,
            message_to_seller=decision.message_to_seller,
            weight_changed=parsed.response.weight.changed,
            weight_used=parsed.response.weight.used,
            smart_table_updated=False,
            raw_response=raw_response,
            error_message=None,
            warnings=warnings,
        )


def _build_history_lines(records: List[HistoryRecord]) -> List[str]:
    lines: List[str] = []
    for record in records:
        price_str = "null" if record.ebay_price is None else str(record.ebay_price)
        summary = (record.reasoning_summary or "").replace("\"", "'")
        lines.append(f"[{record.decision}] ${price_str} - \"{summary}\"")
    return lines


def _route_decision(parsed) -> object:
    """@alg: agent-2-route-decision"""
    decision = parsed.response.decision
    if decision == "BUY":
        return exit_buy(parsed.response.max_price)
    if decision == "CLARIFY":
        return exit_clarify(parsed.response.max_price, parsed.response.message_to_seller)
    if decision == "REJECT":
        reason = parsed.response.reject_reason
        if reason == "fake":
            return exit_reject_fake()
        if reason == "quality":
            return exit_reject_quality()
        if reason == "incomplete":
            return exit_reject_incomplete()
        return exit_reject_price(parsed.response.max_price)
    return exit_model_error("Unknown decision")
