"""Generate a sanitized, credential-free production validation report."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _junit(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"status": "not-run", "tests": 0, "failures": 0, "errors": 0}
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    totals = {
        key: sum(int(suite.attrib.get(key, 0)) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    totals["status"] = (
        "passed"
        if totals["tests"] > 0 and totals["failures"] == 0 and totals["errors"] == 0
        else "failed" if totals["failures"] or totals["errors"] else "not-run"
    )
    return totals


def _optional_json(path: Path) -> Any:
    if not path.is_file():
        return {"status": "not-collected"}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {"status": "invalid-artifact"}


def build_report(junit: Path, artifact_dir: Path) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit_sha": _git("rev-parse", "HEAD"),
        "source_tree_dirty": bool(_git("status", "--porcelain")),
        "validation_scope": os.getenv("CHAT_HISTORY_VALIDATION_SCOPE", "local-unit"),
        "tigergraph_version": os.getenv(
            "CHAT_HISTORY_VALIDATED_TIGERGRAPH_VERSION", "not-collected"
        ),
        "test_matrix": _junit(junit),
        "role_grant_matrix": {
            "GraphRAGChatHistoryUser": {
                "owner_queries": True,
                "admin_feedback": False,
                "maintenance": False,
                "health": False,
            },
            "GraphRAGChatHistoryAdmin": {
                "owner_queries": False,
                "admin_feedback": True,
                "maintenance": False,
                "health": False,
            },
            "GraphRAGChatHistoryMaintenance": {
                "owner_queries": False,
                "admin_feedback": False,
                "maintenance": True,
                "health": False,
            },
            "GraphRAGChatHistoryHealth": {
                "owner_queries": False,
                "admin_feedback": False,
                "maintenance": False,
                "health": True,
            },
        },
        "rest_transcripts": _optional_json(artifact_dir / "rest-transcripts.json"),
        "websocket_transcripts": _optional_json(
            artifact_dir / "websocket-transcripts.json"
        ),
        "query_profiles": _optional_json(artifact_dir / "query-profiles.json"),
        "screenshots": sorted(path.name for path in artifact_dir.glob("*.png")),
        "sanitization": {
            "credentials_included": False,
            "owner_scopes_included": False,
            "message_content_included": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = build_report(args.junit, args.output.parent)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
