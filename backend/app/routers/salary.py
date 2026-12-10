"""What-if salary simulation endpoint backed by the trained GroupKFold model bundle."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from slowapi import Limiter

from app.schemas import SalarySimulateRequest, SalarySimulateResponse
from app.services.intelligence import run_salary_simulation
from config.settings import Settings


def build_salary_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create POST /api/salary/simulate route."""
    router = APIRouter(prefix="/api/salary", tags=["salary"])

    @router.post("/simulate", response_model=SalarySimulateResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def simulate_salary(
        request: Request,
        body: SalarySimulateRequest,
    ) -> SalarySimulateResponse:
        try:
            res = run_salary_simulation(
                request.app.state.tp,
                role_family=body.role_family,
                seniority=body.seniority,
                region=body.region,
                work_mode=body.work_mode,
                skills=body.skills,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return SalarySimulateResponse(**res)

    return router
