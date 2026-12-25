from __future__ import annotations

from pathlib import Path

from codepulse.lexer import scrub_source
from codepulse.parsers import analyze_file, analyze_project_files
from codepulse.scanner import scan_workspace


def test_python_triple_quoted_strings_and_comments_do_not_leak_branches_or_todos(
    tmp_path: Path,
) -> None:
    code = '''# TODO: real comment marker
def compute(x: int) -> int:
    """
    Triple-quoted docstring:
    if fake_a and fake_b:
        while True:
            for item in items:
                pass
    TODO: docstring text inside string should NOT be a comment marker
    FIXME: also inside triple-quoted string
    """
    sql = \'\'\'
    SELECT * FROM orders
    WHERE if (x && y) { FIXME: fake }
    \'\'\'
    raw_doc = rf"""
    if another_fake or third_fake: {x}
    TODO: still inside raw f-string
    """
    if x > 0:
        return x
    return 0
'''
    fpath = tmp_path / "calc.py"
    fpath.write_text(code, encoding="utf-8")

    metrics = analyze_file(tmp_path, fpath)
    assert metrics is not None
    assert metrics.function_count == 1
    assert metrics.class_count == 0
    assert metrics.cyclomatic_complexity == 2  # base 1 + single real 'if x > 0'
    assert len(metrics.todo_markers) == 1
    assert metrics.todo_markers[0].tag == "TODO"
    assert metrics.todo_markers[0].line == 1


def test_python_syntax_error_fallback_still_ignores_triple_quoted_strings(
    tmp_path: Path,
) -> None:
    broken = '''# FIXME: broken legacy snippet
def old_fn(a):
    """
    if fake1 and fake2:
        while fake3:
            TODO: inside broken file triple string
    """
    if a > 1:
        print "python2 syntax error"
'''
    fpath = tmp_path / "legacy_broken.py"
    fpath.write_text(broken, encoding="utf-8")

    metrics = analyze_file(tmp_path, fpath)
    assert metrics is not None
    assert metrics.parse_warning is not None
    assert "SyntaxError" in metrics.parse_warning
    assert metrics.function_count == 1
    assert metrics.cyclomatic_complexity == 2  # base 1 + single real 'if a > 1'
    assert [m.tag for m in metrics.todo_markers] == ["FIXME"]


def test_csharp_verbatim_interpolated_and_raw_strings_ignore_inner_code_and_todos(
    tmp_path: Path,
) -> None:
    cs_code = r'''using System;

namespace Demo.Orders;

// TODO: real C# debt note
public class OrderFormatter
{
    public string Format(string? customer, int count)
    {
        var path = @"C:\temp\if (fake) { // TODO: verbatim } ""quoted""\";
        var msg = $"User {customer ?? "guest"}: if (a && b) {{ FIXME: interp }}";
        var verInterp = $@"Line1 {count}
            if (fakeLoop) {{ while (true) {{ /* TODO */ }} }}";
        var rawJson = """
            {
                "rule": "if (x && y || z) { foreach (var i in list) { // TODO: raw } }",
                "quotes": ""still inside raw""
            }
            """;
        var rawInterp = $$"""
            {
                "literal_json_brace": "if (fake) { FIXME: raw interp }",
                "actual_value": {{count}}
            }
            """;

        if (count > 0)
        {
            return msg;
        }
        return path + verInterp + rawJson + rawInterp;
    }
}
'''
    fpath = tmp_path / "OrderFormatter.cs"
    fpath.write_text(cs_code, encoding="utf-8")

    metrics = analyze_file(tmp_path, fpath)
    assert metrics is not None
    assert metrics.class_count == 1
    assert metrics.function_count == 1
    # Base 1 + '??' inside real interpolation hole {customer ?? "guest"} + 'if (count > 0)' = 3
    # Notice 'string? customer' nullable type is NOT counted as ternary '?'!
    assert metrics.cyclomatic_complexity == 3
    assert metrics.max_nesting_depth == 1
    assert len(metrics.todo_markers) == 1
    assert metrics.todo_markers[0].message == "real C# debt note"


def test_jsts_template_literals_optional_chaining_and_regex_quotes(tmp_path: Path) -> None:
    ts_code = '''import { helper } from "./helper";

/* FIXME: real block comment */
export class QueryBuilder {
    build(user?: { name?: string }, active = true): string {
        const clean = (user?.name ?? "anon").replace(/"/g, "'");
        const query = `
            SELECT * FROM users
            WHERE if (a && b || c) {
                // TODO: inside template literal
                FIXME: not a real comment
            }
            AND label = ${active ? `nested if (fake) { TODO } ${clean}` : "none"}
        `;
        if (active) {
            return helper(query);
        }
        return "";
    }
}
'''
    (tmp_path / "helper.ts").write_text(
        "export const helper = (s: string): string => s.trim();\n",
        encoding="utf-8",
    )
    fpath = tmp_path / "query.ts"
    fpath.write_text(ts_code, encoding="utf-8")

    metrics = analyze_file(tmp_path, fpath)
    assert metrics is not None
    assert metrics.class_count == 1
    assert metrics.function_count == 1
    # Base 1 + ternary 'active ? ... : ...' inside ${...} + real 'if (active)' = 3
    # Optional chaining 'user?.name', nullish '??', and TS optional param 'user?:' are NOT ternaries!
    assert metrics.cyclomatic_complexity == 3
    assert len(metrics.todo_markers) == 1
    assert metrics.todo_markers[0].tag == "FIXME"


def test_java_text_blocks_and_comments_scrubbed_accurately(tmp_path: Path) -> None:
    java_code = '''package com.acme.sql;

public class ReportDao {
    // HACK: temporary SQL query
    public String loadSql(boolean includeArchived) {
        String sql = """
            SELECT *
            FROM invoices
            WHERE status = "if (a && b) { // TODO: fake java text block }"
            AND note = \\"""escaped triple quote if (c) FIXME\\"""
            """;
        if (includeArchived) {
            return sql;
        }
        return "";
    }
}
'''
    fpath = tmp_path / "ReportDao.java"
    fpath.write_text(java_code, encoding="utf-8")

    metrics = analyze_file(tmp_path, fpath)
    assert metrics is not None
    assert metrics.class_count == 1
    assert metrics.function_count == 1
    assert metrics.cyclomatic_complexity == 2
    assert len(metrics.todo_markers) == 1
    assert metrics.todo_markers[0].tag == "HACK"


def test_conservative_heuristic_dependencies_across_languages(tmp_path: Path) -> None:
    # Python + non-standard test file matched via import
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "core.py").write_text("def calc(): return 42\n", encoding="utf-8")
    (tmp_path / "pkg" / "api.py").write_text(
        "from .core import calc\ndef handle(): return calc()\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_integration_suite.py").write_text(
        "from pkg.core import calc\ndef test_ok(): assert calc() == 42\n",
        encoding="utf-8",
    )

    # C#: two files in Demo.Shared namespace, caller only references TaxCalculator (not UnusedHelper)
    (tmp_path / "cs" / "TaxCalculator.cs").parent.mkdir(parents=True)
    (tmp_path / "cs" / "TaxCalculator.cs").write_text(
        "namespace Demo.Shared;\npublic class TaxCalculator { public decimal Run() => 1m; }\n",
        encoding="utf-8",
    )
    (tmp_path / "cs" / "UnusedHelper.cs").write_text(
        "namespace Demo.Shared;\npublic class UnusedHelper { public void Noop() {} }\n",
        encoding="utf-8",
    )
    (tmp_path / "cs" / "Checkout.cs").write_text(
        "using Demo.Shared;\nnamespace Demo.Web;\n"
        "public class Checkout { private readonly TaxCalculator _tax = new(); }\n",
        encoding="utf-8",
    )

    discovered = scan_workspace(tmp_path)
    analyzed = {m.rel_path: m for m in analyze_project_files(discovered)}

    assert analyzed["pkg/api.py"].estimated_internal_dependencies == ["pkg/core.py"]
    assert analyzed["pkg/core.py"].estimated_dependents == ["pkg/api.py"]
    assert analyzed["pkg/core.py"].matching_test_files == ["tests/test_integration_suite.py"]
    assert analyzed["pkg/core.py"].dependency_is_estimate is True

    # C# conservative check: Checkout depends on TaxCalculator, NOT UnusedHelper
    assert analyzed["cs/Checkout.cs"].estimated_internal_dependencies == ["cs/TaxCalculator.cs"]
    assert analyzed["cs/TaxCalculator.cs"].estimated_dependents == ["cs/Checkout.cs"]
    assert analyzed["cs/UnusedHelper.cs"].estimated_dependents == []


def test_scrub_source_line_count_invariance() -> None:
    sample = 'a = 1\n# comment\n"""\nline4\nline5\n"""\n\nb = 2\n'
    res = scrub_source(sample, "Python")
    assert res.total_lines == 8
    assert res.code_lines + res.comment_lines + res.blank_lines == res.total_lines
    assert len(res.cleaned_code.splitlines()) == res.total_lines
