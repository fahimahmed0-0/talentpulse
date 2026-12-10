"""Market health, KPI summary, and server-side job search routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from slowapi import Limiter

from app.schemas import HealthResponse, JobsSearchResponse, MarketSummaryResponse
from app.services.intelligence import (
    get_health_payload,
    get_market_summary_payload,
    query_jobs_catalog,
)
from app.state import AppState
from config.settings import Settings


def _get_tp_state(request: Request) -> AppState:
    return request.app.state.tp


def build_market_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create /api/health, /api/market/summary, and /api/market/jobs routes."""
    router = APIRouter(prefix="/api", tags=["market"])

    @router.get("/health", response_model=HealthResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def health(request: Request) -> HealthResponse:
        return HealthResponse(**get_health_payload(_get_tp_state(request)))

    @router.get("/market/summary", response_model=MarketSummaryResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def market_summary(request: Request) -> MarketSummaryResponse:
        payload = get_market_summary_payload(_get_tp_state(request))
        return MarketSummaryResponse(
            run_date=payload["run_date"],
            ingested_at=payload["ingested_at"],
            history_start_date=payload["history_start_date"],
            total_open_target_jobs=payload["total_open_target_jobs"],
            fx=payload["fx"],
            attributions=payload["attributions"],
            sources=payload["sources"],
            kpis=payload["kpis"],
            daily_series=payload["daily_series"],
            top_skills=payload["top_skills"],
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
        total, items = query_jobs_catalog(
            _get_tp_state(request),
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
