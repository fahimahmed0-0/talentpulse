"""Typed Pydantic request and response schemas for TalentPulse API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health check payload returned by GET /api/health."""

    status: str
    artifact_date: str | None
    loaded_jobs: int
    loaded_embeddings: int
    salary_model_loaded: bool
    chosen_salary_model: str | None
    llm_configured: bool
    llm_model: str | None = None


class MarketSummaryResponse(BaseModel):
    """Aggregate KPI snapshot, sync metadata, and top skills."""

    run_date: str | None
    ingested_at: str | None
    history_start_date: str | None
    total_open_target_jobs: int
    fx: dict[str, Any] | None = None
    attributions: list[dict[str, str]] = Field(default_factory=list)
    sources: dict[str, Any] = Field(default_factory=dict)
    kpis: list[dict[str, Any]] = Field(default_factory=list)
    daily_series: list[dict[str, Any]] = Field(default_factory=list)
    top_skills: list[dict[str, Any]] = Field(default_factory=list)


class JobListingItem(BaseModel):
    """Derived job item (never contains raw JD description text)."""

    source: str
    source_job_id: str
    company_raw: str
    company_domain: str
    title_raw: str
    role_family: str
    seniority: str
    region: str
    country: str | None = None
    city: str | None = None
    work_mode: str
    remote_eligible_india: str
    salary_mid_usd: float | None = None
    salary_mid_inr: float | None = None
    salary_currency_orig: str | None = None
    skills: list[str] = Field(default_factory=list)
    days_open: int = 0
    repost_count: int = 0
    staleness_score: int = 0
    apply_url: str


class JobsSearchResponse(BaseModel):
    """Paginated job search response returned by GET /api/market/jobs."""

    total: int
    limit: int
    offset: int
    items: list[JobListingItem]


class SalarySimulateRequest(BaseModel):
    """Input payload for POST /api/salary/simulate."""

    role_family: str = Field(..., min_length=2, max_length=60)
    seniority: str = Field(..., min_length=2, max_length=40)
    region: str = Field(..., min_length=2, max_length=40)
    work_mode: str = Field(..., min_length=2, max_length=30)
    skills: list[str] = Field(default_factory=list, max_length=30)


class SkillAssociationOut(BaseModel):
    """Controlled association contribution for one skill."""

    canonical_skill: str
    association_pct: float


class SalarySimulateResponse(BaseModel):
    """Predicted USD and INR salary ranges plus honest sample-size context."""

    point_estimate_usd: float
    low_estimate_usd: float
    high_estimate_usd: float
    point_estimate_inr: float | None = None
    low_estimate_inr: float | None = None
    high_estimate_inr: float | None = None
    inr_per_usd: float | None = None
    chosen_model: str
    cv_rmse_log: float
    n_training_rows: int
    segment_n_salaries: int | None = None
    region_n_salaries: int | None = None
    is_region_extrapolated: bool = False
    matched_skills: list[str] = Field(default_factory=list)
    matched_skill_associations: list[SkillAssociationOut] = Field(default_factory=list)
    sample_size_note: str
    disclaimer: str


class GhostAnalyzeRequest(BaseModel):
    """Input payload for POST /api/ghost/analyze."""

    title: str = Field(..., min_length=2, max_length=200)
    company: str | None = Field(default=None, max_length=120)
    description: str = Field(..., min_length=10, max_length=25_000)
    salary_disclosed: bool = False
    days_open: int = Field(default=0, ge=0, le=3650)
    repost_count: int = Field(default=0, ge=0, le=100)
    edit_count: int = Field(default=0, ge=0, le=100)


class HistoryMatchOut(BaseModel):
    """Observed posting match in active history for 'seen before?' lookup."""

    source: str
    source_job_id: str
    company_raw: str
    title_raw: str
    region: str
    days_open: int
    repost_count: int
    staleness_score: int
    apply_url: str


class GhostAnalyzeResponse(BaseModel):
    """Posting staleness & specificity analysis response."""

    staleness_score: int
    staleness_band: str
    word_count: int
    reasons: list[str]
    extracted_skills: list[str]
    seen_before_count: int
    history_matches: list[HistoryMatchOut] = Field(default_factory=list)
    company_velocity: dict[str, Any] | None = None
    methodology_note: str


class MatchedJobOut(BaseModel):
    """Ranked job recommendation returned by /api/resume/match & copilot."""

    source: str
    source_job_id: str
    company_raw: str
    title_raw: str
    role_family: str
    seniority: str
    region: str
    work_mode: str
    salary_mid_usd: float | None = None
    salary_mid_inr: float | None = None
    staleness_score: int = 0
    apply_url: str
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    snippet_preview: str
    rrf_score: float
    dense_similarity: float


class SkillGapOut(BaseModel):
    """High-demand market skill missing from the candidate's resume."""

    canonical_skill: str
    skill_category: str
    open_jobs: int
    market_share_pct: float
    association_pct: float | None = None


class ResumeMatchResponse(BaseModel):
    """Structured resume-to-market match payload (never echoes raw PII)."""

    redaction_counts: dict[str, int]
    redacted_text: str | None = None
    extracted_skills: list[str]
    target_role_family: str | None = None
    matched_jobs: list[MatchedJobOut]
    skill_gaps: list[SkillGapOut]


class CopilotStreamRequest(BaseModel):
    """Input payload for POST /api/copilot/stream SSE career Q&A."""

    resume_text: str | None = Field(default=None, max_length=30_000)
    demo_persona: str | None = Field(default=None, max_length=60)
    question: str = Field(
        default=(
            "Which roles fit my profile best, what top skills am I missing, "
            "and what should I prioritize next?"
        ),
        min_length=3,
        max_length=1500,
    )
    region: str | None = Field(default=None, max_length=30)
    role_family: str | None = Field(default=None, max_length=50)
    work_mode: str | None = Field(default=None, max_length=30)
    seniority: str | None = Field(default=None, max_length=60)
    top_k: int = Field(default=6, ge=1, le=15)
