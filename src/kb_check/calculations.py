"""
Расчёты для KB Check.

Формула маржи (docs: margin-formula):
  max_buy_price = min_price_avito - delivery - margin
  delivery = weight_kg × $18
  margin = MAX(min_price_avito × 10%, $20)
"""
from decimal import Decimal
from typing import Optional

from src.config import DELIVERY_RATE_USD_PER_KG, MARGIN_PERCENT, MARGIN_MIN_USD


def calculate_delivery(weight_kg: Optional[Decimal]) -> Decimal:
    """Стоимость доставки из США в Россию.

    Если вес неизвестен — возвращает 0 (предварительный расчёт).
    """
    if weight_kg is None:
        return Decimal("0")
    return weight_kg * DELIVERY_RATE_USD_PER_KG


def calculate_margin(min_price_avito: Decimal) -> Decimal:
    """Требуемая маржа прибыли.

    MAX(10% от цены, $20 минимум).
    """
    percent_margin = min_price_avito * MARGIN_PERCENT
    return max(percent_margin, MARGIN_MIN_USD)


def calculate_max_buy_price(
    min_price_avito: Decimal,
    weight_kg: Optional[Decimal] = None
) -> tuple[Decimal, Decimal, Decimal]:
    """Максимальная цена покупки на eBay.

    Returns:
        (max_buy_price, delivery, margin)
    """
    delivery = calculate_delivery(weight_kg)
    margin = calculate_margin(min_price_avito)
    max_price = min_price_avito - delivery - margin
    return max_price, delivery, margin
