"""Longitudinal job staleness, repost, and specificity scorer.

Computes an observable 0-100 ``staleness_score`` per open job from days open,
repost history, description edit churn, salary non-disclosure, and JD specificity,
then aggregates company-level velocity metrics into ``mart_company_velocity.json``.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from config.settings import Settings, get_settings

METHODOLOGY_NOTE = (
    "Staleness scores (0-100) measure observable lifecycle and specificity signals "
    "(days open, reposts, edits, missing salary disclosure, and technical skill specificity), "
    "not an accusation of fake hiring. Longitudinal signals sharpen automatically as daily "
    "snapshots accumulate."
)

_BOILERPLATE_RE = re.compile(
    r"\b(?:fast[- ]paced environment|rockstar|ninja|guru|wear many hats|"
    r"self[- ]starter|hit the ground running|synergy)\b",
    re.IGNORECASE,
)


def score_job_staleness(
    *,
    days_open: int,
    repost_count: int,
    edit_count: int,
    has_salary: bool,
    skill_count: int,
    description_text: str | None,
) -> dict[str, Any]:
    """Compute a transparent 0-100 staleness score and evidence tags for one job posting."""
    days = max(0, int(days_open or 0))
    reposts = max(0, int(repost_count or 0))
    edits = max(0, int(edit_count or 0))
    skills = max(0, int(skill_count or 0))
    text = (description_text or "").strip()
    word_count = len(text.split()) if text else 0

    reasons: list[str] = []

    # 1. Longevity component (0..38 pts): ramps cleanly after 14 days open.
    age_pts = min(38.0, max(0.0, (days - 14) * 0.6))
    if days >= 30:
        reasons.append(f"open_{days}d")

    # 2. Repost churn component (0..28 pts).
    repost_pts = min(28.0, reposts * 14.0)
    if reposts > 0:
        reasons.append(f"reposted_{reposts}x")

    # 3. Description churn component (0..14 pts).
    edit_pts = min(14.0, edits * 4.5)
    if edits >= 2:
        reasons.append(f"edited_{edits}x")

    # 4. Salary opacity signal (0..8 pts).
    salary_pts = 0.0 if has_salary else 8.0
    if not has_salary:
        reasons.append("no_salary_disclosed")

    # 5. Specificity / vagueness signal (0..12 pts).
    vague_pts = 0.0
    if word_count < 80:
        vague_pts += 6.0
        reasons.append("thin_description")
    elif _BOILERPLATE_RE.search(text) and skills < 3:
        vague_pts += 2.0

    if skills == 0:
        vague_pts += 6.0
        reasons.append("zero_extracted_skills")
    elif skills <= 2:
        vague_pts += 3.0 if skills == 1 else 1.5
        reasons.append("low_skill_specificity")
    vague_pts = min(12.0, vague_pts)

    score = int(
        round(min(100.0, max(0.0, age_pts + repost_pts + edit_pts + salary_pts + vague_pts)))
    )
    band = "stale" if score >= 50 else ("watch" if score >= 25 else "fresh")

    return {
        "staleness_score": score,
        "staleness_band": band,
        "word_count": word_count,
        "reasons": reasons,
    }


def _summarize_velocity_slice(slice_df: pd.DataFrame) -> dict[str, Any]:
    if slice_df.empty:
        return {
            "total_open_roles": 0,
            "total_companies": 0,
            "fresh_roles": 0,
            "watch_roles": 0,
            "stale_roles": 0,
            "avg_staleness_score": 0.0,
        }
    n_cos = int(slice_df.groupby(["company_raw", "company_domain"], dropna=False).ngroups)
    return {
        "total_open_roles": int(len(slice_df)),
        "total_companies": n_cos,
        "fresh_roles": int((slice_df["staleness_band"] == "fresh").sum()),
        "watch_roles": int((slice_df["staleness_band"] == "watch").sum()),
        "stale_roles": int((slice_df["staleness_band"] == "stale").sum()),
        "avg_staleness_score": round(float(slice_df["staleness_score"].mean()), 2),
    }


def _company_slice_metrics(sub: pd.DataFrame) -> dict[str, Any] | None:
    if sub.empty:
        return None
    return {
        "open_roles": int(len(sub)),
        "fresh_roles": int((sub["staleness_band"] == "fresh").sum()),
        "watch_roles": int((sub["staleness_band"] == "watch").sum()),
        "stale_roles": int((sub["staleness_band"] == "stale").sum()),
        "avg_days_open": round(float(sub["days_open"].mean()), 2),
        "max_days_open": int(sub["days_open"].max()),
        "repost_rate": round(float((sub["repost_count"] > 0).mean()), 4),
        "avg_edit_count": round(float(sub["edit_count"].mean()), 2),
        "pct_missing_salary": round(float((~sub["has_salary"]).mean() * 100.0), 1),
        "avg_skill_count": round(float(sub["skill_count"].mean()), 2),
        "avg_staleness_score": round(float(sub["staleness_score"].mean()), 1),
    }


def compute_company_velocity(
    df_jobs: pd.DataFrame,
    *,
    history_start_date: str | None = None,
    history_days: int = 1,
) -> tuple[dict[str, Any], dict[tuple[str, str], int]]:
    """Score all open jobs and aggregate company-level hiring velocity metrics."""
    if df_jobs.empty:
        empty_summary = _summarize_velocity_slice(pd.DataFrame())
        empty_payload = {
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "history_start_date": history_start_date,
            "history_days": int(history_days),
            "methodology_note": METHODOLOGY_NOTE,
            "summary": empty_summary,
            "region_summaries": {
                "All": empty_summary,
                "India": empty_summary,
                "Global": empty_summary,
            },
            "companies": [],
        }
        return empty_payload, {}

    scored_rows: list[dict[str, Any]] = []
    score_map: dict[tuple[str, str], int] = {}

    for row in df_jobs.itertuples(index=False):
        scored = score_job_staleness(
            days_open=int(getattr(row, "days_open", 0) or 0),
            repost_count=int(getattr(row, "repost_count", 0) or 0),
            edit_count=int(getattr(row, "edit_count", 0) or 0),
            has_salary=bool(getattr(row, "has_salary", False)),
            skill_count=int(getattr(row, "skill_count", 0) or 0),
            description_text=getattr(row, "description_text", None),
        )
        key = (str(row.source), str(row.source_job_id))
        score_map[key] = scored["staleness_score"]
        scored_rows.append(
            {
                "source": str(row.source),
                "source_job_id": str(row.source_job_id),
                "company_raw": str(row.company_raw),
                "company_domain": str(row.company_domain or ""),
                "region": str(row.region or "Global"),
                "days_open": int(getattr(row, "days_open", 0) or 0),
                "repost_count": int(getattr(row, "repost_count", 0) or 0),
                "edit_count": int(getattr(row, "edit_count", 0) or 0),
                "has_salary": bool(getattr(row, "has_salary", False)),
                "skill_count": int(getattr(row, "skill_count", 0) or 0),
                "staleness_score": scored["staleness_score"],
                "staleness_band": scored["staleness_band"],
            }
        )

    scored_df = pd.DataFrame(scored_rows)

    companies: list[dict[str, Any]] = []
    grouped = scored_df.groupby(["company_raw", "company_domain"], dropna=False)
    for (company_raw, company_domain), grp in grouped:
        open_roles = int(len(grp))
        india_df = grp[grp["region"] == "India"]
        global_df = grp[grp["region"] == "Global"]
        india_roles = int(len(india_df))
        primary_region = "India" if india_roles * 2 >= open_roles else "Global"
        fresh_roles = int((grp["staleness_band"] == "fresh").sum())
        watch_roles = int((grp["staleness_band"] == "watch").sum())
        stale_roles = int((grp["staleness_band"] == "stale").sum())
        repost_rate = float((grp["repost_count"] > 0).mean())
        pct_missing_salary = float((~grp["has_salary"]).mean() * 100.0)

        by_region: dict[str, Any] = {}
        india_m = _company_slice_metrics(india_df)
        global_m = _company_slice_metrics(global_df)
        if india_m is not None:
            by_region["India"] = india_m
        if global_m is not None:
            by_region["Global"] = global_m

        companies.append(
            {
                "company_raw": str(company_raw),
                "company_domain": str(company_domain),
                "primary_region": primary_region,
                "open_roles": open_roles,
                "india_roles": india_roles,
                "global_roles": int(len(global_df)),
                "fresh_roles": fresh_roles,
                "watch_roles": watch_roles,
                "stale_roles": stale_roles,
                "avg_days_open": round(float(grp["days_open"].mean()), 2),
                "max_days_open": int(grp["days_open"].max()),
                "repost_rate": round(repost_rate, 4),
                "avg_edit_count": round(float(grp["edit_count"].mean()), 2),
                "pct_missing_salary": round(pct_missing_salary, 1),
                "avg_skill_count": round(float(grp["skill_count"].mean()), 2),
                "avg_staleness_score": round(float(grp["staleness_score"].mean()), 1),
                "by_region": by_region,
            }
        )

    companies.sort(
        key=lambda c: (-c["open_roles"], -c["avg_staleness_score"], c["company_raw"].lower())
    )

    overall_summary = {
        "total_open_roles": int(len(scored_df)),
        "total_companies": len(companies),
        "fresh_roles": int((scored_df["staleness_band"] == "fresh").sum()),
        "watch_roles": int((scored_df["staleness_band"] == "watch").sum()),
        "stale_roles": int((scored_df["staleness_band"] == "stale").sum()),
        "avg_staleness_score": round(float(scored_df["staleness_score"].mean()), 2),
    }

    payload = {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "history_start_date": history_start_date,
        "history_days": int(history_days),
        "methodology_note": METHODOLOGY_NOTE,
        "summary": overall_summary,
        "region_summaries": {
            "All": overall_summary,
            "India": _summarize_velocity_slice(scored_df[scored_df["region"] == "India"]),
            "Global": _summarize_velocity_slice(scored_df[scored_df["region"] == "Global"]),
        },
        "companies": companies,
    }
    return payload, score_map


def run_ghost_scorer(
    *,
    settings: Settings | None = None,
    output_json_path: Path = Path("frontend/public/data/mart_company_velocity.json"),
) -> tuple[dict[str, Any], dict[tuple[str, str], int]]:
    """Run staleness scoring on open DuckDB jobs and export mart_company_velocity.json."""
    cfg = settings or get_settings()
    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        df_jobs = con.execute(
            """
            WITH skill_counts AS (
                SELECT source, source_job_id, COUNT(*) AS skill_count
                FROM main.int_job_skills
                GROUP BY source, source_job_id
            )
            SELECT
                j.source,
                j.source_job_id,
                j.company_raw,
                j.company_domain,
                j.region,
                j.days_open,
                j.repost_count,
                j.edit_count,
                (s.salary_mid_usd IS NOT NULL) AS has_salary,
                COALESCE(k.skill_count, 0) AS skill_count,
                d.description_text
            FROM main.int_deduped_jobs AS j
            LEFT JOIN main.int_salaries_fx AS s
                ON j.source = s.source
                AND j.source_job_id = s.source_job_id
            LEFT JOIN skill_counts AS k
                ON j.source = k.source
                AND j.source_job_id = k.source_job_id
            LEFT JOIN main.int_job_descriptions AS d
                ON j.content_hash = d.content_hash
            WHERE j.is_open = true
            """
        ).df()

        history_meta = con.execute(
            """
            SELECT
                CAST(MIN(first_seen_at) AS VARCHAR),
                COUNT(DISTINCT last_seen_at)
            FROM main.int_deduped_jobs
            """
        ).fetchone()
    finally:
        con.close()

    totals_path = cfg.state_next_dir / "daily_totals.parquet"
    history_start = history_meta[0] if history_meta else None
    history_days = int(history_meta[1]) if history_meta and history_meta[1] else 1
    if totals_path.exists():
        t_con = duckdb.connect(":memory:")
        try:
            row = t_con.execute(
                "SELECT CAST(MIN(run_date) AS VARCHAR), COUNT(*) "
                f"FROM read_parquet('{totals_path.as_posix()}')"
            ).fetchone()
            if row and row[0]:
                history_start = row[0]
            if row and row[1]:
                history_days = max(history_days, int(row[1]))
        finally:
            t_con.close()

    payload, score_map = compute_company_velocity(
        df_jobs,
        history_start_date=history_start,
        history_days=history_days,
    )
    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload, score_map


if __name__ == "__main__":
    summary, _ = run_ghost_scorer()
    print("Ghost/staleness scorer summary:", summary["summary"])
