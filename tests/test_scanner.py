from __future__ import annotations

from pathlib import Path

from codepulse.scanner import (
    is_test_path,
    normalize_logical_path,
    read_source_safely,
    scan_workspace,
)


def test_discovers_all_five_languages_and_skips_ignored_dirs(tmp_path: Path) -> None:
    (tmp_path / "src" / "app.py").parent.mkdir(parents=True)
    (tmp_path / "src" / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    (tmp_path / "src" / "OrderService.cs").write_text("public class OrderService {}\n", encoding="utf-8")
    (tmp_path / "src" / "client.js").write_text("export function go() {}\n", encoding="utf-8")
    (tmp_path / "src" / "store.ts").write_text("export const x: number = 1;\n", encoding="utf-8")
    (tmp_path / "src" / "View.tsx").write_text("export const View = () => null;\n", encoding="utf-8")
    (tmp_path / "src" / "Billing.java").write_text("public class Billing {}\n", encoding="utf-8")

    # Ignored directories and generated/minified files
    for ignored in (
        tmp_path / "node_modules" / "pkg" / "index.js",
        tmp_path / "bin" / "Debug" / "Generated.cs",
        tmp_path / "obj" / "Temp.cs",
        tmp_path / ".venv" / "lib" / "helper.py",
        tmp_path / "src" / "vendor.min.js",
        tmp_path / "src" / "types.d.ts",
        tmp_path / "src" / "Form.designer.cs",
    ):
        ignored.parent.mkdir(parents=True, exist_ok=True)
        ignored.write_text("const x = 1;\n", encoding="utf-8")

    discovered = scan_workspace(tmp_path)
    rels = [p.relative_to(tmp_path.resolve()).as_posix() for p in discovered.source_files]
    assert sorted(rels) == [
        "src/Billing.java",
        "src/OrderService.cs",
        "src/View.tsx",
        "src/app.py",
        "src/client.js",
        "src/store.ts",
    ]


def test_matches_test_files_across_language_conventions(tmp_path: Path) -> None:
    files = {
        "src/billing.py": "def charge(): return True\n",
        "tests/test_billing.py": "def test_charge(): assert True\n",
        "Services/OrderService.cs": "public class OrderService {}\n",
        "Services.Tests/OrderServiceTests.cs": "public class OrderServiceTests {}\n",
        "web/cart.ts": "export function add() {}\n",
        "web/__tests__/cart.spec.ts": "test('add', () => {});\n",
        "src/main/java/com/acme/Auth.java": "package com.acme; class Auth {}\n",
        "src/test/java/com/acme/AuthTest.java": "package com.acme; class AuthTest {}\n",
        "src/untested_legacy.js": "function old() {}\n",
    }
    for rel, content in files.items():
        target = tmp_path / Path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    discovered = scan_workspace(tmp_path)
    assert discovered.test_matches["src/billing.py"] == ["tests/test_billing.py"]
    assert discovered.test_matches["Services/OrderService.cs"] == [
        "Services.Tests/OrderServiceTests.cs"
    ]
    assert discovered.test_matches["web/cart.ts"] == ["web/__tests__/cart.spec.ts"]
    assert discovered.test_matches["src/main/java/com/acme/Auth.java"] == [
        "src/test/java/com/acme/AuthTest.java"
    ]
    assert discovered.test_matches["src/untested_legacy.js"] == []


def test_windows_backslash_logical_path_normalization() -> None:
    assert normalize_logical_path(r".\Services\Billing\InvoiceService.cs") == (
        "Services/Billing/InvoiceService.cs"
    )
    assert is_test_path(r"MyApp.Tests\Billing\InvoiceServiceTests.cs") is True
    assert is_test_path(r".github\scripts\helper.py") is False


def test_read_source_safely_handles_latin1_utf16_and_skips_binary_nul(tmp_path: Path) -> None:
    latin_file = tmp_path / "legacy.py"
    latin_file.write_bytes("# café résumé\nx = 1\n".encode("latin-1"))

    utf16_file = tmp_path / "Program.cs"
    utf16_file.write_bytes("public class Program {}\n".encode("utf-16"))

    binary_file = tmp_path / "corrupt.py"
    binary_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    assert read_source_safely(latin_file) is not None
    assert "x = 1" in (read_source_safely(latin_file) or "")
    assert "class Program" in (read_source_safely(utf16_file) or "")
    assert read_source_safely(binary_file) is None
