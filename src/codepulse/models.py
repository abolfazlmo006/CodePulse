"""Data models for CodePulse static, Git, and risk analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".py": "Python",
    ".cs": "C#",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
}

DEPENDENCY_ESTIMATE_NOTE = (
    "Internal dependencies, fan-in, and fan-out are heuristic estimates derived from "
    "import, using, package, and namespace statements (especially approximate for C# and Java) "
    "and carry conservative weight in risk scoring."
)

NO_SUPPORTED_FILES_MESSAGE = (
    "No supported source files were found. Supported extensions: "
    ".py, .cs, .js, .jsx, .mjs, .cjs, .ts, .tsx, .java."
)


@dataclass(slots=True)
class DebtMarker:
    tag: str
    line: int
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "line": self.line,
            "message": self.message,
        }


@dataclass(slots=True)
class StaticFileMetrics:
    rel_path: str
    language: str
    total_lines: int
    code_lines: int
    comment_lines: int
    blank_lines: int
    function_count: int
    class_count: int
    max_function_lines: int
    avg_function_lines: float
    cyclomatic_complexity: int
    max_nesting_depth: int
    todo_markers: list[DebtMarker] = field(default_factory=list)
    raw_imports: list[str] = field(default_factory=list)
    estimated_internal_dependencies: list[str] = field(default_factory=list)
    estimated_dependents: list[str] = field(default_factory=list)
    dependency_is_estimate: bool = True
    is_test_file: bool = False
    matching_test_files: list[str] = field(default_factory=list)
    parse_warning: str | None = None

    @property
    def estimated_fan_out(self) -> int:
        return len(self.estimated_internal_dependencies)

    @property
    def estimated_fan_in(self) -> int:
        return len(self.estimated_dependents)

    @property
    def has_matching_test(self) -> bool:
        return self.is_test_file or bool(self.matching_test_files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "language": self.language,
            "total_lines": self.total_lines,
            "code_lines": self.code_lines,
            "comment_lines": self.comment_lines,
            "blank_lines": self.blank_lines,
            "function_count": self.function_count,
            "class_count": self.class_count,
            "max_function_lines": self.max_function_lines,
            "avg_function_lines": round(self.avg_function_lines, 2),
            "cyclomatic_complexity": self.cyclomatic_complexity,
            "max_nesting_depth": self.max_nesting_depth,
            "todo_count": len(self.todo_markers),
            "todo_markers": [m.to_dict() for m in self.todo_markers],
            "raw_imports": list(self.raw_imports),
            "dependencies_are_estimates": self.dependency_is_estimate,
            "estimated_fan_out": self.estimated_fan_out,
            "estimated_fan_in": self.estimated_fan_in,
            "estimated_internal_dependencies": list(self.estimated_internal_dependencies),
            "estimated_dependents": list(self.estimated_dependents),
            "is_test_file": self.is_test_file,
            "has_matching_test": self.has_matching_test,
            "matching_test_files": list(self.matching_test_files),
            "parse_warning": self.parse_warning,
        }


@dataclass(slots=True)
class CoChangeLink:
    file_a: str
    file_b: str
    shared_commits: int
    jaccard_similarity: float
    support_ratio: float
    has_estimated_direct_dependency: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_a": self.file_a,
            "file_b": self.file_b,
            "shared_commits": self.shared_commits,
            "jaccard_similarity": round(self.jaccard_similarity, 3),
            "support_ratio": round(self.support_ratio, 3),
            "has_estimated_direct_dependency": self.has_estimated_direct_dependency,
        }


@dataclass(slots=True)
class GitFileMetrics:
    commit_count: int = 0
    recent_commits_90d: int = 0
    recency_hotspot_score: float = 0.0
    lines_added: int = 0
    lines_deleted: int = 0
    total_churn: int = 0
    bug_fix_commits: int = 0
    distinct_authors: int = 0
    last_modified_iso: str | None = None
    co_changed_with: list[tuple[str, int, float]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "commit_count": self.commit_count,
            "recent_commits_90d": self.recent_commits_90d,
            "recency_hotspot_score": round(self.recency_hotspot_score, 3),
            "lines_added": self.lines_added,
            "lines_deleted": self.lines_deleted,
            "total_churn": self.total_churn,
            "bug_fix_commits": self.bug_fix_commits,
            "distinct_authors": self.distinct_authors,
            "last_modified_iso": self.last_modified_iso,
            "co_changed_with": [
                {
                    "peer_file": peer,
                    "shared_commits": shared,
                    "coupling_ratio": round(ratio, 3),
                }
                for peer, shared, ratio in self.co_changed_with
            ],
        }


@dataclass(slots=True)
class GitRepoSummary:
    is_git_repo: bool
    commits_analyzed: int = 0
    total_authors: int = 0
    bug_fix_commits_total: int = 0
    file_metrics: dict[str, GitFileMetrics] = field(default_factory=dict)
    co_change_links: list[CoChangeLink] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_git_repo": self.is_git_repo,
            "commits_analyzed": self.commits_analyzed,
            "total_authors": self.total_authors,
            "bug_fix_commits_total": self.bug_fix_commits_total,
            "co_change_links": [link.to_dict() for link in self.co_change_links],
        }


@dataclass(slots=True)
class FactorContribution:
    key: str
    label: str
    category: str
    raw_value: str
    normalized_score: float
    weight: float
    weighted_points: float
    is_estimate: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "category": self.category,
            "raw_value": self.raw_value,
            "normalized_score": round(self.normalized_score, 2),
            "weight": round(self.weight, 4),
            "weighted_points": round(self.weighted_points, 2),
            "is_estimate": self.is_estimate,
        }


@dataclass(slots=True)
class FileRiskReport:
    rel_path: str
    language: str
    risk_score: float
    risk_tier: str
    predicted_issues: list[str]
    static: StaticFileMetrics
    git: GitFileMetrics
    factors: list[FactorContribution]
    reasons: list[str]
    recommendations: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "language": self.language,
            "risk_score": round(self.risk_score, 1),
            "risk_tier": self.risk_tier,
            "predicted_issues": list(self.predicted_issues),
            "reasons": list(self.reasons),
            "recommendations": list(self.recommendations),
            "factors": [f.to_dict() for f in self.factors],
            "static_metrics": self.static.to_dict(),
            "git_metrics": self.git.to_dict(),
        }


@dataclass(slots=True)
class HealthBreakdown:
    overall_score: float | None
    grade: str
    sloc_weighted_health: float | None
    hotspot_tail_health: float | None
    test_coverage_presence: float | None
    architecture_hygiene: float | None
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_score": round(self.overall_score, 1) if self.overall_score is not None else None,
            "grade": self.grade,
            "sloc_weighted_health": (
                round(self.sloc_weighted_health, 1)
                if self.sloc_weighted_health is not None
                else None
            ),
            "hotspot_tail_health": (
                round(self.hotspot_tail_health, 1)
                if self.hotspot_tail_health is not None
                else None
            ),
            "test_coverage_presence": (
                round(self.test_coverage_presence, 1)
                if self.test_coverage_presence is not None
                else None
            ),
            "architecture_hygiene": (
                round(self.architecture_hygiene, 1)
                if self.architecture_hygiene is not None
                else None
            ),
            "summary": self.summary,
        }


@dataclass(slots=True)
class ProjectReport:
    project_name: str
    root_path: str
    generated_at_iso: str
    analysis_mode: str
    has_supported_files: bool
    dependency_note: str
    health: HealthBreakdown
    files: list[FileRiskReport]
    test_files_count: int
    language_summary: dict[str, dict[str, float | int]]
    git_summary: GitRepoSummary

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "project_name": self.project_name,
            "root_path": self.root_path,
            "generated_at_iso": self.generated_at_iso,
            "analysis_mode": self.analysis_mode,
            "has_supported_files": self.has_supported_files,
            "dependency_note": self.dependency_note,
            "health": self.health.to_dict(),
            "summary": {
                "source_files_scored": len(self.files),
                "test_files_detected": self.test_files_count,
                "total_code_lines": sum(f.static.code_lines for f in self.files),
                "critical_files": sum(1 for f in self.files if f.risk_tier == "CRITICAL"),
                "high_risk_files": sum(1 for f in self.files if f.risk_tier == "HIGH"),
                "moderate_risk_files": sum(1 for f in self.files if f.risk_tier == "MODERATE"),
                "low_risk_files": sum(1 for f in self.files if f.risk_tier == "LOW"),
            },
            "language_summary": self.language_summary,
            "git_summary": self.git_summary.to_dict(),
            "files": [f.to_dict() for f in self.files],
        }
