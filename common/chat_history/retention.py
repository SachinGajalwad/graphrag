"""Daily bounded trace, conversation, and orphan retention sweeps."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
from typing import Any

from .repository import create_maintenance_history_repository
from .settings import HistorySettings


async def run_retention(
    *,
    batch_size: int | None = None,
    now_epoch: int | None = None,
    repository: Any | None = None,
) -> dict[str, int]:
    settings = HistorySettings.from_env()
    size = min(
        int(batch_size or settings.maintenance_batch_size),
        settings.maintenance_batch_size,
        500,
    )
    now = int(now_epoch or time.time())
    repository = repository or create_maintenance_history_repository(settings=settings)
    totals = {"traces": 0, "conversations": 0, "orphans": 0}

    while True:
        count = await repository.expire_traces(cutoff_epoch=now, batch_size=size)
        totals["traces"] += count
        if count < size:
            break
    conversation_cutoff = now - settings.conversation_retention_days * 24 * 60 * 60
    while True:
        count = await repository.purge_inactive_conversations(
            cutoff_epoch=conversation_cutoff, batch_size=size
        )
        totals["conversations"] += count
        if count < size:
            break
    while True:
        count = await repository.cleanup_orphans(batch_size=size)
        totals["orphans"] += count
        if count < size:
            break
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run TigerGraph history retention and orphan cleanup"
    )
    parser.add_argument("--batch-size", type=int, default=None)
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOGLEVEL", "INFO"))
    print(asyncio.run(run_retention(batch_size=args.batch_size)))


if __name__ == "__main__":
    main()
