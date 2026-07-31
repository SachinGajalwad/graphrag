"""Privacy-preserving audit helpers for destructive history operations."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger("chat_history.audit")


def hash_identifier(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def log_purge(*, actor: str, conversation_id: str, counts: Mapping[str, Any]) -> None:
    logger.info(
        "history_purge actor_hash=%s conversation_hash=%s counts=%s",
        hash_identifier(actor),
        hash_identifier(conversation_id),
        {
            str(key): int(value)
            for key, value in counts.items()
            if isinstance(value, (int, float))
        },
    )
