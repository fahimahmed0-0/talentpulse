"""What-if salary simulation endpoint backed by the trained GroupKFold model bundle."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from slowapi import Limiter

from app.schemas import SalarySimulateRequest, SalarySimulateResponse
from config.settings import Settings
from pipeline.ml.salary_model import predict_salary_whatif


def build_salary_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create POST /api/salary/simulate route."""
    router = APIRouter(prefix="/api/salary", tags=["salary"])

    @router.post("/simulate", response_model=SalarySimulateResponse)
    @limiter.limit(settings.RATE_LIMIT_DEFAULT)
    def simulate_salary(
        request: Request,
        body: SalarySimulateRequest,
    ) -> SalarySimulateResponse:
        tp = request.app.state.tp
        if tp.salary_bundle is None:
            raise HTTPException(
                status_code=503,
                detail="Salary model bundle not loaded; run pipeline.ml.salary_model first.",
            )

        prediction = predict_salary_whatif(
            tp.salary_bundle,
            role_family=body.role_family,
            seniority=body.seniority,
            region=body.region,
            work_mode=body.work_mode,
            skills=body.skills,
        )

        fx_rate = (tp.sync_meta.get("fx") or {}).get("inr_per_usd")
        point_inr = low_inr = high_inr = None
        if isinstance(fx_rate, (int, float)) and fx_rate > 0:
            point_inr = round(prediction["point_estimate_usd"] * float(fx_rate), 2)
            low_inr = round(prediction["low_estimate_usd"] * float(fx_rate), 2)
            high_inr = round(prediction["high_estimate_usd"] * float(fx_rate), 2)

        # Look up disclosed sample size for the requested role_family & region cleanly
        baselines = tp.salary_meta.get("segment_baselines", {})
        role_n = next(
            (
                int(row["n_salaries"])
                for row in baselines.get("role_family", [])
                if row["segment"] == body.role_family
            ),
            None,
        )
        region_n = next(
            (
                int(row["n_salaries"])
                for row in baselines.get("region", [])
                if row["segment"] == body.region
            ),
            None,
        )
        segment_n = (
            min(x for x in (role_n, region_n) if x is not None) if (role_n or region_n) else None
        )

        sample_note = (
            f"Trained on {prediction['n_training_rows']} disclosed USD-normalized postings "
            f"(out-of-fold CV RMSE_log={prediction['cv_rmse_log']})."
        )
        if body.region == "India" and (region_n or 0) < tp.settings.MIN_SEGMENT_N:
            sample_note += (
                f" India salary disclosure sample is small (n={region_n or 0} < "
                f"{tp.settings.MIN_SEGMENT_N}); USD global associations heavily inform estimate."
            )

        return SalarySimulateResponse(
            point_estimate_usd=prediction["point_estimate_usd"],
            low_estimate_usd=prediction["low_estimate_usd"],
            high_estimate_usd=prediction["high_estimate_usd"],
            point_estimate_inr=point_inr,
            low_estimate_inr=low_inr,
            high_estimate_inr=high_inr,
            inr_per_usd=float(fx_rate) if fx_rate else None,
            chosen_model=prediction["chosen_model"],
            cv_rmse_log=prediction["cv_rmse_log"],
            n_training_rows=prediction["n_training_rows"],
            segment_n_salaries=segment_n,
            matched_skills=prediction["matched_skills"],
            matched_skill_associations=prediction["matched_skill_associations"],
            sample_size_note=sample_note,
            disclaimer=prediction["disclaimer"],
        )

    return router
