from __future__ import annotations

from pathlib import Path
import re
import subprocess

from codepulse.cli import main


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


def test_standalone_html_report_embeds_svg_charts_and_has_no_external_assets(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    _git(repo, "init")

    (repo / "billing.py").write_text(
        "# TODO: split tax brackets\n"
        "def compute_tax(amount: float, region: str) -> float:\n"
        "    if amount <= 0:\n"
        "        return 0.0\n"
        "    if region == 'EU':\n"
        "        return amount * 0.2\n"
        "    return amount * 0.1\n",
        encoding="utf-8",
    )
    (repo / "OrderProcessor.cs").write_text(
        "namespace Shop;\n"
        "public class OrderProcessor {\n"
        "    public int Process(List<int> items) {\n"
        "        // FIXME: check <script>alert(1)</script> escaping in generics & comments\n"
        "        if (items.Count == 0) { return 0; }\n"
        "        return items.Count;\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: add billing and order processor")

    (repo / "billing.py").write_text(
        (repo / "billing.py").read_text(encoding="utf-8") + "\n# extra fix\n",
        encoding="utf-8",
    )
    (repo / "OrderProcessor.cs").write_text(
        (repo / "OrderProcessor.cs").read_text(encoding="utf-8") + "\n// co-change\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fix: align tax rounding with order processor")

    out_dir = tmp_path / "reports_git"
    rc = main([str(repo), "--output-dir", str(out_dir), "--quiet"])
    assert rc == 0

    html_file = out_dir / "codepulse-report.html"
    json_file = out_dir / "codepulse-report.json"
    assert html_file.exists()
    assert json_file.exists()

    html_text = html_file.read_text(encoding="utf-8")
    # Three Matplotlib inline SVG figures embedded
    assert html_text.count("<svg") >= 3
    # No external CDN stylesheets or scripts
    assert not re.search(r'<(?:script|link|img)\b[^>]*(?:src|href)=["\']https?://', html_text, re.I)
    # Heuristic coupling notice clearly displayed
    assert "Heuristic Coupling Estimate" in html_text
    assert "Est. In / Out*" in html_text
    # XSS / HTML escaping check on comment containing <script>
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text

    # Also verify Static-Only (--no-git) HTML report generation
    static_html = tmp_path / "static_report.html"
    rc_static = main([str(repo), "--no-git", "--html", str(static_html), "--quiet"])
    assert rc_static == 0
    static_text = static_html.read_text(encoding="utf-8")
    assert static_text.count("<svg") >= 3
    assert "Static Analysis Only" in static_text


def test_empty_project_html_report_displays_na_and_clear_message(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_proj"
    empty_dir.mkdir()
    (empty_dir / "README.md").write_text("# Empty\n", encoding="utf-8")

    html_out = tmp_path / "empty.html"
    rc = main([str(empty_dir), "--html", str(html_out), "--quiet"])
    assert rc == 0

    content = html_out.read_text(encoding="utf-8")
    assert ">N/A<" in content
    assert "No supported source files were found." in content
    assert "100.0" not in content


def test_persian_rtl_html_report_and_empty_state(tmp_path: Path) -> None:
    repo = tmp_path / "fa_repo"
    repo.mkdir()
    (repo / "billing.py").write_text(
        "# TODO: split VAT rules\n"
        "def calc(x: int) -> int:\n"
        "    if x > 10:\n"
        "        return x * 2\n"
        "    return x\n",
        encoding="utf-8",
    )

    fa_html = tmp_path / "report-fa.html"
    rc = main([str(repo), "--no-git", "--html", str(fa_html), "--html-lang", "fa", "--quiet"])
    assert rc == 0

    fa_text = fa_html.read_text(encoding="utf-8")
    assert '<html lang="fa" dir="rtl">' in fa_text
    assert "گزارش ریسک و سلامت پروژه CodePulse" in fa_text
    assert "پیشنهادهای عملی برای بهبود" in fa_text
    assert "سهم دقیق فاکتورها در امتیاز ریسک" in fa_text
    assert fa_text.count("<svg") >= 3
    assert not re.search(r'<(?:script|link|img)\b[^>]*(?:src|href)=["\']https?://', fa_text, re.I)

    empty_dir = tmp_path / "empty_fa"
    empty_dir.mkdir()
    fa_empty_html = tmp_path / "empty-fa.html"
    rc_empty = main(
        [str(empty_dir), "--no-git", "--html", str(fa_empty_html), "--html-lang", "fa", "--quiet"]
    )
    assert rc_empty == 0
    empty_text = fa_empty_html.read_text(encoding="utf-8")
    assert '<html lang="fa" dir="rtl">' in empty_text
    assert ">N/A<" in empty_text
    assert "هیچ فایل منبع پشتیبانی‌شده‌ای یافت نشد." in empty_text
    assert "100.0" not in empty_text
