"""Adaptive explainable file Risk Score (0-100) and Project Health Score (0-100 / N/A)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from codepulse.git_analyzer import analyze_git_history
from codepulse.models import (
    DEPENDENCY_ESTIMATE_NOTE,
    NO_SUPPORTED_FILES_MESSAGE,
    FactorContribution,
    FileRiskReport,
    GitFileMetrics,
    GitRepoSummary,
    HealthBreakdown,
    ProjectReport,
    StaticFileMetrics,
)
from codepulse.parsers import analyze_project_files
from codepulse.scanner import scan_workspace

# Base weights in Git + Static mode (sum = 1.00; heuristic coupling capped at 0.05)
GIT_WEIGHTS: dict[str, float] = {
    "complexity": 0.20,
    "change_frequency": 0.15,
    "size_structure": 0.13,
    "bug_history": 0.13,
    "code_churn": 0.11,
    "test_gap": 0.10,
    "co_change": 0.08,
    "tech_debt": 0.05,
    "estimated_coupling": 0.05,
}

# Base weights in Static-Only mode (sum = 1.00; heuristic coupling capped at 0.08)
STATIC_WEIGHTS: dict[str, float] = {
    "complexity": 0.36,
    "size_structure": 0.25,
    "test_gap": 0.20,
    "tech_debt": 0.11,
    "estimated_coupling": 0.08,
}


def _piecewise(value: float, knots: Sequence[tuple[float, float]]) -> float:
    if value <= knots[0][0]:
        return knots[0][1]
    for idx in range(1, len(knots)):
        x0, y0 = knots[idx - 1]
        x1, y1 = knots[idx]
        if value <= x1:
            if x1 == x0:
                return y1
            ratio = (value - x0) / (x1 - x0)
            return y0 + ratio * (y1 - y0)
    return knots[-1][1]


def _risk_tier(score: float) -> str:
    if score >= 75.0:
        return "CRITICAL"
    if score >= 50.0:
        return "HIGH"
    if score >= 25.0:
        return "MODERATE"
    return "LOW"


def _health_grade(score: float | None) -> str:
    if score is None:
        return "N/A"
    if score >= 85.0:
        return "A"
    if score >= 70.0:
        return "B"
    if score >= 55.0:
        return "C"
    if score >= 40.0:
        return "D"
    return "F"


def _is_trivial_stub(static: StaticFileMetrics) -> bool:
    name = PurePosixPath(static.rel_path).name.lower()
    if static.code_lines < 10 and static.cyclomatic_complexity <= 1:
        return True
    if name in {"__init__.py", "index.ts", "index.js"} and (
        static.code_lines < 16 and static.cyclomatic_complexity <= 2
    ):
        return True
    return False


def _predict_trouble_archetypes(
    static: StaticFileMetrics,
    git: GitFileMetrics,
    norms: dict[str, float],
    has_git: bool,
    total_score: float,
) -> list[str]:
    if total_score < 25.0:
        return []

    tags: list[str] = []
    if has_git and (git.bug_fix_commits >= 2 or norms["bug_history"] >= 55.0) and norms["complexity"] >= 35.0:
        tags.append("Bug Magnet")
    if has_git and (
        (git.distinct_authors >= 2 and norms["change_frequency"] >= 45.0)
        or norms["co_change"] >= 55.0
    ):
        tags.append("Merge Conflict Hotspot")
    if norms["complexity"] >= 50.0 and (
        norms["estimated_coupling"] >= 45.0 or norms["co_change"] >= 45.0 or static.max_function_lines >= 60
    ):
        tags.append("Refactoring Bottleneck")
    if norms["size_structure"] >= 50.0 or norms["tech_debt"] >= 55.0 or static.max_nesting_depth >= 4:
        tags.append("Maintenance Burden")
    if not static.has_matching_test and norms["test_gap"] >= 55.0 and (
        norms["complexity"] >= 40.0 or norms.get("code_churn", 0.0) >= 45.0
    ):
        tags.append("Untested Risk Core")

    if not tags and total_score >= 35.0:
        tags.append("Elevated Complexity")
    return tags[:3]


def _build_reasons_and_recommendations(
    static: StaticFileMetrics,
    git: GitFileMetrics,
    factors: list[FactorContribution],
    has_git: bool,
    dep_pairs: set[tuple[str, str]],
) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    recs: list[str] = []

    top_factors = sorted(
        (f for f in factors if f.weighted_points >= 2.0),
        key=lambda f: f.weighted_points,
        reverse=True,
    )

    for fac in top_factors[:4]:
        est_suffix = " (heuristic estimate)" if fac.is_estimate else ""
        reasons.append(
            f"+{fac.weighted_points:.1f} pts — {fac.label}{est_suffix}: {fac.raw_value}"
        )

    if static.parse_warning:
        reasons.append(f"Parser note: {static.parse_warning}")

    if not reasons:
        reasons.append(
            f"Low risk profile ({static.code_lines} SLOC, cyclomatic complexity {static.cyclomatic_complexity})."
        )

    # Actionable, metric-specific improvement suggestions
    if not static.has_matching_test and not _is_trivial_stub(static) and (
        static.cyclomatic_complexity >= 4 or static.code_lines >= 30 or git.bug_fix_commits >= 1
    ):
        stem = PurePosixPath(static.rel_path).stem
        suggested_test = (
            f"tests/test_{stem}.py"
            if static.language == "Python"
            else f"{stem}Tests.cs"
            if static.language == "C#"
            else f"{stem}.test.ts"
            if static.language in {"TypeScript", "JavaScript"}
            else f"{stem}Test.java"
        )
        recs.append(
            f"Add automated unit/characterization tests (e.g., `{suggested_test}`) before refactoring "
            f"({static.cyclomatic_complexity} decision paths currently lack a matching test file)."
        )

    if static.cyclomatic_complexity >= 18 or static.max_nesting_depth >= 4:
        recs.append(
            f"Reduce branching complexity (CC={static.cyclomatic_complexity}, max nesting={static.max_nesting_depth}) "
            "using guard clauses, early returns, or strategy/dispatch helpers."
        )

    if static.code_lines >= 260 or static.max_function_lines >= 65 or static.class_count >= 3:
        recs.append(
            f"Split large unit ({static.code_lines} SLOC, {static.function_count} functions, "
            f"longest function {static.max_function_lines} lines) into smaller single-responsibility modules."
        )

    if has_git and git.co_changed_with:
        peer, shared, ratio = git.co_changed_with[0]
        is_direct = (static.rel_path, peer) in dep_pairs or (peer, static.rel_path) in dep_pairs
        coupling_kind = (
            "shared interface" if is_direct else "hidden implicit coupling (no estimated direct import)"
        )
        recs.append(
            f"Inspect temporal coupling with `{peer}` (co-changed in {shared} commits, "
            f"{ratio * 100:.0f}% rate — {coupling_kind}); encapsulate shared contracts to cut ripple edits."
        )

    if has_git and git.bug_fix_commits >= 2:
        recs.append(
            f"Prioritize root-cause review: {git.bug_fix_commits} bug-fix commits touched this file; "
            "add regression assertions around recent failure paths."
        )

    if static.todo_markers:
        first_m = static.todo_markers[0]
        recs.append(
            f"Triage {len(static.todo_markers)} debt marker(s) (starting with {first_m.tag} at line {first_m.line})."
        )

    if static.estimated_fan_in >= 4 and static.cyclomatic_complexity >= 12:
        recs.append(
            f"Stabilize public surface: ~{static.estimated_fan_in} internal files appear to depend on this module "
            "(heuristic estimate), increasing change blast radius."
        )

    if not recs:
        recs.append("Maintain current modularity and keep test coverage aligned with future edits.")

    return reasons, recs[:4]


def score_file(
    static: StaticFileMetrics,
    git_summary: GitRepoSummary,
    dep_pairs: set[tuple[str, str]] | None = None,
) -> FileRiskReport:
    """Calculate an explainable 0-100 Risk Score for a single file."""
    has_git = git_summary.is_git_repo and git_summary.commits_analyzed > 0
    git = git_summary.file_metrics.get(static.rel_path, GitFileMetrics())
    pairs = dep_pairs or set()

    # 1. Complexity & Nesting (0..100)
    cc_s = _piecewise(
        float(static.cyclomatic_complexity),
        [(1, 0), (8, 20), (20, 52), (38, 80), (60, 100)],
    )
    nest_s = _piecewise(
        float(static.max_nesting_depth),
        [(0, 0), (2, 12), (4, 52), (6, 86), (8, 100)],
    )
    cc_per_fn = static.cyclomatic_complexity / max(1, static.function_count)
    dens_s = _piecewise(cc_per_fn, [(1.5, 0), (4.0, 30), (8.0, 70), (14.0, 100)])
    complexity_norm = min(100.0, 0.55 * cc_s + 0.30 * nest_s + 0.15 * dens_s)

    # 2. Size & Structure (0..100)
    sloc_s = _piecewise(
        float(static.code_lines),
        [(15, 0), (120, 24), (280, 56), (550, 84), (900, 100)],
    )
    fn_len_s = _piecewise(
        float(static.max_function_lines),
        [(15, 0), (40, 30), (80, 68), (130, 90), (180, 100)],
    )
    entity_load = static.function_count + 2.5 * max(0, static.class_count - 1)
    entity_s = _piecewise(entity_load, [(2, 0), (12, 26), (24, 62), (42, 90), (60, 100)])
    size_norm = min(100.0, 0.45 * sloc_s + 0.30 * fn_len_s + 0.25 * entity_s)

    # 3. Heuristic Estimated Coupling (0..100, conservative weight!)
    in_s = _piecewise(
        float(static.estimated_fan_in),
        [(0, 0), (2, 28), (5, 62), (9, 88), (14, 100)],
    )
    out_s = _piecewise(
        float(static.estimated_fan_out),
        [(0, 0), (3, 25), (6, 58), (10, 85), (15, 100)],
    )
    imp_s = _piecewise(float(len(static.raw_imports)), [(2, 0), (10, 25), (20, 60), (32, 100)])
    coupling_norm = min(100.0, 0.50 * in_s + 0.35 * out_s + 0.15 * imp_s)

    # 4. Technical debt marker sub-score (0..100)
    weighted_debt = sum(
        1.5 if m.tag in {"FIXME", "BUG", "HACK"} else 1.0 for m in static.todo_markers
    )
    debt_norm = _piecewise(weighted_debt, [(0, 0), (1, 30), (3, 64), (6, 88), (9, 100)])

    # 5. Missing Test File Signal (0..100)
    if static.has_matching_test or _is_trivial_stub(static):
        test_gap_norm = 0.0
    else:
        non_triviality = min(
            1.0,
            0.22
            + 0.39 * min(1.0, static.code_lines / 75.0)
            + 0.39 * min(1.0, max(0, static.cyclomatic_complexity - 1) / 10.0),
        )
        test_gap_norm = 100.0 * non_triviality

    norms: dict[str, float] = {
        "complexity": complexity_norm,
        "size_structure": size_norm,
        "estimated_coupling": coupling_norm,
        "tech_debt": debt_norm,
        "test_gap": test_gap_norm,
        "change_frequency": 0.0,
        "code_churn": 0.0,
        "bug_history": 0.0,
        "co_change": 0.0,
    }

    if has_git:
        commit_s = _piecewise(
            float(git.commit_count),
            [(0, 0), (2, 22), (6, 56), (14, 86), (24, 100)],
        )
        recency_s = _piecewise(
            git.recency_hotspot_score,
            [(0.0, 0), (1.4, 30), (3.8, 66), (7.5, 90), (11.0, 100)],
        )
        author_s = _piecewise(float(git.distinct_authors), [(1, 0), (2, 32), (4, 72), (6, 100)])
        norms["change_frequency"] = min(100.0, 0.45 * commit_s + 0.35 * recency_s + 0.20 * author_s)

        abs_churn_s = _piecewise(
            float(git.total_churn),
            [(0, 0), (60, 26), (240, 62), (650, 88), (1200, 100)],
        )
        churn_ratio = git.total_churn / max(20, static.code_lines)
        rel_churn_s = _piecewise(churn_ratio, [(0.0, 0), (0.8, 25), (2.0, 62), (4.0, 90), (6.0, 100)])
        norms["code_churn"] = min(100.0, 0.55 * abs_churn_s + 0.45 * rel_churn_s)

        bug_cnt_s = _piecewise(
            float(git.bug_fix_commits),
            [(0, 0), (1, 38), (3, 74), (5, 92), (8, 100)],
        )
        bug_ratio = (git.bug_fix_commits / max(1, git.commit_count)) if git.bug_fix_commits else 0.0
        bug_rat_s = _piecewise(bug_ratio, [(0.0, 0), (0.25, 35), (0.5, 72), (0.8, 100)])
        norms["bug_history"] = min(100.0, 0.72 * bug_cnt_s + 0.28 * bug_rat_s)

        if git.co_changed_with:
            top_peer, top_shared, top_ratio = git.co_changed_with[0]
            hidden_mult = (
                1.0
                if ((static.rel_path, top_peer) in pairs or (top_peer, static.rel_path) in pairs)
                else 1.18
            )
            co_base = _piecewise(float(top_shared), [(1, 10), (2, 42), (4, 75), (7, 95), (10, 100)])
            norms["co_change"] = min(
                100.0,
                (0.65 * co_base + 0.35 * min(100.0, top_ratio * 100.0)) * hidden_mult,
            )

    weights = GIT_WEIGHTS if has_git else STATIC_WEIGHTS
    raw_descriptions: dict[str, str] = {
        "complexity": f"CC={static.cyclomatic_complexity}, max nesting={static.max_nesting_depth}",
        "size_structure": (
            f"{static.code_lines} SLOC, {static.function_count} fn, "
            f"{static.class_count} cls, max fn={static.max_function_lines}L"
        ),
        "estimated_coupling": (
            f"est. fan-in={static.estimated_fan_in}, est. fan-out={static.estimated_fan_out}, "
            f"imports={len(static.raw_imports)}"
        ),
        "tech_debt": f"{len(static.todo_markers)} marker(s)",
        "test_gap": (
            f"matched ({len(static.matching_test_files)})"
            if static.matching_test_files
            else ("test file" if static.is_test_file else "no matching test")
        ),
        "change_frequency": (
            f"{git.commit_count} commits ({git.recent_commits_90d} in 90d), "
            f"{git.distinct_authors} author(s)"
        ),
        "code_churn": f"{git.total_churn} lines (+{git.lines_added}/-{git.lines_deleted})",
        "bug_history": f"{git.bug_fix_commits} bug-fix commit(s)",
        "co_change": (
            f"{len(git.co_changed_with)} coupled peer(s), top={git.co_changed_with[0][0]} ({git.co_changed_with[0][1]}x)"
            if git.co_changed_with
            else "none"
        ),
    }

    factor_meta: dict[str, tuple[str, str, bool]] = {
        "complexity": ("Code Complexity & Nesting", "Complexity & Size", False),
        "size_structure": ("File Size & Structure", "Complexity & Size", False),
        "estimated_coupling": ("Estimated Dependency Coupling (Heuristic)", "Coupling", True),
        "tech_debt": ("TODO / FIXME Debt Markers", "Testing & Debt", False),
        "test_gap": ("Missing Test Coverage Signal", "Testing & Debt", False),
        "change_frequency": ("Change Frequency & Ownership", "Git Evolution", False),
        "code_churn": ("Code Churn Volatility", "Git Evolution", False),
        "bug_history": ("Bug-Fix Commit History", "Git Evolution", False),
        "co_change": ("Temporal Co-Change Coupling", "Git Evolution", False),
    }

    factors: list[FactorContribution] = []
    base_points_sum = 0.0
    for key, weight in weights.items():
        label, category, is_est = factor_meta[key]
        ns = norms[key]
        pts = ns * weight
        base_points_sum += pts
        factors.append(
            FactorContribution(
                key=key,
                label=label,
                category=category,
                raw_value=raw_descriptions[key],
                normalized_score=ns,
                weight=weight,
                weighted_points=pts,
                is_estimate=is_est,
            )
        )

    # Bounded Hotspot Synergy (Tornhill Hotspot interaction: complexity × churn/bugs or untested monolith)
    synergy_raw = 0.0
    if has_git:
        evo_signal = max(
            norms["bug_history"],
            0.55 * norms["change_frequency"] + 0.45 * norms["code_churn"],
        )
        if complexity_norm >= 40.0 and evo_signal >= 40.0:
            synergy_raw = (
                10.0
                * ((complexity_norm - 40.0) / 60.0)
                * ((evo_signal - 40.0) / 60.0)
            )
            if not static.has_matching_test:
                synergy_raw *= 1.25
        synergy_cap = max(0.0, 100.0 - base_points_sum)
        synergy_pts = min(10.0, synergy_raw, synergy_cap)
        if synergy_pts >= 0.15:
            factors.append(
                FactorContribution(
                    key="hotspot_synergy",
                    label="Hotspot Synergy (Complexity × Churn)",
                    category="Git Evolution",
                    raw_value="high complexity combined with active churn/bug fixes",
                    normalized_score=min(100.0, synergy_pts * 10.0),
                    weight=0.10,
                    weighted_points=synergy_pts,
                    is_estimate=False,
                )
            )
    else:
        if complexity_norm >= 45.0 and size_norm >= 45.0 and test_gap_norm >= 50.0:
            synergy_raw = (
                8.0
                * ((complexity_norm - 45.0) / 55.0)
                * ((size_norm - 45.0) / 55.0)
            )
        synergy_cap = max(0.0, 100.0 - base_points_sum)
        synergy_pts = min(8.0, synergy_raw, synergy_cap)
        if synergy_pts >= 0.15:
            factors.append(
                FactorContribution(
                    key="monolith_synergy",
                    label="Untested Monolith Synergy",
                    category="Complexity & Size",
                    raw_value="high complexity + large structure without matching test",
                    normalized_score=min(100.0, synergy_pts * 12.5),
                    weight=0.08,
                    weighted_points=synergy_pts,
                    is_estimate=False,
                )
            )

    total_score = round(min(100.0, max(0.0, sum(f.weighted_points for f in factors))), 1)
    tier = _risk_tier(total_score)
    archetypes = _predict_trouble_archetypes(static, git, norms, has_git, total_score)
    reasons, recommendations = _build_reasons_and_recommendations(
        static, git, factors, has_git, pairs
    )

    return FileRiskReport(
        rel_path=static.rel_path,
        language=static.language,
        risk_score=total_score,
        risk_tier=tier,
        predicted_issues=archetypes,
        static=static,
        git=git,
        factors=factors,
        reasons=reasons,
        recommendations=recommendations,
    )


def compute_project_health(
    files: list[FileRiskReport],
    git_summary: GitRepoSummary,
) -> HealthBreakdown:
    """Compute Project Health Score (0-100), or null/N/A when no supported source files exist."""
    if not files:
        return HealthBreakdown(
            overall_score=None,
            grade="N/A",
            sloc_weighted_health=None,
            hotspot_tail_health=None,
            test_coverage_presence=None,
            architecture_hygiene=None,
            summary=NO_SUPPORTED_FILES_MESSAGE,
        )

    total_sloc = sum(max(1, f.static.code_lines) for f in files)
    weighted_risk = sum(max(1, f.static.code_lines) * f.risk_score for f in files) / total_sloc
    sloc_weighted_health = max(0.0, min(100.0, 100.0 - weighted_risk))

    sorted_risks = sorted(f.risk_score for f in files)
    p90_idx = min(len(sorted_risks) - 1, int(0.90 * (len(sorted_risks) - 1) + 0.5))
    p90_risk = sorted_risks[p90_idx]
    hotspot_tail_health = max(0.0, min(100.0, 100.0 - p90_risk))

    non_trivial = [f for f in files if not _is_trivial_stub(f.static)]
    if non_trivial:
        nt_sloc = sum(max(1, f.static.code_lines) for f in non_trivial)
        tested_sloc = sum(
            max(1, f.static.code_lines) for f in non_trivial if f.static.has_matching_test
        )
        test_presence = 100.0 * (tested_sloc / nt_sloc)
    else:
        test_presence = 100.0

    total_todos = sum(len(f.static.todo_markers) for f in files)
    debt_per_ksloc = (total_todos * 1000.0) / max(100, total_sloc)
    hidden_cochanges = sum(
        1 for link in git_summary.co_change_links if not link.has_estimated_direct_dependency
    )
    hygiene_penalty = min(60.0, debt_per_ksloc * 2.2 + hidden_cochanges * 4.5)
    architecture_hygiene = max(0.0, min(100.0, 100.0 - hygiene_penalty))

    overall = round(
        max(
            0.0,
            min(
                100.0,
                0.50 * sloc_weighted_health
                + 0.25 * hotspot_tail_health
                + 0.15 * test_presence
                + 0.10 * architecture_hygiene,
            ),
        ),
        1,
    )
    grade = _health_grade(overall)
    crit_count = sum(1 for f in files if f.risk_tier == "CRITICAL")
    high_count = sum(1 for f in files if f.risk_tier == "HIGH")

    summary = (
        f"Project health is {overall:.1f}/100 (Grade {grade}) across {len(files)} source file(s): "
        f"{crit_count} critical and {high_count} high-risk hotspot(s); "
        f"{test_presence:.0f}% of non-trivial SLOC has a matching test file."
    )
    return HealthBreakdown(
        overall_score=overall,
        grade=grade,
        sloc_weighted_health=round(sloc_weighted_health, 1),
        hotspot_tail_health=round(hotspot_tail_health, 1),
        test_coverage_presence=round(test_presence, 1),
        architecture_hygiene=round(architecture_hygiene, 1),
        summary=summary,
    )


def build_project_report(
    root: Path,
    static_files: list[StaticFileMetrics],
    git_summary: GitRepoSummary,
    test_files_count: int,
) -> ProjectReport:
    resolved_root = root.resolve()
    dep_pairs: set[tuple[str, str]] = set()
    for sf in static_files:
        for tgt in sf.estimated_internal_dependencies:
            dep_pairs.add((sf.rel_path, tgt))

    # Update co-change links with estimated dependency awareness
    for link in git_summary.co_change_links:
        link.has_estimated_direct_dependency = (
            (link.file_a, link.file_b) in dep_pairs or (link.file_b, link.file_a) in dep_pairs
        )

    scored_files = [score_file(sf, git_summary, dep_pairs) for sf in static_files]
    scored_files.sort(
        key=lambda fr: (fr.risk_score, fr.static.code_lines, fr.rel_path),
        reverse=True,
    )

    has_supported = len(scored_files) > 0
    has_git = git_summary.is_git_repo and git_summary.commits_analyzed > 0
    mode = "git+static" if has_git else "static-only"
    health = compute_project_health(scored_files, git_summary)

    lang_buckets: dict[str, list[FileRiskReport]] = defaultdict(list)
    for fr in scored_files:
        lang_buckets[fr.language].append(fr)

    language_summary: dict[str, dict[str, float | int]] = {}
    for lang, items in sorted(lang_buckets.items()):
        language_summary[lang] = {
            "files": len(items),
            "code_lines": sum(i.static.code_lines for i in items),
            "avg_risk_score": round(sum(i.risk_score for i in items) / len(items), 1),
            "max_risk_score": round(max(i.risk_score for i in items), 1),
        }

    return ProjectReport(
        project_name=resolved_root.name or "project",
        root_path=resolved_root.as_posix(),
        generated_at_iso=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        analysis_mode=mode,
        has_supported_files=has_supported,
        dependency_note=DEPENDENCY_ESTIMATE_NOTE,
        health=health,
        files=scored_files,
        test_files_count=test_files_count,
        language_summary=language_summary,
        git_summary=git_summary,
    )


def analyze_project(
    root: Path | str,
    *,
    use_git: bool = True,
    max_commits: int = 500,
    since_days: int | None = None,
    extra_excludes: Sequence[str] = (),
    include_tests: bool = False,
    include_generated: bool = False,
) -> ProjectReport:
    """Run full CodePulse discovery, static analysis, optional Git mining, and risk scoring."""
    root_path = Path(root).resolve()
    discovered = scan_workspace(
        root_path,
        extra_excludes=extra_excludes,
        include_tests_in_sources=include_tests,
        include_generated=include_generated,
    )
    static_files = analyze_project_files(discovered)

    dep_pairs: set[tuple[str, str]] = set()
    for sf in static_files:
        for tgt in sf.estimated_internal_dependencies:
            dep_pairs.add((sf.rel_path, tgt))

    if use_git and static_files:
        known_rels = {sf.rel_path for sf in static_files}
        git_summary = analyze_git_history(
            root_path,
            known_rels,
            max_commits=max_commits,
            since_days=since_days,
            estimated_dep_pairs=dep_pairs,
        )
    elif use_git:
        # Still detect whether folder is a Git repo for metadata accuracy
        git_summary = analyze_git_history(
            root_path,
            set(),
            max_commits=max_commits,
            since_days=since_days,
        )
    else:
        git_summary = GitRepoSummary(is_git_repo=False)

    return build_project_report(
        root_path,
        static_files,
        git_summary,
        test_files_count=len(discovered.test_files),
    )
