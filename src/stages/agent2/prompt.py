"""Prompt construction for Agent 2 VLM calls."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.models.agent2 import Agent2Dossier
from src.stages.agent2.settings import Agent2Config


@dataclass(frozen=True)
class PromptPayload:
    system_prompt: str
    user_content: List[Dict[str, Any]]


def _format_decimal(value: Optional[Decimal]) -> str:
    if value is None:
        return "null"
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _encode_image(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _build_system_prompt() -> str:
    return (
        "You are an expert in OEM automotive parts. "
        "Your task is to make a final decision about buying a specific eBay listing.\n"
        "Analysis order (strict): weight -> economics -> originality -> completeness -> decision.\n"
        "If the price is not profitable, do NOT analyze originality; return REJECT with reason price.\n"
        "Use these formulas: \n"
        "delivery = weight_kg * delivery_per_kg\n"
        "margin = max(min_price_avito * margin_percent, margin_min_usd)\n"
        "formula_max = min_price_avito - delivery - margin\n"
        "final_max = min(formula_max, dynamic_max, adjusted_by_weight)\n"
        "If min_price_usa is provided, final_max must NOT exceed min_price_usa.\n"
        "OEM criteria: brand OEM, packaging matches OEM, new condition, matches reference photos.\n"
        "FAKE criteria: any aftermarket or mismatch, refurbished/used signs, wrong branding.\n"
        "QUALITY: defects that affect the part (scratches, cracks, rust, deformation).\n"
        "COMPLETENESS: missing components -> REJECT incomplete; if strong doubts -> CLARIFY.\n"
        "Seller location China requires extra attention but is not an automatic reject.\n"
        "You must respond with a single JSON object only (no markdown).\n"
        "Valid decisions: BUY, REJECT, CLARIFY.\n"
        "For REJECT, include reject_reason: fake | price | quality | incomplete.\n"
        "For BUY or CLARIFY, include max_price > 0 (final_max after weight adjustment).\n"
        "Include reasoning_summary (1-2 sentences).\n"
        "If you change the weight, set weight.changed=true and include weight.used.\n"
        "If decision is CLARIFY, include message_to_seller in English when possible."
    )


def _select_photos(
    ebay_photos: List[bytes],
    reference_photos: List[bytes],
    limit: int,
    reference_limit: Optional[int],
) -> Tuple[List[bytes], List[bytes]]:
    if reference_limit is not None:
        reference_photos = reference_photos[:reference_limit]

    total_limit = max(0, int(limit))
    if total_limit <= 0:
        return [], []

    ebay_selected = ebay_photos[:total_limit]
    remaining = total_limit - len(ebay_selected)
    if remaining <= 0:
        return ebay_selected, []

    ref_selected = reference_photos[:remaining]
    return ebay_selected, ref_selected


def build_prompt(
    dossier: Agent2Dossier,
    config: Agent2Config,
    formula_max: Decimal,
    dynamic_max: Optional[Decimal],
    delivery: Decimal,
    history_lines: Iterable[str],
) -> PromptPayload:
    """@alg: agent-2-build-prompt

    Build system and user messages for VLM.
    """
    system_prompt = _build_system_prompt()

    ebay_photos, reference_photos = _select_photos(
        dossier.ebay_photos,
        dossier.reference_photos,
        config.max_photos_per_request,
        config.reference_photos_limit,
    )

    history_text = "\n".join(history_lines) if history_lines else "(empty)"

    user_text = (
        "EBAY LISTING DATA\n"
        f"ebay_item_id: {dossier.ebay_item_id}\n"
        f"smart_article: {dossier.smart_article}\n"
        f"title: {dossier.title}\n"
        f"condition: {dossier.condition}\n"
        f"seller_name: {dossier.seller_name}\n"
        f"seller_location: {dossier.seller_location}\n"
        f"ebay_price: {_format_decimal(dossier.ebay_price)}\n"
        "\nDESCRIPTION (full)\n"
        f"{dossier.description}\n"
        "\nITEM SPECIFICS (full JSON)\n"
        f"{json.dumps(dossier.item_specifics, ensure_ascii=False)}\n"
        "\nBRAND VALUES\n"
        f"{', '.join(dossier.brand_values)}\n"
        "\nARTICLE VALUES\n"
        f"{', '.join(dossier.article_values)}\n"
        "\nECONOMICS INPUT\n"
        f"min_price_avito: {_format_decimal(dossier.min_price_avito_usd)}\n"
        f"weight_kg: {_format_decimal(dossier.weight_kg)}\n"
        f"weight_source: {dossier.weight_source or 'null'}\n"
        f"min_price_usa: {_format_decimal(dossier.min_price_usa)}\n"
        f"formula_max: {_format_decimal(formula_max)}\n"
        f"dynamic_max: {_format_decimal(dynamic_max)}\n"
        f"delivery: {_format_decimal(delivery)}\n"
        "\nHISTORY (latest first)\n"
        f"{history_text}\n"
    )

    content: List[Dict[str, Any]] = [
        {"type": "text", "text": user_text},
        {"type": "text", "text": "\nEBAY PHOTOS (base64)\n"},
    ]

    for idx, photo in enumerate(ebay_photos, 1):
        b64 = _encode_image(photo)
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }
        )
        content.append({"type": "text", "text": f"ebay_photo_{idx}"})

    if reference_photos:
        content.append({"type": "text", "text": "\nREFERENCE PHOTOS (base64)\n"})

    for idx, photo in enumerate(reference_photos, 1):
        b64 = _encode_image(photo)
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            }
        )
        content.append({"type": "text", "text": f"reference_photo_{idx}"})

    return PromptPayload(system_prompt=system_prompt, user_content=content)
