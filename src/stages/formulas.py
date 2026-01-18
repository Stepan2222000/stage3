"""Shared formulas for validation and pricing logic."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Optional


@dataclass(frozen=True)
class PriceInputs:
    min_price_avito: Decimal
    weight_kg: Optional[Decimal]
    delivery_per_kg: Decimal
    margin_percent: Decimal
    margin_min_usd: Decimal


@dataclass(frozen=True)
class PriceOutputs:
    delivery: Decimal
    margin: Decimal
    formula_max: Decimal


def _to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def calculate_formula_max(inputs: PriceInputs) -> PriceOutputs:
    """@alg: agent-2-calc-formula-max

    Calculate delivery, margin, and formula_max.
    """
    weight_kg = inputs.weight_kg or Decimal("0")
    delivery = _to_decimal(weight_kg) * _to_decimal(inputs.delivery_per_kg)
    margin_percent = _to_decimal(inputs.margin_percent)
    margin_min = _to_decimal(inputs.margin_min_usd)
    margin = max(_to_decimal(inputs.min_price_avito) * margin_percent, margin_min)
    formula_max = _to_decimal(inputs.min_price_avito) - delivery - margin
    return PriceOutputs(delivery=delivery, margin=margin, formula_max=formula_max)


def calculate_dynamic_max(
    buy_prices: Iterable[Decimal],
    tolerance_min: Decimal,
    tolerance_max: Decimal,
    ignore_history: bool,
) -> Optional[Decimal]:
    """@alg: agent-2-calc-dynamic-max

    Calculate dynamic max price from BUY history.
    """
    if ignore_history:
        return None

    prices = [p for p in buy_prices if p is not None]
    if not prices:
        return None

    prices_sorted = sorted(prices)
    n = len(prices_sorted)
    mid = n // 2
    if n % 2 == 1:
        median = prices_sorted[mid]
    else:
        median = (prices_sorted[mid - 1] + prices_sorted[mid]) / Decimal("2")

    tol_min = _to_decimal(tolerance_min)
    tol_max = _to_decimal(tolerance_max)
    if n <= 2:
        tolerance = tol_max
    elif n >= 10:
        tolerance = tol_min
    else:
        # Linear interpolation between 2 and 10 records.
        factor = Decimal(n - 2) / Decimal(8)
        tolerance = tol_max - (tol_max - tol_min) * factor

    return median * (Decimal("1") + tolerance)


def calculate_max_buy_price(
    avito_price_usd: Decimal,
    margin_percent: Decimal,
    margin_min_usd: Decimal,
) -> Decimal:
    """@alg: avito-parser/calculate-max-buy-price

    max_buy_price = avito_price_usd - max(avito_price_usd * margin_percent, margin_min_usd)
    """
    price = _to_decimal(avito_price_usd)
    margin_by_percent = price * _to_decimal(margin_percent)
    margin = max(margin_by_percent, _to_decimal(margin_min_usd))
    return price - margin
