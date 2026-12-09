"""Market health, KPI summary, and server-side job search routes."""

from __future__ import annotations

from typing import Any

import duckdb
from fastapi import APIRouter, Query, Request
from slowapi import Limiter

from app.schemas import HealthResponse, JobsSearchResponse, MarketSummaryResponse
from app.state import AppState
from config.settings import Settings


def _get_tp_state(request: Request) -> AppState:
    return request.app.state.tp


def _query_jobs_parquet(
    *,
    state: AppState,
    q: str | None,
    region: str | None,
    role_family: str | None,
    seniority: str | None,
    work_mode: str | None,
    skill: str | None,
    limit: int,
    offset: int,
) -> tuple[int, list[dict[str, Any]]]:
    parquet_path = state.jobs_parquet_path
    if not parquet_path.exists():
        # Fall back gracefully to in-memory vector_store snippet dataframe if jobs.parquet absent
        vs = state.vector_store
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


def build_market_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create /api/health, /api/market/summary, and /api/market/jobs routes."""
    router = APIRouter(prefix="/api", tags=["market"])

    @router.get("/health", response_model=HealthResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def health(request: Request) -> HealthResponse:
        tp = _get_tp_state(request)
        n_jobs = len(tp.vector_store.df) if tp.vector_store is not None else 0
        n_emb = int(tp.vector_store.embeddings.shape[0]) if tp.vector_store is not None else 0
        return HealthResponse(
            status="ok",
            artifact_date=tp.artifact_date,
            loaded_jobs=n_jobs,
            loaded_embeddings=n_emb,
            salary_model_loaded=tp.salary_bundle is not None,
            chosen_salary_model=(
                tp.salary_bundle.get("chosen_model")
                if tp.salary_bundle
                else tp.salary_meta.get("chosen_model")
            ),
            llm_configured=bool(tp.llm_client and tp.llm_client.is_configured),
        )

    @router.get("/market/summary", response_model=MarketSummaryResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def market_summary(request: Request) -> MarketSummaryResponse:
        tp = _get_tp_state(request)
        return MarketSummaryResponse(
            run_date=tp.sync_meta.get("run_date"),
            ingested_at=tp.sync_meta.get("ingested_at"),
            history_start_date=tp.sync_meta.get("history_start_date"),
            total_open_target_jobs=int(tp.sync_meta.get("total_open_target_jobs") or 0),
            fx=tp.sync_meta.get("fx"),
            attributions=tp.sync_meta.get("attributions", []),
            sources=tp.sync_meta.get("sources", {}),
            kpis=tp.market_pulse.get("kpis", []),
            daily_series=tp.market_pulse.get("daily_series", []),
            top_skills=tp.skill_demand.get("skills", [])[:25],
        )

    @router.get("/market/jobs", response_model=JobsSearchResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def search_jobs(
        request: Request,
        q: str | None = Query(default=None, max_length=120),
        region: str | None = Query(default=None, max_length=30),
        role_family: str | None = Query(default=None, max_length=50),
        seniority: str | None = Query(default=None, max_length=40),
        work_mode: str | None = Query(default=None, max_length=30),
        skill: str | None = Query(default=None, max_length=60),
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> JobsSearchResponse:
        tp = _get_tp_state(request)
        total, items = _query_jobs_parquet(
            state=tp,
            q=q,
            region=region,
            role_family=role_family,
            seniority=seniority,
            work_mode=work_mode,
            skill=skill,
            limit=limit,
            offset=offset,
        )
        return JobsSearchResponse(total=total, limit=limit, offset=offset, items=items)

    return router
