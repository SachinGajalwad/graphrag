"""Write-pause migration from GraphRAGChatHistory to V2.

The utility intentionally has no dual-write mode. It requires an operator
confirmation and a backup reference before it will mutate V2.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import defaultdict
from typing import Any

from .bootstrap import _admin_connection
from .indexing import index_term_hashes
from .provision import provision_history_user
from .repository import _payload, create_job_history_connection
from .settings import HistorySettings


def _attributes(vertex: Any) -> dict[str, Any]:
    if not isinstance(vertex, dict):
        return {}
    attrs = vertex.get("attributes")
    result = dict(attrs) if isinstance(attrs, dict) else dict(vertex)
    result.setdefault("_id", vertex.get("v_id", ""))
    return result


def _hash_rows(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(
            rows,
            default=str,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def migrate_history_v2(
    *,
    write_pause_confirmed: bool,
    backup_reference: str,
    dry_run: bool = False,
    old_connection: Any | None = None,
    new_connection: Any | None = None,
    old_graph: str = "GraphRAGChatHistory",
    settings: HistorySettings | None = None,
) -> dict[str, Any]:
    if not write_pause_confirmed and not dry_run:
        raise RuntimeError("A history write pause must be confirmed")
    if not backup_reference.strip() and not dry_run:
        raise RuntimeError("A backup/export reference is required")
    settings = settings or HistorySettings.from_env()
    old_settings = HistorySettings(graph_name=old_graph)
    old = old_connection or _admin_connection(old_settings)
    old.graphname = old_graph
    new = new_connection or create_job_history_connection(
        "maintenance", settings=settings
    )

    users = [_attributes(row) for row in old.getVertices("ChatUser")]
    conversations = {
        str(row.get("conversation_id") or row.get("_id")): row
        for row in map(_attributes, old.getVertices("ChatConversation"))
        if str(row.get("status") or "active") != "deleted"
    }
    messages = [_attributes(row) for row in old.getVertices("ChatMessage")]
    traces = [_attributes(row) for row in old.getVertices("ChatTrace")]
    steps = [_attributes(row) for row in old.getVertices("ChatTraceStep")]

    owners: dict[str, str] = {}
    for user in users:
        username = str(user.get("user_id") or user.get("_id") or "")
        if not username:
            continue
        for edge in old.getEdges(
            "ChatUser",
            username,
            edgeType="OWNS_CONVERSATION",
        ):
            conversation_id = str(edge.get("to_id") or "")
            if conversation_id in conversations:
                owners[conversation_id] = username

    active_messages = [
        row for row in messages if str(row.get("conversation_id") or "") in owners
    ]
    active_messages.sort(
        key=lambda row: (
            str(row.get("conversation_id") or ""),
            int(row.get("sequence_no") or 0),
        )
    )
    summary = {
        "old_graph": old_graph,
        "new_graph": settings.graph_name,
        "backup_reference_hash": hashlib.sha256(
            backup_reference.encode("utf-8")
        ).hexdigest(),
        "conversations": len(owners),
        "messages": len(active_messages),
        "traces": sum(
            1 for row in traces if str(row.get("conversation_id") or "") in owners
        ),
        "content_hash": _hash_rows(
            [
                {
                    "conversation_id": row.get("conversation_id"),
                    "message_id": row.get("message_id"),
                    "content": row.get("content"),
                }
                for row in active_messages
            ]
        ),
        "dry_run": dry_run,
    }
    if dry_run:
        return summary

    identities: dict[str, dict[str, str]] = {}
    counts = defaultdict(int)
    for username in sorted(set(owners.values())):
        identities[username] = provision_history_user(username, settings=settings)
    for row in active_messages:
        conversation_id = str(row.get("conversation_id") or "")
        username = owners[conversation_id]
        identity = identities[username]
        conversation = conversations[conversation_id]
        message_id = str(row.get("message_id") or row.get("_id") or "")
        raw = new.runInstalledQuery(
            "Chat_Import_Legacy_Message",
            params={
                "owner_role": identity["owner_role"],
                "scope_id": identity["scope_id"],
                "graph_name": str(conversation.get("graph_name") or ""),
                "conversation_id": conversation_id,
                "conversation_title": str(conversation.get("title") or ""),
                "conversation_hash": str(conversation.get("payload_hash") or ""),
                "message_id": message_id,
                "parent_message_id": str(row.get("parent_message_id") or ""),
                "role_name": str(row.get("role") or ""),
                "model_name": str(row.get("model") or ""),
                "content": str(row.get("content") or ""),
                "response_time": float(row.get("response_time") or 0),
                "feedback": int(row.get("feedback") or 0),
                "comment": str(row.get("comment") or ""),
                "sequence_no": int(row.get("sequence_no") or 0),
                "created_at": int(row.get("created_at") or time.time()),
                "updated_at": int(row.get("updated_at") or time.time()),
                "payload_hash": str(row.get("payload_hash") or ""),
                "search_term_hashes": index_term_hashes(
                    identity["scope_id"],
                    str(row.get("content") or ""),
                    max_terms=settings.search_max_index_terms,
                ),
            },
        )
        status = str(_payload(raw).get("status") or "")
        if status not in {"created", "replayed"}:
            raise RuntimeError(
                f"V2 migration failed for message {message_id}: {status}"
            )
        counts[status] += 1
    steps_by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for step in steps:
        steps_by_trace[str(step.get("trace_id") or "")].append(step)
    for row in traces:
        conversation_id = str(row.get("conversation_id") or "")
        if conversation_id not in owners:
            continue
        identity = identities[owners[conversation_id]]
        trace_id = str(row.get("trace_id") or row.get("_id") or "")
        trace_steps = sorted(
            steps_by_trace.get(trace_id, []),
            key=lambda value: int(value.get("ordinal") or 0),
        )
        raw = new.runInstalledQuery(
            "Chat_Import_Legacy_Trace",
            params={
                "owner_role": identity["owner_role"],
                "scope_id": identity["scope_id"],
                "conversation_id": conversation_id,
                "message_id": str(row.get("message_id") or ""),
                "trace_id": trace_id,
                "request_id": str(row.get("request_id") or ""),
                "trace_status": str(row.get("status") or ""),
                "response_type": str(row.get("response_type") or ""),
                "elapsed": float(row.get("elapsed") or 0),
                "trace_json": str(row.get("trace_json") or ""),
                "provenance_json": str(row.get("provenance_json") or ""),
                "trace_truncated": bool(row.get("truncated") or False),
                "created_at": int(row.get("created_at") or time.time()),
                "expires_at": int(row.get("expires_at") or 0),
                "payload_hash": str(row.get("payload_hash") or ""),
                "steps_json": json.dumps(trace_steps, default=str),
            },
        )
        status = str(_payload(raw).get("status") or "")
        if status not in {"created", "replayed"}:
            raise RuntimeError(f"V2 migration failed for trace {trace_id}: {status}")
        counts[f"trace_{status}"] += 1
    expected_message_keys = {
        (
            identities[owners[str(row.get("conversation_id") or "")]]["owner_role"],
            str(row.get("message_id") or row.get("_id") or ""),
        )
        for row in active_messages
    }
    expected_conversation_keys = {
        (
            identities[username]["owner_role"],
            conversation_id,
        )
        for conversation_id, username in owners.items()
    }
    migrated_conversations = [
        row
        for row in map(_attributes, new.getVertices("ChatConversation"))
        if (
            str(row.get("owner_role") or ""),
            str(row.get("conversation_id") or row.get("_id") or ""),
        )
        in expected_conversation_keys
    ]
    migrated_messages = [
        row
        for row in map(_attributes, new.getVertices("ChatMessage"))
        if (
            str(row.get("owner_role") or ""),
            str(row.get("message_id") or row.get("_id") or ""),
        )
        in expected_message_keys
    ]
    migrated_messages.sort(
        key=lambda row: (
            str(row.get("conversation_id") or ""),
            int(row.get("sequence_no") or 0),
        )
    )
    migrated_content_hash = _hash_rows(
        [
            {
                "conversation_id": row.get("conversation_id"),
                "message_id": row.get("message_id"),
                "content": row.get("content"),
            }
            for row in migrated_messages
        ]
    )
    expected_counts: dict[str, int] = defaultdict(int)
    actual_counts: dict[str, int] = defaultdict(int)
    for owner_role, _ in expected_message_keys:
        expected_counts[owner_role] += 1
    for row in migrated_messages:
        actual_counts[str(row.get("owner_role") or "")] += 1
    expected_trace_keys = {
        (
            identities[owners[str(row.get("conversation_id") or "")]]["owner_role"],
            str(row.get("trace_id") or row.get("_id") or ""),
        )
        for row in traces
        if str(row.get("conversation_id") or "") in owners
    }
    migrated_traces = [
        row
        for row in map(_attributes, new.getVertices("ChatTrace"))
        if (
            str(row.get("owner_role") or ""),
            str(row.get("trace_id") or row.get("_id") or ""),
        )
        in expected_trace_keys
    ]
    if (
        len(migrated_conversations) != len(owners)
        or len(migrated_messages) != len(active_messages)
        or len(migrated_traces) != len(expected_trace_keys)
        or dict(actual_counts) != dict(expected_counts)
        or migrated_content_hash != summary["content_hash"]
    ):
        raise RuntimeError(
            "V2 migration verification failed: count or content hash mismatch"
        )
    summary.update(counts)
    summary["verification"] = {
        "expected_conversations": len(owners),
        "actual_conversations": len(migrated_conversations),
        "expected_messages": len(active_messages),
        "actual_messages": len(migrated_messages),
        "expected_traces": len(expected_trace_keys),
        "actual_traces": len(migrated_traces),
        "deterministic_content_hash": summary["content_hash"],
        "migrated_content_hash": migrated_content_hash,
        "per_user_counts_match": True,
    }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate active V1 history into GraphRAGChatHistoryV2"
    )
    parser.add_argument("--old-graph", default="GraphRAGChatHistory")
    parser.add_argument("--backup-reference", default="")
    parser.add_argument("--write-pause-confirmed", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(
        migrate_history_v2(
            write_pause_confirmed=args.write_pause_confirmed,
            backup_reference=args.backup_reference,
            dry_run=args.dry_run,
            old_graph=args.old_graph,
        )
    )


if __name__ == "__main__":
    main()
