from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from codepulse.git_analyzer import analyze_git_history


def _git(cwd: Path, *args: str, author_name: str = "Alice", author_email: str = "alice@example.com") -> None:
    res = subprocess.run(
        [
            "git",
            "-C",
            str(cwd),
            "-c",
            f"user.name={author_name}",
            "-c",
            f"user.email={author_email}",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        pytest.fail(f"git {' '.join(args)} failed: {res.stderr}")


def test_non_git_and_zero_commit_git_repo_return_graceful_summary(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    assert analyze_git_history(plain, set()).is_git_repo is False

    empty_git = tmp_path / "empty_git"
    empty_git.mkdir()
    _git(empty_git, "init")
    summary = analyze_git_history(empty_git, set())
    assert summary.is_git_repo is False
    assert summary.commits_analyzed == 0


def test_git_churn_bugfix_word_boundaries_authors_and_renames(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    old_file = tmp_path / "legacy_billing.py"
    old_file.write_text("def bill(x):\n    return x\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    # Notice "prefix" contains "fix" as substring — must NOT count as a bug-fix commit!
    _git(tmp_path, "commit", "-m", "feat: add currency prefix helper", author_name="Alice")

    old_file.write_text("def bill(x):\n    return max(0, x)\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(
        tmp_path,
        "commit",
        "-m",
        "fix: handle negative invoice crash",
        author_name="Bob",
        author_email="bob@example.com",
    )

    # Rename file and modify once more
    _git(tmp_path, "mv", "legacy_billing.py", "billing.py")
    (tmp_path / "billing.py").write_text(
        "def bill(x):\n    if x is None:\n        return 0\n    return max(0, x)\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "refactor: rename billing module", author_name="Alice")

    summary = analyze_git_history(tmp_path, {"billing.py"})
    assert summary.is_git_repo is True
    assert summary.commits_analyzed == 3
    assert summary.bug_fix_commits_total == 1

    fm = summary.file_metrics["billing.py"]
    assert fm.commit_count == 3
    assert fm.bug_fix_commits == 1
    assert fm.distinct_authors == 2
    assert fm.total_churn > 0


def test_co_change_detects_coupled_pairs_and_skips_mega_commits(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    a = tmp_path / "order.py"
    b = tmp_path / "inventory.py"
    for step in range(3):
        a.write_text(f"x = {step}\n", encoding="utf-8")
        b.write_text(f"y = {step}\n", encoding="utf-8")
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-m", f"feat: sync order and inventory {step}")

    # Create a 30-file mass formatting commit — must NOT pollute co-change pairs!
    known = {"order.py", "inventory.py"}
    for idx in range(30):
        name = f"bulk_{idx}.py"
        (tmp_path / name).write_text(f"v = {idx}\n", encoding="utf-8")
        known.add(name)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "chore: format entire codebase")

    summary = analyze_git_history(tmp_path, known)
    pairs = {(link.file_a, link.file_b) for link in summary.co_change_links}
    assert ("inventory.py", "order.py") in pairs
    assert len(pairs) == 1
