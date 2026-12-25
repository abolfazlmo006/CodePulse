"""Clean, tested pricing calculation rules."""

from __future__ import annotations


def apply_tier_multiplier(subtotal: float, tier: str) -> float:
    if subtotal <= 0:
        return 0.0
    multipliers = {
        "enterprise": 0.85,
        "pro": 0.92,
        "standard": 1.0,
    }
    return round(subtotal * multipliers.get(tier.lower(), 1.0), 2)


def clamp_discount(amount: float, max_cap: float) -> float:
    if amount <= 0:
        return 0.0
    return min(amount, max(0.0, max_cap))
