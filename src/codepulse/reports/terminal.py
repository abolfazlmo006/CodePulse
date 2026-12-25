"""Rich terminal report renderer for CodePulse."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from codepulse.models import FileRiskReport, ProjectReport

_TIER_STYLE: dict[str, str] = {
    "CRITICAL": "bold white on red",
    "HIGH": "bold red",
    "MODERATE": "bold yellow",
    "LOW": "bold green",
}

_GRADE_COLOR: dict[str, str] = {
    "A": "bright_green",
    "B": "green",
    "C": "yellow",
    "D": "dark_orange",
    "F": "red",
    "N/A": "grey70",
}


def _score_bar(score: float, width: int = 8) -> Text:
    filled = int(round((max(0.0, min(100.0, score)) / 100.0) * width))
    empty = max(0, width - filled)
    color = (
        "red"
        if score >= 75
        else "dark_orange"
        if score >= 50
        else "yellow"
        if score >= 25
        else "green"
    )
    txt = Text()
    txt.append("█" * filled, style=color)
    txt.append("░" * empty, style="grey35")
    txt.append(f" {score:5.1f}", style=f"bold {color}")
    return txt


def render_terminal_report(
    report: ProjectReport,
    *,
    console: Console | None = None,
    top_n: int = 10,
) -> None:
    """Render an explainable CodePulse dashboard to the terminal via Rich."""
    if console is None:
        con = Console()
        if not con.is_terminal and con.width < 135:
            con = Console(width=140)
    else:
        con = console
    has_git = report.analysis_mode == "git+static"
    mode_label = (
        f"Git + Static ({report.git_summary.commits_analyzed} commits, {report.git_summary.total_authors} authors)"
        if has_git
        else "Static Analysis Only (no Git commit history)"
    )

    if not report.has_supported_files or report.health.overall_score is None:
        header = Text()
        header.append(f"CodePulse — {report.project_name}\n", style="bold cyan")
        header.append("Project Health Score: ", style="bold")
        header.append("N/A", style="bold yellow")
        header.append("  |  Grade: ", style="bold")
        header.append("N/A\n", style="bold grey70")
        header.append(f"Mode: {mode_label}\n\n", style="dim")
        header.append(report.health.summary, style="yellow")
        con.print(Panel(header, title="[bold cyan]CodePulse Analysis[/bold cyan]", border_style="yellow"))
        return

    health = report.health
    h_score = health.overall_score
    g_color = _GRADE_COLOR.get(health.grade, "white")

    banner = Table.grid(expand=True, padding=(0, 2))
    banner.add_column(ratio=3)
    banner.add_column(ratio=2, justify="right")

    left = Text()
    left.append(f"{report.project_name}\n", style="bold bright_cyan")
    left.append(f"Mode: {mode_label}\n", style="dim")
    left.append("Health Score: ", style="bold")
    left.append(f"{h_score:.1f} / 100", style=f"bold {g_color}")
    left.append("   Grade: ", style="bold")
    left.append(f" {health.grade} ", style=f"bold black on {g_color}")
    left.append("\n")
    left.append(
        f"SLOC Health: {health.sloc_weighted_health:.1f}  •  "
        f"Hotspot Tail: {health.hotspot_tail_health:.1f}  •  "
        f"Test Backing: {health.test_coverage_presence:.1f}%  •  "
        f"Hygiene: {health.architecture_hygiene:.1f}",
        style="grey78",
    )

    total_sloc = sum(f.static.code_lines for f in report.files)
    crit_n = sum(1 for f in report.files if f.risk_tier == "CRITICAL")
    high_n = sum(1 for f in report.files if f.risk_tier == "HIGH")
    mod_n = sum(1 for f in report.files if f.risk_tier == "MODERATE")
    low_n = sum(1 for f in report.files if f.risk_tier == "LOW")

    right = Text()
    right.append(f"Source Files: {len(report.files)}  |  Tests: {report.test_files_count}\n", style="bold")
    right.append(f"Total SLOC: {total_sloc:,}\n", style="grey82")
    right.append(f"CRITICAL: {crit_n}  ", style="bold red")
    right.append(f"HIGH: {high_n}  ", style="dark_orange")
    right.append(f"MOD: {mod_n}  ", style="yellow")
    right.append(f"LOW: {low_n}", style="green")

    banner.add_row(left, right)
    con.print(
        Panel(
            banner,
            title="[bold bright_cyan]CodePulse Project Health & Risk Forecast[/bold bright_cyan]",
            border_style="bright_cyan",
        )
    )

    # Language breakdown table
    if report.language_summary:
        lang_tbl = Table(
            title="Language Summary",
            box=box.SIMPLE_HEAVY,
            header_style="bold cyan",
            show_edge=False,
        )
        lang_tbl.add_column("Language")
        lang_tbl.add_column("Files", justify="right")
        lang_tbl.add_column("SLOC", justify="right")
        lang_tbl.add_column("Avg Risk", justify="right")
        lang_tbl.add_column("Max Risk", justify="right")
        for lang, stats in report.language_summary.items():
            lang_tbl.add_row(
                lang,
                str(stats["files"]),
                f"{int(stats['code_lines']):,}",
                f"{float(stats['avg_risk_score']):.1f}",
                f"{float(stats['max_risk_score']):.1f}",
            )
        con.print(lang_tbl)

    # Top Riskiest Files table
    shown_files = report.files[: max(1, top_n)]
    _short_lang = {"Python": "Py", "JavaScript": "JS", "TypeScript": "TS", "Java": "Java", "C#": "C#"}
    narrow = con.width < 128
    risk_tbl = Table(
        title=f"Top {len(shown_files)} Riskiest Source Files (0–100)",
        box=box.ROUNDED,
        header_style="bold bright_white",
        expand=True,
        padding=(0, 1),
    )
    risk_tbl.add_column("#", justify="right", no_wrap=True, style="dim")
    risk_tbl.add_column("File", overflow="fold", ratio=4, min_width=22)
    risk_tbl.add_column("Lang", no_wrap=True)
    risk_tbl.add_column("Risk", no_wrap=True)
    if not narrow:
        risk_tbl.add_column("Tier", no_wrap=True)
    risk_tbl.add_column("SLOC", justify="right", no_wrap=True)
    risk_tbl.add_column("CC", justify="right", no_wrap=True)
    risk_tbl.add_column("Est*" if narrow else "Est. In/Out*", justify="center", no_wrap=True)
    if has_git:
        if narrow:
            risk_tbl.add_column("C/B/Δ", justify="right", no_wrap=True)
        else:
            risk_tbl.add_column("Commits/Bugs", justify="center", no_wrap=True)
            risk_tbl.add_column("Churn", justify="right", no_wrap=True)
    risk_tbl.add_column("T" if narrow else "Test", justify="center", no_wrap=True)
    if not narrow:
        risk_tbl.add_column("Predicted Risks", overflow="fold", ratio=3, min_width=22)

    for idx, fr in enumerate(shown_files, start=1):
        tier_txt = Text(fr.risk_tier, style=_TIER_STYLE.get(fr.risk_tier, "white"))
        test_badge = Text("Y", style="bold green") if fr.static.has_matching_test else Text("N", style="bold red")
        archetypes = ", ".join(fr.predicted_issues) if fr.predicted_issues else "—"
        est_io = (
            f"~{fr.static.estimated_fan_in}/{fr.static.estimated_fan_out}"
            if narrow
            else f"~{fr.static.estimated_fan_in}/~{fr.static.estimated_fan_out}"
        )

        row: list[str | Text] = [
            str(idx),
            fr.rel_path,
            _short_lang.get(fr.language, fr.language) if narrow else fr.language,
            _score_bar(fr.risk_score, width=5 if narrow else 8),
        ]
        if not narrow:
            row.append(tier_txt)
        row.extend(
            [
                str(fr.static.code_lines),
                str(fr.static.cyclomatic_complexity),
                est_io,
            ]
        )
        if has_git:
            if narrow:
                row.append(f"{fr.git.commit_count}/{fr.git.bug_fix_commits}/{fr.git.total_churn}")
            else:
                row.append(f"{fr.git.commit_count} / {fr.git.bug_fix_commits}")
                row.append(str(fr.git.total_churn))
        row.append(test_badge)
        if not narrow:
            row.append(archetypes)
        risk_tbl.add_row(*row)

    con.print(risk_tbl)
    con.print(f"[dim]* {report.dependency_note}[/dim]\n")

    # Temporal Co-Change Coupling table (when Git co-changes exist)
    if has_git and report.git_summary.co_change_links:
        co_tbl = Table(
            title="Files Frequently Changing Together (Temporal Co-Change Hotspots)",
            box=box.SIMPLE_HEAVY,
            header_style="bold magenta",
        )
        co_tbl.add_column("File A", overflow="fold")
        co_tbl.add_column("File B", overflow="fold")
        co_tbl.add_column("Shared Commits", justify="right")
        co_tbl.add_column("Support", justify="right")
        co_tbl.add_column("Coupling Type")
        for link in report.git_summary.co_change_links[:6]:
            ctype = (
                "[cyan]Estimated direct import[/cyan]"
                if link.has_estimated_direct_dependency
                else "[bold yellow]Hidden coupling (no direct import)[/bold yellow]"
            )
            co_tbl.add_row(
                link.file_a,
                link.file_b,
                str(link.shared_commits),
                f"{link.support_ratio * 100:.0f}%",
                ctype,
            )
        con.print(co_tbl)

    # Explainability & Practical Recommendations for top hotspots
    hotspots_to_explain: list[FileRiskReport] = [
        f for f in shown_files[: min(5, len(shown_files))] if f.risk_score >= 20.0
    ]
    if not hotspots_to_explain and shown_files:
        hotspots_to_explain = shown_files[:1]

    for fr in hotspots_to_explain:
        detail = Text()
        if fr.predicted_issues:
            detail.append("Predicted Trouble: ", style="bold")
            detail.append(", ".join(fr.predicted_issues) + "\n", style="bold yellow")
        detail.append("Why it scored ", style="bold")
        detail.append(f"{fr.risk_score:.1f}/100 ({fr.risk_tier}):\n", style="bold cyan")
        for reason in fr.reasons:
            detail.append(f"  • {reason}\n")
        detail.append("Practical Improvements:\n", style="bold green")
        for rec in fr.recommendations:
            detail.append(f"  → {rec}\n")

        border = "red" if fr.risk_tier == "CRITICAL" else "yellow" if fr.risk_tier in {"HIGH", "MODERATE"} else "green"
        con.print(
            Panel(
                detail,
                title=f"[bold]{fr.rel_path}[/bold] ({fr.language})",
                border_style=border,
            )
        )
