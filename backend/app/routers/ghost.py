"""Paste-a-JD staleness, vagueness, and historical lookup route."""

from __future__ import annotations

from fastapi import APIRouter, Request
from slowapi import Limiter

from app.schemas import GhostAnalyzeRequest, GhostAnalyzeResponse
from config.settings import Settings
from pipeline.ml.ghost_scorer import METHODOLOGY_NOTE, score_job_staleness
from pipeline.ml.skill_extractor import get_skill_extractor


def build_ghost_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create POST /api/ghost/analyze route."""
    router = APIRouter(prefix="/api/ghost", tags=["ghost"])

    @router.post("/analyze", response_model=GhostAnalyzeResponse)
    @limiter.limit(settings.RATE_LIMIT_HEAVY)
    def analyze_posting(
        request: Request,
        body: GhostAnalyzeRequest,
    ) -> GhostAnalyzeResponse:
        tp = request.app.state.tp
        extractor = get_skill_extractor()
        extracted = [skill for skill, _ in extractor.extract(body.title, body.description)]

        scored = score_job_staleness(
            days_open=body.days_open,
            repost_count=body.repost_count,
            edit_count=body.edit_count,
            has_salary=body.salary_disclosed,
            skill_count=len(extracted),
            description_text=body.description,
        )

        history_matches = (
            tp.vector_store.find_company_title_matches(
                company=body.company,
                title=body.title,
                limit=5,
            )
            if tp.vector_store is not None
            else []
        )

        company_vel = None
        if body.company:
            target = body.company.strip().lower()
            company_vel = next(
                (
                    row
                    for row in tp.company_velocity.get("companies", [])
                    if target in str(row.get("company_raw", "")).lower()
                ),
                None,
            )

        return GhostAnalyzeResponse(
            staleness_score=scored["staleness_score"],
            staleness_band=scored["staleness_band"],
            word_count=scored["word_count"],
            reasons=scored["reasons"],
            extracted_skills=extracted,
            seen_before_count=len(history_matches),
            history_matches=history_matches,
            company_velocity=company_vel,
            methodology_note=METHODOLOGY_NOTE,
        )

    return router
