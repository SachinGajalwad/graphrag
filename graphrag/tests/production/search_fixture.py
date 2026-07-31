"""Disposable 100,000-message fixture for indexed-search profiling."""

from __future__ import annotations

import time
import uuid
from typing import Any

from common.chat_history.indexing import owner_scoped_term_hashes


def load_search_fixture(
    connection: Any,
    *,
    owner_role: str,
    scope_id: str,
    graph_name: str,
    message_count: int = 100_000,
    batch_size: int = 1_000,
) -> dict[str, str | int]:
    """Bulk load an owner-visible conversation through maintenance REST++.

    The fixture deliberately bypasses application writes. It is permitted only
    in the disposable production-validation environment and exercises the
    same row-policy limitation the opaque owner scope is designed to contain.
    """
    if message_count < 100_000:
        raise ValueError("Production search fixture requires 100,000 messages")
    conversation_id = "search-fixture-" + uuid.uuid4().hex
    conversation_key = f"{scope_id}:{conversation_id}"
    term = "performancecommon"
    term_hash = owner_scoped_term_hashes(scope_id, [term])[0]
    term_key = f"{scope_id}:{term_hash}"
    event_time = int(time.time())

    connection.upsertVertex(
        "ChatConversation",
        conversation_key,
        {
            "conversation_id": conversation_id,
            "owner_role": owner_role,
            "scope_id": scope_id,
            "graph_name": graph_name,
            "title": "production search fixture",
            "status": "active",
            "next_sequence": message_count,
            "created_at": event_time,
            "updated_at": event_time,
            "payload_hash": "production-validation-fixture",
        },
    )
    connection.upsertEdge(
        "ChatUser",
        scope_id,
        "OWNS_CONVERSATION",
        "ChatConversation",
        conversation_key,
    )
    connection.upsertVertex(
        "ChatSearchTerm",
        term_key,
        {
            "term_hash": term_hash,
            "owner_role": owner_role,
            "created_at": event_time,
        },
    )

    accepted = 0
    for offset in range(0, message_count, batch_size):
        size = min(batch_size, message_count - offset)
        vertices = []
        conversation_edges = []
        term_edges = []
        for relative in range(size):
            sequence = offset + relative
            message_id = f"{conversation_id}-{sequence}"
            message_key = f"{scope_id}:{message_id}"
            vertices.append(
                (
                    message_key,
                    {
                        "message_id": message_id,
                        "conversation_id": conversation_id,
                        "owner_role": owner_role,
                        "turn_id": message_id,
                        "sequence_no": sequence,
                        "role": "user",
                        "content": f"{term} fixture message {sequence}",
                        "created_at": event_time,
                        "updated_at": event_time,
                        "payload_hash": "production-validation-fixture",
                    },
                )
            )
            conversation_edges.append((conversation_key, message_key, {}))
            term_edges.append((term_key, message_key, {}))
        accepted += connection.upsertVertices("ChatMessage", vertices)
        connection.upsertEdges(
            "ChatConversation",
            "HAS_MESSAGE",
            "ChatMessage",
            conversation_edges,
            vertexMustExist=True,
        )
        connection.upsertEdges(
            "ChatSearchTerm",
            "TERM_HAS_MESSAGE",
            "ChatMessage",
            term_edges,
            vertexMustExist=True,
        )
    if accepted != message_count:
        raise RuntimeError(
            f"Search fixture accepted {accepted} of {message_count} messages"
        )
    return {
        "conversation_id": conversation_id,
        "term": term,
        "message_count": message_count,
    }
