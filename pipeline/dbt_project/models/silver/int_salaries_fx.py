"""dbt Python model extracting and FX-normalizing compensation per deduped job."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pyarrow as pa

from pipeline.ingestion.salary_parser import parse_salary


def _load_fx_rates(fx_fallback_rel) -> dict[str, float]:
    rates: dict[str, float] = {"USD": 1.0}
    for currency, rate_per_usd in fx_fallback_rel.fetchall():
        if currency and rate_per_usd:
            rates[str(currency).upper()] = float(rate_per_usd)

    fx_path_env = os.environ.get("TP_FX_RATES_PATH")
    candidates = [Path(fx_path_env)] if fx_path_env else []
    for base in (*Path(__file__).resolve().parents, Path.cwd(), *Path.cwd().parents):
        candidates.append(base / "data" / "fx_rates.json")

    for fx_file in candidates:
        if fx_file.exists():
            try:
                data = json.loads(fx_file.read_text(encoding="utf-8"))
                for k, v in (data.get("rates") or {}).items():
                    if isinstance(v, (int, float)) and v > 0:
                        rates[str(k).upper()] = float(v)
                break
            except (json.JSONDecodeError, OSError):
                continue
    rates["USD"] = 1.0
    return rates


def model(dbt, session):
    """Parse structured and text salaries, convert via FX, and enforce USD bounds."""
    dbt.config(materialized="table")

    fx_rates = _load_fx_rates(dbt.ref("fx_fallback"))
    desc_by_hash = {
        row[0]: row[1]
        for row in dbt.ref("int_job_descriptions")
        .project("content_hash, description_text")
        .fetchall()
    }
    job_rows = (
        dbt.ref("int_deduped_jobs")
        .project("source, source_job_id, salary_raw, content_hash")
        .fetchall()
    )

    records: list[dict[str, object]] = []
    for source, source_job_id, salary_raw, content_hash in job_rows:
        desc_text = desc_by_hash.get(content_hash)
        parsed = parse_salary(salary_raw, desc_text, fx_rates)
        if parsed is None:
            continue
        records.append(
            {
                "source": source,
                "source_job_id": source_job_id,
                "salary_min_usd": parsed.salary_min_usd,
                "salary_max_usd": parsed.salary_max_usd,
                "salary_mid_usd": parsed.salary_mid_usd,
                "salary_mid_inr": parsed.salary_mid_inr,
                "salary_currency_orig": parsed.salary_currency_orig,
                "salary_source": parsed.salary_source,
            }
        )

    schema = pa.schema(
        [
            ("source", pa.string()),
            ("source_job_id", pa.string()),
            ("salary_min_usd", pa.float64()),
            ("salary_max_usd", pa.float64()),
            ("salary_mid_usd", pa.float64()),
            ("salary_mid_inr", pa.float64()),
            ("salary_currency_orig", pa.string()),
            ("salary_source", pa.string()),
        ]
    )
    table = pa.Table.from_pylist(records, schema=schema)
    return session.from_arrow(table)
