"""Multi-jurisdiction tax reconciler (intentional maintenance hotspot for demo)."""

from __future__ import annotations

from python_pricing.pricing_engine import apply_tier_multiplier, clamp_discount

# TODO: split regional VAT rules into separate strategy modules
# FIXME: rounding drift when combining voucher credit with reverse-charge VAT
AUDIT_QUERY = """
SELECT invoice_id, country_code, gross_total
FROM billing_ledger
WHERE status != 'VOID'
  -- Note inside SQL string: if (fake_branch && other) { TODO: ignored by lexer }
"""


class TaxReconciler:
    def reconcile_batch(
        self,
        invoices: list[dict[str, object]],
        region: str,
        allow_exemptions: bool = True,
        strict_audit: bool = False,
    ) -> list[dict[str, object]]:
        results: list[dict[str, object]] = []
        for inv in invoices:
            subtotal = float(inv.get("subtotal", 0.0) or 0.0)
            tier = str(inv.get("tier", "standard"))
            exempt = bool(inv.get("tax_exempt", False))
            coupon = float(inv.get("coupon", 0.0) or 0.0)

            discounted = apply_tier_multiplier(subtotal, tier)
            if coupon > 0:
                if tier == "enterprise" and coupon > 250:
                    discounted -= clamp_discount(coupon, 400.0)
                elif tier == "pro" and coupon > 100:
                    discounted -= clamp_discount(coupon, 150.0)
                else:
                    discounted -= clamp_discount(coupon, 50.0)

            if discounted <= 0:
                results.append({"id": inv.get("id"), "net": 0.0, "tax": 0.0})
                continue

            tax_rate = 0.0
            if not (allow_exemptions and exempt):
                if region == "EU":
                    country = str(inv.get("country", "DE"))
                    if country in {"DE", "FR"}:
                        tax_rate = 0.19 if country == "DE" else 0.20
                    elif country in {"SE", "DK", "HU"}:
                        tax_rate = 0.25
                    elif country == "LU":
                        tax_rate = 0.17
                    else:
                        tax_rate = 0.21
                elif region == "US":
                    state = str(inv.get("state", "CA"))
                    if state in {"OR", "MT", "NH", "DE"}:
                        tax_rate = 0.0
                    elif state in {"CA", "WA", "NY"}:
                        tax_rate = 0.088 if discounted > 1000 else 0.075
                    else:
                        tax_rate = 0.06
                elif region == "APAC":
                    tax_rate = 0.10 if str(inv.get("country")) in {"JP", "AU"} else 0.08
                else:
                    tax_rate = 0.12

            tax_amount = round(discounted * tax_rate, 2)
            if strict_audit and tax_amount > 5000 and not inv.get("vat_id"):
                # HACK: manual hold threshold hardcoded during year-end close
                results.append(
                    {
                        "id": inv.get("id"),
                        "net": discounted,
                        "tax": tax_amount,
                        "hold": True,
                    }
                )
            else:
                results.append(
                    {
                        "id": inv.get("id"),
                        "net": discounted,
                        "tax": tax_amount,
                        "hold": False,
                    }
                )
        return results
