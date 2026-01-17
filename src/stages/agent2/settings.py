"""Configuration helpers for Agent 2."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from src import config as global_config


@dataclass(frozen=True)
class Agent2Config:
    history_limit: int
    reference_photos_limit: Optional[int]
    tolerance_min: Decimal
    tolerance_max: Decimal
    margin_percent: Decimal
    margin_min_usd: Decimal
    delivery_per_kg: Decimal
    require_min_price_avito: bool
    include_clarify_in_median: bool
    include_reject_in_history: bool
    include_clarify_in_history: bool
    ignore_history: bool
    max_photos_per_request: int
    reputation_api_url: str
    reputation_api_timeout: float
    reputation_api_retry_attempts: int
    reputation_api_retry_base_delay: float
    vlm_provider: str
    vlm_model: str
    vlm_base_url: str
    vlm_api_key: str
    vlm_deployment_id: Optional[str]
    vlm_thinking_budget: Optional[int]
    vlm_timeout: float
    vlm_max_concurrent: int
    vlm_retry_attempts: int
    vlm_retry_base_delay: float
    vlm_max_tokens: Optional[int]
    vlm_temperature: Optional[float]
    save_raw_response: bool
    results_table: str
    weight_log_table: str
    smart_table: str
    smart_table_key: str
    smart_table_weight_col: str
    smart_table_volume_col: str
    auto_migrate: bool


def _to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def load_agent2_config() -> Agent2Config:
    """Load Agent 2 configuration from src.config."""
    return Agent2Config(
        history_limit=getattr(global_config, "AGENT2_HISTORY_LIMIT"),
        reference_photos_limit=getattr(global_config, "AGENT2_REFERENCE_PHOTOS_LIMIT"),
        tolerance_min=_to_decimal(getattr(global_config, "AGENT2_TOLERANCE_MIN")),
        tolerance_max=_to_decimal(getattr(global_config, "AGENT2_TOLERANCE_MAX")),
        margin_percent=_to_decimal(getattr(global_config, "AGENT2_MARGIN_PERCENT")),
        margin_min_usd=_to_decimal(getattr(global_config, "AGENT2_MARGIN_MIN_USD")),
        delivery_per_kg=_to_decimal(getattr(global_config, "AGENT2_DELIVERY_PER_KG")),
        require_min_price_avito=getattr(global_config, "AGENT2_REQUIRE_MIN_PRICE_AVITO"),
        include_clarify_in_median=getattr(global_config, "AGENT2_INCLUDE_CLARIFY_IN_MEDIAN"),
        include_reject_in_history=getattr(global_config, "AGENT2_INCLUDE_REJECT_IN_HISTORY"),
        include_clarify_in_history=getattr(global_config, "AGENT2_INCLUDE_CLARIFY_IN_HISTORY"),
        ignore_history=getattr(global_config, "AGENT2_IGNORE_HISTORY"),
        max_photos_per_request=getattr(global_config, "AGENT2_MAX_PHOTOS_PER_REQUEST"),
        reputation_api_url=getattr(global_config, "AGENT2_REPUTATION_API_URL"),
        reputation_api_timeout=float(getattr(global_config, "AGENT2_REPUTATION_API_TIMEOUT")),
        reputation_api_retry_attempts=int(getattr(global_config, "AGENT2_REPUTATION_API_RETRY_ATTEMPTS")),
        reputation_api_retry_base_delay=float(
            getattr(global_config, "AGENT2_REPUTATION_API_RETRY_BASE_DELAY")
        ),
        vlm_provider=getattr(global_config, "AGENT2_VLM_PROVIDER"),
        vlm_model=getattr(global_config, "AGENT2_VLM_MODEL"),
        vlm_base_url=getattr(global_config, "AGENT2_VLM_BASE_URL"),
        vlm_api_key=getattr(global_config, "AGENT2_VLM_API_KEY"),
        vlm_deployment_id=getattr(global_config, "AGENT2_VLM_DEPLOYMENT_ID", None),
        vlm_thinking_budget=getattr(global_config, "AGENT2_VLM_THINKING_BUDGET", None),
        vlm_timeout=float(getattr(global_config, "AGENT2_VLM_TIMEOUT")),
        vlm_max_concurrent=int(getattr(global_config, "AGENT2_VLM_MAX_CONCURRENT")),
        vlm_retry_attempts=int(getattr(global_config, "AGENT2_VLM_RETRY_ATTEMPTS")),
        vlm_retry_base_delay=float(getattr(global_config, "AGENT2_VLM_RETRY_BASE_DELAY")),
        vlm_max_tokens=getattr(global_config, "AGENT2_VLM_MAX_TOKENS", None),
        vlm_temperature=getattr(global_config, "AGENT2_VLM_TEMPERATURE", None),
        save_raw_response=bool(getattr(global_config, "AGENT2_SAVE_RAW_RESPONSE")),
        results_table=getattr(global_config, "AGENT2_RESULTS_TABLE"),
        weight_log_table=getattr(global_config, "AGENT2_WEIGHT_LOG_TABLE"),
        smart_table=getattr(global_config, "AGENT2_SMART_TABLE"),
        smart_table_key=getattr(global_config, "AGENT2_SMART_TABLE_KEY_COLUMN"),
        smart_table_weight_col=getattr(global_config, "AGENT2_SMART_TABLE_WEIGHT_COLUMN"),
        smart_table_volume_col=getattr(global_config, "AGENT2_SMART_TABLE_VOLUME_COLUMN"),
        auto_migrate=bool(getattr(global_config, "AGENT2_AUTO_MIGRATE")),
    )
