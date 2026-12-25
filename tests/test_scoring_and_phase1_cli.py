from __future__ import annotations

import json
from pathlib import Path
import subprocess

from codepulse import analyze_project
from codepulse.cli import main
from codepulse.scoring import GIT_WEIGHTS, STATIC_WEIGHTS


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(cwd),
            "-c",
            "user.name=Dev",
            "-c",
            "user.email=dev@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        capture_output=True,
        text=True,
        check=True,
    )


def _complex_hotspot_code(extra_round: int = 0) -> str:
    branches = "\n".join(
        f"    if val == {i}:\n"
        f"        for k in range({i + 1}):\n"
        f"            if (k % 2 == 0 and val > 0) or k == {extra_round}:\n"
        f"                total += k\n"
        for i in range(1, 18)
    )
    return (
        "# TODO: split monster processor\n"
        "# FIXME: race condition on concurrent refunds\n"
        "# BUG: rounding drift on multi-currency invoices\n"
        "class PaymentMonster:\n"
        "    def process_all(self, val: int) -> int:\n"
        "        total = 0\n"
        + "\n".join("    " + line for line in branches.splitlines())
        + "\n        return total\n"
    )


def test_empty_and_unsupported_projects_return_null_and_na_never_100(
    tmp_path: Path,
    capsys,
) -> None:
    # Directory with only markdown and text files (no supported source files)
    (tmp_path / "README.md").write_text("# Docs only\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("just notes\n", encoding="utf-8")

    json_out = tmp_path / "out" / "empty.json"
    rc = main([str(tmp_path), "--json", str(json_out), "--no-color"])
    assert rc == 0

    captured = capsys.readouterr().out
    assert "N/A" in captured
    assert "No supported source files were found" in captured
    assert "100.0 / 100" not in captured

    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["has_supported_files"] is False
    assert payload["health"]["overall_score"] is None
    assert payload["health"]["grade"] == "N/A"
    assert payload["files"] == []

    # Health gate --fail-under on empty project must fail (exit 1) because health is N/A
    rc_gate = main([str(tmp_path), "--fail-under", "70", "--quiet"])
    assert rc_gate == 1


def test_heuristic_dependency_weights_are_conservative_and_labeled_as_estimates(
    tmp_path: Path,
) -> None:
    assert GIT_WEIGHTS["estimated_coupling"] <= 0.06
    assert STATIC_WEIGHTS["estimated_coupling"] <= 0.10

    (tmp_path / "a.py").write_text("import b\ndef fa(): return b.fb()\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def fb(): return 1\n", encoding="utf-8")

    report = analyze_project(tmp_path, use_git=False)
    assert "heuristic estimates" in report.dependency_note.lower()
    for fr in report.files:
        coupling_factors = [f for f in fr.factors if f.key == "estimated_coupling"]
        assert len(coupling_factors) == 1
        assert coupling_factors[0].is_estimate is True
        assert "Estimated" in coupling_factors[0].label
        assert fr.static.to_dict()["dependencies_are_estimates"] is True


def test_risk_score_explainability_hotspot_ordering_and_non_git_scaling(
    tmp_path: Path,
) -> None:
    _git(tmp_path, "init")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text('"""Package init."""\n', encoding="utf-8")
    (tmp_path / "pkg" / "clean.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_clean.py").write_text(
        "from pkg.clean import add\ndef test_add(): assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    hotspot = tmp_path / "pkg" / "hotspot.py"
    hotspot.write_text(_complex_hotspot_code(0), encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "feat: initial modules")

    for step in range(1, 5):
        hotspot.write_text(_complex_hotspot_code(step) + f"\nEXTRA_{step} = {step}\n", encoding="utf-8")
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-m", f"fix: patch payment bug {step}")

    # 1. Git + Static mode
    git_report = analyze_project(tmp_path, use_git=True)
    assert git_report.analysis_mode == "git+static"
    assert git_report.health.overall_score is not None
    assert 0.0 <= git_report.health.overall_score <= 100.0

    by_path = {f.rel_path: f for f in git_report.files}
    hot_git = by_path["pkg/hotspot.py"]
    clean_git = by_path["pkg/clean.py"]
    init_git = by_path["pkg/__init__.py"]

    assert hot_git.risk_score > clean_git.risk_score
    assert hot_git.risk_score >= 60.0
    assert "Bug Magnet" in hot_git.predicted_issues
    assert init_git.risk_score < 5.0  # Trivial __init__.py not penalized for missing test

    for fr in git_report.files:
        assert 0.0 <= fr.risk_score <= 100.0
        assert round(min(100.0, sum(f.weighted_points for f in fr.factors)), 1) == fr.risk_score

    # 2. Static-Only mode (--no-git) still scales hotspot properly
    static_report = analyze_project(tmp_path, use_git=False)
    assert static_report.analysis_mode == "static-only"
    by_path_static = {f.rel_path: f for f in static_report.files}
    assert by_path_static["pkg/hotspot.py"].risk_score >= 60.0
    assert by_path_static["pkg/hotspot.py"].risk_score > by_path_static["pkg/clean.py"].risk_score
