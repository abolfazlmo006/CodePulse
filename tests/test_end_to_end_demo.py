from __future__ import annotations

import json
from pathlib import Path
import subprocess

from codepulse.cli import main as codepulse_main


def _git(
    cwd: Path,
    *args: str,
    author: str = "Alice Chen",
    email: str = "alice@example.com",
) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(cwd),
            "-c",
            f"user.name={author}",
            "-c",
            f"user.email={email}",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def _create_polyglot_fixture(root: Path) -> None:
    """Create a realistic five-language project (Python, C#, TS, JS, Java) with partial test coverage."""
    files: dict[str, str] = {
        "python_pricing/pricing_engine.py": (
            "def apply_tier_multiplier(subtotal: float, tier: str) -> float:\n"
            "    if subtotal <= 0:\n"
            "        return 0.0\n"
            "    rates = {'enterprise': 0.85, 'pro': 0.92, 'standard': 1.0}\n"
            "    return round(subtotal * rates.get(tier.lower(), 1.0), 2)\n"
        ),
        "python_pricing/tax_reconciler.py": (
            "from python_pricing.pricing_engine import apply_tier_multiplier\n\n"
            "# TODO: split regional VAT rules into separate strategy modules\n"
            "# FIXME: rounding drift on reverse-charge VAT\n"
            'SQL = """\nSELECT * FROM invoices WHERE note != "if (fake) { TODO }"\n"""\n\n'
            "class TaxReconciler:\n"
            "    def reconcile(self, invoices: list[dict], region: str, strict: bool = False) -> list[float]:\n"
            "        out: list[float] = []\n"
            "        for inv in invoices:\n"
            "            net = apply_tier_multiplier(float(inv.get('subtotal', 0.0)), str(inv.get('tier', 'standard')))\n"
            "            if net <= 0:\n"
            "                out.append(0.0)\n"
            "                continue\n"
            "            if region == 'EU':\n"
            "                country = inv.get('country', 'DE')\n"
            "                if country in {'DE', 'FR'}:\n"
            "                    rate = 0.19 if country == 'DE' else 0.20\n"
            "                elif country in {'SE', 'DK'}:\n"
            "                    rate = 0.25\n"
            "                else:\n"
            "                    rate = 0.21\n"
            "            elif region == 'US':\n"
            "                state = inv.get('state', 'CA')\n"
            "                rate = 0.0 if state in {'OR', 'MT'} else (0.088 if net > 1000 else 0.06)\n"
            "            else:\n"
            "                rate = 0.10\n"
            "            if strict and net * rate > 5000 and not inv.get('vat_id'):\n"
            "                out.append(-1.0)\n"
            "            else:\n"
            "                out.append(round(net * (1.0 + rate), 2))\n"
            "        return out\n"
        ),
        "tests/test_pricing_engine.py": (
            "from python_pricing.pricing_engine import apply_tier_multiplier\n\n"
            "def test_tier() -> None:\n"
            "    assert apply_tier_multiplier(100.0, 'enterprise') == 85.0\n"
        ),
        "csharp_orders/DiscountPolicy.cs": (
            "namespace PolyglotShop.Orders;\n\n"
            "public sealed class DiscountPolicy\n"
            "{\n"
            "    public decimal ComputeCredit(decimal total, int orders)\n"
            "    {\n"
            "        if (total <= 0m || orders <= 0) { return 0m; }\n"
            "        return orders >= 10 ? total * 0.05m : total * 0.02m;\n"
            "    }\n"
            "}\n"
        ),
        "csharp_orders/OrderOrchestrator.cs": (
            "using System;\n"
            "using System.Collections.Generic;\n"
            "using PolyglotShop.Orders;\n\n"
            "namespace PolyglotShop.Checkout;\n\n"
            "// FIXME: split validation, fraud rules, and routing\n"
            "// BUG: duplicate memo on partial refund retry\n"
            "public class OrderOrchestrator\n"
            "{\n"
            "    private readonly DiscountPolicy _policy = new();\n"
            "    public string Execute(string? customerId, List<decimal> items, string method, bool express, int orders)\n"
            "    {\n"
            '        var archive = @"C:\\Archive\\if (fake) { TODO }\\";\n'
            '        var rawCfg = """\n            { "check": "if (rawFake && x) { FIXME }" }\n            """;\n'
            "        if (string.IsNullOrWhiteSpace(customerId) || items.Count == 0) { return \"INVALID\"; }\n"
            "        decimal gross = 0m;\n"
            "        foreach (var line in items)\n"
            "        {\n"
            "            if (line < 0m)\n"
            "            {\n"
            "                if (method == \"CREDIT\") { gross += line; } else { return \"REJECTED\"; }\n"
            "            }\n"
            "            else if (line > 25000m && express)\n"
            "            {\n"
            "                // TODO: configurable express threshold\n"
            "                return \"FRAUD_REVIEW\";\n"
            "            }\n"
            "            else { gross += line; }\n"
            "        }\n"
            "        var net = Math.Max(0m, gross - _policy.ComputeCredit(gross, orders));\n"
            "        if (method == \"CARD\" && net > 10000m && orders < 2) { return \"3DS_REQUIRED\"; }\n"
            "        if (method == \"WIRE\" && express) { return \"NO_EXPRESS_WIRE\"; }\n"
            '        return $"OK:{customerId}:{net:0.00}:{archive.Length}:{rawCfg.Length}";\n'
            "    }\n"
            "}\n"
        ),
        "csharp_orders.Tests/DiscountPolicyTests.cs": (
            "using PolyglotShop.Orders;\n"
            "namespace PolyglotShop.Orders.Tests;\n"
            "public class DiscountPolicyTests {\n"
            "    public void ChecksLoyaltyCredit() { var p = new DiscountPolicy(); }\n"
            "}\n"
        ),
        "web_checkout/currencyFormat.ts": (
            "export function formatMoney(cents: number, currency = 'USD'): string {\n"
            "    const safe = Number.isFinite(cents) ? cents : 0;\n"
            "    return `${currency} ${(safe / 100).toFixed(2)}`;\n"
            "}\n"
        ),
        "web_checkout/__tests__/currencyFormat.spec.ts": (
            "import { formatMoney } from '../currencyFormat';\n"
            "export const ok = formatMoney(500) === 'USD 5.00';\n"
        ),
        "web_checkout/legacyCartSync.js": (
            "// HACK: legacy cart merger\n"
            "// TODO: remove nested merge loop\n"
            "export function syncLegacyCart(localItems, remoteItems) {\n"
            "    const out = [];\n"
            "    if (!Array.isArray(localItems) && !Array.isArray(remoteItems)) { return out; }\n"
            "    for (let i = 0; i < (localItems || []).length; i += 1) {\n"
            "        const item = localItems[i];\n"
            "        if (item && item.sku && item.qty > 0) { out.push({ sku: item.sku, qty: item.qty }); }\n"
            "    }\n"
            "    for (let j = 0; j < (remoteItems || []).length; j += 1) {\n"
            "        const r = remoteItems[j];\n"
            "        if (r && r.sku && r.qty > 0) {\n"
            "            for (let k = 0; k < out.length; k += 1) {\n"
            "                if (out[k].sku === r.sku && r.qty > out[k].qty) { out[k].qty = r.qty; }\n"
            "            }\n"
            "        }\n"
            "    }\n"
            "    return out;\n"
            "}\n"
        ),
        "web_checkout/checkoutController.ts": (
            "import { formatMoney } from './currencyFormat';\n"
            "import { syncLegacyCart } from './legacyCartSync';\n\n"
            "// FIXME: decouple checkout banner from payment retry state\n"
            "export class CheckoutController {\n"
            "    submit(session?: { userId?: string; currency?: string }, localItems = [], remoteItems = [], code = 'CARD'): string {\n"
            "        if (!session?.userId) { return 'AUTH_REQUIRED'; }\n"
            "        const merged = syncLegacyCart(localItems, remoteItems);\n"
            "        if (merged.length === 0) { return 'EMPTY'; }\n"
            "        let cents = 0;\n"
            "        for (const item of merged) {\n"
            "            if (item.qty > 100 && code === 'COD') { return 'COD_LIMIT'; }\n"
            "            cents += item.qty * 1000;\n"
            "        }\n"
            "        const msg = `Summary ${session.userId}: if (fake) { TODO } ${formatMoney(cents, session?.currency ?? 'USD')}`;\n"
            "        if (code === 'CARD' && cents > 500000) { return `3DS:${msg}`; }\n"
            "        return `OK:${msg}`;\n"
            "    }\n"
            "}\n"
        ),
        "src/main/java/com/polyglot/inventory/StockItem.java": (
            "package com.polyglot.inventory;\n\n"
            "public class StockItem {\n"
            "    private final String sku;\n"
            "    private final int available;\n"
            "    public StockItem(String sku, int available) {\n"
            "        this.sku = sku;\n"
            "        this.available = Math.max(0, available);\n"
            "    }\n"
            "    public int getAvailable() { return available; }\n"
            "}\n"
        ),
        "src/main/java/com/polyglot/inventory/InventoryLedger.java": (
            "package com.polyglot.inventory;\n\n"
            "import java.util.List;\n\n"
            "// TODO: split reservation from backorder allocation\n"
            "// FIXME: lock contention on flash sales\n"
            "public class InventoryLedger {\n"
            "    public String reserve(List<StockItem> stock, int qty, boolean backorder, boolean vip) {\n"
            '        String sql = """\n            SELECT sku FROM bins WHERE note != "if (fake) { TODO }"\n            """;\n'
            "        if (stock == null || stock.isEmpty() || qty <= 0) { return \"INVALID\"; }\n"
            "        int rem = qty;\n"
            "        for (StockItem item : stock) {\n"
            "            if (item.getAvailable() > 0) {\n"
            "                if (item.getAvailable() >= rem) { rem = 0; break; }\n"
            "                rem -= item.getAvailable();\n"
            "            }\n"
            "        }\n"
            "        if (rem == 0) { return \"FULL:\" + sql.length(); }\n"
            "        if (backorder && (vip || rem <= 10)) { return \"BACKORDER:\" + rem; }\n"
            "        return \"SHORT:\" + rem;\n"
            "    }\n"
            "}\n"
        ),
        "src/test/java/com/polyglot/inventory/StockItemTest.java": (
            "package com.polyglot.inventory;\n\n"
            "public class StockItemTest {\n"
            "    public void clampsNegativeStock() {\n"
            "        StockItem item = new StockItem(\"A\", -1);\n"
            "    }\n"
            "}\n"
        ),
    }

    for rel, content in files.items():
        fpath = root / Path(rel)
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(content, encoding="utf-8")


def test_polyglot_end_to_end_in_git_and_nongit_modes_across_all_five_languages(
    tmp_path: Path,
    capsys,
) -> None:
    repo = tmp_path / "polyglot_shop"
    _create_polyglot_fixture(repo)
    _git(repo, "init")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: initial polyglot commerce modules")

    orchestrator = repo / "csharp_orders" / "OrderOrchestrator.cs"
    checkout_ts = repo / "web_checkout" / "checkoutController.ts"
    tax_py = repo / "python_pricing" / "tax_reconciler.py"

    commits = [
        (
            [orchestrator, checkout_ts],
            "fix: align 3DS step-up status between OrderOrchestrator and checkoutController",
            "Bob Martinez",
            "bob@example.com",
        ),
        (
            [orchestrator, checkout_ts, tax_py],
            "feat: sync express high-value threshold",
            "Sara Patel",
            "sara@example.com",
        ),
        (
            [orchestrator, checkout_ts],
            "fix: patch duplicate refund retry code across order and checkout",
            "Alice Chen",
            "alice@example.com",
        ),
    ]
    for idx, (targets, msg, author, email) in enumerate(commits, start=1):
        for target in targets:
            prefix = "#" if target.suffix == ".py" else "//"
            target.write_text(
                target.read_text(encoding="utf-8") + f"\n{prefix} rev {idx}\n",
                encoding="utf-8",
            )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", msg, author=author, email=email)

    git_out = tmp_path / "out_git"
    static_out = tmp_path / "out_static"

    rc_git = codepulse_main([str(repo), "--output-dir", str(git_out), "--top", "10"])
    rc_static = codepulse_main([str(repo), "--no-git", "--output-dir", str(static_out), "--top", "10"])
    assert rc_git == 0
    assert rc_static == 0

    term_out = capsys.readouterr().out
    assert "OrderOrchestrator.cs" in term_out
    assert "tax_reconciler.py" in term_out
    assert "InventoryLedger.java" in term_out

    git_json = git_out / "codepulse-report.json"
    git_html = git_out / "codepulse-report.html"
    static_json = static_out / "codepulse-report.json"
    static_html = static_out / "codepulse-report.html"

    for artifact in (git_json, git_html, static_json, static_html):
        assert artifact.exists()
        assert artifact.stat().st_size > 500

    git_data = json.loads(git_json.read_text(encoding="utf-8"))
    static_data = json.loads(static_json.read_text(encoding="utf-8"))

    expected_langs = {"Python", "C#", "JavaScript", "TypeScript", "Java"}
    assert set(git_data["language_summary"].keys()) == expected_langs
    assert set(static_data["language_summary"].keys()) == expected_langs
    assert git_data["analysis_mode"] == "git+static"
    assert static_data["analysis_mode"] == "static-only"

    co_pairs = {
        tuple(sorted((link["file_a"], link["file_b"])))
        for link in git_data["git_summary"]["co_change_links"]
    }
    assert (
        "csharp_orders/OrderOrchestrator.cs",
        "web_checkout/checkoutController.ts",
    ) in co_pairs

    for data in (git_data, static_data):
        scores = {f["rel_path"]: f["risk_score"] for f in data["files"]}
        assert scores["csharp_orders/OrderOrchestrator.cs"] > scores["csharp_orders/DiscountPolicy.cs"]
        assert scores["python_pricing/tax_reconciler.py"] > scores["python_pricing/pricing_engine.py"]
        assert scores["web_checkout/checkoutController.ts"] > scores["web_checkout/currencyFormat.ts"]
        assert (
            scores["src/main/java/com/polyglot/inventory/InventoryLedger.java"]
            > scores["src/main/java/com/polyglot/inventory/StockItem.java"]
        )

    html_text = git_html.read_text(encoding="utf-8")
    assert html_text.count("<svg") >= 3
    assert 'id="toggle-details-btn"' in html_text
    assert 'data-sort="score"' in html_text

    files_by_path = {f["rel_path"]: f for f in git_data["files"]}
    java_ledger = files_by_path["src/main/java/com/polyglot/inventory/InventoryLedger.java"]
    assert java_ledger["static_metrics"]["dependencies_are_estimates"] is True
    assert (
        "src/main/java/com/polyglot/inventory/StockItem.java"
        in java_ledger["static_metrics"]["estimated_internal_dependencies"]
    )
