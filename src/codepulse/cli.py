"""Command-line interface for CodePulse."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys

from rich.console import Console

from codepulse import __version__
from codepulse.reports.json_report import write_json_report
from codepulse.reports.terminal import render_terminal_report
from codepulse.scoring import analyze_project


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codepulse",
        description=(
            "CodePulse — Predict high-risk files, maintenance hotspots, and project health "
            "using static code metrics and Git history."
        ),
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Target project directory to analyze (default: current directory).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Number of top risky files to display in terminal and charts (default: 10).",
    )
    parser.add_argument(
        "--json",
        dest="json_path",
        default=None,
        help="Write structured JSON report to the specified file path.",
    )
    parser.add_argument(
        "--html",
        dest="html_path",
        default=None,
        help="Write standalone HTML report with charts to the specified file path.",
    )
    parser.add_argument(
        "--output-dir",
        dest="output_dir",
        default=None,
        help="Directory to write both codepulse-report.json and codepulse-report.html.",
    )
    parser.add_argument(
        "--no-git",
        action="store_true",
        help="Disable Git history analysis and run in static-only mode.",
    )
    parser.add_argument(
        "--max-commits",
        type=int,
        default=500,
        help="Maximum Git commits to inspect (default: 500).",
    )
    parser.add_argument(
        "--since",
        type=int,
        default=None,
        metavar="DAYS",
        help="Only analyze Git commits from the last N days.",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="Additional file or directory glob pattern to exclude (repeatable).",
    )
    parser.add_argument(
        "--include-tests",
        action="store_true",
        help="Include test files themselves in the scored source file list.",
    )
    parser.add_argument(
        "--fail-under",
        type=float,
        default=None,
        metavar="SCORE",
        help="Exit with status 1 if Project Health Score is N/A or below SCORE (0-100).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress Rich terminal report output (useful when only writing JSON/HTML).",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors in terminal output.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"codepulse {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    target_root = Path(args.path)
    import os

    min_non_tty_width = None if (sys.stdout.isatty() or "COLUMNS" in os.environ) else 140
    console = Console(no_color=args.no_color, width=min_non_tty_width)
    err_console = Console(stderr=True, no_color=args.no_color)

    if not target_root.exists() or not target_root.is_dir():
        err_console.print(f"[bold red]Error:[/bold red] Target directory not found: {target_root}")
        return 2

    report = analyze_project(
        target_root,
        use_git=not args.no_git,
        max_commits=max(1, args.max_commits),
        since_days=args.since,
        extra_excludes=args.exclude,
        include_tests=args.include_tests,
    )

    if not args.quiet:
        render_terminal_report(report, console=console, top_n=max(1, args.top))

    json_target: Path | None = Path(args.json_path) if args.json_path else None
    html_target: Path | None = Path(args.html_path) if args.html_path else None

    if args.output_dir:
        out_dir = Path(args.output_dir)
        if json_target is None:
            json_target = out_dir / "codepulse-report.json"
        if html_target is None:
            html_target = out_dir / "codepulse-report.html"

    if json_target is not None:
        written_json = write_json_report(report, json_target)
        if not args.quiet:
            console.print(f"[green]JSON report saved to:[/green] {written_json}")

    if html_target is not None:
        from codepulse.reports.html_report import write_html_report

        written_html = write_html_report(report, html_target, top_n=max(5, args.top))
        if not args.quiet:
            console.print(f"[green]HTML report saved to:[/green] {written_html}")

    if args.fail_under is not None:
        if report.health.overall_score is None:
            err_console.print(
                f"[bold red]Health gate failed:[/bold red] Project Health Score is N/A "
                f"(threshold: {args.fail_under:.1f})."
            )
            return 1
        if report.health.overall_score < args.fail_under:
            err_console.print(
                f"[bold red]Health gate failed:[/bold red] Project Health Score "
                f"{report.health.overall_score:.1f} is below {args.fail_under:.1f}."
            )
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
