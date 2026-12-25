"""Cross-platform demo runner for CodePulse (Git + Static and Static-Only modes).

Copies `examples/polyglot_demo` into a temporary directory, synthesizes a realistic
multi-author Git commit history (including bug-fix commits and cross-language co-changes),
and executes CodePulse in both Git and Static-Only modes.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# Allow running `python examples/run_demo.py` directly from repo checkout
REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from codepulse.cli import main as codepulse_main  # noqa: E402


def _git(cwd: Path, *args: str, author: str = "Alice Chen", email: str = "alice@example.com") -> None:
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


def populate_demo_git_repo(source_demo: Path, target_repo: Path) -> None:
    """Copy polyglot_demo into target_repo and synthesize realistic multi-commit Git history."""
    shutil.copytree(source_demo, target_repo, dirs_exist_ok=True)
    _git(target_repo, "init")
    _git(target_repo, "add", ".")
    _git(
        target_repo,
        "commit",
        "-m",
        "feat: bootstrap polyglot e-commerce pricing, orders, checkout, and inventory",
        author="Alice Chen",
        email="alice@example.com",
    )

    orchestrator = target_repo / "csharp_orders" / "OrderOrchestrator.cs"
    checkout_ts = target_repo / "web_checkout" / "checkoutController.ts"
    tax_py = target_repo / "python_pricing" / "tax_reconciler.py"
    cart_js = target_repo / "web_checkout" / "legacyCartSync.js"
    ledger_java = (
        target_repo
        / "src"
        / "main"
        / "java"
        / "com"
        / "polyglot"
        / "inventory"
        / "InventoryLedger.java"
    )

    history_steps = [
        (
            [orchestrator, checkout_ts],
            "fix: align 3DS payment step-up status between OrderOrchestrator and checkoutController",
            "Bob Martinez",
            "bob@example.com",
        ),
        (
            [orchestrator, checkout_ts, tax_py],
            "feat: add express high-value threshold synchronization",
            "Sara Patel",
            "sara@example.com",
        ),
        (
            [tax_py, orchestrator],
            "fix: resolve multi-currency VAT rounding bug on enterprise coupons",
            "Alice Chen",
            "alice@example.com",
        ),
        (
            [cart_js, checkout_ts],
            "hotfix: prevent null SKU crash during legacy cart merge",
            "Bob Martinez",
            "bob@example.com",
        ),
        (
            [orchestrator, checkout_ts],
            "fix: patch duplicate refund retry code across checkout and order pipeline",
            "Sara Patel",
            "sara@example.com",
        ),
        (
            [ledger_java],
            "fix: guard warehouse backorder reservation against negative stock count",
            "Alice Chen",
            "alice@example.com",
        ),
    ]

    for idx, (targets, message, author, email) in enumerate(history_steps, start=1):
        for fpath in targets:
            prefix = "#" if fpath.suffix == ".py" else "//"
            original = fpath.read_text(encoding="utf-8")
            fpath.write_text(
                f"{original}\n{prefix} Revision {idx}: {message}\n",
                encoding="utf-8",
            )
        _git(target_repo, "add", ".")
        _git(target_repo, "commit", "-m", message, author=author, email=email)


def run_demo(output_base: Path, quiet: bool = False) -> tuple[int, int]:
    demo_src = REPO_ROOT / "examples" / "polyglot_demo"
    git_out = output_base / "git_mode"
    static_out = output_base / "static_mode"

    with tempfile.TemporaryDirectory(
        prefix="codepulse_polyglot_",
        ignore_cleanup_errors=True,
    ) as tmp_dir:
        synth_repo = Path(tmp_dir) / "polyglot_shop"
        populate_demo_git_repo(demo_src, synth_repo)

        git_args = [str(synth_repo), "--output-dir", str(git_out), "--top", "10"]
        if quiet:
            git_args.append("--quiet")
        rc_git = codepulse_main(git_args)

    static_args = [str(demo_src), "--no-git", "--output-dir", str(static_out), "--top", "10"]
    if quiet:
        static_args.append("--quiet")
    rc_static = codepulse_main(static_args)
    return rc_git, rc_static


def main() -> int:
    parser = argparse.ArgumentParser(description="Run CodePulse polyglot demo in Git and Static modes.")
    parser.add_argument(
        "--output-dir",
        default=str(REPO_ROOT / "reports" / "demo"),
        help="Output folder for generated JSON and HTML demo reports.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress terminal dashboard output.",
    )
    args = parser.parse_args()
    rc_git, rc_static = run_demo(Path(args.output_dir), quiet=args.quiet)
    return 0 if (rc_git == 0 and rc_static == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
