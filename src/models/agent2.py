"""Pydantic models for Agent 2."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class WeightInfo(BaseModel):
    changed: bool
    used: Optional[Decimal] = None
    visual_estimate: Optional[bool] = None

    class Config:
        arbitrary_types_allowed = True


class Agent2Response(BaseModel):
    decision: str
    reasoning_summary: str
    max_price: Optional[Decimal] = None
    reject_reason: Optional[str] = None
    message_to_seller: Optional[str] = None
    weight: WeightInfo

    class Config:
        arbitrary_types_allowed = True


class Agent2Dossier(BaseModel):
    ebay_item_id: str
    ebay_photos: List[bytes]
    reference_photos: List[bytes]
    title: str
    description: str
    condition: str
    seller_name: str
    seller_location: str
    ebay_price: Decimal
    item_specifics: Dict[str, Any]
    brand_values: List[str]
    article_values: List[str]
    min_price_avito_usd: Decimal
    weight_kg: Optional[Decimal] = None
    weight_source: Optional[str] = None
    volume_cm3: Optional[Decimal] = None
    dimensions_cm: Optional[Dict[str, Decimal]] = None
    min_price_usa: Optional[Decimal] = None
    smart_article: str

    class Config:
        arbitrary_types_allowed = True


class Agent2Result(BaseModel):
    success: bool
    decision: Optional[str] = None
    reject_reason: Optional[str] = None
    max_price: Optional[Decimal] = None
    reasoning_summary: Optional[str] = None
    message_to_seller: Optional[str] = None
    weight_changed: bool = False
    weight_used: Optional[Decimal] = None
    smart_table_updated: bool = False
    raw_response: Optional[str] = None
    error_message: Optional[str] = None
    reputation_api_result: Optional[Dict[str, Any]] = None
    warnings: List[str] = Field(default_factory=list)

    class Config:
        arbitrary_types_allowed = True
