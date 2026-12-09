"""Enrichment clients for daily FX rates (Frankfurter API + CSV seed fallback)."""

from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from pipeline.ingestion.ats_clients import DEFAULT_TIMEOUT, DEFAULT_USER_AGENT

logger = logging.getLogger(__name__)

FRANKFURTER_LATEST_URL = "https://api.frankfurter.dev/v1/latest?base=USD"
DEFAULT_FX_FALLBACK_CSV = Path("pipeline/dbt_project/seeds/fx_fallback.csv")


def load_fx_fallback_csv(csv_path: Path = DEFAULT_FX_FALLBACK_CSV) -> dict[str, float]:
    """Load fallback USD->currency exchange rates from seed CSV."""
    rates: dict[str, float] = {"USD": 1.0}
    if not csv_path.exists():
        return {"USD": 1.0, "INR": 84.5, "EUR": 0.92, "GBP": 0.79, "CAD": 1.40, "AUD": 1.54}

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            code = (row.get("currency") or "").strip().upper()
            rate = row.get("rate_per_usd")
            if code and rate:
                rates[code] = float(rate)
    rates["USD"] = 1.0
    return rates


def fetch_fx_rates(
    *,
    fallback_csv: Path = DEFAULT_FX_FALLBACK_CSV,
    client: httpx.Client | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Fetch live USD exchange rates from Frankfurter API, falling back to CSV seed."""
    fallback_rates = load_fx_fallback_csv(fallback_csv)
    owns_client = client is None
    active_client = client or httpx.Client(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    payload: dict[str, Any]
    try:
        resp = active_client.get(FRANKFURTER_LATEST_URL)
        resp.raise_for_status()
        data = resp.json()
        live_rates = {
            str(k).upper(): float(v)
            for k, v in (data.get("rates") or {}).items()
            if isinstance(v, (int, float)) and v > 0
        }
        merged_rates = {**fallback_rates, **live_rates, "USD": 1.0}
        payload = {
            "base": "USD",
            "date": data.get("date") or datetime.now(tz=UTC).date().isoformat(),
            "source": "frankfurter",
            "rates": merged_rates,
        }
    except Exception as exc:
        logger.warning("Frankfurter FX fetch failed (%s); using fx_fallback.csv", exc)
        payload = {
            "base": "USD",
            "date": datetime.now(tz=UTC).date().isoformat(),
            "source": "fallback",
            "rates": fallback_rates,
        }
    finally:
        if owns_client:
            active_client.close()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
