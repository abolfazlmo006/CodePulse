"""Cross-platform workspace scanner and multi-language test-file mapper."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import fnmatch
import os
from pathlib import Path, PurePosixPath
import re

from codepulse.models import SUPPORTED_EXTENSIONS

DEFAULT_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        "dist",
        "build",
        "target",
        "bin",
        "obj",
        "out",
        "coverage",
        "htmlcov",
        ".next",
        ".nuxt",
        ".turbo",
        "vendor",
        "testresults",
        ".idea",
        ".vs",
        ".vscode",
        ".superpowers",
    }
)

DEFAULT_EXCLUDED_FILE_PATTERNS: tuple[str, ...] = (
    "*.min.js",
    "*.min.mjs",
    "*.min.cjs",
    "*.bundle.js",
    "*.d.ts",
    "*.g.cs",
    "*.designer.cs",
    "*.generated.cs",
)

TEST_DIR_NAMES: frozenset[str] = frozenset(
    {
        "test",
        "tests",
        "__tests__",
        "spec",
        "specs",
        "testing",
        "unittests",
        "integrationtests",
    }
)

_LANG_FAMILY: dict[str, str] = {
    "Python": "python",
    "C#": "csharp",
    "Java": "java",
    "JavaScript": "jsts",
    "TypeScript": "jsts",
}


@dataclass(slots=True)
class DiscoveredProject:
    root: Path
    source_files: list[Path] = field(default_factory=list)
    test_files: list[Path] = field(default_factory=list)
    all_supported_files: list[Path] = field(default_factory=list)
    test_matches: dict[str, list[str]] = field(default_factory=dict)


def normalize_logical_path(raw_path: str | Path) -> str:
    """Normalize any Windows or POSIX relative path string to clean POSIX form."""
    text = str(raw_path).replace("\\", "/")
    text = re.sub(r"/+", "/", text)
    while text.startswith("./"):
        text = text[2:]
    text = text.strip("/")
    return "" if text == "." else text


def normalize_rel_path(path: Path, root: Path) -> str:
    """Return a cross-platform forward-slash path relative to root."""
    rel = path.resolve().relative_to(root.resolve())
    return normalize_logical_path(rel.as_posix())


def detect_language(path: str | Path) -> str | None:
    suffix = Path(path).suffix.lower()
    return SUPPORTED_EXTENSIONS.get(suffix)


def read_source_safely(path: Path, max_bytes: int = 4 * 1024 * 1024) -> str | None:
    """Read a source file resiliently across encodings; return None for binary/oversized files."""
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return None
        raw = path.read_bytes()
    except OSError:
        return None

    # UTF-16 BOM text files contain 0x00 bytes legitimately; check BOM before NUL rejection.
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16", errors="replace")
        except LookupError:
            return None

    if b"\x00" in raw[:8192]:
        return None

    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def is_test_path(rel_path: str) -> bool:
    """Determine whether a relative path represents a test file across supported languages."""
    norm = normalize_logical_path(rel_path)
    posix = PurePosixPath(norm)
    parts_lower = [part.lower() for part in posix.parts[:-1]]
    filename = posix.name
    lower_name = filename.lower()
    stem = posix.stem
    lower_stem = stem.lower()

    for part in parts_lower:
        if part in TEST_DIR_NAMES:
            return True
        if part.endswith((".tests", ".test", ".specs", ".unittests", ".integrationtests", "_tests")):
            return True

    if lower_name == "conftest.py":
        return True

    # JS / TS: foo.test.ts, foo.spec.tsx
    if re.search(r"\.(test|spec)\.(js|jsx|mjs|cjs|ts|tsx)$", lower_name):
        return True

    # Python: test_foo.py, foo_test.py, foo_tests.py
    if lower_name.endswith(".py") and (
        lower_stem.startswith("test_")
        or lower_stem.endswith(("_test", "_tests"))
        or lower_stem == "tests"
    ):
        return True

    # C#: OrderServiceTest.cs, OrderServiceTests.cs, OrderSpec.cs
    if lower_name.endswith(".cs") and re.search(r"(test|tests|spec|specs)$", stem):
        return True

    # Java: AuthServiceTest.java, AuthServiceTests.java, TestAuthService.java
    if lower_name.endswith(".java") and (
        re.search(r"(Test|Tests|TestCase|IT)$", stem) or re.match(r"^Test[A-Z]", stem)
    ):
        return True

    return False


def _canonical_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _extract_test_target_keys(test_rel_path: str) -> tuple[str, str]:
    """Return (raw_clean_stem_lower, alphanumeric_canonical_key) targeted by a test file."""
    posix = PurePosixPath(test_rel_path)
    name = posix.name
    # Strip multi-part extensions like .test.ts or .spec.tsx first
    base = re.sub(
        r"\.(test|spec)\.(js|jsx|mjs|cjs|ts|tsx)$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    if base == name:
        base = posix.stem

    cleaned = base
    cleaned = re.sub(r"^(test_|tests_)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^Test(?=[A-Z0-9_])", "", cleaned)
    cleaned = re.sub(r"(_tests?|_specs?)$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(Tests?|Specs?|TestCase|IT)$", "", cleaned)
    cleaned_lower = cleaned.lower().strip("._-")
    return cleaned_lower, _canonical_key(cleaned_lower)


def match_tests_to_sources(
    source_rel_paths: Sequence[str],
    test_rel_paths: Sequence[str],
) -> dict[str, list[str]]:
    """Map each source relative path to matching test file relative paths."""
    matches: dict[str, list[str]] = {src: [] for src in source_rel_paths}
    if not source_rel_paths or not test_rel_paths:
        return matches

    parsed_tests: list[tuple[str, str, str, str]] = []
    for test_rel in test_rel_paths:
        lang = detect_language(test_rel)
        if not lang:
            continue
        family = _LANG_FAMILY[lang]
        clean_lower, canon = _extract_test_target_keys(test_rel)
        if canon:
            parsed_tests.append((test_rel, family, clean_lower, canon))

    for src_rel in source_rel_paths:
        lang = detect_language(src_rel)
        if not lang:
            continue
        src_family = _LANG_FAMILY[lang]
        src_posix = PurePosixPath(src_rel)
        src_stem_lower = src_posix.stem.lower()
        if src_stem_lower in {"__init__", "index", "program", "main"} and len(src_posix.parts) > 1:
            # Allow index.ts / __init__.py to match parent directory tests if explicitly named
            parent_canon = _canonical_key(src_posix.parts[-2])
        else:
            parent_canon = ""
        src_canon = _canonical_key(src_stem_lower)
        if not src_canon:
            continue

        matched_for_src: list[str] = []
        for test_rel, test_family, test_clean_lower, test_canon in parsed_tests:
            if test_family != src_family:
                continue
            if test_canon == src_canon or (parent_canon and test_canon == parent_canon):
                matched_for_src.append(test_rel)
                continue
            # Prefix match for compound test suites like test_billing_discounts.py -> billing.py
            if len(src_stem_lower) >= 4 and (
                test_clean_lower.startswith(src_stem_lower + "_")
                or test_clean_lower.startswith(src_stem_lower + ".")
                or (len(src_canon) >= 5 and test_canon.startswith(src_canon))
            ):
                matched_for_src.append(test_rel)

        matches[src_rel] = sorted(set(matched_for_src))

    return matches


def _matches_any_glob(rel_posix: str, filename: str, patterns: Sequence[str]) -> bool:
    lower_rel = rel_posix.lower()
    lower_name = filename.lower()
    for pat in patterns:
        norm_pat = pat.replace("\\", "/").lower()
        if fnmatch.fnmatch(lower_name, norm_pat) or fnmatch.fnmatch(lower_rel, norm_pat):
            return True
    return False


def scan_workspace(
    root: Path,
    extra_excludes: Sequence[str] = (),
    include_tests_in_sources: bool = False,
) -> DiscoveredProject:
    """Walk root cross-platform, discover supported files, and build source-to-test mappings."""
    resolved_root = root.resolve()
    discovered = DiscoveredProject(root=resolved_root)
    if not resolved_root.exists() or not resolved_root.is_dir():
        return discovered

    production_paths: list[Path] = []
    test_paths: list[Path] = []
    all_excl_patterns = tuple(DEFAULT_EXCLUDED_FILE_PATTERNS) + tuple(extra_excludes)

    for current_dir, dirnames, filenames in os.walk(resolved_root, topdown=True):
        current_path = Path(current_dir)
        # Prune ignored directories in-place (deterministic order)
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname.lower() in DEFAULT_EXCLUDED_DIRS:
                continue
            rel_dir = normalize_rel_path(current_path / dname, resolved_root)
            if extra_excludes and _matches_any_glob(rel_dir, dname, extra_excludes):
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            fpath = current_path / fname
            if fpath.is_symlink():
                continue
            if detect_language(fpath) is None:
                continue
            rel_posix = normalize_rel_path(fpath, resolved_root)
            if _matches_any_glob(rel_posix, fname, all_excl_patterns):
                continue
            if read_source_safely(fpath) is None:
                continue

            discovered.all_supported_files.append(fpath)
            if is_test_path(rel_posix):
                test_paths.append(fpath)
            else:
                production_paths.append(fpath)

    prod_rels = [normalize_rel_path(p, resolved_root) for p in production_paths]
    test_rels = [normalize_rel_path(p, resolved_root) for p in test_paths]

    discovered.test_files = test_paths
    discovered.test_matches = match_tests_to_sources(prod_rels, test_rels)
    if include_tests_in_sources:
        discovered.source_files = sorted(
            production_paths + test_paths,
            key=lambda p: normalize_rel_path(p, resolved_root),
        )
    else:
        discovered.source_files = production_paths

    return discovered
