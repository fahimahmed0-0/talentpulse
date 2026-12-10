"""Paste-a-JD staleness, vagueness, and historical lookup route."""

from __future__ import annotations

from fastapi import APIRouter, Request
from slowapi import Limiter

from app.schemas import GhostAnalyzeRequest, GhostAnalyzeResponse
from app.services.intelligence import run_ghost_analysis
from config.settings import Settings


def build_ghost_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create POST /api/ghost/analyze route."""
    router = APIRouter(prefix="/api/ghost", tags=["ghost"])

    @router.post("/analyze", response_model=GhostAnalyzeResponse)
    @limiter.limit(settings.RATE_LIMIT_HEAVY)
    def analyze_posting(
        request: Request,
        body: GhostAnalyzeRequest,
    ) -> GhostAnalyzeResponse:
        res = run_ghost_analysis(
            request.app.state.tp,
            title=body.title,
            description=body.description,
            company=body.company,
            salary_disclosed=body.salary_disclosed,
            days_open=body.days_open,
            repost_count=body.repost_count,
            edit_count=body.edit_count,
        )
        return GhostAnalyzeResponse(**res)

    return router
