"""JSON report serializer for CodePulse."""

from __future__ import annotations

import json
from pathlib import Path

from codepulse.models import ProjectReport


def write_json_report(report: ProjectReport, output_path: Path | str) -> Path:
    """Serialize ProjectReport to UTF-8 JSON (with null health score on empty projects)."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = report.to_dict()
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return target
