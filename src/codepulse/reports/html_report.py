"""Standalone HTML report generator with embedded headless Matplotlib SVG charts."""

from __future__ import annotations

import html
import io
from pathlib import Path, PurePosixPath
import re

from matplotlib.backends.backend_svg import FigureCanvasSVG
from matplotlib.figure import Figure

from codepulse.models import FileRiskReport, ProjectReport

_TIER_COLORS: dict[str, str] = {
    "CRITICAL": "#dc2626",
    "HIGH": "#ea580c",
    "MODERATE": "#d97706",
    "LOW": "#16a34a",
}

_CATEGORY_COLORS: dict[str, str] = {
    "Complexity & Size": "#ef4444",
    "Git Evolution": "#f59e0b",
    "Testing & Debt": "#8b5cf6",
    "Coupling": "#06b6d4",
}

_CATEGORY_LABELS: dict[str, str] = {
    "Complexity & Size": "Complexity & Size",
    "Git Evolution": "Git Churn & Bugs",
    "Testing & Debt": "Test Gap & Debt",
    "Coupling": "Est. Coupling (Heuristic)",
}


def _short_label(rel_path: str, max_len: int = 34) -> str:
    if len(rel_path) <= max_len:
        return rel_path
    parts = PurePosixPath(rel_path).parts
    if len(parts) >= 2:
        tail = f"{parts[-2]}/{parts[-1]}"
        if len(tail) <= max_len - 2:
            return f"…/{tail}"
    return "…" + rel_path[-(max_len - 1) :]


def _fig_to_inline_svg(fig: Figure) -> str:
    """Render a Matplotlib Figure via FigureCanvasSVG into responsive inline HTML5 <svg>."""
    buf = io.StringIO()
    FigureCanvasSVG(fig)
    fig.savefig(buf, format="svg", bbox_inches="tight")
    raw_svg = buf.getvalue()
    # Strip XML declaration and DOCTYPE headers so SVG embeds cleanly in HTML5
    raw_svg = re.sub(r"<\?xml[^>]*\?>\s*", "", raw_svg)
    raw_svg = re.sub(r"<!DOCTYPE[^>]*>\s*", "", raw_svg, flags=re.DOTALL)
    # Remove fixed width/height attributes on root <svg> so viewBox drives responsive sizing
    raw_svg = re.sub(
        r"(<svg\b[^>]*?)\s+width=\"[^\"]*\"",
        r"\1",
        raw_svg,
        count=1,
    )
    raw_svg = re.sub(
        r"(<svg\b[^>]*?)\s+height=\"[^\"]*\"",
        r"\1",
        raw_svg,
        count=1,
    )
    return raw_svg.strip()


def _style_axes(ax) -> None:
    ax.set_facecolor("#ffffff")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(colors="#334155", labelsize=9)
    ax.grid(True, linestyle="--", linewidth=0.6, color="#e2e8f0", alpha=0.8)
    ax.set_axisbelow(True)


def _chart_top_files_breakdown(files: list[FileRiskReport], top_n: int, has_git: bool) -> str:
    shown = list(reversed(files[: max(1, min(top_n, len(files)))]))
    height = max(3.2, 0.44 * len(shown) + 1.2)
    fig = Figure(figsize=(7.6, height), facecolor="#ffffff")
    ax = fig.add_subplot(111)
    _style_axes(ax)
    ax.grid(False, axis="y")

    labels = [_short_label(f.rel_path) for f in shown]
    y_positions = list(range(len(shown)))

    categories = (
        ["Complexity & Size", "Git Evolution", "Testing & Debt", "Coupling"]
        if has_git
        else ["Complexity & Size", "Testing & Debt", "Coupling"]
    )

    lefts = [0.0] * len(shown)
    for cat in categories:
        vals: list[float] = []
        for fr in shown:
            pts = sum(fc.weighted_points for fc in fr.factors if fc.category == cat)
            vals.append(pts)
        ax.barh(
            y_positions,
            vals,
            left=lefts,
            height=0.62,
            color=_CATEGORY_COLORS[cat],
            label=_CATEGORY_LABELS[cat],
            edgecolor="#ffffff",
            linewidth=0.6,
        )
        lefts = [l_val + v_val for l_val, v_val in zip(lefts, vals)]

    for y_pos, fr in zip(y_positions, shown):
        ax.text(
            min(99.0, fr.risk_score) + 1.2,
            y_pos,
            f"{fr.risk_score:.1f}",
            va="center",
            ha="left",
            fontsize=8.5,
            fontweight="bold",
            color="#0f172a",
        )

    ax.set_yticks(y_positions)
    ax.set_yticklabels(labels, fontsize=8.5)
    ax.set_xlim(0, 108)
    ax.set_xlabel("Explainable Risk Score Contributions (0–100)", fontsize=9.5, color="#334155")
    ax.set_title(
        "Top Riskiest Files — Score Breakdown by Factor Category",
        fontsize=11,
        fontweight="bold",
        color="#0f172a",
        pad=12,
    )
    ax.legend(
        loc="lower right",
         frameon=True,
        facecolor="#f8fafc",
        edgecolor="#e2e8f0",
        fontsize=8,
    )
    return _fig_to_inline_svg(fig)


def _chart_hotspot_matrix(files: list[FileRiskReport], has_git: bool) -> str:
    fig = Figure(figsize=(6.8, 4.4), facecolor="#ffffff")
    ax = fig.add_subplot(111)
    _style_axes(ax)

    xs = [float(f.static.cyclomatic_complexity) for f in files]
    if has_git:
        ys = [float(f.git.total_churn + f.git.commit_count * 10) for f in files]
        y_label = "Evolutionary Activity (Churn + 10 × Commits)"
        title = "Hotspot Quadrant: Complexity vs. Git Activity"
    else:
        ys = [float(f.static.code_lines) for f in files]
        y_label = "File Size (Code Lines / SLOC)"
        title = "Static Hotspot Matrix: Complexity vs. File Size"

    sizes = [
        max(55.0, min(460.0, 45.0 + f.static.code_lines * 1.1))
        for f in files
    ]
    colors = [_TIER_COLORS.get(f.risk_tier, "#64748b") for f in files]

    ax.scatter(
        xs,
        ys,
        s=sizes,
        c=colors,
        alpha=0.82,
        edgecolors="#0f172a",
        linewidths=0.7,
    )

    if len(files) >= 2:
        mid_x = sorted(xs)[len(xs) // 2]
        mid_y = sorted(ys)[len(ys) // 2]
        ax.axvline(mid_x, color="#94a3b8", linestyle=":", linewidth=1.0)
        ax.axhline(mid_y, color="#94a3b8", linestyle=":", linewidth=1.0)

    for fr, x_val, y_val in list(zip(files, xs, ys))[:6]:
        short_name = PurePosixPath(fr.rel_path).name
        ax.annotate(
            short_name,
            (x_val, y_val),
            xytext=(5, 4),
            textcoords="offset points",
            fontsize=8,
            color="#1e293b",
            fontweight="bold" if fr.risk_tier in {"CRITICAL", "HIGH"} else "normal",
        )

    ax.set_xlabel("Cyclomatic Complexity", fontsize=9.5, color="#334155")
    ax.set_ylabel(y_label, fontsize=9.5, color="#334155")
    ax.set_title(title, fontsize=11, fontweight="bold", color="#0f172a", pad=12)
    return _fig_to_inline_svg(fig)


def _chart_tiers_and_languages(report: ProjectReport) -> str:
    fig = Figure(figsize=(11.2, 3.6), facecolor="#ffffff")
    ax_tier = fig.add_subplot(121)
    ax_lang = fig.add_subplot(122)
    _style_axes(ax_tier)
    _style_axes(ax_lang)

    # Left: Risk Tier counts
    tiers = ["CRITICAL", "HIGH", "MODERATE", "LOW"]
    counts = [sum(1 for f in report.files if f.risk_tier == t) for t in tiers]
    t_colors = [_TIER_COLORS[t] for t in tiers]
    bars = ax_tier.bar(tiers, counts, color=t_colors, width=0.56, edgecolor="#ffffff")
    for bar, cnt in zip(bars, counts):
        ax_tier.text(
            bar.get_x() + bar.get_width() / 2.0,
            bar.get_height() + 0.12,
            str(cnt),
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
            color="#0f172a",
        )
    ax_tier.set_ylim(0, max(counts or [1]) * 1.25 + 0.8)
    ax_tier.set_ylabel("Files", fontsize=9, color="#334155")
    ax_tier.set_title("Files by Risk Tier", fontsize=10.5, fontweight="bold", color="#0f172a")

    # Right: Average & Max Risk by Language
    langs = list(report.language_summary.keys())
    avg_risks = [float(report.language_summary[l]["avg_risk_score"]) for l in langs]
    max_risks = [float(report.language_summary[l]["max_risk_score"]) for l in langs]
    x_idx = list(range(len(langs)))
    w = 0.36

    ax_lang.bar(
        [x - w / 2 for x in x_idx],
        avg_risks,
        width=w,
        color="#3b82f6",
        label="Avg Risk",
    )
    ax_lang.bar(
        [x + w / 2 for x in x_idx],
        max_risks,
        width=w,
        color="#f97316",
        label="Max Risk",
    )
    ax_lang.set_xticks(x_idx)
    ax_lang.set_xticklabels(langs, fontsize=8.5)
    ax_lang.set_ylim(0, 105)
    ax_lang.set_ylabel("Risk Score (0–100)", fontsize=9, color="#334155")
    ax_lang.set_title("Risk Profile by Language", fontsize=10.5, fontweight="bold", color="#0f172a")
    ax_lang.legend(loc="upper right", fontsize=8, frameon=True, facecolor="#f8fafc")

    fig.subplots_adjust(wspace=0.26)
    return _fig_to_inline_svg(fig)


def write_html_report(
    report: ProjectReport,
    output_path: Path | str,
    *,
    top_n: int = 12,
) -> Path:
    """Write a standalone, zero-CDN HTML report with embedded Matplotlib SVG charts."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    has_git = report.analysis_mode == "git+static"
    mode_badge = (
        f"Git + Static ({report.git_summary.commits_analyzed} commits, {report.git_summary.total_authors} authors)"
        if has_git
        else "Static Analysis Only (No Git commit history)"
    )

    esc_project = html.escape(report.project_name)
    esc_root = html.escape(report.root_path)
    esc_gen = html.escape(report.generated_at_iso)
    esc_dep_note = html.escape(report.dependency_note)

    if not report.has_supported_files or report.health.overall_score is None:
        empty_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CodePulse Report — {esc_project}</title>
  <style>
    body {{
      font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
      background: #f8fafc; color: #0f172a; margin: 0; padding: 2rem;
    }}
    .container {{ max-width: 920px; margin: 0 auto; }}
    .card {{
      background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;
      padding: 1.75rem; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
    }}
    .na-badge {{
      display: inline-block; background: #fef3c7; color: #92400e;
      font-weight: 700; padding: 0.35rem 0.85rem; border-radius: 999px;
      font-size: 1.25rem;
    }}
    .meta {{ color: #64748b; font-size: 0.9rem; margin-top: 0.5rem; }}
    .notice {{
      margin-top: 1.25rem; padding: 1rem 1.25rem; background: #fffbeb;
      border-left: 4px solid #f59e0b; border-radius: 6px; color: #78350f;
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <h1 style="margin: 0 0 0.5rem 0;">CodePulse Project Health Report — {esc_project}</h1>
      <div class="meta">Path: <code>{esc_root}</code> &bull; Mode: {html.escape(mode_badge)} &bull; Generated: {esc_gen}</div>
      <p style="margin-top: 1.25rem;">
        <strong>Project Health Score:</strong> <span class="na-badge">N/A</span>
        &nbsp;&nbsp;<strong>Grade:</strong> <span class="na-badge">N/A</span>
      </p>
      <div class="notice">
        <strong>No supported source files were found.</strong><br>
        {html.escape(report.health.summary)}
      </div>
    </div>
  </div>
</body>
</html>
"""
        target.write_text(empty_html, encoding="utf-8")
        return target

    health = report.health
    h_score = health.overall_score
    total_sloc = sum(f.static.code_lines for f in report.files)
    total_todos = sum(len(f.static.todo_markers) for f in report.files)
    crit_n = sum(1 for f in report.files if f.risk_tier == "CRITICAL")
    high_n = sum(1 for f in report.files if f.risk_tier == "HIGH")

    svg_breakdown = _chart_top_files_breakdown(report.files, top_n=top_n, has_git=has_git)
    svg_matrix = _chart_hotspot_matrix(report.files, has_git=has_git)
    svg_overview = _chart_tiers_and_languages(report)

    grade_bg = {
        "A": "#16a34a",
        "B": "#22c55e",
        "C": "#eab308",
        "D": "#f97316",
        "F": "#dc2626",
    }.get(health.grade, "#64748b")

    # Build co-change section if Git co-changes exist
    cochange_html = ""
    if has_git and report.git_summary.co_change_links:
        co_rows: list[str] = []
        for link in report.git_summary.co_change_links[:10]:
            dep_tag = (
                '<span class="pill pill-info">Estimated direct import</span>'
                if link.has_estimated_direct_dependency
                else '<span class="pill pill-warn">Hidden coupling (no direct import)</span>'
            )
            co_rows.append(
                "<tr>"
                f"<td><code>{html.escape(link.file_a)}</code></td>"
                f"<td><code>{html.escape(link.file_b)}</code></td>"
                f"<td class='num'>{link.shared_commits}</td>"
                f"<td class='num'>{link.support_ratio * 100:.0f}%</td>"
                f"<td class='num'>{link.jaccard_similarity:.2f}</td>"
                f"<td>{dep_tag}</td>"
                "</tr>"
            )
        cochange_html = f"""
    <section class="card" style="margin-top: 1.5rem;">
      <h2 class="section-title">Temporal Co-Change Hotspots (Files Frequently Changing Together)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>File A</th>
              <th>File B</th>
              <th class="num">Shared Commits</th>
              <th class="num">Support</th>
              <th class="num">Jaccard</th>
              <th>Coupling Signal</th>
            </tr>
          </thead>
          <tbody>
            {''.join(co_rows)}
          </tbody>
        </table>
      </div>
    </section>
"""

    # Build file table rows with expandable explainability drawer
    languages_present = sorted({f.language for f in report.files})
    lang_options = "".join(
        f'<option value="{html.escape(lang)}">{html.escape(lang)}</option>'
        for lang in languages_present
    )

    file_rows: list[str] = []
    git_headers = (
        '<th class="num" data-sort="commits">Commits</th>'
        '<th class="num" data-sort="bugs">Bug Fixes</th>'
        '<th class="num" data-sort="churn">Churn</th>'
        if has_git
        else ""
    )
    col_span = 12 if has_git else 9

    for rank, fr in enumerate(report.files, start=1):
        tier_cls = f"tier-{fr.risk_tier.lower()}"
        issues_html = (
            " ".join(
                f'<span class="archetype">{html.escape(tag)}</span>'
                for tag in fr.predicted_issues
            )
            if fr.predicted_issues
            else '<span class="muted">—</span>'
        )
        test_html = (
            f'<span class="test-yes" title="{html.escape(", ".join(fr.static.matching_test_files))}">Yes</span>'
            if fr.static.has_matching_test
            else '<span class="test-no">No</span>'
        )
        git_cells = (
            f'<td class="num">{fr.git.commit_count}</td>'
            f'<td class="num">{fr.git.bug_fix_commits}</td>'
            f'<td class="num">{fr.git.total_churn}</td>'
            if has_git
            else ""
        )
        git_data_attrs = (
            f' data-commits="{fr.git.commit_count}"'
            f' data-bugs="{fr.git.bug_fix_commits}"'
            f' data-churn="{fr.git.total_churn}"'
            if has_git
            else ""
        )

        factor_items = "".join(
            "<li>"
            f"<strong>+{fc.weighted_points:.1f} pts</strong> &mdash; "
            f"{html.escape(fc.label)}: <code>{html.escape(fc.raw_value)}</code> "
            f"<span class='muted'>(sub-score {fc.normalized_score:.0f}/100 &times; weight {fc.weight:.2f})</span>"
            "</li>"
            for fc in sorted(fr.factors, key=lambda item: item.weighted_points, reverse=True)
            if fc.weighted_points >= 0.1
        )
        rec_items = "".join(f"<li>{html.escape(r)}</li>" for r in fr.recommendations)
        todo_items = (
            "<p class='drawer-sub'><strong>Debt Markers:</strong> "
            + ", ".join(
                f"<code>L{m.line} {html.escape(m.tag)}</code>: {html.escape(m.message)}"
                for m in fr.static.todo_markers[:5]
            )
            + "</p>"
            if fr.static.todo_markers
            else ""
        )

        file_rows.append(
            f'<tr class="file-row" data-tier="{fr.risk_tier}" '
            f'data-lang="{html.escape(fr.language)}" '
            f'data-path="{html.escape(fr.rel_path.lower())}" '
            f'data-score="{fr.risk_score:.1f}" '
            f'data-sloc="{fr.static.code_lines}" '
            f'data-cc="{fr.static.cyclomatic_complexity}"{git_data_attrs}>'
            f'<td class="num">{rank}</td>'
            f'<td><code>{html.escape(fr.rel_path)}</code></td>'
            f'<td>{html.escape(fr.language)}</td>'
            f'<td class="num"><strong>{fr.risk_score:.1f}</strong></td>'
            f'<td><span class="tier-badge {tier_cls}">{fr.risk_tier}</span></td>'
            f'<td class="num">{fr.static.code_lines}</td>'
            f'<td class="num">{fr.static.cyclomatic_complexity}</td>'
            f'<td class="num">~{fr.static.estimated_fan_in} / ~{fr.static.estimated_fan_out}</td>'
            f"{git_cells}"
            f"<td>{test_html}</td>"
            f"<td>{issues_html}</td>"
            "</tr>"
            f'<tr class="detail-row" data-parent-path="{html.escape(fr.rel_path.lower())}">'
            f'<td colspan="{col_span}" class="detail-cell">'
            "<details>"
            f"<summary>Explain score ({fr.risk_score:.1f}/100) &amp; recommended improvements for <code>{html.escape(fr.rel_path)}</code></summary>"
            '<div class="drawer-grid">'
            f"<div><h4>Score Factor Contributions</h4><ul>{factor_items}</ul>{todo_items}</div>"
            f"<div><h4>Practical Improvements</h4><ul>{rec_items}</ul></div>"
            "</div>"
            "</details>"
            "</td>"
            "</tr>"
        )

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CodePulse Report — {esc_project}</title>
  <style>
    :root {{
      --bg: #f1f5f9;
      --card: #ffffff;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --accent: #0284c7;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 1.5rem; background: var(--bg); color: var(--text);
      font-family: 'Segoe UI', system-ui, -apple-system, sans-serif; line-height: 1.5;
    }}
    code {{
      font-family: 'Cascadia Code', 'JetBrains Mono', Consolas, monospace;
      font-size: 0.86em; background: #f8fafc; padding: 0.1rem 0.35rem;
      border-radius: 4px; border: 1px solid #e2e8f0;
    }}
    .container {{ max-width: 1320px; margin: 0 auto; }}
    .hero {{
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
      color: #f8fafc; border-radius: 14px; padding: 1.6rem 2rem;
      display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: center; gap: 1.25rem; box-shadow: 0 4px 14px rgba(15, 23, 42, 0.14);
    }}
    .hero h1 {{ margin: 0; font-size: 1.55rem; letter-spacing: -0.01em; }}
    .hero-meta {{ color: #cbd5e1; font-size: 0.88rem; margin-top: 0.35rem; }}
    .health-box {{
      display: flex; align-items: center; gap: 1rem;
      background: rgba(255, 255, 255, 0.08); padding: 0.85rem 1.25rem;
      border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.14);
    }}
    .health-score {{ font-size: 2.1rem; font-weight: 800; line-height: 1; }}
    .grade-pill {{
      background: {grade_bg}; color: #ffffff; font-weight: 800;
      font-size: 1.2rem; padding: 0.35rem 0.75rem; border-radius: 8px;
    }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 0.9rem; margin-top: 1.15rem;
    }}
    .kpi {{
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 0.95rem 1.1rem;
    }}
    .kpi-label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-val {{ font-size: 1.45rem; font-weight: 700; margin-top: 0.2rem; }}
    .charts-grid {{
      display: grid; grid-template-columns: 1.15fr 0.85fr;
      gap: 1.15rem; margin-top: 1.25rem;
    }}
    @media (max-width: 980px) {{
      .charts-grid {{ grid-template-columns: 1fr; }}
    }}
    .card {{
      background: var(--card); border: 1px solid var(--border);
      border-radius: 12px; padding: 1.25rem 1.4rem;
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }}
    .chart-box svg {{ width: 100%; height: auto; display: block; }}
    .section-title {{ margin: 0 0 0.9rem 0; font-size: 1.1rem; color: #0f172a; }}
    .note-banner {{
      margin-top: 1rem; padding: 0.75rem 1rem; background: #f0f9ff;
      border: 1px solid #bae6fd; border-radius: 8px; font-size: 0.86rem; color: #0c4a6e;
    }}
    .filters {{
      display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center;
      margin-bottom: 1rem;
    }}
    .filters input, .filters select, .btn-toggle {{
      padding: 0.45rem 0.75rem; border: 1px solid #cbd5e1; border-radius: 7px;
      font-size: 0.9rem; background: #ffffff; color: #0f172a;
    }}
    .btn-toggle {{ cursor: pointer; font-weight: 600; background: #f8fafc; }}
    .btn-toggle:hover {{ background: #e2e8f0; }}
    th[data-sort] {{ cursor: pointer; user-select: none; }}
    th[data-sort]:hover {{ background: #eef2f7; color: #0284c7; }}
    .subhealth-strip {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 0.75rem; margin-top: 0.9rem;
    }}
    .subhealth-item {{
      background: #ffffff; border: 1px solid var(--border); border-radius: 9px;
      padding: 0.65rem 0.95rem; font-size: 0.84rem;
    }}
    .bar-track {{ height: 6px; background: #e2e8f0; border-radius: 999px; margin-top: 0.35rem; overflow: hidden; }}
    .bar-fill {{ height: 100%; background: #0284c7; border-radius: 999px; }}
    .filters input {{ min-width: 240px; flex: 1; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ padding: 0.55rem 0.65rem; text-align: left; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f8fafc; color: #334155; font-weight: 600; white-space: nowrap; }}
    th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .detail-cell {{ background: #fcfdff; padding: 0.25rem 0.85rem 0.65rem 2.2rem; border-bottom: 2px solid #e2e8f0; }}
    details summary {{ cursor: pointer; color: #0369a1; font-size: 0.84rem; font-weight: 600; padding: 0.2rem 0; }}
    .drawer-grid {{
      display: grid; grid-template-columns: 1fr 1fr; gap: 1.25rem;
      margin-top: 0.55rem; font-size: 0.85rem;
    }}
    @media (max-width: 820px) {{ .drawer-grid {{ grid-template-columns: 1fr; }} }}
    .drawer-grid h4 {{ margin: 0.2rem 0 0.4rem 0; color: #1e293b; font-size: 0.88rem; }}
    .drawer-grid ul {{ margin: 0; padding-left: 1.2rem; }}
    .drawer-grid li {{ margin-bottom: 0.3rem; }}
    .tier-badge {{
      display: inline-block; padding: 0.15rem 0.5rem; border-radius: 999px;
      font-size: 0.75rem; font-weight: 700;
    }}
    .tier-critical {{ background: #fee2e2; color: #991b1b; }}
    .tier-high {{ background: #ffedd5; color: #9a3412; }}
    .tier-moderate {{ background: #fef3c7; color: #92400e; }}
    .tier-low {{ background: #dcfce7; color: #166534; }}
    .archetype {{
      display: inline-block; background: #eef2ff; color: #3730a3;
      border: 1px solid #c7d2fe; border-radius: 5px; padding: 0.1rem 0.4rem;
      font-size: 0.75rem; margin: 0.1rem 0.15rem 0.1rem 0;
    }}
    .pill {{ display: inline-block; padding: 0.15rem 0.5rem; border-radius: 5px; font-size: 0.76rem; font-weight: 600; }}
    .pill-warn {{ background: #fef3c7; color: #92400e; }}
    .pill-info {{ background: #e0f2fe; color: #075985; }}
    .test-yes {{ color: #15803d; font-weight: 700; }}
    .test-no {{ color: #b91c1c; font-weight: 700; }}
    .muted {{ color: var(--muted); }}
  </style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <div>
        <h1>CodePulse Risk &amp; Health Report — {esc_project}</h1>
        <div class="hero-meta">
          Root: <code style="background:rgba(255,255,255,0.12);color:#e2e8f0;border:none;">{esc_root}</code>
          &bull; Mode: {html.escape(mode_badge)}
          &bull; Generated: {esc_gen}
        </div>
        <div class="hero-meta" style="margin-top:0.4rem;color:#e2e8f0;">
          {html.escape(health.summary)}
        </div>
      </div>
      <div class="health-box">
        <div>
          <div style="font-size:0.78rem;text-transform:uppercase;color:#cbd5e1;">Project Health</div>
          <div class="health-score">{h_score:.1f}<span style="font-size:1rem;font-weight:400;color:#cbd5e1;"> / 100</span></div>
        </div>
        <div class="grade-pill">Grade {html.escape(health.grade)}</div>
      </div>
    </header>

    <section class="subhealth-strip">
      <div class="subhealth-item">
        <div><strong>SLOC-Weighted Health:</strong> {health.sloc_weighted_health:.1f} / 100</div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.sloc_weighted_health:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>90th-Pct Hotspot Tail:</strong> {health.hotspot_tail_health:.1f} / 100</div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.hotspot_tail_health:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>SLOC Test Backing:</strong> {health.test_coverage_presence:.1f}%</div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.test_coverage_presence:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>Architecture &amp; Debt Hygiene:</strong> {health.architecture_hygiene:.1f} / 100</div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.architecture_hygiene:.1f}%;"></div></div>
      </div>
    </section>

    <section class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">Source Files / Tests</div>
        <div class="kpi-val">{len(report.files)} <span class="muted" style="font-size:1rem;">/ {report.test_files_count} tests</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Total Code Lines (SLOC)</div>
        <div class="kpi-val">{total_sloc:,}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Critical / High Hotspots</div>
        <div class="kpi-val" style="color:#dc2626;">{crit_n} <span style="color:#ea580c;font-size:1.05rem;">(+{high_n} high)</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">SLOC Test Backing</div>
        <div class="kpi-val">{health.test_coverage_presence:.1f}%</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">TODO / FIXME Markers</div>
        <div class="kpi-val">{total_todos}</div>
      </div>
    </section>

    <section class="charts-grid">
      <div class="card chart-box">
        {svg_breakdown}
      </div>
      <div class="card chart-box">
        {svg_matrix}
      </div>
    </section>

    <section class="card chart-box" style="margin-top: 1.15rem;">
      {svg_overview}
    </section>

    <div class="note-banner">
      <strong>* Heuristic Coupling Estimate:</strong> {esc_dep_note}
    </div>

    {cochange_html}

    <section class="card" style="margin-top: 1.5rem;">
      <h2 class="section-title">All Source Files — Explainable Risk Breakdown (<span id="shown-count">{len(report.files)}</span> shown)</h2>
      <div class="filters">
        <input type="search" id="search-input" placeholder="Filter by file path or predicted issue..." aria-label="Filter files">
        <select id="tier-filter" aria-label="Filter by risk tier">
          <option value="ALL">All Risk Tiers</option>
          <option value="CRITICAL">CRITICAL (75–100)</option>
          <option value="HIGH">HIGH (50–74)</option>
          <option value="MODERATE">MODERATE (25–49)</option>
          <option value="LOW">LOW (0–24)</option>
        </select>
        <select id="lang-filter" aria-label="Filter by language">
          <option value="ALL">All Languages</option>
          {lang_options}
        </select>
        <button type="button" id="toggle-details-btn" class="btn-toggle">Expand All Explanations</button>
      </div>
      <div class="table-wrap">
        <table id="files-table">
          <thead>
            <tr>
              <th class="num">#</th>
              <th data-sort="path" title="Click to sort by file path">File &#8597;</th>
              <th>Lang</th>
              <th class="num" data-sort="score" title="Click to sort by risk score">Risk &#8597;</th>
              <th>Tier</th>
              <th class="num" data-sort="sloc" title="Click to sort by code lines">SLOC &#8597;</th>
              <th class="num" data-sort="cc" title="Click to sort by cyclomatic complexity">CC &#8597;</th>
              <th class="num">Est. In / Out*</th>
              {git_headers}
              <th>Test</th>
              <th>Predicted Future Trouble</th>
            </tr>
          </thead>
          <tbody>
            {''.join(file_rows)}
          </tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    (function () {{
      var searchInput = document.getElementById('search-input');
      var tierFilter = document.getElementById('tier-filter');
      var langFilter = document.getElementById('lang-filter');
      var shownCount = document.getElementById('shown-count');
      var rows = Array.prototype.slice.call(document.querySelectorAll('tr.file-row'));

      function applyFilters() {{
        var q = (searchInput.value || '').toLowerCase().trim();
        var tier = tierFilter.value;
        var lang = langFilter.value;
        var visible = 0;

        rows.forEach(function (row) {{
          var detail = row.nextElementSibling;
          var matchTier = (tier === 'ALL' || row.getAttribute('data-tier') === tier);
          var matchLang = (lang === 'ALL' || row.getAttribute('data-lang') === lang);
          var text = row.textContent.toLowerCase();
          var matchQuery = (!q || text.indexOf(q) !== -1);
          var show = matchTier && matchLang && matchQuery;

          row.style.display = show ? '' : 'none';
          if (detail && detail.classList.contains('detail-row')) {{
            detail.style.display = show ? '' : 'none';
          }}
          if (show) {{ visible += 1; }}
        }});

        if (shownCount) {{ shownCount.textContent = String(visible); }}
      }}

      if (searchInput) searchInput.addEventListener('input', applyFilters);
      if (tierFilter) tierFilter.addEventListener('change', applyFilters);
      if (langFilter) langFilter.addEventListener('change', applyFilters);

      var toggleBtn = document.getElementById('toggle-details-btn');
      var allExpanded = false;
      if (toggleBtn) {{
        toggleBtn.addEventListener('click', function () {{
          allExpanded = !allExpanded;
          document.querySelectorAll('#files-table details').forEach(function (d) {{
            d.open = allExpanded;
          }});
          toggleBtn.textContent = allExpanded ? 'Collapse All Explanations' : 'Expand All Explanations';
        }});
      }}

      var tbody = document.querySelector('#files-table tbody');
      var sortState = {{ key: 'score', asc: false }};
      document.querySelectorAll('#files-table th[data-sort]').forEach(function (th) {{
        th.addEventListener('click', function () {{
          var key = th.getAttribute('data-sort');
          if (sortState.key === key) {{
            sortState.asc = !sortState.asc;
          }} else {{
            sortState.key = key;
            sortState.asc = (key === 'path');
          }}
          var pairs = rows.map(function (r) {{
            return {{ row: r, detail: r.nextElementSibling }};
          }});
          pairs.sort(function (a, b) {{
            var va = a.row.getAttribute('data-' + key) || '';
            var vb = b.row.getAttribute('data-' + key) || '';
            var cmp = (key === 'path') ? va.localeCompare(vb) : (parseFloat(va) - parseFloat(vb));
            return sortState.asc ? cmp : -cmp;
          }});
          pairs.forEach(function (p, idx) {{
            p.row.children[0].textContent = String(idx + 1);
            tbody.appendChild(p.row);
            if (p.detail) tbody.appendChild(p.detail);
          }});
        }});
      }});
    }})();
  </script>
</body>
</html>
"""
    target.write_text(page_html, encoding="utf-8")
    return target
