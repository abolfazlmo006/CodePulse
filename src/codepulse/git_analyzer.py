"""Single-pass Git history and temporal co-change coupling analyzer."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from itertools import combinations
import math
from pathlib import Path
import re
import subprocess

from codepulse.models import CoChangeLink, GitFileMetrics, GitRepoSummary
from codepulse.scanner import normalize_logical_path

_COMMIT_MARKER = "__CP_COMMIT__"
_FIELD_SEP = "\x1f"
_MAX_COCHANGE_FILES_PER_COMMIT = 25
_DECAY_TAU_DAYS = 60.0

_BUGFIX_RE = re.compile(
    r"\b(?:fix(?:e[sd]|ing)?|bugs?|bugfix(?:es)?|hotfix(?:es)?|defects?|"
    r"crash(?:e[sd]|ing)?|regressions?|patch(?:e[sd])?|issues?|resolv(?:e[sd]|ing))\b",
    re.IGNORECASE,
)


def _run_git(cwd: Path, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def resolve_git_numstat_path(raw_path: str) -> tuple[str | None, str]:
    """Parse a git --numstat path (including rename notations) into (old_path_or_None, new_path)."""
    cleaned = raw_path.strip()
    if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
        cleaned = cleaned[1:-1].replace('\\"', '"').replace("\\\\", "\\")

    if "{" in cleaned and "=>" in cleaned and "}" in cleaned:
        old_expanded = re.sub(
            r"\{([^{}]*?)\s*=>\s*([^{}]*?)\}",
            lambda m: m.group(1).strip(),
            cleaned,
        )
        new_expanded = re.sub(
            r"\{([^{}]*?)\s*=>\s*([^{}]*?)\}",
            lambda m: m.group(2).strip(),
            cleaned,
        )
        return normalize_logical_path(old_expanded), normalize_logical_path(new_expanded)

    if " => " in cleaned:
        old_part, new_part = cleaned.split(" => ", 1)
        return normalize_logical_path(old_part), normalize_logical_path(new_part)

    return None, normalize_logical_path(cleaned)


def is_bugfix_message(subject: str) -> bool:
    return bool(_BUGFIX_RE.search(subject))


def _parse_iso_datetime(iso_str: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(iso_str.strip())
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def analyze_git_history(
    root: Path,
    known_rel_paths: set[str],
    max_commits: int = 500,
    since_days: int | None = None,
    estimated_dep_pairs: set[tuple[str, str]] | None = None,
    now_utc: datetime | None = None,
) -> GitRepoSummary:
    """Mine Git commit history in a single subprocess pass; return graceful non-Git summary when unavailable."""
    resolved_root = root.resolve()
    check_tree = _run_git(resolved_root, ["rev-parse", "--show-toplevel"])
    if check_tree is None or check_tree.returncode != 0:
        return GitRepoSummary(is_git_repo=False)

    toplevel_raw = check_tree.stdout.strip()
    if not toplevel_raw:
        return GitRepoSummary(is_git_repo=False)

    try:
        git_toplevel = Path(toplevel_raw).resolve()
        sub_rel = resolved_root.relative_to(git_toplevel)
        sub_prefix = "" if sub_rel == Path(".") else normalize_logical_path(sub_rel.as_posix())
    except ValueError:
        sub_prefix = ""

    check_head = _run_git(resolved_root, ["rev-parse", "--verify", "HEAD"])
    if check_head is None or check_head.returncode != 0:
        return GitRepoSummary(is_git_repo=False)

    fmt = f"{_COMMIT_MARKER}{_FIELD_SEP}%H{_FIELD_SEP}%an{_FIELD_SEP}%aI{_FIELD_SEP}%s"
    cmd = [
        "log",
        f"-n{max(1, max_commits)}",
        "--numstat",
        "--find-renames=30%",
        "--date=iso-strict",
        f"--pretty=format:{fmt}",
    ]
    if since_days is not None and since_days > 0:
        cmd.append(f"--since={since_days}.days")

    proc = _run_git(resolved_root, cmd, timeout=60)
    if proc is None or proc.returncode != 0:
        return GitRepoSummary(is_git_repo=False)

    ref_now = now_utc or datetime.now(timezone.utc)
    dep_pairs = estimated_dep_pairs or set()

    def strip_subproject_prefix(git_rel: str) -> str | None:
        if not sub_prefix:
            return git_rel
        prefix_slash = sub_prefix + "/"
        if git_rel.startswith(prefix_slash):
            return git_rel[len(prefix_slash) :]
        return None

    metrics_by_file: dict[str, GitFileMetrics] = {}
    authors_by_file: dict[str, set[str]] = defaultdict(set)
    all_authors: set[str] = set()
    pair_shared_counts: dict[tuple[str, str], int] = defaultdict(int)
    rename_alias: dict[str, str] = {}

    commits_analyzed = 0
    bug_fix_commits_total = 0

    current_author = ""
    current_dt: datetime | None = None
    current_iso = ""
    current_is_bug = False
    current_touched: set[str] = set()
    in_commit = False

    def flush_commit() -> None:
        if not in_commit or not current_touched:
            return
        if len(current_touched) <= _MAX_COCHANGE_FILES_PER_COMMIT:
            for fa, fb in combinations(sorted(current_touched), 2):
                pair_shared_counts[(fa, fb)] += 1

    for raw_line in proc.stdout.splitlines():
        if raw_line.startswith(_COMMIT_MARKER + _FIELD_SEP):
            flush_commit()
            parts = raw_line.split(_FIELD_SEP, 4)
            if len(parts) < 5:
                in_commit = False
                continue
            _marker, _sha, author, iso_date, subject = parts
            in_commit = True
            commits_analyzed += 1
            current_author = author.strip() or "unknown"
            all_authors.add(current_author)
            current_iso = iso_date.strip()
            current_dt = _parse_iso_datetime(current_iso)
            current_is_bug = is_bugfix_message(subject)
            if current_is_bug:
                bug_fix_commits_total += 1
            current_touched = set()
            continue

        if not in_commit or not raw_line.strip():
            continue

        numstat_parts = raw_line.split("\t", 2)
        if len(numstat_parts) != 3:
            continue

        added_str, deleted_str, path_spec = numstat_parts
        old_git_rel, new_git_rel = resolve_git_numstat_path(path_spec)
        local_new = strip_subproject_prefix(new_git_rel)
        if not local_new:
            continue

        resolved_current = rename_alias.get(local_new, local_new)
        if old_git_rel is not None:
            local_old = strip_subproject_prefix(old_git_rel)
            if local_old:
                rename_alias[local_old] = resolved_current

        if known_rel_paths and resolved_current not in known_rel_paths:
            continue

        added = int(added_str) if added_str.isdigit() else 0
        deleted = int(deleted_str) if deleted_str.isdigit() else 0

        fm = metrics_by_file.get(resolved_current)
        if fm is None:
            fm = GitFileMetrics()
            metrics_by_file[resolved_current] = fm

        if resolved_current not in current_touched:
            current_touched.add(resolved_current)
            fm.commit_count += 1
            if current_is_bug:
                fm.bug_fix_commits += 1
            authors_by_file[resolved_current].add(current_author)
            if fm.last_modified_iso is None and current_iso:
                fm.last_modified_iso = current_iso
            if current_dt is not None:
                age_days = max(0.0, (ref_now - current_dt).total_seconds() / 86400.0)
                if age_days <= 90.0:
                    fm.recent_commits_90d += 1
                decay = math.exp(-age_days / _DECAY_TAU_DAYS)
                fm.recency_hotspot_score += decay * (1.35 if current_is_bug else 1.0)

        fm.lines_added += added
        fm.lines_deleted += deleted
        fm.total_churn += added + deleted

    flush_commit()

    for rel, fm in metrics_by_file.items():
        fm.distinct_authors = len(authors_by_file[rel])

    co_change_links: list[CoChangeLink] = []
    co_peers_by_file: dict[str, list[tuple[str, int, float]]] = defaultdict(list)

    for (fa, fb), shared in pair_shared_counts.items():
        if shared < 2:
            continue
        ca = metrics_by_file[fa].commit_count
        cb = metrics_by_file[fb].commit_count
        union = max(1, ca + cb - shared)
        jaccard = shared / union
        support_ab = shared / max(1, ca)
        support_ba = shared / max(1, cb)
        max_support = max(support_ab, support_ba)
        if max_support < 0.30 and shared < 3:
            continue

        has_dep = (fa, fb) in dep_pairs or (fb, fa) in dep_pairs
        co_change_links.append(
            CoChangeLink(
                file_a=fa,
                file_b=fb,
                shared_commits=shared,
                jaccard_similarity=jaccard,
                support_ratio=max_support,
                has_estimated_direct_dependency=has_dep,
            )
        )
        co_peers_by_file[fa].append((fb, shared, support_ab))
        co_peers_by_file[fb].append((fa, shared, support_ba))

    co_change_links.sort(
        key=lambda link: (link.shared_commits, link.jaccard_similarity),
        reverse=True,
    )
    for rel, peers in co_peers_by_file.items():
        peers.sort(key=lambda item: (item[1], item[2]), reverse=True)
        metrics_by_file[rel].co_changed_with = peers[:5]

    return GitRepoSummary(
        is_git_repo=True,
        commits_analyzed=commits_analyzed,
        total_authors=len(all_authors),
        bug_fix_commits_total=bug_fix_commits_total,
        file_metrics=metrics_by_file,
        co_change_links=co_change_links,
    )
