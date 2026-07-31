"""Deterministic, owner-scoped token indexing for chat messages."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable

_TOKEN_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)


def normalize_tokens(text: str) -> list[str]:
    """Return distinct NFKC/lowercase tokens in first-seen order."""
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    return list(dict.fromkeys(_TOKEN_RE.findall(normalized)))


def search_tokens(text: str, *, max_bytes: int = 256, max_terms: int = 8) -> list[str]:
    if len((text or "").encode("utf-8")) > max_bytes:
        raise ValueError(f"Search text exceeds {max_bytes} bytes")
    tokens = normalize_tokens(text)
    if not tokens:
        raise ValueError("Search text must contain at least one term")
    if len(tokens) > max_terms:
        raise ValueError(f"Search accepts at most {max_terms} distinct terms")
    return tokens


def owner_scoped_term_hashes(scope_id: str, tokens: Iterable[str]) -> list[str]:
    if not scope_id:
        raise ValueError("Opaque history ownership scope is unavailable")
    return [
        hashlib.sha256(f"{scope_id}\0{token}".encode()).hexdigest() for token in tokens
    ]


def index_term_hashes(scope_id: str, text: str, *, max_terms: int = 128) -> list[str]:
    return owner_scoped_term_hashes(scope_id, normalize_tokens(text)[:max_terms])
