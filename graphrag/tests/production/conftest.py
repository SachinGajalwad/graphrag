"""Mandatory credential gate for the production history validation profile."""

from __future__ import annotations

import os

import pytest

FLAG = os.getenv("CHAT_HISTORY_PRODUCTION_VALIDATION", "").lower() == "true"
REQUIRED = (
    "CHAT_HISTORY_GRAPH",
    "CHAT_HISTORY_PRODUCTION_GRAPH",
    "CHAT_HISTORY_PRODUCTION_API_URL",
    "CHAT_HISTORY_PRODUCTION_ALICE_USERNAME",
    "CHAT_HISTORY_PRODUCTION_ALICE_PASSWORD",
    "CHAT_HISTORY_PRODUCTION_BOB_USERNAME",
    "CHAT_HISTORY_PRODUCTION_BOB_PASSWORD",
    "CHAT_HISTORY_ADMIN_USERNAME",
    "CHAT_HISTORY_ADMIN_PASSWORD",
    "CHAT_HISTORY_BOOTSTRAP_USERNAME",
    "CHAT_HISTORY_BOOTSTRAP_PASSWORD",
    "CHAT_HISTORY_MAINTENANCE_USERNAME",
    "CHAT_HISTORY_MAINTENANCE_PASSWORD",
    "CHAT_HISTORY_PROVISIONING_KEY",
)

if FLAG:
    missing = [name for name in REQUIRED if not os.getenv(name)]
    if missing:
        raise pytest.UsageError(
            "CHAT_HISTORY_PRODUCTION_VALIDATION=true requires: " + ", ".join(missing)
        )
