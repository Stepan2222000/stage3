"""Parse and validate VLM responses for Agent 2."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from src.models.agent2 import Agent2Response, WeightInfo


_ALLOWED_DECISIONS = {"BUY", "REJECT", "CLARIFY"}
_ALLOWED_REJECT_REASONS = {"fake", "price", "quality", "incomplete"}


@dataclass(frozen=True)
class ParsedResponse:
    response: Agent2Response
    reasoning_full: str
    raw_json: Dict[str, Any]
    warnings: List[str]


class ResponseParseError(ValueError):
    pass


def _to_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _extract_json_object(text: str) -> Tuple[str, str]:
    """Extract a single JSON object and return (reasoning_text, json_text)."""
    if not text:
        raise ResponseParseError("Empty response")

    spans: List[Tuple[int, int]] = []
    in_string = False
    escape = False
    depth = 0
    start = None

    for idx, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            if depth == 0:
                start = idx
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    spans.append((start, idx + 1))
                    start = None

    # Only one JSON object is allowed (reasoning before is OK).
    valid_spans: List[Tuple[int, int]] = []
    for start, end in spans:
        fragment = text[start:end]
        try:
            obj = json.loads(fragment)
        except Exception:
            continue
        if isinstance(obj, dict):
            valid_spans.append((start, end))

    if len(valid_spans) != 1:
        raise ResponseParseError("Response must contain exactly one JSON object")

    start, end = valid_spans[0]
    trailing = text[end:].strip()
    if trailing:
        raise ResponseParseError("Trailing text after JSON object")

    reasoning = text[:start].strip()
    json_text = text[start:end]
    return reasoning, json_text


def parse_vlm_response(raw_text: str, ebay_price: Decimal) -> ParsedResponse:
    """@alg: agent-2-parse-vlm-response

    Parse and validate response text from VLM.
    """
    reasoning_full, json_text = _extract_json_object(raw_text)
    try:
        data = json.loads(json_text)
    except Exception as exc:
        raise ResponseParseError(f"Invalid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise ResponseParseError("JSON response must be an object")

    warnings: List[str] = []

    decision_raw = data.get("decision")
    if not decision_raw:
        raise ResponseParseError("decision is required")
    decision = str(decision_raw).upper()
    if decision not in _ALLOWED_DECISIONS:
        raise ResponseParseError(f"Invalid decision: {decision}")

    reasoning_summary = data.get("reasoning_summary")
    if not reasoning_summary or not str(reasoning_summary).strip():
        raise ResponseParseError("reasoning_summary is required")

    reject_reason = data.get("reject_reason")
    if decision == "REJECT":
        if not reject_reason:
            raise ResponseParseError("reject_reason is required for REJECT")
        reject_reason = str(reject_reason).lower()
        if reject_reason not in _ALLOWED_REJECT_REASONS:
            raise ResponseParseError(f"Invalid reject_reason: {reject_reason}")
    else:
        reject_reason = None

    max_price = _to_decimal(data.get("max_price")) if decision in {"BUY", "CLARIFY"} else None
    if decision in {"BUY", "CLARIFY"}:
        if max_price is None or max_price <= 0:
            raise ResponseParseError("max_price must be > 0 for BUY/CLARIFY")
        if decision == "CLARIFY":
            if _to_decimal(ebay_price) is not None and _to_decimal(ebay_price) > max_price:
                raise ResponseParseError("CLARIFY with ebay_price > max_price is invalid")

    weight_obj = data.get("weight")
    if not isinstance(weight_obj, dict):
        raise ResponseParseError("weight object is required")

    weight_changed = weight_obj.get("changed")
    if weight_changed is None:
        raise ResponseParseError("weight.changed is required")

    weight_used = _to_decimal(weight_obj.get("used"))
    if bool(weight_changed) and weight_used is None:
        raise ResponseParseError("weight.used is required when weight.changed=true")

    weight_visual = weight_obj.get("visual_estimate")

    message_to_seller = data.get("message_to_seller")
    if decision == "CLARIFY" and not message_to_seller:
        warnings.append("message_to_seller_missing")

    response = Agent2Response(
        decision=decision,
        reasoning_summary=str(reasoning_summary).strip(),
        max_price=max_price,
        reject_reason=reject_reason,
        message_to_seller=message_to_seller,
        weight=WeightInfo(
            changed=bool(weight_changed),
            used=weight_used,
            visual_estimate=bool(weight_visual) if weight_visual is not None else None,
        ),
    )

    return ParsedResponse(
        response=response,
        reasoning_full=reasoning_full,
        raw_json=data,
        warnings=warnings,
    )
