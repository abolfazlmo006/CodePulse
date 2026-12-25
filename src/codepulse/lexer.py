"""Language-aware lexical scrubber for comments and modern string literals.

Blanks comments and string literal bodies while preserving exact line breaks ('\\n')
so line numbers remain 1-to-1 with raw source, and branching keywords, braces,
or TODO/FIXME text inside strings never pollute static metrics.
"""

from __future__ import annotations

from dataclasses import dataclass

_REGEX_PRECEDING_CHARS = frozenset("=(,[!&|?:;{~+-*%^<>")
_REGEX_PRECEDING_KEYWORDS = frozenset(
    {"return", "throw", "case", "typeof", "void", "delete", "in", "of", "yield", "await"}
)


@dataclass(slots=True)
class ScrubbedSource:
    cleaned_code: str
    comments: list[tuple[int, str]]
    total_lines: int
    code_lines: int
    comment_lines: int
    blank_lines: int


def scrub_source(source: str, language: str) -> ScrubbedSource:
    """Scrub comments and strings according to language syntax rules."""
    norm = source.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = norm.splitlines()
    total_lines = len(raw_lines)
    if total_lines == 0:
        return ScrubbedSource(
            cleaned_code="",
            comments=[],
            total_lines=0,
            code_lines=0,
            comment_lines=0,
            blank_lines=0,
        )

    if language == "Python":
        cleaned, comments, has_code_or_str, has_comment = _scrub_python(norm, total_lines)
    elif language == "C#":
        cleaned, comments, has_code_or_str, has_comment = _scrub_csharp(norm, total_lines)
    elif language in {"JavaScript", "TypeScript"}:
        cleaned, comments, has_code_or_str, has_comment = _scrub_jsts(norm, total_lines)
    elif language == "Java":
        cleaned, comments, has_code_or_str, has_comment = _scrub_java(norm, total_lines)
    else:
        cleaned, comments, has_code_or_str, has_comment = _scrub_java(norm, total_lines)

    code_lines = 0
    comment_lines = 0
    blank_lines = 0
    for idx, raw_line in enumerate(raw_lines):
        line_no = idx + 1
        if raw_line.strip() == "":
            blank_lines += 1
        elif line_no in has_code_or_str:
            code_lines += 1
        elif line_no in has_comment:
            comment_lines += 1
        else:
            code_lines += 1

    return ScrubbedSource(
        cleaned_code=cleaned,
        comments=comments,
        total_lines=total_lines,
        code_lines=code_lines,
        comment_lines=comment_lines,
        blank_lines=blank_lines,
    )


def _record_multiline_comment(
    comments: list[tuple[int, str]],
    start_line: int,
    raw_comment: str,
    has_comment: set[int],
) -> None:
    for offset, seg in enumerate(raw_comment.split("\n")):
        ln = start_line + offset
        has_comment.add(ln)
        stripped = seg.strip()
        if stripped:
            comments.append((ln, stripped))


def _is_py_string_prefix(text: str, quote_pos: int) -> int:
    """Return length (0..2) of Python string prefix immediately preceding quote_pos."""
    max_prefix = min(2, quote_pos)
    for plen in range(max_prefix, 0, -1):
        start = quote_pos - plen
        candidate = text[start:quote_pos].lower()
        if candidate in {"r", "u", "f", "b", "rf", "fr", "rb", "br"}:
            if start == 0 or not (text[start - 1].isalnum() or text[start - 1] == "_"):
                return plen
    return 0


def _scrub_python(
    text: str,
    total_lines: int,
) -> tuple[str, list[tuple[int, str]], set[int], set[int]]:
    n = len(text)
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    has_code_or_str: set[int] = set()
    has_comment: set[int] = set()
    i = 0
    line = 1

    while i < n:
        ch = text[i]
        if ch == "\n":
            out.append("\n")
            line += 1
            i += 1
            continue

        if ch in " \t\f\v":
            out.append(ch)
            i += 1
            continue

        if ch == "#":
            start = i + 1
            end = text.find("\n", start)
            if end == -1:
                end = n
            comment_body = text[start:end]
            has_comment.add(line)
            if comment_body.strip():
                comments.append((line, comment_body.strip()))
            out.append(" " * (end - i))
            i = end
            continue

        if ch in ("'", '"'):
            plen = _is_py_string_prefix(text, i)
            if plen > 0:
                # Blank the prefix characters already appended to `out`
                for back in range(1, plen + 1):
                    out[-back] = " "
            is_triple = text[i : i + 3] == ch * 3
            delim = ch * 3 if is_triple else ch
            dlen = len(delim)
            has_code_or_str.add(line)
            out.append(" " * dlen)
            i += dlen

            while i < n:
                c = text[i]
                if c == "\n":
                    out.append("\n")
                    line += 1
                    i += 1
                    if not is_triple:
                        break
                    continue
                has_code_or_str.add(line)
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt == "\n":
                        out.append(" \n")
                        line += 1
                    else:
                        out.append("  ")
                    i += 2
                    continue
                if text[i : i + dlen] == delim:
                    out.append(" " * dlen)
                    i += dlen
                    break
                out.append(" ")
                i += 1
            continue

        has_code_or_str.add(line)
        out.append(ch)
        i += 1

    return "".join(out), comments, has_code_or_str, has_comment


def _count_run(text: str, pos: int, target: str) -> int:
    end = pos
    n = len(text)
    while end < n and text[end] == target:
        end += 1
    return end - pos


def _scrub_csharp(
    text: str,
    total_lines: int,
) -> tuple[str, list[tuple[int, str]], set[int], set[int]]:
    """Scrub C# comments and regular, verbatim, interpolated, and raw string literals."""
    n = len(text)
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    has_code_or_str: set[int] = set()
    has_comment: set[int] = set()

    # Stack frames for active interpolated string holes:
    # Each frame is dict with keys: kind ('regular' | 'verbatim' | 'raw'),
    # dollars (int), quotes (int), brace_depth (int)
    interp_stack: list[dict[str, int | str]] = []

    i = 0
    line = 1

    def consume_interp_tail(frame: dict[str, int | str]) -> None:
        nonlocal i, line
        kind = frame["kind"]
        dollars = int(frame["dollars"])
        quotes = int(frame["quotes"])

        while i < n:
            c = text[i]
            if c == "\n":
                out.append("\n")
                line += 1
                i += 1
                if kind == "regular":
                    return
                continue

            has_code_or_str.add(line)

            if kind == "raw":
                if c == '"':
                    qrun = _count_run(text, i, '"')
                    if qrun >= quotes:
                        out.append(" " * qrun)
                        i += qrun
                        return
                    out.append(" " * qrun)
                    i += qrun
                    continue
                if dollars > 0 and c == "{":
                    brun = _count_run(text, i, "{")
                    if brun >= 2 * dollars:
                        out.append(" " * brun)
                        i += brun
                        continue
                    if brun >= dollars:
                        # Extra leading '{' beyond `dollars` are literal braces; last `dollars` open hole
                        lit = brun - dollars
                        out.append(" " * lit + " " * (dollars - 1) + "(")
                        i += brun
                        frame["brace_depth"] = 0
                        interp_stack.append(frame)
                        return
                    out.append(" " * brun)
                    i += brun
                    continue
                out.append(" ")
                i += 1
                continue

            if kind == "verbatim":
                if c == '"':
                    if i + 1 < n and text[i + 1] == '"':
                        out.append("  ")
                        i += 2
                        continue
                    out.append(" ")
                    i += 1
                    return
                if dollars > 0 and c == "{":
                    if i + 1 < n and text[i + 1] == "{":
                        out.append("  ")
                        i += 2
                        continue
                    out.append("(")
                    i += 1
                    frame["brace_depth"] = 0
                    interp_stack.append(frame)
                    return
                out.append(" ")
                i += 1
                continue

            # kind == "regular"
            if c == "\\" and i + 1 < n and text[i + 1] != "\n":
                out.append("  ")
                i += 2
                continue
            if c == '"':
                out.append(" ")
                i += 1
                return
            if dollars > 0 and c == "{":
                if i + 1 < n and text[i + 1] == "{":
                    out.append("  ")
                    i += 2
                    continue
                out.append("(")
                i += 1
                frame["brace_depth"] = 0
                interp_stack.append(frame)
                return
            out.append(" ")
            i += 1

    while i < n:
        ch = text[i]
        if ch == "\n":
            out.append("\n")
            line += 1
            i += 1
            continue

        if ch in " \t\f\v":
            out.append(ch)
            i += 1
            continue

        # Comments
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                end = text.find("\n", i + 2)
                if end == -1:
                    end = n
                body = text[i + 2 : end]
                has_comment.add(line)
                if body.strip():
                    comments.append((line, body.strip()))
                out.append(" " * (end - i))
                i = end
                continue
            if nxt == "*":
                end_idx = text.find("*/", i + 2)
                if end_idx == -1:
                    raw_block = text[i + 2 :]
                    end_pos = n
                else:
                    raw_block = text[i + 2 : end_idx]
                    end_pos = end_idx + 2
                _record_multiline_comment(comments, line, raw_block, has_comment)
                for bc in text[i:end_pos]:
                    if bc == "\n":
                        out.append("\n")
                        line += 1
                    else:
                        out.append(" ")
                i = end_pos
                continue

        # Check C# string prefixes: $, $$, @, $@, @$, raw """..."""
        if ch in ('$', '@', '"'):
            pos = i
            dollars = 0
            at_sign = False
            while pos < n and text[pos] in ("$", "@"):
                if text[pos] == "$":
                    dollars += 1
                else:
                    at_sign = True
                pos += 1
            if pos < n and text[pos] == '"':
                qrun = _count_run(text, pos, '"')
                prefix_len = pos - i
                has_code_or_str.add(line)
                if qrun >= 3 and not at_sign:
                    # C# 11+ raw or interpolated raw string literal
                    out.append(" " * (prefix_len + qrun))
                    i = pos + qrun
                    consume_interp_tail(
                        {"kind": "raw", "dollars": dollars, "quotes": qrun, "brace_depth": 0}
                    )
                    continue
                # Verbatim or regular (possibly interpolated) string
                # Note: `@""` (empty verbatim string) has qrun == 2!
                if at_sign:
                    out.append(" " * (prefix_len + 1))
                    i = pos + 1
                    consume_interp_tail(
                        {"kind": "verbatim", "dollars": dollars, "quotes": 1, "brace_depth": 0}
                    )
                    continue
                else:
                    out.append(" " * (prefix_len + 1))
                    i = pos + 1
                    consume_interp_tail(
                        {"kind": "regular", "dollars": dollars, "quotes": 1, "brace_depth": 0}
                    )
                    continue

        # Char literal '...'
        if ch == "'":
            has_code_or_str.add(line)
            out.append(" ")
            i += 1
            while i < n:
                c = text[i]
                if c == "\n":
                    break
                if c == "\\" and i + 1 < n and text[i + 1] != "\n":
                    out.append("  ")
                    i += 2
                    continue
                out.append(" ")
                i += 1
                if c == "'":
                    break
            continue

        # Track braces if inside an active C# interpolation hole
        if interp_stack:
            top = interp_stack[-1]
            dollars = int(top["dollars"])
            if ch == "{":
                top["brace_depth"] = int(top["brace_depth"]) + 1
            elif ch == "}":
                if int(top["brace_depth"]) > 0:
                    top["brace_depth"] = int(top["brace_depth"]) - 1
                else:
                    crun = _count_run(text, i, "}")
                    if crun >= dollars:
                        has_code_or_str.add(line)
                        out.append(")" + " " * (dollars - 1))
                        i += dollars
                        popped = interp_stack.pop()
                        consume_interp_tail(popped)
                        continue

        has_code_or_str.add(line)
        out.append(ch)
        i += 1

    return "".join(out), comments, has_code_or_str, has_comment


def _can_start_js_regex(text: str, slash_pos: int, last_non_ws_char: str, last_word: str) -> bool:
    if slash_pos + 1 < len(text) and text[slash_pos + 1] in ("/", "*"):
        return False
    # Exclude JSX closing tag like </div> or </>
    if last_non_ws_char == "<" and slash_pos > 0 and text[slash_pos - 1] == "<":
        return False
    if last_non_ws_char == "":
        return True
    if last_non_ws_char in _REGEX_PRECEDING_CHARS:
        return True
    if last_word in _REGEX_PRECEDING_KEYWORDS:
        return True
    return False


def _try_scan_js_regex_end(text: str, slash_pos: int) -> int | None:
    """If text[slash_pos:] forms a valid single-line JS regex literal, return index after closing '/'."""
    n = len(text)
    i = slash_pos + 1
    if i >= n or text[i] in ("\n", "*"):
        return None
    in_char_class = False
    while i < n:
        c = text[i]
        if c == "\n":
            return None
        if c == "\\":
            if i + 1 >= n or text[i + 1] == "\n":
                return None
            i += 2
            continue
        if c == "[":
            in_char_class = True
            i += 1
            continue
        if c == "]" and in_char_class:
            in_char_class = False
            i += 1
            continue
        if c == "/" and not in_char_class:
            return i + 1
        i += 1
    return None


def _scrub_jsts(
    text: str,
    total_lines: int,
) -> tuple[str, list[tuple[int, str]], set[int], set[int]]:
    """Scrub JS/TS comments, strings, regex literals, and nested template literals."""
    n = len(text)
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    has_code_or_str: set[int] = set()
    has_comment: set[int] = set()

    template_brace_stack: list[int] = []
    last_non_ws_char = ""
    last_word = ""
    i = 0
    line = 1

    def consume_template_tail() -> None:
        nonlocal i, line, last_non_ws_char, last_word
        while i < n:
            c = text[i]
            if c == "\n":
                out.append("\n")
                line += 1
                i += 1
                continue
            has_code_or_str.add(line)
            if c == "\\" and i + 1 < n:
                nxt = text[i + 1]
                if nxt == "\n":
                    out.append(" \n")
                    line += 1
                else:
                    out.append("  ")
                i += 2
                continue
            if c == "$" and i + 1 < n and text[i + 1] == "{":
                out.append(" (")
                i += 2
                template_brace_stack.append(0)
                last_non_ws_char = "("
                last_word = ""
                return
            if c == "`":
                out.append(" ")
                i += 1
                last_non_ws_char = '"'
                last_word = ""
                return
            out.append(" ")
            i += 1

    while i < n:
        ch = text[i]
        if ch == "\n":
            out.append("\n")
            line += 1
            i += 1
            continue

        if ch in " \t\f\v":
            out.append(ch)
            i += 1
            continue

        # Comments
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                end = text.find("\n", i + 2)
                if end == -1:
                    end = n
                body = text[i + 2 : end]
                has_comment.add(line)
                if body.strip():
                    comments.append((line, body.strip()))
                out.append(" " * (end - i))
                i = end
                continue
            if nxt == "*":
                end_idx = text.find("*/", i + 2)
                if end_idx == -1:
                    raw_block = text[i + 2 :]
                    end_pos = n
                else:
                    raw_block = text[i + 2 : end_idx]
                    end_pos = end_idx + 2
                _record_multiline_comment(comments, line, raw_block, has_comment)
                for bc in text[i:end_pos]:
                    if bc == "\n":
                        out.append("\n")
                        line += 1
                    else:
                        out.append(" ")
                i = end_pos
                continue

        # Regex literal check (prevents quotes/slashes inside /"/g from corrupting strings)
        if ch == "/" and _can_start_js_regex(text, i, last_non_ws_char, last_word):
            regex_end = _try_scan_js_regex_end(text, i)
            if regex_end is not None:
                has_code_or_str.add(line)
                while regex_end < n and text[regex_end].isalpha():
                    regex_end += 1
                out.append(" " * (regex_end - i))
                i = regex_end
                last_non_ws_char = "/"
                last_word = ""
                continue

        # Single/double quoted strings
        if ch in ("'", '"'):
            quote = ch
            has_code_or_str.add(line)
            out.append(" ")
            i += 1
            while i < n:
                c = text[i]
                if c == "\n":
                    break
                has_code_or_str.add(line)
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt == "\n":
                        out.append(" \n")
                        line += 1
                    else:
                        out.append("  ")
                    i += 2
                    continue
                out.append(" ")
                i += 1
                if c == quote:
                    break
            last_non_ws_char = quote
            last_word = ""
            continue

        # Template literal `...`
        if ch == "`":
            has_code_or_str.add(line)
            out.append(" ")
            i += 1
            consume_template_tail()
            continue

        # Braces inside template interpolation ${ ... }
        if template_brace_stack:
            if ch == "{":
                template_brace_stack[-1] += 1
            elif ch == "}":
                if template_brace_stack[-1] > 0:
                    template_brace_stack[-1] -= 1
                else:
                    template_brace_stack.pop()
                    has_code_or_str.add(line)
                    out.append(")")
                    i += 1
                    consume_template_tail()
                    continue

        # Identifier word tracking for regex detection
        if ch.isalpha() or ch in ("_", "$"):
            start = i
            while i < n and (text[i].isalnum() or text[i] in ("_", "$")):
                has_code_or_str.add(line)
                out.append(text[i])
                i += 1
            last_word = text[start:i]
            last_non_ws_char = text[i - 1]
            continue

        has_code_or_str.add(line)
        out.append(ch)
        last_non_ws_char = ch
        last_word = ""
        i += 1

    return "".join(out), comments, has_code_or_str, has_comment


def _scrub_java(
    text: str,
    total_lines: int,
) -> tuple[str, list[tuple[int, str]], set[int], set[int]]:
    """Scrub Java comments, regular strings, char literals, and Java 15+ text blocks."""
    n = len(text)
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    has_code_or_str: set[int] = set()
    has_comment: set[int] = set()
    i = 0
    line = 1

    while i < n:
        ch = text[i]
        if ch == "\n":
            out.append("\n")
            line += 1
            i += 1
            continue

        if ch in " \t\f\v":
            out.append(ch)
            i += 1
            continue

        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                end = text.find("\n", i + 2)
                if end == -1:
                    end = n
                body = text[i + 2 : end]
                has_comment.add(line)
                if body.strip():
                    comments.append((line, body.strip()))
                out.append(" " * (end - i))
                i = end
                continue
            if nxt == "*":
                end_idx = text.find("*/", i + 2)
                if end_idx == -1:
                    raw_block = text[i + 2 :]
                    end_pos = n
                else:
                    raw_block = text[i + 2 : end_idx]
                    end_pos = end_idx + 2
                _record_multiline_comment(comments, line, raw_block, has_comment)
                for bc in text[i:end_pos]:
                    if bc == "\n":
                        out.append("\n")
                        line += 1
                    else:
                        out.append(" ")
                i = end_pos
                continue

        # Java text block """ ... """
        if ch == '"' and text[i : i + 3] == '"""':
            has_code_or_str.add(line)
            out.append("   ")
            i += 3
            while i < n:
                c = text[i]
                if c == "\n":
                    out.append("\n")
                    line += 1
                    i += 1
                    continue
                has_code_or_str.add(line)
                if c == "\\" and i + 1 < n and text[i + 1] != "\n":
                    out.append("  ")
                    i += 2
                    continue
                if text[i : i + 3] == '"""':
                    out.append("   ")
                    i += 3
                    break
                out.append(" ")
                i += 1
            continue

        # Regular string or char literal
        if ch in ('"', "'"):
            quote = ch
            has_code_or_str.add(line)
            out.append(" ")
            i += 1
            while i < n:
                c = text[i]
                if c == "\n":
                    break
                has_code_or_str.add(line)
                if c == "\\" and i + 1 < n and text[i + 1] != "\n":
                    out.append("  ")
                    i += 2
                    continue
                out.append(" ")
                i += 1
                if c == quote:
                    break
            continue

        has_code_or_str.add(line)
        out.append(ch)
        i += 1

    return "".join(out), comments, has_code_or_str, has_comment
