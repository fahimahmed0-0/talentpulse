"""Privacy-first resume matching and SSE career copilot routes."""

from __future__ import annotations

import io
import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from slowapi import Limiter

from app.schemas import CopilotStreamRequest, ResumeMatchResponse
from app.services.intelligence import run_resume_matching
from app.services.pii_redactor import redact_pii
from app.state import AppState
from config.settings import Settings

_PERSONA_SLUG_RE = re.compile(r"^[a-z0-9_]{2,40}$")


def _load_demo_persona(demo_dir: Path, slug: str) -> str:
    if not _PERSONA_SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=400, detail="Invalid demo_persona identifier.")
    target = (demo_dir / f"{slug}.txt").resolve()
    if not target.is_relative_to(demo_dir.resolve()) or not target.exists():
        raise HTTPException(status_code=404, detail=f"Demo persona '{slug}' not found.")
    return target.read_text(encoding="utf-8")


async def _extract_pdf_text_in_memory(
    upload: UploadFile,
    *,
    max_bytes: int,
    max_pages: int,
) -> str:
    filename = (upload.filename or "").lower()
    ctype = (upload.content_type or "").lower()
    if filename and not filename.endswith(".pdf") and "pdf" not in ctype:
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    raw = await upload.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded PDF exceeds max limit ({max_bytes // 1024} KB).",
        )
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")

    try:
        reader = PdfReader(io.BytesIO(raw))
    except (PdfReadError, Exception) as exc:
        raise HTTPException(status_code=400, detail="Unable to parse PDF content.") from exc

    if len(reader.pages) > max_pages:
        raise HTTPException(
            status_code=400,
            detail=f"PDF exceeds maximum allowed {max_pages} pages.",
        )

    extracted = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if len(extracted) < 20:
        raise HTTPException(
            status_code=400,
            detail="PDF contained too little extractable text.",
        )
    return extracted


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def build_copilot_router(limiter: Limiter, settings: Settings) -> APIRouter:
    """Create /api/resume/match and /api/copilot/stream routes."""
    router = APIRouter(prefix="/api", tags=["copilot"])

    @router.post("/resume/match", response_model=ResumeMatchResponse)
    @limiter.limit(settings.RATE_LIMIT_HEAVY)
    async def match_resume(
        request: Request,
        file: Annotated[UploadFile | None, File()] = None,
        resume_text: Annotated[str | None, Form()] = None,
        demo_persona: Annotated[str | None, Form()] = None,
        region: Annotated[str | None, Form()] = None,
        role_family: Annotated[str | None, Form()] = None,
        work_mode: Annotated[str | None, Form()] = None,
        seniority: Annotated[str | None, Form()] = None,
        top_k: Annotated[int, Form()] = 8,
    ) -> ResumeMatchResponse:
        tp: AppState = request.app.state.tp
        content_type = (request.headers.get("content-type") or "").lower()

        if "application/json" in content_type:
            try:
                payload = await request.json()
            except Exception as exc:
                raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
            resume_text = payload.get("resume_text")
            demo_persona = payload.get("demo_persona")
            region = payload.get("region")
            role_family = payload.get("role_family")
            work_mode = payload.get("work_mode")
            seniority = payload.get("seniority")
            top_k = int(payload.get("top_k") or 8)

        top_k = max(1, min(15, top_k))

        if file is not None:
            raw_text = await _extract_pdf_text_in_memory(
                file,
                max_bytes=tp.settings.MAX_BODY_BYTES,
                max_pages=tp.settings.MAX_PDF_PAGES,
            )
        elif demo_persona:
            raw_text = _load_demo_persona(tp.demo_dir, demo_persona)
        elif resume_text and len(resume_text.strip()) >= 20:
            raw_text = resume_text[:30_000]
        else:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Provide a PDF file, demo_persona, or at least 20 characters of resume_text."
                ),
            )

        redaction, skills, target_role, matches, gaps = run_resume_matching(
            tp=tp,
            raw_text=raw_text,
            region=region,
            role_family=role_family,
            work_mode=work_mode,
            seniority=seniority,
            top_k=top_k,
        )
        return ResumeMatchResponse(
            redaction_counts=redaction.counts,
            redacted_text=redaction.redacted_text,
            extracted_skills=skills,
            target_role_family=target_role,
            matched_jobs=matches,
            skill_gaps=gaps,
        )

    @router.post("/copilot/stream")
    @limiter.limit(settings.RATE_LIMIT_HEAVY)
    async def stream_copilot(
        request: Request,
        body: CopilotStreamRequest,
    ) -> StreamingResponse:
        tp: AppState = request.app.state.tp

        if body.demo_persona:
            raw_text = _load_demo_persona(tp.demo_dir, body.demo_persona)
        elif body.resume_text and len(body.resume_text.strip()) >= 20:
            raw_text = body.resume_text
        else:
            raise HTTPException(
                status_code=400,
                detail="Provide resume_text (min 20 chars) or demo_persona.",
            )

        redaction, skills, target_role, matches, gaps = run_resume_matching(
            tp=tp,
            raw_text=raw_text,
            region=body.region,
            role_family=body.role_family,
            work_mode=body.work_mode,
            seniority=body.seniority,
            top_k=body.top_k,
        )
        clean_question = redact_pii(
            body.question,
            extra_names=redaction.detected_names,
        ).redacted_text

        async def event_generator() -> AsyncIterator[str]:
            yield _format_sse(
                "context",
                {
                    "redaction_counts": redaction.counts,
                    "extracted_skills": skills,
                    "target_role_family": target_role,
                    "matched_jobs": matches,
                    "skill_gaps": gaps,
                },
            )
            if tp.llm_client is not None:
                async for token in tp.llm_client.stream_advice(
                    redacted_resume=redaction.redacted_text,
                    question=clean_question,
                    extracted_skills=skills,
                    matched_jobs=matches,
                    skill_gaps=gaps,
                ):
                    yield _format_sse("token", {"delta": token})
            yield _format_sse("done", {"status": "complete"})

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return router
