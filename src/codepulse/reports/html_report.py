"""Standalone HTML report generator (English & Persian RTL) with embedded headless Matplotlib SVG charts."""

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

_FA_TIER_LABELS: dict[str, str] = {
    "CRITICAL": "بحرانی",
    "HIGH": "بالا",
    "MODERATE": "متوسط",
    "LOW": "پایین",
}

_FA_ARCHETYPES: dict[str, str] = {
    "Bug Magnet": "جاذب باگ",
    "Merge Conflict Hotspot": "مستعد تداخل ادغام",
    "Refactoring Bottleneck": "گلوگاه بازآرایی",
    "Maintenance Burden": "پرهزینه در نگهداری",
    "Untested Risk Core": "هستهٔ پرریسک بدون تست",
    "Elevated Complexity": "پیچیدگی بالا",
}

_FA_FACTOR_LABELS: dict[str, str] = {
    "complexity": "پیچیدگی کد و عمق تودرتویی",
    "size_structure": "اندازه و ساختار فایل",
    "estimated_coupling": "تخمین وابستگی‌های داخلی (ابتکاری)",
    "tech_debt": "بدهی فنی (TODO / FIXME)",
    "test_gap": "فقدان فایل تست متناظر",
    "change_frequency": "تواتر تغییرات و تعدد نویسندگان",
    "code_churn": "نوسان و تغییرات کد (Churn)",
    "bug_history": "سابقهٔ کامیت‌های رفع باگ",
    "co_change": "وابستگی زمانی (تغییر هم‌زمان)",
    "hotspot_synergy": "هم‌افزایی نقطهٔ داغ (پیچیدگی × تغییرات)",
    "monolith_synergy": "هم‌افزایی فایل بزرگ بدون تست",
}

_FA_DEPENDENCY_NOTE = (
    "وابستگی‌های داخلی، Fan-In و Fan-Out تخمین‌های ابتکاری مبتنی بر دستورات "
    "import، using، package و namespace هستند (به‌ویژه در C# و Java تقریبی‌ترند) "
    "و وزن محافظه‌کارانه‌ای در محاسبهٔ امتیاز ریسک دارند."
)

_FA_NO_FILES_SUMMARY = (
    "هیچ فایل منبع پشتیبانی‌شده‌ای در این مسیر یافت نشد. "
    "پسوندهای پشتیبانی‌شده: .py، .cs، .js، .jsx، .mjs، .cjs، .ts، .tsx و .java."
)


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
    raw_svg = re.sub(r"<\?xml[^>]*\?>\s*", "", raw_svg)
    raw_svg = re.sub(r"<!DOCTYPE[^>]*>\s*", "", raw_svg, flags=re.DOTALL)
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


def _chart_top_files_breakdown(
    files: list[FileRiskReport],
    top_n: int,
    has_git: bool,
    *,
    show_title: bool = True,
) -> str:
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
    ax.set_xlabel("Risk Score Contributions (0–100)", fontsize=9.5, color="#334155")
    if show_title:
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


def _chart_hotspot_matrix(
    files: list[FileRiskReport],
    has_git: bool,
    *,
    show_title: bool = True,
) -> str:
    fig = Figure(figsize=(6.8, 4.4), facecolor="#ffffff")
    ax = fig.add_subplot(111)
    _style_axes(ax)

    xs = [float(f.static.cyclomatic_complexity) for f in files]
    if has_git:
        ys = [float(f.git.total_churn + f.git.commit_count * 10) for f in files]
        y_label = "Git Activity (Churn + 10 × Commits)"
        title = "Hotspot Quadrant: Complexity vs. Git Activity"
    else:
        ys = [float(f.static.code_lines) for f in files]
        y_label = "File Size (SLOC)"
        title = "Static Hotspot Matrix: Complexity vs. File Size"

    sizes = [max(55.0, min(460.0, 45.0 + f.static.code_lines * 1.1)) for f in files]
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

    ax.set_xlabel("Cyclomatic Complexity (CC)", fontsize=9.5, color="#334155")
    ax.set_ylabel(y_label, fontsize=9.5, color="#334155")
    if show_title:
        ax.set_title(title, fontsize=11, fontweight="bold", color="#0f172a", pad=12)
    return _fig_to_inline_svg(fig)


def _chart_tiers_and_languages(report: ProjectReport, *, show_title: bool = True) -> str:
    fig = Figure(figsize=(11.2, 3.6), facecolor="#ffffff")
    ax_tier = fig.add_subplot(121)
    ax_lang = fig.add_subplot(122)
    _style_axes(ax_tier)
    _style_axes(ax_lang)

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
    if show_title:
        ax_tier.set_title("Files by Risk Tier", fontsize=10.5, fontweight="bold", color="#0f172a")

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
    if show_title:
        ax_lang.set_title("Risk Profile by Language", fontsize=10.5, fontweight="bold", color="#0f172a")
    ax_lang.legend(loc="upper right", fontsize=8, frameon=True, facecolor="#f8fafc")

    fig.subplots_adjust(wspace=0.26)
    return _fig_to_inline_svg(fig)


def _fa_recommendations(
    fr: FileRiskReport,
    has_git: bool,
    dep_pairs: set[tuple[str, str]],
) -> list[str]:
    """Generate localized Persian actionable improvement recommendations from file metrics."""
    static = fr.static
    git = fr.git
    recs: list[str] = []

    is_stub = (static.code_lines < 10 and static.cyclomatic_complexity <= 1) or (
        PurePosixPath(static.rel_path).name.lower() in {"__init__.py", "index.ts", "index.js"}
        and static.code_lines < 16
        and static.cyclomatic_complexity <= 2
    )

    if not static.has_matching_test and not is_stub and (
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
            f"پیش از بازآرایی، تست واحد خودکار (مثلاً <code dir='ltr'>{html.escape(suggested_test)}</code>) "
            f"اضافه کنید؛ هم‌اکنون {static.cyclomatic_complexity} مسیر تصمیم‌گیری بدون فایل تست متناظر است."
        )

    if static.cyclomatic_complexity >= 18 or static.max_nesting_depth >= 4:
        recs.append(
            f"پیچیدگی شرطی را کاهش دهید (<span dir='ltr'>CC={static.cyclomatic_complexity}</span>، "
            f"حداکثر عمق تودرتویی {static.max_nesting_depth}) با استفاده از Guard Clause، بازگشت زودهنگام یا تفکیک منطق."
        )

    if static.code_lines >= 260 or static.max_function_lines >= 65 or static.class_count >= 3:
        recs.append(
            f"این فایل بزرگ ({static.code_lines} خط کد، {static.function_count} تابع و بلندترین تابع "
            f"{static.max_function_lines} خط) را به ماژول‌های کوچک‌تر با مسئولیت واحد تفکیک کنید."
        )

    if has_git and git.co_changed_with:
        peer, shared, ratio = git.co_changed_with[0]
        is_direct = (static.rel_path, peer) in dep_pairs or (peer, static.rel_path) in dep_pairs
        kind = (
            "رابط مشترک تخمینی"
            if is_direct
            else "وابستگی ضمنی پنهان (بدون import مستقیم تخمینی)"
        )
        recs.append(
            f"وابستگی زمانی با <code dir='ltr'>{html.escape(peer)}</code> را بررسی کنید "
            f"(تغییر هم‌زمان در {shared} کامیت با نرخ {ratio * 100:.0f}% — {kind}) و قرارداد مشترک را کپسوله کنید."
        )

    if has_git and git.bug_fix_commits >= 2:
        recs.append(
            f"بررسی ریشه‌ای در اولویت قرار گیرد: {git.bug_fix_commits} کامیت رفع باگ این فایل را لمس کرده است؛ "
            "تست‌های رگرسیون برای مسیرهای خطای اخیر اضافه کنید."
        )

    if static.todo_markers:
        first_m = static.todo_markers[0]
        recs.append(
            f"تعداد {len(static.todo_markers)} نشانگر بدهی فنی را تعیین تکلیف کنید "
            f"(شروع از <code dir='ltr'>{html.escape(first_m.tag)}</code> در خط {first_m.line})."
        )

    if static.estimated_fan_in >= 4 and static.cyclomatic_complexity >= 12:
        recs.append(
            f"رابط عمومی این ماژول را پایدار نگه دارید: حدود {static.estimated_fan_in} فایل داخلی "
            "(تخمین ابتکاری) به آن وابسته‌اند که شعاع اثر تغییرات را افزایش می‌دهد."
        )

    if not recs:
        recs.append("ساختار ماژولار فعلی را حفظ کنید و همگام با تغییرات آینده، پوشش تست را به‌روز نگه دارید.")

    return recs[:4]


def write_html_report(
    report: ProjectReport,
    output_path: Path | str,
    *,
    top_n: int = 12,
    lang: str = "en",
) -> Path:
    """Write a standalone, zero-CDN HTML report (English 'en' or Persian RTL 'fa') with embedded Matplotlib SVGs."""
    norm_lang = lang.strip().lower()
    if norm_lang not in {"en", "fa"}:
        raise ValueError(f"Unsupported HTML report language: {lang!r}. Expected 'en' or 'fa'.")

    is_fa = norm_lang == "fa"
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    has_git = report.analysis_mode == "git+static"
    if is_fa:
        mode_badge = (
            f"تحلیل Git + ایستا ({report.git_summary.commits_analyzed} کامیت، {report.git_summary.total_authors} نویسنده)"
            if has_git
            else "تحلیل صرفاً ایستا (بدون تاریخچهٔ Git)"
        )
    else:
        mode_badge = (
            f"Git + Static ({report.git_summary.commits_analyzed} commits, {report.git_summary.total_authors} authors)"
            if has_git
            else "Static Analysis Only (No Git commit history)"
        )

    esc_project = html.escape(report.project_name)
    esc_root = html.escape(report.root_path)
    esc_gen = html.escape(report.generated_at_iso)
    esc_dep_note = html.escape(_FA_DEPENDENCY_NOTE if is_fa else report.dependency_note)

    html_lang_attr = "fa" if is_fa else "en"
    html_dir_attr = "rtl" if is_fa else "ltr"
    font_family = (
        "'Vazirmatn', 'Tahoma', 'Segoe UI', system-ui, -apple-system, sans-serif"
        if is_fa
        else "'Segoe UI', system-ui, -apple-system, sans-serif"
    )
    text_align = "right" if is_fa else "left"
    num_align = "left" if is_fa else "right"
    detail_padding = "0.25rem 2.2rem 0.65rem 0.85rem" if is_fa else "0.25rem 0.85rem 0.65rem 2.2rem"
    ul_padding = "padding-right: 1.2rem; padding-left: 0;" if is_fa else "padding-left: 1.2rem; padding-right: 0;"
    notice_border = "border-right: 4px solid #f59e0b;" if is_fa else "border-left: 4px solid #f59e0b;"

    if not report.has_supported_files or report.health.overall_score is None:
        empty_title = (
            f"گزارش سلامت پروژه CodePulse — {esc_project}"
            if is_fa
            else f"CodePulse Project Health Report — {esc_project}"
        )
        empty_heading = (
            "هیچ فایل منبع پشتیبانی‌شده‌ای یافت نشد."
            if is_fa
            else "No supported source files were found."
        )
        empty_body = html.escape(_FA_NO_FILES_SUMMARY if is_fa else report.health.summary)
        lbl_health = "امتیاز سلامت پروژه:" if is_fa else "Project Health Score:"
        lbl_grade = "رتبه:" if is_fa else "Grade:"
        lbl_path = "مسیر:" if is_fa else "Path:"
        lbl_mode = "حالت:" if is_fa else "Mode:"
        lbl_gen = "زمان تولید:" if is_fa else "Generated:"

        empty_html = f"""<!DOCTYPE html>
<html lang="{html_lang_attr}" dir="{html_dir_attr}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{empty_title}</title>
  <style>
    body {{
      font-family: {font_family};
      background: #f8fafc; color: #0f172a; margin: 0; padding: 2rem;
    }}
    code {{ direction: ltr; unicode-bidi: isolate; }}
    .container {{ max-width: 920px; margin: 0 auto; }}
    .card {{
      background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;
      padding: 1.75rem; box-shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
    }}
    .na-badge {{
      display: inline-block; background: #fef3c7; color: #92400e;
      font-weight: 700; padding: 0.35rem 0.85rem; border-radius: 999px;
      font-size: 1.15rem; direction: ltr; unicode-bidi: isolate;
    }}
    .meta {{ color: #64748b; font-size: 0.9rem; margin-top: 0.5rem; }}
    .notice {{
      margin-top: 1.25rem; padding: 1rem 1.25rem; background: #fffbeb;
      {notice_border} border-radius: 6px; color: #78350f;
    }}
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <h1 style="margin: 0 0 0.5rem 0;">{empty_title}</h1>
      <div class="meta">{lbl_path} <code dir="ltr">{esc_root}</code> &bull; {lbl_mode} {html.escape(mode_badge)} &bull; {lbl_gen} <span dir="ltr">{esc_gen}</span></div>
      <p style="margin-top: 1.25rem;">
        <strong>{lbl_health}</strong> <span class="na-badge">N/A</span>
        &nbsp;&nbsp;<strong>{lbl_grade}</strong> <span class="na-badge">N/A</span>
      </p>
      <div class="notice">
        <strong>{empty_heading}</strong><br>
        {empty_body}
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

    dep_pairs: set[tuple[str, str]] = set()
    for fr in report.files:
        for tgt in fr.static.estimated_internal_dependencies:
            dep_pairs.add((fr.rel_path, tgt))

    # In Persian mode, display native browser-rendered RTL Persian headings above SVGs
    # while keeping Matplotlib's internal tick/legend text crisp Latin/numeric (avoids broken RTL shaping in SVG).
    svg_breakdown = _chart_top_files_breakdown(
        report.files, top_n=top_n, has_git=has_git, show_title=not is_fa
    )
    svg_matrix = _chart_hotspot_matrix(report.files, has_git=has_git, show_title=not is_fa)
    svg_overview = _chart_tiers_and_languages(report, show_title=not is_fa)

    grade_bg = {
        "A": "#16a34a",
        "B": "#22c55e",
        "C": "#eab308",
        "D": "#f97316",
        "F": "#dc2626",
    }.get(health.grade, "#64748b")

    if is_fa:
        page_title = f"گزارش CodePulse — {esc_project}"
        hero_h1 = f"گزارش ریسک و سلامت پروژه CodePulse — {esc_project}"
        hero_summary = (
            f"امتیاز سلامت پروژه {h_score:.1f} از ۱۰۰ (رتبه {health.grade}) در میان {len(report.files)} فایل منبع: "
            f"{crit_n} فایل بحرانی و {high_n} فایل با ریسک بالا؛ "
            f"{health.test_coverage_presence:.0f}% از خطوط کد غیربدیهی دارای فایل تست متناظر است."
        )
        lbl_root = "مسیر:"
        lbl_mode = "حالت تحلیل:"
        lbl_gen = "زمان تولید:"
        lbl_proj_health = "سلامت کل پروژه"
        lbl_grade_pill = f"رتبه {html.escape(health.grade)}"
        lbl_sub_sloc = "سلامت وزنی بر اساس حجم کد (SLOC):"
        lbl_sub_tail = "سلامت دهک بالای نقاط داغ (P90):"
        lbl_sub_tests = "پوشش حضور فایل تست (SLOC):"
        lbl_sub_hygiene = "بهداشت معماری و بدهی فنی:"
        lbl_kpi_files = "فایل‌های منبع / تست"
        lbl_kpi_tests_suffix = "فایل تست"
        lbl_kpi_sloc = "مجموع خطوط کد (SLOC)"
        lbl_kpi_hotspots = "نقاط داغ بحرانی / بالا"
        lbl_kpi_high_suffix = "ریسک بالا"
        lbl_kpi_test_cov = "پوشش حضور تست (SLOC)"
        lbl_kpi_todos = "نشانگرهای TODO / FIXME"
        chart1_header = "<h3 class='chart-heading'>پرریسک‌ترین فایل‌ها — تفکیک سهم عوامل امتیاز (۰ تا ۱۰۰)</h3>"
        chart2_header = (
            "<h3 class='chart-heading'>ماتریس نقاط داغ: پیچیدگی در برابر فعالیت Git</h3>"
            if has_git
            else "<h3 class='chart-heading'>ماتریس نقاط داغ ایستا: پیچیدگی در برابر اندازهٔ فایل (SLOC)</h3>"
        )
        chart3_header = "<h3 class='chart-heading'>توزیع فایل‌ها بر اساس سطح ریسک و پروفایل ریسک به تفکیک زبان</h3>"
        lbl_dep_prefix = "* نکته دربارهٔ تخمین وابستگی‌ها:"
        lbl_cochange_title = "نقاط داغ تغییر هم‌زمان (فایل‌هایی که مکرراً با هم ویرایش می‌شوند)"
        lbl_col_fa = "فایل اول"
        lbl_col_fb = "فایل دوم"
        lbl_col_shared = "کامیت مشترک"
        lbl_col_support = "نرخ هم‌تغییری"
        lbl_col_jaccard = "شاخص ژاکارد"
        lbl_col_signal = "نوع وابستگی"
        lbl_dep_direct = "import مستقیم تخمینی"
        lbl_dep_hidden = "وابستگی پنهان (بدون import مستقیم)"
        lbl_all_files = "فهرست کامل فایل‌های منبع — توضیح شفاف امتیاز ریسک"
        lbl_shown_suffix = "فایل نمایش داده شده"
        lbl_search_ph = "جست‌وجو بر اساس مسیر فایل یا نوع ریسک..."
        lbl_all_tiers = "همهٔ سطوح ریسک"
        lbl_t_crit = "بحرانی (75–100)"
        lbl_t_high = "بالا (50–74)"
        lbl_t_mod = "متوسط (25–49)"
        lbl_t_low = "پایین (0–24)"
        lbl_all_langs = "همهٔ زبان‌ها"
        lbl_expand_all = "باز کردن همهٔ توضیحات"
        lbl_collapse_all = "بستن همهٔ توضیحات"
        lbl_th_file = "فایل &#8597;"
        lbl_th_lang = "زبان"
        lbl_th_risk = "ریسک &#8597;"
        lbl_th_tier = "سطح"
        lbl_th_sloc = "خط کد &#8597;"
        lbl_th_cc = "پیچیدگی &#8597;"
        lbl_th_est = "ورودی/خروجی تخمینی*"
        lbl_th_commits = "کامیت"
        lbl_th_bugs = "رفع باگ"
        lbl_th_churn = "تغییرات"
        lbl_th_test = "تست"
        lbl_th_issues = "ریسک‌های پیش‌بینی‌شده"
        lbl_yes = "دارد"
        lbl_no = "ندارد"
        lbl_factor_heading = "سهم دقیق فاکتورها در امتیاز ریسک"
        lbl_rec_heading = "پیشنهادهای عملی برای بهبود"
        lbl_debt_heading = "نشانگرهای بدهی فنی:"
    else:
        page_title = f"CodePulse Report — {esc_project}"
        hero_h1 = f"CodePulse Risk &amp; Health Report — {esc_project}"
        hero_summary = html.escape(health.summary)
        lbl_root = "Root:"
        lbl_mode = "Mode:"
        lbl_gen = "Generated:"
        lbl_proj_health = "Project Health"
        lbl_grade_pill = f"Grade {html.escape(health.grade)}"
        lbl_sub_sloc = "SLOC-Weighted Health:"
        lbl_sub_tail = "90th-Pct Hotspot Tail:"
        lbl_sub_tests = "SLOC Test Backing:"
        lbl_sub_hygiene = "Architecture &amp; Debt Hygiene:"
        lbl_kpi_files = "Source Files / Tests"
        lbl_kpi_tests_suffix = "tests"
        lbl_kpi_sloc = "Total Code Lines (SLOC)"
        lbl_kpi_hotspots = "Critical / High Hotspots"
        lbl_kpi_high_suffix = "high"
        lbl_kpi_test_cov = "SLOC Test Backing"
        lbl_kpi_todos = "TODO / FIXME Markers"
        chart1_header = ""
        chart2_header = ""
        chart3_header = ""
        lbl_dep_prefix = "* Heuristic Coupling Estimate:"
        lbl_cochange_title = "Temporal Co-Change Hotspots (Files Frequently Changing Together)"
        lbl_col_fa = "File A"
        lbl_col_fb = "File B"
        lbl_col_shared = "Shared Commits"
        lbl_col_support = "Support"
        lbl_col_jaccard = "Jaccard"
        lbl_col_signal = "Coupling Signal"
        lbl_dep_direct = "Estimated direct import"
        lbl_dep_hidden = "Hidden coupling (no direct import)"
        lbl_all_files = "All Source Files — Explainable Risk Breakdown"
        lbl_shown_suffix = "shown"
        lbl_search_ph = "Filter by file path or predicted issue..."
        lbl_all_tiers = "All Risk Tiers"
        lbl_t_crit = "CRITICAL (75–100)"
        lbl_t_high = "HIGH (50–74)"
        lbl_t_mod = "MODERATE (25–49)"
        lbl_t_low = "LOW (0–24)"
        lbl_all_langs = "All Languages"
        lbl_expand_all = "Expand All Explanations"
        lbl_collapse_all = "Collapse All Explanations"
        lbl_th_file = "File &#8597;"
        lbl_th_lang = "Lang"
        lbl_th_risk = "Risk &#8597;"
        lbl_th_tier = "Tier"
        lbl_th_sloc = "SLOC &#8597;"
        lbl_th_cc = "CC &#8597;"
        lbl_th_est = "Est. In / Out*"
        lbl_th_commits = "Commits"
        lbl_th_bugs = "Bug Fixes"
        lbl_th_churn = "Churn"
        lbl_th_test = "Test"
        lbl_th_issues = "Predicted Future Trouble"
        lbl_yes = "Yes"
        lbl_no = "No"
        lbl_factor_heading = "Score Factor Contributions"
        lbl_rec_heading = "Practical Improvements"
        lbl_debt_heading = "Debt Markers:"

    cochange_html = ""
    if has_git and report.git_summary.co_change_links:
        co_rows: list[str] = []
        for link in report.git_summary.co_change_links[:10]:
            dep_tag = (
                f'<span class="pill pill-info">{lbl_dep_direct}</span>'
                if link.has_estimated_direct_dependency
                else f'<span class="pill pill-warn">{lbl_dep_hidden}</span>'
            )
            co_rows.append(
                "<tr>"
                f'<td><code dir="ltr">{html.escape(link.file_a)}</code></td>'
                f'<td><code dir="ltr">{html.escape(link.file_b)}</code></td>'
                f'<td class="num"><span dir="ltr">{link.shared_commits}</span></td>'
                f'<td class="num"><span dir="ltr">{link.support_ratio * 100:.0f}%</span></td>'
                f'<td class="num"><span dir="ltr">{link.jaccard_similarity:.2f}</span></td>'
                f"<td>{dep_tag}</td>"
                "</tr>"
            )
        cochange_html = f"""
    <section class="card" style="margin-top: 1.5rem;">
      <h2 class="section-title">{lbl_cochange_title}</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{lbl_col_fa}</th>
              <th>{lbl_col_fb}</th>
              <th class="num">{lbl_col_shared}</th>
              <th class="num">{lbl_col_support}</th>
              <th class="num">{lbl_col_jaccard}</th>
              <th>{lbl_col_signal}</th>
            </tr>
          </thead>
          <tbody>
            {''.join(co_rows)}
          </tbody>
        </table>
      </div>
    </section>
"""

    languages_present = sorted({f.language for f in report.files})
    lang_options = "".join(
        f'<option value="{html.escape(lang_name)}">{html.escape(lang_name)}</option>'
        for lang_name in languages_present
    )

    file_rows: list[str] = []
    git_headers = (
        f'<th class="num" data-sort="commits">{lbl_th_commits} &#8597;</th>'
        f'<th class="num" data-sort="bugs">{lbl_th_bugs} &#8597;</th>'
        f'<th class="num" data-sort="churn">{lbl_th_churn} &#8597;</th>'
        if has_git
        else ""
    )
    col_span = 12 if has_git else 9

    for rank, fr in enumerate(report.files, start=1):
        tier_cls = f"tier-{fr.risk_tier.lower()}"
        tier_display = _FA_TIER_LABELS[fr.risk_tier] if is_fa else fr.risk_tier
        issues_html = (
            " ".join(
                f'<span class="archetype">{html.escape(_FA_ARCHETYPES.get(tag, tag) if is_fa else tag)}</span>'
                for tag in fr.predicted_issues
            )
            if fr.predicted_issues
            else '<span class="muted">—</span>'
        )
        test_html = (
            f'<span class="test-yes" title="{html.escape(", ".join(fr.static.matching_test_files))}">{lbl_yes}</span>'
            if fr.static.has_matching_test
            else f'<span class="test-no">{lbl_no}</span>'
        )
        git_cells = (
            f'<td class="num"><span dir="ltr">{fr.git.commit_count}</span></td>'
            f'<td class="num"><span dir="ltr">{fr.git.bug_fix_commits}</span></td>'
            f'<td class="num"><span dir="ltr">{fr.git.total_churn}</span></td>'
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

        if is_fa:
            factor_items = "".join(
                "<li>"
                f'<strong dir="ltr">+{fc.weighted_points:.1f}</strong> امتیاز &mdash; '
                f"{html.escape(_FA_FACTOR_LABELS.get(fc.key, fc.label))}: "
                f'<code dir="ltr">{html.escape(fc.raw_value)}</code> '
                f"<span class='muted'>(زیرشاخص {fc.normalized_score:.0f}/100 &times; وزن {fc.weight:.2f})</span>"
                "</li>"
                for fc in sorted(fr.factors, key=lambda item: item.weighted_points, reverse=True)
                if fc.weighted_points >= 0.1
            )
            rec_items = "".join(f"<li>{rec}</li>" for rec in _fa_recommendations(fr, has_git, dep_pairs))
            summary_label = (
                f"نمایش جزئیات امتیاز ({fr.risk_score:.1f}/100) و پیشنهادهای بهبود برای "
                f'<code dir="ltr">{html.escape(fr.rel_path)}</code>'
            )
        else:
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
            summary_label = (
                f"Explain score ({fr.risk_score:.1f}/100) &amp; recommended improvements for "
                f"<code>{html.escape(fr.rel_path)}</code>"
            )

        todo_items = (
            f"<p class='drawer-sub'><strong>{lbl_debt_heading}</strong> "
            + ", ".join(
                f'<code dir="ltr">L{m.line} {html.escape(m.tag)}</code>: {html.escape(m.message)}'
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
            f'<td><code dir="ltr">{html.escape(fr.rel_path)}</code></td>'
            f'<td><span dir="ltr">{html.escape(fr.language)}</span></td>'
            f'<td class="num"><strong dir="ltr">{fr.risk_score:.1f}</strong></td>'
            f'<td><span class="tier-badge {tier_cls}">{tier_display}</span></td>'
            f'<td class="num"><span dir="ltr">{fr.static.code_lines}</span></td>'
            f'<td class="num"><span dir="ltr">{fr.static.cyclomatic_complexity}</span></td>'
            f'<td class="num"><span dir="ltr">~{fr.static.estimated_fan_in} / ~{fr.static.estimated_fan_out}</span></td>'
            f"{git_cells}"
            f"<td>{test_html}</td>"
            f"<td>{issues_html}</td>"
            "</tr>"
            f'<tr class="detail-row" data-parent-path="{html.escape(fr.rel_path.lower())}">'
            f'<td colspan="{col_span}" class="detail-cell">'
            "<details>"
            f"<summary>{summary_label}</summary>"
            '<div class="drawer-grid">'
            f"<div><h4>{lbl_factor_heading}</h4><ul>{factor_items}</ul>{todo_items}</div>"
            f"<div><h4>{lbl_rec_heading}</h4><ul>{rec_items}</ul></div>"
            "</div>"
            "</details>"
            "</td>"
            "</tr>"
        )

    page_html = f"""<!DOCTYPE html>
<html lang="{html_lang_attr}" dir="{html_dir_attr}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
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
      font-family: {font_family}; line-height: 1.6;
    }}
    code {{
      font-family: 'Cascadia Code', 'JetBrains Mono', Consolas, monospace;
      font-size: 0.85em; background: #f8fafc; padding: 0.1rem 0.35rem;
      border-radius: 4px; border: 1px solid #e2e8f0;
      direction: ltr; unicode-bidi: isolate; display: inline-block;
    }}
    .container {{ max-width: 1320px; margin: 0 auto; }}
    .hero {{
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
      color: #f8fafc; border-radius: 14px; padding: 1.6rem 2rem;
      display: flex; flex-wrap: wrap; justify-content: space-between;
      align-items: center; gap: 1.25rem; box-shadow: 0 4px 14px rgba(15, 23, 42, 0.14);
    }}
    .hero h1 {{ margin: 0; font-size: 1.5rem; letter-spacing: -0.01em; }}
    .hero-meta {{ color: #cbd5e1; font-size: 0.88rem; margin-top: 0.35rem; }}
    .health-box {{
      display: flex; align-items: center; gap: 1rem;
      background: rgba(255, 255, 255, 0.08); padding: 0.85rem 1.25rem;
      border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.14);
    }}
    .health-score {{ font-size: 2.1rem; font-weight: 800; line-height: 1; direction: ltr; }}
    .grade-pill {{
      background: {grade_bg}; color: #ffffff; font-weight: 800;
      font-size: 1.15rem; padding: 0.35rem 0.8rem; border-radius: 8px;
    }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 0.9rem; margin-top: 1.15rem;
    }}
    .kpi {{
      background: var(--card); border: 1px solid var(--border);
      border-radius: 10px; padding: 0.95rem 1.1rem;
    }}
    .kpi-label {{ color: var(--muted); font-size: 0.8rem; }}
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
    .chart-heading {{
      margin: 0 0 0.7rem 0; font-size: 1.02rem; color: #0f172a;
    }}
    .chart-box svg {{ width: 100%; height: auto; display: block; direction: ltr; }}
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
      font-size: 0.9rem; background: #ffffff; color: #0f172a; font-family: inherit;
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
    .bar-track {{ height: 6px; background: #e2e8f0; border-radius: 999px; margin-top: 0.35rem; overflow: hidden; direction: ltr; }}
    .bar-fill {{ height: 100%; background: #0284c7; border-radius: 999px; }}
    .filters input {{ min-width: 240px; flex: 1; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ padding: 0.55rem 0.65rem; text-align: {text_align}; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f8fafc; color: #334155; font-weight: 600; white-space: nowrap; }}
    th.num, td.num {{ text-align: {num_align}; font-variant-numeric: tabular-nums; }}
    .detail-cell {{ background: #fcfdff; padding: {detail_padding}; border-bottom: 2px solid #e2e8f0; }}
    details summary {{ cursor: pointer; color: #0369a1; font-size: 0.84rem; font-weight: 600; padding: 0.2rem 0; }}
    .drawer-grid {{
      display: grid; grid-template-columns: 1fr 1fr; gap: 1.25rem;
      margin-top: 0.55rem; font-size: 0.85rem;
    }}
    @media (max-width: 820px) {{ .drawer-grid {{ grid-template-columns: 1fr; }} }}
    .drawer-grid h4 {{ margin: 0.2rem 0 0.4rem 0; color: #1e293b; font-size: 0.88rem; }}
    .drawer-grid ul {{ margin: 0; {ul_padding} }}
    .drawer-grid li {{ margin-bottom: 0.35rem; }}
    .tier-badge {{
      display: inline-block; padding: 0.15rem 0.55rem; border-radius: 999px;
      font-size: 0.75rem; font-weight: 700;
    }}
    .tier-critical {{ background: #fee2e2; color: #991b1b; }}
    .tier-high {{ background: #ffedd5; color: #9a3412; }}
    .tier-moderate {{ background: #fef3c7; color: #92400e; }}
    .tier-low {{ background: #dcfce7; color: #166534; }}
    .archetype {{
      display: inline-block; background: #eef2ff; color: #3730a3;
      border: 1px solid #c7d2fe; border-radius: 5px; padding: 0.1rem 0.45rem;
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
        <h1>{hero_h1}</h1>
        <div class="hero-meta">
          {lbl_root} <code dir="ltr" style="background:rgba(255,255,255,0.12);color:#e2e8f0;border:none;">{esc_root}</code>
          &bull; {lbl_mode} {html.escape(mode_badge)}
          &bull; {lbl_gen} <span dir="ltr">{esc_gen}</span>
        </div>
        <div class="hero-meta" style="margin-top:0.4rem;color:#e2e8f0;">
          {hero_summary}
        </div>
      </div>
      <div class="health-box">
        <div>
          <div style="font-size:0.78rem;color:#cbd5e1;">{lbl_proj_health}</div>
          <div class="health-score">{h_score:.1f}<span style="font-size:1rem;font-weight:400;color:#cbd5e1;"> / 100</span></div>
        </div>
        <div class="grade-pill">{lbl_grade_pill}</div>
      </div>
    </header>

    <section class="subhealth-strip">
      <div class="subhealth-item">
        <div><strong>{lbl_sub_sloc}</strong> <span dir="ltr">{health.sloc_weighted_health:.1f} / 100</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.sloc_weighted_health:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>{lbl_sub_tail}</strong> <span dir="ltr">{health.hotspot_tail_health:.1f} / 100</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.hotspot_tail_health:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>{lbl_sub_tests}</strong> <span dir="ltr">{health.test_coverage_presence:.1f}%</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.test_coverage_presence:.1f}%;"></div></div>
      </div>
      <div class="subhealth-item">
        <div><strong>{lbl_sub_hygiene}</strong> <span dir="ltr">{health.architecture_hygiene:.1f} / 100</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:{health.architecture_hygiene:.1f}%;"></div></div>
      </div>
    </section>

    <section class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">{lbl_kpi_files}</div>
        <div class="kpi-val">{len(report.files)} <span class="muted" style="font-size:1rem;">/ {report.test_files_count} {lbl_kpi_tests_suffix}</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">{lbl_kpi_sloc}</div>
        <div class="kpi-val"><span dir="ltr">{total_sloc:,}</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">{lbl_kpi_hotspots}</div>
        <div class="kpi-val" style="color:#dc2626;">{crit_n} <span style="color:#ea580c;font-size:1.05rem;">(+{high_n} {lbl_kpi_high_suffix})</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">{lbl_kpi_test_cov}</div>
        <div class="kpi-val"><span dir="ltr">{health.test_coverage_presence:.1f}%</span></div>
      </div>
      <div class="kpi">
        <div class="kpi-label">{lbl_kpi_todos}</div>
        <div class="kpi-val">{total_todos}</div>
      </div>
    </section>

    <section class="charts-grid">
      <div class="card chart-box">
        {chart1_header}
        {svg_breakdown}
      </div>
      <div class="card chart-box">
        {chart2_header}
        {svg_matrix}
      </div>
    </section>

    <section class="card chart-box" style="margin-top: 1.15rem;">
      {chart3_header}
      {svg_overview}
    </section>

    <div class="note-banner">
      <strong>{lbl_dep_prefix}</strong> {esc_dep_note}
    </div>

    {cochange_html}

    <section class="card" style="margin-top: 1.5rem;">
      <h2 class="section-title">{lbl_all_files} (<span id="shown-count">{len(report.files)}</span> {lbl_shown_suffix})</h2>
      <div class="filters">
        <input type="search" id="search-input" placeholder="{lbl_search_ph}" aria-label="Filter files">
        <select id="tier-filter" aria-label="Filter by risk tier">
          <option value="ALL">{lbl_all_tiers}</option>
          <option value="CRITICAL">{lbl_t_crit}</option>
          <option value="HIGH">{lbl_t_high}</option>
          <option value="MODERATE">{lbl_t_mod}</option>
          <option value="LOW">{lbl_t_low}</option>
        </select>
        <select id="lang-filter" aria-label="Filter by language">
          <option value="ALL">{lbl_all_langs}</option>
          {lang_options}
        </select>
        <button type="button" id="toggle-details-btn" class="btn-toggle">{lbl_expand_all}</button>
      </div>
      <div class="table-wrap">
        <table id="files-table">
          <thead>
            <tr>
              <th class="num">#</th>
              <th data-sort="path">{lbl_th_file}</th>
              <th>{lbl_th_lang}</th>
              <th class="num" data-sort="score">{lbl_th_risk}</th>
              <th>{lbl_th_tier}</th>
              <th class="num" data-sort="sloc">{lbl_th_sloc}</th>
              <th class="num" data-sort="cc">{lbl_th_cc}</th>
              <th class="num">{lbl_th_est}</th>
              {git_headers}
              <th>{lbl_th_test}</th>
              <th>{lbl_th_issues}</th>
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
      var expandText = {lbl_expand_all!r};
      var collapseText = {lbl_collapse_all!r};
      if (toggleBtn) {{
        toggleBtn.addEventListener('click', function () {{
          allExpanded = !allExpanded;
          document.querySelectorAll('#files-table details').forEach(function (d) {{
            d.open = allExpanded;
          }});
          toggleBtn.textContent = allExpanded ? collapseText : expandText;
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
