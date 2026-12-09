"""Registry health checker flagging 404 or 0-job ATS company tokens."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from pipeline.ingestion.ats_clients import (
    SUPPORTED_ATS_SOURCES,
    BoardStatus,
    fetch_ats_source_detailed,
    load_companies_registry,
)

logger = logging.getLogger(__name__)


def summarize_board_health(statuses: list[BoardStatus]) -> dict[str, Any]:
    """Summarize dead (404), zero-job, and errored ATS tokens from BoardStatus items."""
    dead_tokens: list[dict[str, str]] = []
    zero_job_tokens: list[dict[str, str]] = []
    error_tokens: list[dict[str, str]] = []
    ok_count = 0

    for item in statuses:
        entry = {"name": item.name, "ats": item.ats, "token": item.token}
        if item.status == "ok":
            ok_count += 1
        elif item.status == "not_found":
            dead_tokens.append(entry)
        elif item.status == "zero_jobs":
            zero_job_tokens.append(entry)
        else:
            error_tokens.append({**entry, "error": item.error or "unknown"})

    return {
        "total_boards": len(statuses),
        "ok_boards": ok_count,
        "dead_tokens": dead_tokens,
        "zero_job_tokens": zero_job_tokens,
        "error_tokens": error_tokens,
    }


def check_registry(
    registry_path: Path | str = Path("config/companies_registry.json"),
) -> dict[str, Any]:
    """Probe every ATS board in companies_registry.json and return health summary."""
    companies = load_companies_registry(registry_path)

    async def _run() -> list[BoardStatus]:
        all_statuses: list[BoardStatus] = []
        for source in SUPPORTED_ATS_SOURCES:
            try:
                res = await fetch_ats_source_detailed(source, companies, max_retries=1)
                all_statuses.extend(res.board_statuses)
            except Exception as exc:
                logger.warning("Registry check failed for ATS %s: %s", source, exc)
                for c in companies:
                    if c.ats == source:
                        all_statuses.append(
                            BoardStatus(
                                name=c.name,
                                ats=c.ats,
                                token=c.token,
                                status="error",
                                row_count=0,
                                error=str(exc),
                            )
                        )
        return all_statuses

    statuses = asyncio.run(_run())
    return summarize_board_health(statuses)


def main() -> None:
    """CLI entrypoint printing live ATS registry health as JSON."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    summary = check_registry()
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
