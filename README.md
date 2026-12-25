# CodePulse

> **Language / زبان:** **English** | [فارسی (Persian)](README.fa.md)

**CodePulse** is a lightweight, explainable command-line static and Git-evolutionary code risk analyzer written in Python. It scans a local software project and predicts which source files are most likely to cause **bugs, maintenance problems, merge conflicts, or refactoring difficulties** in the future.

CodePulse generates three outputs:
1. **Rich Terminal Dashboard** — health banner, language summary, top risky files with score bars, predicted trouble archetypes, temporal co-change hotspots, plain-English explanations, and actionable improvement steps.
2. **Structured JSON Report** — machine-readable report for CI pipelines and automation.
3. **Standalone HTML Report** — single self-contained `.html` file (zero external CDN dependencies) with embedded **Matplotlib** SVG charts, interactive search, risk-tier & language filters, sortable columns, and expandable per-file score breakdowns.

---

## Supported Languages

CodePulse analyzes multi-language repositories—and works **both with and without Git**:
- **Python** (`.py`) — `ast` analysis with resilient lexical fallback on syntax errors, handling triple-quoted strings (`'''...'''`, `"""..."""`) and prefixed raw/format strings
- **C#** (`.cs`) — handles regular, verbatim (`@""`), interpolated (`$""`, `$@""`, `@$""`), and C# 11+ raw (`"""..."""`, `$$"""..."""`) strings
- **TypeScript** (`.ts`, `.tsx`) — handles nested template literals (`` `...${...}...` ``), optional chaining (`?.`), nullish coalescing (`??`), and inline object parameter types
- **JavaScript** (`.js`, `.jsx`, `.mjs`, `.cjs`) — ES modules, CommonJS `require`, regex literals, and template literals
- **Java** (`.java`) — classes, interfaces, enums, records, and Java 15+ multi-line text blocks (`"""..."""`)

All comments and string literals are scrubbed in a language-aware lexical pass before brace, branching, and `TODO`/`FIXME` analysis so code snippets or keywords inside strings never inflate metrics.

---

## Installation (Windows, macOS, Linux)

Requires **Python 3.11+**. Runtime dependencies are strictly limited to `rich` and `matplotlib` (`pytest` for running tests).

### Using `uv` (Cross-Platform)
```bash
uv venv .venv
uv pip install -e ".[dev]"
```

### Standard `venv` + `pip`

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

**Windows (CMD):**
```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

**Linux / macOS:**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

---

## Usage Examples

### Full Analysis (Terminal + JSON + Standalone HTML)

**With `uv`:**
```bash
uv run codepulse . --output-dir reports
```

**Windows:**
```powershell
.\.venv\Scripts\codepulse.exe . --output-dir reports
# Or as a Python module on any target folder:
.\.venv\Scripts\python.exe -m codepulse C:\path\to\project --json reports\risk.json --html reports\risk.html
```

**Linux / macOS:**
```bash
.venv/bin/codepulse . --output-dir reports
# Or as a Python module on any target folder:
.venv/bin/python -m codepulse /path/to/project --json reports/risk.json --html reports/risk.html
```

### Static-Only Mode (Non-Git Projects or `--no-git`)
```bash
uv run codepulse /path/to/project --no-git --output-dir reports/static
```

### CI Health Gate (`--fail-under`)
```bash
# Exits with status 1 if Project Health Score is N/A or below 70.0:
uv run codepulse . --fail-under 70 --json reports/ci-risk.json
```

---

## Explainable Risk Model (`0–100`) & Project Health (`0–100` / `N/A`)

### File Risk Factors & Adaptive Weights

Every source file receives normalized sub-scores $s_i \in [0, 100]$. Each factor's weighted point contribution (`sub-score × weight`) is recorded directly on the file report so contributions sum transparently to the `Risk Score`.

| Factor | Signal Measured | Git + Static Weight | Static-Only Weight |
| :--- | :--- | :---: | :---: |
| **Code Complexity & Nesting** | Cyclomatic complexity, max control-block nesting depth, complexity per function | `20%` | `36%` |
| **Change Frequency & Ownership** | Commit count, 60-day exponential recency hotspot decay, distinct author count | `15%` | — |
| **File Size & Structure** | Code lines (SLOC), function & class count, longest function length | `13%` | `25%` |
| **Bug-Fix Commit History** | Word-bounded bug-fix commits (`fix`, `bug`, `hotfix`, `crash`, `regression`, etc.) | `13%` | — |
| **Code Churn Volatility** | Total lines added + deleted and relative churn ratio (`churn / SLOC`) | `11%` | — |
| **Missing Test Coverage Signal** | Matching test file detection (naming/path conventions + test imports), scaled by file non-triviality | `10%` | `20%` |
| **Temporal Co-Change Coupling** | Files frequently modified together in Git commits (filtering mega-commits `> 25` files) | `8%` | — |
| **TODO / FIXME Debt Markers** | Comment-only `TODO`, `FIXME`, `HACK`, `BUG`, and `XXX` markers with line numbers | `5%` | `11%` |
| **Estimated Dependency Coupling*** | Heuristic internal fan-in and fan-out from `import` / `using` / `package` / `namespace` analysis | `5%` | `8%` |
| **Hotspot Synergy Bonus** | Bounded interaction term (up to `+10` pts in Git mode, `+8` pts in Static mode, clamped to `100`) when high complexity meets high churn or untested size | `+0..10 pts` | `+0..8 pts` |

> **\*Heuristic Dependency Estimate Note:** Static `fan-in`, `fan-out`, and internal coupling metrics are heuristic estimates inferred from import and namespace statements without invoking language compilers (such as Roslyn or `javac`). They are clearly marked as estimates in all reports and carry conservative scoring weight (`5%` in Git mode, `8%` in Static-Only mode).

### Predicted Future Trouble Archetypes
- **Bug Magnet** — Frequent historical bug-fix commits combined with high branching complexity.
- **Merge Conflict Hotspot** — High change frequency across multiple authors or strong temporal co-change coupling.
- **Refactoring Bottleneck** — Elevated complexity paired with internal coupling or oversized functions.
- **Maintenance Burden** — Large SLOC, deep nesting, multi-class concentration, or accumulated debt markers.
- **Untested Risk Core** — Non-trivial complex or churning source file without a matching test file.

### Overall Project Health Score (`0–100` or `N/A`)
- **When supported source files exist:** Weighted composite of `50%` SLOC-weighted file health, `25%` 90th-percentile hotspot tail health, `15%` non-trivial SLOC test backing, and `10%` architecture & debt hygiene (`Grade A`–`F`).
- **Empty or unsupported directories:** Never receives a misleading `100`. Outputs `"overall_score": null` in JSON and displays **`N/A`** in the terminal and HTML reports with a clear message stating that no supported source files were found.

---

## CLI Options

| Option | Description |
| :--- | :--- |
| `path` | Target project directory to analyze (default: `.`) |
| `--top N` | Number of top risky files highlighted in terminal and bar chart (default: `10`) |
| `--json PATH` | Write JSON report to `PATH` |
| `--html PATH` | Write standalone HTML report with Matplotlib SVG charts to `PATH` |
| `--output-dir DIR` | Write both `codepulse-report.json` and `codepulse-report.html` into `DIR` |
| `--no-git` | Disable Git history analysis and run in static-only mode |
| `--max-commits N` | Maximum Git commits to scan (default: `500`) |
| `--since DAYS` | Only inspect Git commits from the last `DAYS` days |
| `--exclude GLOB` | Exclude matching file or directory glob pattern (repeatable) |
| `--include-tests` | Include test files themselves in the scored source list |
| `--fail-under SCORE` | Exit with code `1` if Project Health Score is `N/A` or `< SCORE` |
| `--quiet` | Suppress terminal output |
| `--no-color` | Disable ANSI terminal colors |

---

## Running Automated Tests (Pytest)

CodePulse uses **Pytest** exclusively:

- **With `uv`:**
  ```bash
  uv run pytest -v
  ```
- **Windows:**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Linux / macOS:**
  ```bash
  .venv/bin/python -m pytest -v
  ```

---

## License

MIT
