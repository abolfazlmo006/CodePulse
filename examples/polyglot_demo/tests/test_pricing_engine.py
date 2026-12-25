from python_pricing.pricing_engine import apply_tier_multiplier, clamp_discount


def test_apply_tier_multiplier() -> None:
    assert apply_tier_multiplier(100.0, "enterprise") == 85.0
    assert apply_tier_multiplier(0.0, "pro") == 0.0


def test_clamp_discount() -> None:
    assert clamp_discount(80.0, 50.0) == 50.0
