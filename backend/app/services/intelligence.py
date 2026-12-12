"""Shared domain intelligence services consumed by both FastAPI routes and MCP tools."""

from __future__ import annotations

from collections import Counter
from typing import Any

import duckdb

from app.services.pii_redactor import RedactionResult, redact_pii
from app.state import AppState, compute_skill_gaps
from pipeline.ml.ghost_scorer import METHODOLOGY_NOTE, score_job_staleness
from pipeline.ml.salary_model import predict_salary_whatif
from pipeline.ml.skill_extractor import get_skill_extractor

DEFAULT_FALLBACK_FX = 92.54


def get_health_payload(tp: AppState) -> dict[str, Any]:
    """Build runtime health summary for both REST /api/health and MCP diagnostics."""
    n_jobs = len(tp.vector_store.df) if tp.vector_store is not None else 0
    n_emb = int(tp.vector_store.embeddings.shape[0]) if tp.vector_store is not None else 0
    return {
        "status": "ok",
        "artifact_date": tp.artifact_date,
        "loaded_jobs": n_jobs,
        "loaded_embeddings": n_emb,
        "salary_model_loaded": tp.salary_bundle is not None,
        "chosen_salary_model": (
            tp.salary_bundle.get("chosen_model")
            if tp.salary_bundle
            else tp.salary_meta.get("chosen_model")
        ),
        "llm_configured": bool(tp.llm_client and tp.llm_client.is_configured),
        "llm_model": (
            (
                tp.settings.LLM_MODEL
                or ("llama3.2" if tp.settings.LLM_BASE_URL else "llama-3.3-70b-versatile")
            )
            if (tp.llm_client and tp.llm_client.is_configured)
            else None
        ),
    }


def get_market_summary_payload(tp: AppState, *, top_skills_limit: int = 25) -> dict[str, Any]:
    """Return latest market summary, regional disclosure rates, FX, and top skills."""
    return {
        "run_date": tp.sync_meta.get("run_date"),
        "ingested_at": tp.sync_meta.get("ingested_at"),
        "history_start_date": tp.sync_meta.get("history_start_date"),
        "total_open_target_jobs": int(tp.sync_meta.get("total_open_target_jobs") or 0),
        "fx": tp.sync_meta.get("fx"),
        "attributions": tp.sync_meta.get("attributions", []),
        "sources": tp.sync_meta.get("sources", {}),
        "summary": tp.market_pulse.get("summary", {}),
        "kpis": tp.market_pulse.get("kpis", []),
        "daily_series": tp.market_pulse.get("daily_series", []),
        "top_skills": tp.skill_demand.get("skills", [])[:top_skills_limit],
    }


def query_jobs_catalog(
    tp: AppState,
    *,
    q: str | None = None,
    region: str | None = None,
    role_family: str | None = None,
    seniority: str | None = None,
    work_mode: str | None = None,
    skill: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    """Query derived open-job metadata from public jobs.parquet (or snippets fallback)."""
    parquet_path = tp.jobs_parquet_path
    if not parquet_path.exists():
        vs = tp.vector_store
        if vs is None or vs.df.empty:
            return 0, []
        con = duckdb.connect(":memory:")
        con.register("jobs_tbl", vs.df)
        src_sql = "jobs_tbl"
    else:
        con = duckdb.connect(":memory:")
        src_sql = f"read_parquet('{parquet_path.resolve().as_posix()}')"

    try:
        clauses: list[str] = ["1 = 1"]
        params: list[Any] = []
        if region and region.lower() != "all":
            clauses.append("lower(region) = lower(?)")
            params.append(region)
        if role_family and role_family.lower() != "all":
            clauses.append("lower(role_family) = lower(?)")
            params.append(role_family)
        if seniority and seniority.lower() != "all":
            clauses.append("lower(seniority) = lower(?)")
            params.append(seniority)
        if work_mode and work_mode.lower() != "all":
            clauses.append("lower(work_mode) = lower(?)")
            params.append(work_mode)
        if skill:
            clauses.append("list_contains(skills, ?)")
            params.append(skill)
        if q:
            clauses.append("(lower(title_raw) LIKE lower(?) OR lower(company_raw) LIKE lower(?))")
            pattern = f"%{q.strip()}%"
            params.extend([pattern, pattern])

        where_sql = " AND ".join(clauses)
        total = int(
            con.execute(f"SELECT COUNT(*) FROM {src_sql} WHERE {where_sql}", params).fetchone()[0]
        )

        rows = con.execute(
            f"""
            SELECT
                source,
                source_job_id,
                company_raw,
                company_domain,
                title_raw,
                role_family,
                seniority,
                region,
                country,
                city,
                work_mode,
                remote_eligible_india,
                salary_mid_usd,
                salary_mid_inr,
                COALESCE(salary_currency_orig, '') AS salary_currency_orig,
                skills,
                days_open,
                repost_count,
                staleness_score,
                apply_url
            FROM {src_sql}
            WHERE {where_sql}
            ORDER BY days_open ASC, company_raw ASC, title_raw ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
    finally:
        con.close()

    items = [
        {
            "source": str(r[0]),
            "source_job_id": str(r[1]),
            "company_raw": str(r[2]),
            "company_domain": str(r[3] or ""),
            "title_raw": str(r[4]),
            "role_family": str(r[5]),
            "seniority": str(r[6]),
            "region": str(r[7]),
            "country": str(r[8]) if r[8] else None,
            "city": str(r[9]) if r[9] else None,
            "work_mode": str(r[10]),
            "remote_eligible_india": str(r[11] or "unknown"),
            "salary_mid_usd": float(r[12]) if r[12] is not None else None,
            "salary_mid_inr": float(r[13]) if r[13] is not None else None,
            "salary_currency_orig": str(r[14]) if r[14] else None,
            "skills": list(r[15]) if r[15] is not None else [],
            "days_open": int(r[16] or 0),
            "repost_count": int(r[17] or 0),
            "staleness_score": int(r[18] or 0),
            "apply_url": str(r[19] or ""),
        }
        for r in rows
    ]
    return total, items


def run_salary_simulation(
    tp: AppState,
    *,
    role_family: str,
    seniority: str,
    region: str,
    work_mode: str,
    skills: list[str],
) -> dict[str, Any]:
    """Run GroupKFold compensation simulation with FX normalization and sample-size context."""
    if tp.salary_bundle is None:
        raise RuntimeError(
            "Salary model bundle not loaded; run pipeline.ml.salary_model first."
        )

    prediction = predict_salary_whatif(
        tp.salary_bundle,
        role_family=role_family,
        seniority=seniority,
        region=region,
        work_mode=work_mode,
        skills=skills,
    )

    fx_rate = (tp.sync_meta.get("fx") or {}).get("inr_per_usd")
    point_inr = low_inr = high_inr = None
    if isinstance(fx_rate, (int, float)) and fx_rate > 0:
        point_inr = round(prediction["point_estimate_usd"] * float(fx_rate), 2)
        low_inr = round(prediction["low_estimate_usd"] * float(fx_rate), 2)
        high_inr = round(prediction["high_estimate_usd"] * float(fx_rate), 2)

    baselines = tp.salary_meta.get("segment_baselines", {})
    role_n = next(
        (
            int(row["n_salaries"])
            for row in baselines.get("role_family", [])
            if row["segment"] == role_family
        ),
        None,
    )
    region_n = next(
        (
            int(row["n_salaries"])
            for row in baselines.get("region", [])
            if row["segment"] == region
        ),
        None,
    )
    segment_n = (
        min(x for x in (role_n, region_n) if x is not None) if (role_n or region_n) else None
    )
    is_region_extrapolated = region == "India" and (region_n or 0) < tp.settings.MIN_SEGMENT_N

    sample_note = (
        f"Trained on {prediction['n_training_rows']} disclosed USD-normalized postings "
        f"(out-of-fold CV RMSE_log={prediction['cv_rmse_log']})."
    )
    if is_region_extrapolated:
        sample_note = (
            f"India salary disclosures are sparse (n={region_n or 0} < "
            f"{tp.settings.MIN_SEGMENT_N}); because >99% of training rows are Global/US roles, "
            "this model outputs a Global USD benchmark at FX rather than local Indian pay."
        )

    return {
        "point_estimate_usd": prediction["point_estimate_usd"],
        "low_estimate_usd": prediction["low_estimate_usd"],
        "high_estimate_usd": prediction["high_estimate_usd"],
        "point_estimate_inr": point_inr,
        "low_estimate_inr": low_inr,
        "high_estimate_inr": high_inr,
        "inr_per_usd": float(fx_rate) if fx_rate else None,
        "chosen_model": prediction["chosen_model"],
        "cv_rmse_log": prediction["cv_rmse_log"],
        "n_training_rows": prediction["n_training_rows"],
        "segment_n_salaries": segment_n,
        "region_n_salaries": region_n,
        "is_region_extrapolated": is_region_extrapolated,
        "matched_skills": prediction["matched_skills"],
        "matched_skill_associations": prediction["matched_skill_associations"],
        "sample_size_note": sample_note,
        "disclaimer": prediction["disclaimer"],
    }


def _interpolate_quantile_percentile(value: float, anchors: list[tuple[int, float]]) -> int:
    """Piecewise-linear interpolation against P10/P25/P50/P75/P90 quantiles."""
    if value <= anchors[0][1]:
        ratio = max(0.0, value / max(anchors[0][1], 1.0))
        return max(1, min(9, round(anchors[0][0] * ratio)))
    for (p_lo, v_lo), (p_hi, v_hi) in zip(anchors[:-1], anchors[1:], strict=True):
        if value <= v_hi:
            span = max(v_hi - v_lo, 1.0)
            frac = (value - v_lo) / span
            return round(p_lo + frac * (p_hi - p_lo))
    last_p, last_v = anchors[-1]
    extra = min(9.0, ((value - last_v) / max(last_v, 1.0)) * 25.0)
    return min(99, round(last_p + extra))


def benchmark_job_offer(
    tp: AppState,
    *,
    offer_amount: float,
    currency: str = "USD",
    role_family: str = "AI / ML",
    seniority: str = "Senior",
    region: str = "Global",
) -> dict[str, Any]:
    """Compare a candidate offer against disclosed P10-P90 market segment distributions."""
    fx_raw = (tp.sync_meta.get("fx") or {}).get("inr_per_usd")
    fx_rate = (
        float(fx_raw)
        if isinstance(fx_raw, (int, float)) and fx_raw > 0
        else DEFAULT_FALLBACK_FX
    )

    curr_key = currency.strip().upper()
    if curr_key in {"INR_LPA", "LPA"}:
        offer_inr = float(offer_amount) * 100_000.0
        offer_usd = offer_inr / fx_rate
    elif curr_key == "INR":
        offer_inr = float(offer_amount)
        offer_usd = offer_inr / fx_rate
    else:
        offer_usd = float(offer_amount)
        offer_inr = offer_usd * fx_rate

    baselines = tp.salary_meta.get("segment_baselines", {})
    role_row = next(
        (r for r in baselines.get("role_family", []) if r.get("segment") == role_family),
        None,
    )
    sen_row = next(
        (r for r in baselines.get("seniority", []) if r.get("segment") == seniority),
        None,
    )
    region_row = next(
        (r for r in baselines.get("region", []) if r.get("segment") == region),
        None,
    )

    # Prefer seniority quantiles when unmasked (>= MIN_SEGMENT_N), fall back cleanly to role_family
    def _has_quantiles(row: dict[str, Any] | None) -> bool:
        return bool(
            row
            and row.get("p10_usd") is not None
            and row.get("p25_usd") is not None
            and row.get("median_usd") is not None
            and row.get("p75_usd") is not None
            and row.get("p90_usd") is not None
        )

    chosen_row = sen_row if _has_quantiles(sen_row) else role_row
    chosen_dim = "seniority" if chosen_row is sen_row and sen_row is not None else "role_family"

    percentile: int | None = None
    quantiles_usd: dict[str, float] | None = None
    gap_to_median_usd: float | None = None
    gap_to_p75_usd: float | None = None

    if chosen_row and _has_quantiles(chosen_row):
        anchors = [
            (10, float(chosen_row["p10_usd"])),
            (25, float(chosen_row["p25_usd"])),
            (50, float(chosen_row["median_usd"])),
            (75, float(chosen_row["p75_usd"])),
            (90, float(chosen_row["p90_usd"])),
        ]
        percentile = _interpolate_quantile_percentile(offer_usd, anchors)
        quantiles_usd = {
            "p10_usd": anchors[0][1],
            "p25_usd": anchors[1][1],
            "median_usd": anchors[2][1],
            "p75_usd": anchors[3][1],
            "p90_usd": anchors[4][1],
        }
        gap_to_median_usd = round(offer_usd - anchors[2][1], 2)
        gap_to_p75_usd = round(offer_usd - anchors[3][1], 2)

    region_n = int(region_row.get("n_salaries") or 0) if region_row else 0
    sparse_region_warning: str | None = None
    if region == "India" and region_n < tp.settings.MIN_SEGMENT_N:
        sparse_region_warning = (
            f"India salary disclosure sample is below MIN_SEGMENT_N "
            f"(n={region_n} < {tp.settings.MIN_SEGMENT_N}); percentile compares nominal FX "
            f"value against predominantly global disclosed postings."
        )

    return {
        "offer_usd": round(offer_usd, 2),
        "offer_inr": round(offer_inr, 2),
        "offer_inr_lpa": round(offer_inr / 100_000.0, 2),
        "inr_per_usd": fx_rate,
        "role_family": role_family,
        "seniority": seniority,
        "region": region,
        "benchmark_dimension": chosen_dim,
        "benchmark_segment": str(chosen_row["segment"]) if chosen_row else None,
        "benchmark_n_salaries": int(chosen_row.get("n_salaries") or 0) if chosen_row else 0,
        "estimated_percentile": percentile,
        "quantiles_usd": quantiles_usd,
        "gap_to_median_usd": gap_to_median_usd,
        "gap_to_p75_usd": gap_to_p75_usd,
        "sparse_region_warning": sparse_region_warning,
        "methodology_note": (
            "Piecewise linear interpolation against disclosed segment quantiles; "
            "equity/bonus outside base or total disclosed cash bounds is not modeled."
        ),
    }


def run_ghost_analysis(
    tp: AppState,
    *,
    title: str,
    description: str,
    company: str | None = None,
    salary_disclosed: bool = False,
    days_open: int = 0,
    repost_count: int = 0,
    edit_count: int = 0,
) -> dict[str, Any]:
    """Compute posting staleness signals and search active ATS history."""
    extractor = get_skill_extractor()
    extracted = [skill for skill, _ in extractor.extract(title, description)]

    scored = score_job_staleness(
        days_open=days_open,
        repost_count=repost_count,
        edit_count=edit_count,
        has_salary=salary_disclosed,
        skill_count=len(extracted),
        description_text=description,
    )

    history_matches = (
        tp.vector_store.find_company_title_matches(
            company=company,
            title=title,
            limit=5,
        )
        if tp.vector_store is not None
        else []
    )

    company_vel = None
    if company:
        target = company.strip().lower()
        company_vel = next(
            (
                row
                for row in tp.company_velocity.get("companies", [])
                if target in str(row.get("company_raw", "")).lower()
            ),
            None,
        )

    return {
        "staleness_score": scored["staleness_score"],
        "staleness_band": scored["staleness_band"],
        "word_count": scored["word_count"],
        "reasons": scored["reasons"],
        "extracted_skills": extracted,
        "seen_before_count": len(history_matches),
        "history_matches": history_matches,
        "company_velocity": company_vel,
        "methodology_note": METHODOLOGY_NOTE,
    }


def run_resume_matching(
    *,
    tp: AppState,
    raw_text: str,
    region: str | None = None,
    role_family: str | None = None,
    work_mode: str | None = None,
    seniority: str | None = None,
    top_k: int = 8,
) -> tuple[RedactionResult, list[str], str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Scrub PII in memory, extract canonical skills, run Hybrid RRF search, and rank gaps."""
    redaction = redact_pii(raw_text)
    extractor = get_skill_extractor()
    extracted_skills = [skill for skill, _ in extractor.extract(None, redaction.redacted_text)]

    matched_jobs = (
        tp.vector_store.search(
            redaction.redacted_text,
            query_skills=extracted_skills,
            top_k=top_k,
            region=region,
            role_family=role_family,
            work_mode=work_mode,
            seniority=seniority,
        )
        if tp.vector_store is not None
        else []
    )

    inferred_role = role_family
    if (not inferred_role or inferred_role.lower() == "all") and matched_jobs:
        role_counts = Counter(job["role_family"] for job in matched_jobs)
        inferred_role = role_counts.most_common(1)[0][0]

    skill_gaps = compute_skill_gaps(
        extracted_skills,
        tp,
        role_family=inferred_role if inferred_role and inferred_role.lower() != "all" else None,
        region=region if region and region.lower() != "all" else None,
        limit=8,
    )
    return redaction, extracted_skills, inferred_role, matched_jobs, skill_gaps
