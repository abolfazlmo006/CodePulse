"""Multi-language static code analyzer and conservative heuristic dependency resolver."""

from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath
import re

from codepulse.lexer import ScrubbedSource, scrub_source
from codepulse.models import DebtMarker, StaticFileMetrics
from codepulse.scanner import (
    DiscoveredProject,
    detect_language,
    is_test_path,
    normalize_rel_path,
    read_source_safely,
)

_DEBT_RE = re.compile(
    r"\b(TODO|FIXME|HACK|XXX|BUG)\b\s*[:\-]?\s*(.*)",
    re.IGNORECASE,
)

# C-family control keywords that precede '(' and are NEVER method/function declarations
_CFAMILY_NON_FUNC_NAMES: frozenset[str] = frozenset(
    {
        "if",
        "else",
        "for",
        "foreach",
        "while",
        "do",
        "switch",
        "case",
        "catch",
        "finally",
        "try",
        "using",
        "lock",
        "fixed",
        "checked",
        "unchecked",
        "sizeof",
        "typeof",
        "nameof",
        "default",
        "return",
        "throw",
        "new",
        "await",
        "yield",
        "synchronized",
        "assert",
        "super",
        "this",
        "base",
        "when",
        "where",
        "select",
        "import",
        "require",
    }
)

_CSHARP_JAVA_CLASS_RE = re.compile(r"\b(?:class|interface|struct|record|enum)\s+([A-Za-z_]\w*)")
_JSTS_CLASS_RE = re.compile(r"\b(?:class|interface|enum)\s+([A-Za-z_$][\w$]*)")

_CSHARP_JAVA_METHOD_RE = re.compile(
    r"(?:^|[;{}])\s*"
    r"(?:(?:\[[^\]]*\]|@[A-Za-z_][\w.]*(?:\([^)]*\))?)\s*)*"
    r"(?:(?:public|private|protected|internal|static|virtual|override|abstract|sealed|"
    r"async|extern|unsafe|partial|readonly|new|synchronized|final|native|strictfp|default)\s+)+"
    r"(?:[A-Za-z_][\w<>,.\[\]\s?]*?\s+)?"
    r"([A-Za-z_]\w*)\s*(?:<[^>;{}]*>)?\s*\([^;{}]*\)\s*(?:where[^{;]+|throws[^{;]+)?(?:\{|=>)",
    re.MULTILINE,
)

# Package-private / minimal modifier C# or Java methods inside class blocks (ReturnType Name(...) {)
_CSHARP_JAVA_BARE_METHOD_RE = re.compile(
    r"(?:^|[{}])\s*"
    r"(?:[A-Za-z_][\w<>,.\[\]?]*)\s+"
    r"([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:throws[^{;]+)?\{",
    re.MULTILINE,
)

_JSTS_ARROW_RE = re.compile(
    r"(?:const|let|var|export\s+const|readonly|public|private|protected)?\s*"
    r"([A-Za-z_$][\w$]*)\s*(?::[^=;]+)?=\s*(?:async\s*)?(?:<[^>{};]*>\s*)?"
    r"(?:\([^;]*?\)|[A-Za-z_$][\w$]*)\s*=>",
)


def _scan_balanced(text: str, open_pos: int, open_ch: str, close_ch: str) -> int | None:
    """Return index immediately after matching close_ch, or None if unbalanced."""
    depth = 0
    n = len(text)
    i = open_pos
    while i < n:
        ch = text[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def _detect_jsts_functions_and_methods(cleaned: str) -> tuple[int, list[int]]:
    """Detect JS/TS function declarations, arrow functions, and class/object methods (including destructured/object-typed params)."""
    func_positions: set[int] = set()
    func_open_braces: list[int] = []
    n = len(cleaned)

    # 1. Arrow functions
    for m in _JSTS_ARROW_RE.finditer(cleaned):
        name = m.group(1)
        if name and name.lower() not in _CFAMILY_NON_FUNC_NAMES:
            func_positions.add(m.start(1))
            rest = cleaned[m.end() :]
            stripped = rest.lstrip()
            if stripped.startswith("{"):
                ws_len = len(rest) - len(stripped)
                func_open_braces.append(m.end() + ws_len)

    # 2. `function` keyword declarations/expressions and class/object methods
    header_re = re.compile(
        r"(?:\bfunction\s*\*?\s*([A-Za-z_$][\w$]*)?|"
        r"(?:^|[;{}])\s*(?:(?:export|default|public|private|protected|static|async|readonly|override|abstract|get|set)\s+)*"
        r"([A-Za-z_$][\w$]*))"
        r"\s*(?:<[^>;]*>)?\s*\(",
        re.MULTILINE,
    )
    for m in header_re.finditer(cleaned):
        is_fn_kw = m.group(0).lstrip().startswith("function")
        name = m.group(1) if is_fn_kw else m.group(2)
        if not is_fn_kw:
            if not name or name.lower() in _CFAMILY_NON_FUNC_NAMES or name == "function":
                continue
        open_paren = m.end() - 1
        after_parens = _scan_balanced(cleaned, open_paren, "(", ")")
        if after_parens is None:
            continue

        # Skip whitespace and optional TypeScript `: ReturnType` (which may contain `{ a: number }`)
        pos = after_parens
        while pos < n and cleaned[pos].isspace():
            pos += 1
        if pos < n and cleaned[pos] == ":":
            pos += 1
            angle_depth = 0
            brace_depth = 0
            paren_depth = 0
            while pos < n:
                c = cleaned[pos]
                if c == "<":
                    angle_depth += 1
                elif c == ">" and angle_depth > 0:
                    angle_depth -= 1
                elif c == "(":
                    paren_depth += 1
                elif c == ")" and paren_depth > 0:
                    paren_depth -= 1
                elif c == "{":
                    # A '{' after ':' is either an inline object return type `{ ok: boolean } {`
                    # or the start of the method body `{ ... }`!
                    end_obj = _scan_balanced(cleaned, pos, "{", "}")
                    if end_obj is not None:
                        look = end_obj
                        while look < n and cleaned[look].isspace():
                            look += 1
                        if look < n and cleaned[look] in ("{", "|", "&", "["):
                            pos = end_obj
                            continue
                    if angle_depth == 0 and paren_depth == 0 and brace_depth == 0:
                        break
                elif c in (";", "=") and angle_depth == 0 and paren_depth == 0 and brace_depth == 0:
                    # Handle `=>` in function return type `(): (x: number) => void {`
                    if c == "=" and pos + 1 < n and cleaned[pos + 1] == ">":
                        pos += 2
                        continue
                    break
                pos += 1

        while pos < n and cleaned[pos].isspace():
            pos += 1
        if pos < n and cleaned[pos] == "{":
            anchor = m.start(1) if (is_fn_kw and m.group(1)) else (m.start(2) if m.group(2) else m.start())
            func_positions.add(anchor)
            func_open_braces.append(pos)

    return len(func_positions), func_open_braces


def extract_debt_markers(comments: list[tuple[int, str]]) -> list[DebtMarker]:
    markers: list[DebtMarker] = []
    for line_no, text in comments:
        match = _DEBT_RE.search(text)
        if match:
            tag = match.group(1).upper()
            msg = match.group(2).strip().rstrip("*/").strip()
            markers.append(DebtMarker(tag=tag, line=line_no, message=msg[:140]))
    return markers


class _PythonAstAnalyzer(ast.NodeVisitor):
    def __init__(self) -> None:
        self.function_count = 0
        self.class_count = 0
        self.function_lengths: list[int] = []
        self.complexity = 1
        self.max_nesting = 0
        self._current_nesting = 0
        self.raw_imports: list[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.raw_imports.append(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        dots = "." * (node.level or 0)
        mod = node.module or ""
        base = f"{dots}{mod}"
        if base:
            self.raw_imports.append(base)
        for alias in node.names:
            if alias.name != "*":
                sep = "." if mod else ""
                self.raw_imports.append(f"{dots}{mod}{sep}{alias.name}")
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.class_count += 1
        self.generic_visit(node)

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.function_count += 1
        end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
        self.function_lengths.append(max(1, end_line - node.lineno + 1))
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    def _enter_nested_branch(self, node: ast.AST, decision_increment: int = 1) -> None:
        self.complexity += decision_increment
        self._current_nesting += 1
        if self._current_nesting > self.max_nesting:
            self.max_nesting = self._current_nesting
        self.generic_visit(node)
        self._current_nesting -= 1

    def visit_If(self, node: ast.If) -> None:
        self._enter_nested_branch(node, 1)

    def visit_For(self, node: ast.For) -> None:
        self._enter_nested_branch(node, 1)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._enter_nested_branch(node, 1)

    def visit_While(self, node: ast.While) -> None:
        self._enter_nested_branch(node, 1)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self._enter_nested_branch(node, 1)

    def visit_With(self, node: ast.With) -> None:
        self._enter_nested_branch(node, 0)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._enter_nested_branch(node, 0)

    def visit_Match(self, node: ast.Match) -> None:
        cases = sum(1 for c in node.cases if not isinstance(c.pattern, ast.MatchAs) or c.guard)
        self._enter_nested_branch(node, max(1, cases))

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.complexity += 1
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.complexity += max(1, len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.complexity += 1 + len(node.ifs)
        self.generic_visit(node)


def _analyze_python(
    rel_path: str,
    raw_source: str,
    scrubbed: ScrubbedSource,
    is_test: bool,
    matching_tests: list[str],
) -> StaticFileMetrics:
    todos = extract_debt_markers(scrubbed.comments)
    try:
        tree = ast.parse(raw_source, filename=rel_path)
        visitor = _PythonAstAnalyzer()
        visitor.visit(tree)
        fn_lengths = visitor.function_lengths
        max_fn = max(fn_lengths) if fn_lengths else 0
        avg_fn = (sum(fn_lengths) / len(fn_lengths)) if fn_lengths else 0.0
        return StaticFileMetrics(
            rel_path=rel_path,
            language="Python",
            total_lines=scrubbed.total_lines,
            code_lines=scrubbed.code_lines,
            comment_lines=scrubbed.comment_lines,
            blank_lines=scrubbed.blank_lines,
            function_count=visitor.function_count,
            class_count=visitor.class_count,
            max_function_lines=max_fn,
            avg_function_lines=avg_fn,
            cyclomatic_complexity=visitor.complexity,
            max_nesting_depth=visitor.max_nesting,
            todo_markers=todos,
            raw_imports=sorted(set(visitor.raw_imports)),
            is_test_file=is_test,
            matching_test_files=list(matching_tests),
        )
    except SyntaxError as exc:
        # Resilient fallback on scrubbed code (comments and triple-quoted strings already blanked)
        cleaned = scrubbed.cleaned_code
        fn_matches = list(re.finditer(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(", cleaned, re.M))
        cls_matches = list(re.finditer(r"^\s*class\s+([A-Za-z_]\w*)", cleaned, re.M))
        branch_tokens = re.findall(
            r"\b(?:if|elif|for|while|except|and|or|case)\b",
            cleaned,
        )
        max_indent_depth = 0
        for line in cleaned.splitlines():
            stripped = line.lstrip(" ")
            if stripped:
                indent = len(line) - len(stripped)
                max_indent_depth = max(max_indent_depth, indent // 4)
        return StaticFileMetrics(
            rel_path=rel_path,
            language="Python",
            total_lines=scrubbed.total_lines,
            code_lines=scrubbed.code_lines,
            comment_lines=scrubbed.comment_lines,
            blank_lines=scrubbed.blank_lines,
            function_count=len(fn_matches),
            class_count=len(cls_matches),
            max_function_lines=0,
            avg_function_lines=0.0,
            cyclomatic_complexity=1 + len(branch_tokens),
            max_nesting_depth=max(0, max_indent_depth - 1),
            todo_markers=todos,
            raw_imports=_extract_fallback_py_imports(cleaned),
            is_test_file=is_test,
            matching_test_files=list(matching_tests),
            parse_warning=f"SyntaxError fallback used (line {exc.lineno or '?'}): {exc.msg}",
        )


def _extract_fallback_py_imports(cleaned: str) -> list[str]:
    imports: list[str] = []
    for line in cleaned.splitlines():
        m_from = re.match(r"^\s*from\s+([.\w]+)\s+import\s+(.+)", line)
        if m_from:
            imports.append(m_from.group(1))
            continue
        m_imp = re.match(r"^\s*import\s+([.\w,\s]+)", line)
        if m_imp:
            for part in m_imp.group(1).split(","):
                token = part.strip().split()[0]
                if token:
                    imports.append(token)
    return sorted(set(imports))


def _compute_brace_spans_and_nesting(
    cleaned: str,
    func_open_offsets: list[int],
    language: str,
) -> tuple[int, list[int]]:
    """Compute max control-block nesting depth and per-function line lengths on scrubbed code."""
    # Precompute line number array for offsets via newline scan
    line_at_brace_open: dict[int, int] = {}
    func_open_set = set(func_open_offsets)
    stack: list[tuple[int, int, bool]] = []  # (open_offset, open_line, is_func_root)
    func_lengths: list[int] = []

    baseline_containers = 2 if language in {"C#", "Java"} else 1
    max_raw_depth = 0
    line = 1

    for idx, ch in enumerate(cleaned):
        if ch == "\n":
            line += 1
            continue
        if ch == "{":
            is_fn = idx in func_open_set
            stack.append((idx, line, is_fn))
            line_at_brace_open[idx] = line
            if len(stack) > max_raw_depth:
                max_raw_depth = len(stack)
        elif ch == "}" and stack:
            _open_idx, open_line, is_fn = stack.pop()
            if is_fn:
                func_lengths.append(max(1, line - open_line + 1))

    # Control nesting depth excludes namespace/class/method wrapper braces
    structural_nesting = max(0, max_raw_depth - baseline_containers)
    return structural_nesting, func_lengths


def _count_cfamily_complexity(cleaned: str, language: str) -> int:
    """Count cyclomatic decision points on comment- and string-scrubbed code."""
    keywords = re.findall(r"\b(?:if|for|foreach|while|case|catch)\b", cleaned)
    logical_ops = re.findall(r"&&|\|\|", cleaned)

    # Remove '??=', '??', '?.', '?[' and TypeScript optional parameter/property 'ident?:' / 'ident?)'
    no_nullish = re.sub(r"\?\?=|\?\?|\?\.|\?\[", "  ", cleaned)
    if language == "TypeScript":
        no_nullish = re.sub(r"([A-Za-z0-9_$>\])])\s*\?\s*(?=[:;,)=])", r"\1 ", no_nullish)
    if language == "C#":
        # Remove nullable type markers like 'int? x', 'string? Name', 'List<int>?'
        no_nullish = re.sub(
            r"\b(?:[A-Za-z_]\w*(?:<[^>;{}]*>)?)\?(?=\s+[A-Za-z_]\w*|\s*[),;=>])",
            "Type ",
            no_nullish,
        )
    if language == "Java":
        # Remove Java wildcard generics like '<?>' or '<? extends Foo>'
        no_nullish = re.sub(r"<\s*\?(?:\s+(?:extends|super)\b)?", "< ", no_nullish)

    ternaries = no_nullish.count("?")
    csharp_null_coalesce = len(re.findall(r"\?\?(?!=)", cleaned)) if language == "C#" else 0

    return 1 + len(keywords) + len(logical_ops) + ternaries + csharp_null_coalesce


def _extract_cfamily_imports(cleaned: str, language: str) -> list[str]:
    imports: list[str] = []
    if language == "C#":
        for m in re.finditer(
            r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:[A-Za-z_]\w*\s*=\s*)?([A-Za-z_][\w.]*)\s*;",
            cleaned,
            re.MULTILINE,
        ):
            imports.append(m.group(1))
    elif language == "Java":
        for m in re.finditer(
            r"^\s*import\s+(?:static\s+)?([A-Za-z_][\w.*]*)\s*;",
            cleaned,
            re.MULTILINE,
        ):
            imports.append(m.group(1))
    elif language in {"JavaScript", "TypeScript"}:
        # Must extract module specifier strings from raw source before string scrubbing; handled by caller
        pass
    return sorted(set(imports))


def _extract_jsts_imports_from_raw(raw_source: str, scrubbed: ScrubbedSource) -> list[str]:
    """Extract JS/TS import/export/require specifiers from non-comment lines."""
    comment_only_lines: set[int] = set()
    raw_lines = raw_source.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    cleaned_lines = scrubbed.cleaned_code.splitlines()
    specs: list[str] = []

    spec_patterns = (
        re.compile(r"""\b(?:import|export)\b[^;]*?\bfrom\s*['"]([^'"]+)['"]"""),
        re.compile(r"""^\s*import\s*['"]([^'"]+)['"]"""),
        re.compile(r"""\brequire\s*\(\s*['"]([^'"]+)['"]\s*\)"""),
        re.compile(r"""\bimport\s*\(\s*['"]([^'"]+)['"]\s*\)"""),
    )

    # Check multi-line import statements by pairing cleaned keyword presence with raw text
    # Build raw text with ONLY comments blanked so strings inside comments are ignored!
    no_comments = _blank_jsts_comments_only(raw_source)
    for pat in spec_patterns:
        for m in pat.finditer(no_comments):
            spec = m.group(1).strip()
            if spec:
                specs.append(spec)
    return sorted(set(specs))


def _blank_jsts_comments_only(source: str) -> str:
    """Blank // and /* */ comments while keeping string literals intact for import path extraction."""
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    n = len(text)
    out: list[str] = []
    i = 0
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n:
            if text[i + 1] == "/":
                end = text.find("\n", i + 2)
                if end == -1:
                    end = n
                out.append(" " * (end - i))
                i = end
                continue
            if text[i + 1] == "*":
                end_idx = text.find("*/", i + 2)
                end_pos = n if end_idx == -1 else end_idx + 2
                for c in text[i:end_pos]:
                    out.append("\n" if c == "\n" else " ")
                i = end_pos
                continue
        if ch in ("'", '"', "`"):
            q = ch
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                i += 1
                if c == q or (c == "\n" and q != "`"):
                    break
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _analyze_cfamily(
    rel_path: str,
    language: str,
    raw_source: str,
    scrubbed: ScrubbedSource,
    is_test: bool,
    matching_tests: list[str],
) -> StaticFileMetrics:
    cleaned = scrubbed.cleaned_code
    todos = extract_debt_markers(scrubbed.comments)

    if language in {"C#", "Java"}:
        class_count = len(_CSHARP_JAVA_CLASS_RE.findall(cleaned))
        func_spans: dict[int, str] = {}
        func_open_braces: list[int] = []
        for regex in (_CSHARP_JAVA_METHOD_RE, _CSHARP_JAVA_BARE_METHOD_RE):
            for m in regex.finditer(cleaned):
                name = m.group(1)
                if name.lower() in _CFAMILY_NON_FUNC_NAMES:
                    continue
                name_pos = m.start(1)
                if name_pos not in func_spans:
                    func_spans[name_pos] = name
                    if cleaned[m.end() - 1] == "{":
                        func_open_braces.append(m.end() - 1)
        function_count = len(func_spans)
        raw_imports = _extract_cfamily_imports(cleaned, language)
    else:
        class_count = len(_JSTS_CLASS_RE.findall(cleaned))
        function_count, func_open_braces = _detect_jsts_functions_and_methods(cleaned)
        raw_imports = _extract_jsts_imports_from_raw(raw_source, scrubbed)

    max_nesting, fn_lengths = _compute_brace_spans_and_nesting(
        cleaned,
        func_open_braces,
        language,
    )
    max_fn = max(fn_lengths) if fn_lengths else (1 if function_count > 0 else 0)
    avg_fn = (sum(fn_lengths) / len(fn_lengths)) if fn_lengths else float(max_fn)
    complexity = _count_cfamily_complexity(cleaned, language)

    return StaticFileMetrics(
        rel_path=rel_path,
        language=language,
        total_lines=scrubbed.total_lines,
        code_lines=scrubbed.code_lines,
        comment_lines=scrubbed.comment_lines,
        blank_lines=scrubbed.blank_lines,
        function_count=function_count,
        class_count=class_count,
        max_function_lines=max_fn,
        avg_function_lines=avg_fn,
        cyclomatic_complexity=complexity,
        max_nesting_depth=max_nesting,
        todo_markers=todos,
        raw_imports=raw_imports,
        is_test_file=is_test,
        matching_test_files=list(matching_tests),
    )


def analyze_file(
    root: Path,
    file_path: Path,
    is_test: bool = False,
    matching_tests: list[str] | None = None,
) -> StaticFileMetrics | None:
    """Analyze a single source file and return its static metrics."""
    language = detect_language(file_path)
    if language is None:
        return None
    raw_source = read_source_safely(file_path)
    if raw_source is None:
        return None

    rel_path = normalize_rel_path(file_path, root)
    scrubbed = scrub_source(raw_source, language)
    tests_list = list(matching_tests or [])

    if language == "Python":
        return _analyze_python(rel_path, raw_source, scrubbed, is_test, tests_list)
    return _analyze_cfamily(rel_path, language, raw_source, scrubbed, is_test, tests_list)


def _build_python_module_index(rel_paths: list[str]) -> dict[str, str]:
    """Map dotted Python module names to project relative paths."""
    index: dict[str, str] = {}
    for rel in rel_paths:
        if not rel.endswith(".py"):
            continue
        posix = PurePosixPath(rel)
        parts = list(posix.with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        full_dotted = ".".join(parts)
        index[full_dotted] = rel
        # Strip common top-level layout roots such as 'src' or 'app'
        if len(parts) > 1 and parts[0] in {"src", "lib"}:
            index[".".join(parts[1:])] = rel
    return index


def _resolve_python_import(imp: str, importer_rel: str, py_index: dict[str, str]) -> str | None:
    if imp.startswith("."):
        level = len(imp) - len(imp.lstrip("."))
        remainder = imp.lstrip(".")
        importer_parts = list(PurePosixPath(importer_rel).parts[:-1])
        up = max(0, level - 1)
        if up <= len(importer_parts):
            base_parts = importer_parts[: len(importer_parts) - up]
            target_parts = base_parts + ([p for p in remainder.split(".") if p] if remainder else [])
            for trim in range(len(target_parts), 0, -1):
                candidate = ".".join(target_parts[:trim])
                if candidate in py_index:
                    return py_index[candidate]
        return None

    parts = [p for p in imp.split(".") if p]
    for trim in range(len(parts), 0, -1):
        candidate = ".".join(parts[:trim])
        if candidate in py_index:
            return py_index[candidate]
    return None


def _resolve_jsts_import(spec: str, importer_rel: str, known_set: set[str]) -> str | None:
    if not spec.startswith("."):
        return None
    base_dir = PurePosixPath(importer_rel).parent
    joined_parts: list[str] = []
    for part in (base_dir / PurePosixPath(spec)).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if joined_parts:
                joined_parts.pop()
        else:
            joined_parts.append(part)
    if not joined_parts:
        return None
    candidate_base = "/".join(joined_parts)
    candidates = [
        candidate_base,
        *(f"{candidate_base}{ext}" for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")),
        *(f"{candidate_base}/index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs")),
    ]
    for cand in candidates:
        if cand in known_set:
            return cand
    return None


def analyze_project_files(discovered: DiscoveredProject) -> list[StaticFileMetrics]:
    """Analyze all discovered source files and populate conservative heuristic dependencies."""
    root = discovered.root
    scored_rels = {normalize_rel_path(p, root) for p in discovered.source_files}
    all_metrics_by_rel: dict[str, StaticFileMetrics] = {}
    scrubbed_code_by_rel: dict[str, str] = {}

    # Parse both production and test files so test->source imports can enrich test matching
    for fpath in discovered.all_supported_files:
        rel = normalize_rel_path(fpath, root)
        is_test = is_test_path(rel)
        matched = discovered.test_matches.get(rel, [])
        metrics = analyze_file(root, fpath, is_test=is_test, matching_tests=matched)
        if metrics is None:
            continue
        all_metrics_by_rel[rel] = metrics
        raw = read_source_safely(fpath) or ""
        scrubbed_code_by_rel[rel] = scrub_source(raw, metrics.language).cleaned_code

    all_rels = list(all_metrics_by_rel.keys())
    known_set = set(all_rels)
    py_index = _build_python_module_index(all_rels)

    # Build conservative C# and Java type/namespace indexes
    csharp_ns_types: dict[str, list[tuple[str, set[str]]]] = {}
    java_fqn_to_rel: dict[str, str] = {}
    java_pkg_types: dict[str, list[tuple[str, set[str]]]] = {}
    word_tokens_by_rel: dict[str, set[str]] = {}

    for rel, m in all_metrics_by_rel.items():
        cleaned = scrubbed_code_by_rel.get(rel, "")
        if m.language == "C#":
            ns_match = re.search(r"\bnamespace\s+([A-Za-z_][\w.]*)", cleaned)
            ns = ns_match.group(1) if ns_match else ""
            declared_types = set(_CSHARP_JAVA_CLASS_RE.findall(cleaned))
            if ns and declared_types:
                csharp_ns_types.setdefault(ns, []).append((rel, declared_types))
            word_tokens_by_rel[rel] = set(re.findall(r"\b[A-Za-z_]\w*\b", cleaned))
        elif m.language == "Java":
            pkg_match = re.search(r"\bpackage\s+([A-Za-z_][\w.]*)\s*;", cleaned)
            pkg = pkg_match.group(1) if pkg_match else ""
            declared_types = set(_CSHARP_JAVA_CLASS_RE.findall(cleaned))
            if not declared_types:
                declared_types = {PurePosixPath(rel).stem}
            for tname in declared_types:
                fqn = f"{pkg}.{tname}" if pkg else tname
                java_fqn_to_rel[fqn] = rel
            if pkg:
                java_pkg_types.setdefault(pkg, []).append((rel, declared_types))
            word_tokens_by_rel[rel] = set(re.findall(r"\b[A-Za-z_]\w*\b", cleaned))

    # Resolve internal dependencies across all files
    resolved_deps_all: dict[str, set[str]] = {rel: set() for rel in all_rels}

    for rel, m in all_metrics_by_rel.items():
        targets: set[str] = set()
        if m.language == "Python":
            for imp in m.raw_imports:
                target = _resolve_python_import(imp, rel, py_index)
                if target and target != rel:
                    targets.add(target)
        elif m.language in {"JavaScript", "TypeScript"}:
            for spec in m.raw_imports:
                target = _resolve_jsts_import(spec, rel, known_set)
                if target and target != rel:
                    targets.add(target)
        elif m.language == "Java":
            tokens = word_tokens_by_rel.get(rel, set())
            cleaned_self = scrubbed_code_by_rel.get(rel, "")
            pkg_m = re.search(r"\bpackage\s+([A-Za-z_][\w.]*)\s*;", cleaned_self)
            own_pkg = pkg_m.group(1) if pkg_m else ""
            if own_pkg:
                for cand_rel, cand_types in java_pkg_types.get(own_pkg, ()):
                    if cand_rel != rel and (tokens & cand_types):
                        targets.add(cand_rel)
            for imp in m.raw_imports:
                if imp.endswith(".*"):
                    pkg = imp[:-2]
                    for cand_rel, cand_types in java_pkg_types.get(pkg, ()):
                        if cand_rel != rel and (tokens & cand_types):
                            targets.add(cand_rel)
                elif imp in java_fqn_to_rel and java_fqn_to_rel[imp] != rel:
                    targets.add(java_fqn_to_rel[imp])
        elif m.language == "C#":
            # Conservative C# heuristic: check same-namespace sibling types and imported namespaces
            # where a declared type name actually appears as a token in this file.
            tokens = word_tokens_by_rel.get(rel, set())
            cleaned_self = scrubbed_code_by_rel.get(rel, "")
            ns_m = re.search(r"\bnamespace\s+([A-Za-z_][\w.]*)", cleaned_self)
            own_ns = ns_m.group(1) if ns_m else ""
            candidate_namespaces = set(m.raw_imports)
            if own_ns:
                candidate_namespaces.add(own_ns)
            for ns_imp in candidate_namespaces:
                for cand_rel, cand_types in csharp_ns_types.get(ns_imp, ()):
                    if cand_rel != rel and (tokens & cand_types):
                        targets.add(cand_rel)

        resolved_deps_all[rel] = targets

    # Enrich test matching via test-to-source imports, and wire internal dependencies on scored files
    dependents_map: dict[str, set[str]] = {rel: set() for rel in scored_rels}
    for rel, targets in resolved_deps_all.items():
        m = all_metrics_by_rel[rel]
        if m.is_test_file:
            for tgt in targets:
                if tgt in all_metrics_by_rel and not all_metrics_by_rel[tgt].is_test_file:
                    existing = set(all_metrics_by_rel[tgt].matching_test_files)
                    existing.add(rel)
                    all_metrics_by_rel[tgt].matching_test_files = sorted(existing)

        if rel in scored_rels:
            internal_scored_targets = sorted(t for t in targets if t in scored_rels)
            m.estimated_internal_dependencies = internal_scored_targets
            for tgt in internal_scored_targets:
                dependents_map[tgt].add(rel)

    result: list[StaticFileMetrics] = []
    for fpath in discovered.source_files:
        rel = normalize_rel_path(fpath, root)
        if rel in all_metrics_by_rel:
            m = all_metrics_by_rel[rel]
            m.estimated_dependents = sorted(dependents_map.get(rel, set()))
            result.append(m)

    return result
