"""Provision/revoke opaque per-user history roles and scopes."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import re
import secrets
import time
from typing import Any

from .bootstrap import USER_ROLE, _admin_connection, _gsql
from .repository import _payload, _rows
from .settings import HistorySettings

_USERNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _validated_username(username: str) -> str:
    canonical = (username or "").strip()
    if not _USERNAME.fullmatch(canonical):
        raise ValueError(
            "TigerGraph username must contain only letters, digits, and "
            "underscores and cannot begin with a digit"
        )
    return canonical


def _provisioning_key() -> bytes:
    key = os.getenv("CHAT_HISTORY_PROVISIONING_KEY", "").encode("utf-8")
    if len(key) < 32:
        raise RuntimeError(
            "CHAT_HISTORY_PROVISIONING_KEY must contain at least 32 bytes"
        )
    return key


def principal_hash(username: str) -> str:
    canonical = _validated_username(username)
    return hmac.new(
        _provisioning_key(), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _identity_from_result(raw: Any) -> dict[str, str] | None:
    rows = _rows(raw, "identity")
    if not rows:
        return None
    return {
        "owner_role": str(rows[0].get("owner_role") or ""),
        "scope_id": str(rows[0].get("scope_id") or ""),
    }


def provision_history_user(
    username: str,
    *,
    connection: Any | None = None,
    settings: HistorySettings | None = None,
) -> dict[str, str]:
    username = _validated_username(username)
    settings = settings or HistorySettings.from_env()
    conn = connection or _admin_connection(settings)
    conn.graphname = settings.graph_name
    owner_role = "grh_u_" + secrets.token_hex(16)
    scope_id = secrets.token_hex(16)
    raw = conn.runInstalledQuery(
        "Chat_Provision_User_Admin",
        params={
            "principal_hash": principal_hash(username),
            "owner_role": owner_role,
            "scope_id": scope_id,
            "event_time": int(time.time()),
        },
    )
    status = str(_payload(raw).get("status") or "")
    if status not in {"created", "replayed"}:
        raise RuntimeError(f"History provisioning failed with status {status!r}")
    existing = _identity_from_result(raw)
    if existing:
        owner_role = existing["owner_role"]
        scope_id = existing["scope_id"]
    roles = _gsql(conn, f"USE GRAPH {settings.graph_name}\nSHOW ROLE")
    if owner_role not in roles:
        _gsql(
            conn,
            f"CREATE ROLE {owner_role} ON GRAPH {settings.graph_name}",
        )
    _gsql(
        conn,
        f"GRANT ROLE {USER_ROLE}, {owner_role} "
        f"ON GRAPH {settings.graph_name} TO {username}",
    )
    return {
        "username": username,
        "status": status,
        "owner_role": owner_role,
        "scope_id": scope_id,
    }


def revoke_history_user(
    username: str,
    *,
    connection: Any | None = None,
    settings: HistorySettings | None = None,
) -> dict[str, str]:
    username = _validated_username(username)
    settings = settings or HistorySettings.from_env()
    conn = connection or _admin_connection(settings)
    conn.graphname = settings.graph_name
    raw = conn.runInstalledQuery(
        "Chat_Provision_User_Admin",
        params={
            "principal_hash": principal_hash(username),
            "owner_role": "grh_u_" + secrets.token_hex(16),
            "scope_id": secrets.token_hex(16),
            "event_time": int(time.time()),
        },
    )
    identity = _identity_from_result(raw)
    if not identity:
        raise RuntimeError("History identity was not found")
    _gsql(
        conn,
        f"REVOKE ROLE {USER_ROLE}, {identity['owner_role']} "
        f"ON GRAPH {settings.graph_name} FROM {username}",
    )
    return {
        "username": username,
        "status": "revoked",
        "owner_role": identity["owner_role"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Provision a TigerGraph user for private chat history"
    )
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    operation = revoke_history_user if args.revoke else provision_history_user
    result = operation(args.username)
    # The scope is printed only to this explicit privileged CLI session.
    print(result)


if __name__ == "__main__":
    main()
