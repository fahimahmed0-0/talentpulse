"""Integration tests for FastAPI backend endpoints, rate limits, PII safety, and SSE."""

from __future__ import annotations

import io
import json
import math
from pathlib import Path
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from app.main import create_app
from app.state import load_app_state
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from config.settings import Settings
from pipeline.ml.embedder import EMBEDDING_DIM
from pipeline.ml.salary_model import train_and_evaluate_salary_model


class _OfflineEmbedder:
    """Deterministic lightweight embedder avoiding network downloads during API tests."""

    def embed(self, documents: list[str], batch_size: int = 32):
        keywords = ("python", "pytorch", "llm", "fastapi", "kubernetes", "react", "typescript")
        for doc in documents:
            low = doc.lower()
            vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
            for idx, kw in enumerate(keywords):
                if kw in low:
                    vec[idx] = 2.0
            for idx, ch in enumerate(low[:40]):
                vec[(idx + ord(ch)) % EMBEDDING_DIM] += 0.25
            norm = float(np.linalg.norm(vec)) or 1.0
            yield (vec / norm).astype(np.float32)


def _make_minimal_pdf_with_text(text: str) -> bytes:
    """Generate a tiny valid 1-page PDF 1.4 byte payload with extractable text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        (
            f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\n"
        ),
    ]
    buf = io.BytesIO(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return buf.getvalue()


def _setup_api_fixture_env(
    tmp_path: Path,
    *,
    rate_limit_default: str = "60/minute",
    rate_limit_heavy: str = "20/minute",
    max_body_bytes: int = 2_097_152,
    llm_api_key: str | None = None,
) -> tuple[Settings, _OfflineEmbedder]:
    data_dir = tmp_path / "data"
    public_dir = tmp_path / "public" / "data"
    demo_dir = tmp_path / "public" / "demo"
    artifacts_dir = data_dir / "artifacts"
    public_dir.mkdir(parents=True)
    demo_dir.mkdir(parents=True)
    artifacts_dir.mkdir(parents=True)

    # Demo persona for 1-click demo tests
    (demo_dir / "ai_ml_engineer.txt").write_text(
        "Aarav Demo\nSenior AI/ML Engineer | Bengaluru\n"
        "Skills: Python, PyTorch, LLMs, FastAPI, Kubernetes.",
        encoding="utf-8",
    )

    # Public Gold JSON fixtures
    (public_dir / "sync_meta.json").write_text(
        json.dumps(
            {
                "run_date": "2026-12-09",
                "ingested_at": "2026-12-09T10:00:00+00:00",
                "history_start_date": "2026-12-08",
                "total_open_target_jobs": 2,
                "fx": {"source": "frankfurter", "date": "2026-12-08", "inr_per_usd": 92.5},
                "attributions": [{"name": "Himalayas", "url": "https://himalayas.app"}],
                "sources": {"ashby": {"status": "ok", "row_count": 2, "error_count": 0}},
            }
        ),
        encoding="utf-8",
    )
    (public_dir / "mart_market_pulse.json").write_text(
        json.dumps(
            {
                "kpis": [{"segment": "All", "open_jobs": 2, "n_salaries": 2}],
                "daily_series": [{"metric_date": "2026-12-09", "open_jobs": 2}],
            }
        ),
        encoding="utf-8",
    )
    (public_dir / "mart_skill_demand.json").write_text(
        json.dumps(
            {
                "total_open_jobs": 100,
                "skills": [
                    {
                        "canonical_skill": "Kubernetes",
                        "skill_category": "Cloud & DevOps",
                        "job_count": 40,
                        "share_pct": 0.4,
                        "ai_ml_jobs": 25,
                    },
                    {
                        "canonical_skill": "Python",
                        "skill_category": "Languages",
                        "job_count": 80,
                        "share_pct": 0.8,
                        "ai_ml_jobs": 45,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (public_dir / "mart_company_velocity.json").write_text(
        json.dumps(
            {
                "companies": [
                    {
                        "company_raw": "VectorAI",
                        "company_domain": "vectorai.io",
                        "open_roles": 5,
                        "avg_days_open": 42.0,
                        "repost_rate": 0.2,
                        "avg_staleness_score": 44.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    # Synthetic salary model artifact
    rng = np.random.default_rng(7)
    companies = [f"co{i}.example" for i in range(10)]
    sal_jobs = []
    sal_skills = []
    for idx in range(60):
        co = companies[idx % 10]
        is_ai = idx % 2 == 0
        jid = f"j-{idx}"
        sal_jobs.append(
            {
                "source": "ashby",
                "source_job_id": jid,
                "company_raw": co,
                "company_domain": co,
                "role_family": "AI / ML" if is_ai else "SWE / Full-Stack",
                "seniority": "Senior",
                "region": "Global",
                "work_mode": "remote",
                "salary_mid_usd": float(
                    (185_000 if is_ai else 150_000) * math.exp(rng.normal(0, 0.05))
                ),
            }
        )
        for sk, cat in [
            ("Python", "Languages"),
            ("PyTorch" if is_ai else "React", "AI / ML & LLM"),
        ]:
            sal_skills.append(
                {
                    "source": "ashby",
                    "source_job_id": jid,
                    "canonical_skill": sk,
                    "skill_category": cat,
                }
            )

    sal_json, sal_bundle = train_and_evaluate_salary_model(
        pd.DataFrame(sal_jobs),
        pd.DataFrame(sal_skills),
        min_skill_count=3,
        min_segment_n=5,
        n_splits=3,
    )
    (public_dir / "salary_model.json").write_text(json.dumps(sal_json), encoding="utf-8")
    joblib.dump(sal_bundle, artifacts_dir / "salary_model.joblib")

    # Snippets, jobs.parquet & embeddings
    embedder = _OfflineEmbedder()
    snip_rows = [
        {
            "source": "ashby",
            "source_job_id": "ml-1",
            "content_hash": "h-ml-1",
            "company_raw": "VectorAI",
            "company_domain": "vectorai.io",
            "title_raw": "Senior ML Platform Engineer",
            "role_family": "AI / ML",
            "seniority": "Senior",
            "region": "Global",
            "country": "United States",
            "city": "Remote",
            "work_mode": "remote",
            "remote_eligible_india": "true",
            "salary_mid_usd": 210000.0,
            "salary_mid_inr": 19425000.0,
            "days_open": 10,
            "repost_count": 0,
            "staleness_score": 8,
            "skills": ["Python", "PyTorch", "LLMs", "FastAPI", "Kubernetes"],
            "apply_url": "https://jobs.ashbyhq.com/vectorai/ml-1",
            "snippet_text": "Deploy low-latency PyTorch and LLM FastAPI services on Kubernetes.",
        },
        {
            "source": "greenhouse",
            "source_job_id": "fe-1",
            "content_hash": "h-fe-1",
            "company_raw": "PixelLabs",
            "company_domain": "pixellabs.io",
            "title_raw": "Frontend Engineer",
            "role_family": "SWE / Full-Stack",
            "seniority": "Mid / SDE-2",
            "region": "India",
            "country": "India",
            "city": "Bengaluru",
            "work_mode": "hybrid",
            "remote_eligible_india": "false",
            "salary_mid_usd": None,
            "salary_mid_inr": None,
            "days_open": 5,
            "repost_count": 0,
            "staleness_score": 14,
            "skills": ["React", "TypeScript"],
            "apply_url": "https://boards.greenhouse.io/pixellabs/jobs/fe-1",
            "snippet_text": "Build TypeScript and React design systems.",
        },
    ]
    snip_df = pd.DataFrame(snip_rows)
    snip_df.to_parquet(artifacts_dir / "rag_snippets.parquet", index=False)

    jobs_public = snip_df.drop(columns=["content_hash", "snippet_text"]).copy()
    jobs_public["salary_min_usd"] = jobs_public["salary_mid_usd"]
    jobs_public["salary_max_usd"] = jobs_public["salary_mid_usd"]
    jobs_public["salary_currency_orig"] = "USD"
    jobs_public.to_parquet(public_dir / "jobs.parquet", index=False)

    docs = [
        f"Role: {r['title_raw']} Skills: {','.join(r['skills'])} {r['snippet_text']}"
        for r in snip_rows
    ]
    vecs = list(embedder.embed(docs))
    pq.write_table(
        pa.table(
            {
                "content_hash": pa.array([r["content_hash"] for r in snip_rows], type=pa.string()),
                "embedding": pa.array(
                    [v.tolist() for v in vecs], type=pa.list_(pa.float32(), EMBEDDING_DIM)
                ),
            }
        ),
        artifacts_dir / "job_embeddings.parquet",
    )

    cfg = Settings(
        DATA_DIR=data_dir,
        PUBLIC_DATA_DIR=public_dir,
        RATE_LIMIT_DEFAULT=rate_limit_default,
        RATE_LIMIT_HEAVY=rate_limit_heavy,
        MAX_BODY_BYTES=max_body_bytes,
        LLM_API_KEY=llm_api_key,
        _env_file=tmp_path / "none.env",
    )
    return cfg, embedder


def _parse_sse_events(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        evt_name = "message"
        data_raw = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                evt_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_raw = line.split(":", 1)[1].strip()
        events.append((evt_name, json.loads(data_raw)))
    return events


def test_all_api_endpoints_and_pdf_and_no_key_sse(tmp_path: Path) -> None:
    """Verify all API routes, PDF matching limits, and template SSE fallback."""
    cfg, embedder = _setup_api_fixture_env(tmp_path)
    state = load_app_state(cfg, embedding_backend=embedder)
    app = create_app(settings=cfg, app_state=state)

    with TestClient(app) as client:
        # 1. /api/health & /api/market/summary & /api/market/jobs
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["artifact_date"] == "2026-12-09"
        assert h.json()["loaded_jobs"] == 2
        assert h.json()["llm_configured"] is False

        m = client.get("/api/market/summary")
        assert m.status_code == 200
        assert m.json()["total_open_target_jobs"] == 2
        assert m.json()["attributions"][0]["name"] == "Himalayas"

        j = client.get("/api/market/jobs", params={"region": "Global", "skill": "PyTorch"})
        assert j.status_code == 200
        assert j.json()["total"] == 1
        assert j.json()["items"][0]["company_raw"] == "VectorAI"

        # 2. /api/salary/simulate
        sim = client.post(
            "/api/salary/simulate",
            json={
                "role_family": "AI / ML",
                "seniority": "Senior",
                "region": "Global",
                "work_mode": "remote",
                "skills": ["Python", "PyTorch"],
            },
        )
        assert sim.status_code == 200
        sim_data = sim.json()
        assert (
            sim_data["low_estimate_usd"]
            < sim_data["point_estimate_usd"]
            < sim_data["high_estimate_usd"]
        )
        assert sim_data["point_estimate_inr"] > sim_data["point_estimate_usd"]
        assert sim_data["is_region_extrapolated"] is False
        assert "not a guaranteed offer" in sim_data["disclaimer"].lower()

        sim_india = client.post(
            "/api/salary/simulate",
            json={
                "role_family": "AI / ML",
                "seniority": "Senior",
                "region": "India",
                "work_mode": "remote",
                "skills": ["Python", "PyTorch"],
            },
        )
        assert sim_india.status_code == 200
        india_data = sim_india.json()
        assert india_data["is_region_extrapolated"] is True
        assert "sparse" in india_data["sample_size_note"].lower()

        # 3. /api/ghost/analyze (with seen-before lookup)
        ghost = client.post(
            "/api/ghost/analyze",
            json={
                "title": "Senior ML Platform Engineer",
                "company": "VectorAI",
                "description": "Fast-paced team.",
                "salary_disclosed": False,
                "days_open": 45,
                "repost_count": 1,
            },
        )
        assert ghost.status_code == 200
        g_data = ghost.json()
        assert g_data["staleness_score"] >= 35
        assert g_data["seen_before_count"] >= 1
        assert g_data["company_velocity"]["company_raw"] == "VectorAI"

        # 4. /api/resume/match with raw PII + demo persona + valid PDF + too-many-pages PDF
        match_pii = client.post(
            "/api/resume/match",
            json={
                "resume_text": (
                    "Kiran Rao\nkiran.rao@mail.com | +91-9876543210\n"
                    "Senior ML Engineer building Python, PyTorch, LLMs, and FastAPI services."
                ),
                "top_k": 2,
            },
        )
        assert match_pii.status_code == 200
        m_data = match_pii.json()
        assert m_data["redaction_counts"]["email"] == 1
        assert m_data["redaction_counts"]["phone"] == 1
        assert m_data["redaction_counts"]["name"] >= 1
        assert "Kiran Rao" not in json.dumps(m_data)
        assert "PyTorch" in m_data["extracted_skills"]
        assert m_data["matched_jobs"][0]["source_job_id"] == "ml-1"
        assert any(g["canonical_skill"] == "Kubernetes" for g in m_data["skill_gaps"])

        demo_res = client.post("/api/resume/match", json={"demo_persona": "ai_ml_engineer"})
        assert demo_res.status_code == 200
        assert "Python" in demo_res.json()["extracted_skills"]

        pdf_bytes = _make_minimal_pdf_with_text(
            "Rohan Verma | (+91) 86389 49113 | Experienced AI ML Engineer "
            "proficient in Python, PyTorch, LLMs, FastAPI, and Docker"
        )
        pdf_resp = client.post(
            "/api/resume/match",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
        )
        assert pdf_resp.status_code == 200
        pdf_data = pdf_resp.json()
        assert "PyTorch" in pdf_data["extracted_skills"]
        assert pdf_data["redacted_text"]
        assert "86389" not in pdf_data["redacted_text"]
        assert "Rohan Verma" not in pdf_data["redacted_text"]

        senior_filtered = client.post(
            "/api/resume/match",
            json={"demo_persona": "ai_ml_engineer", "seniority": "Intern,Junior / SDE-1"},
        )
        assert senior_filtered.status_code == 200
        assert senior_filtered.json()["matched_jobs"] == []
        pdf_sse = client.post(
            "/api/copilot/stream",
            json={
                "resume_text": pdf_data["redacted_text"],
                "question": "Which roles fit me best?",
            },
        )
        assert pdf_sse.status_code == 200
        assert _parse_sse_events(pdf_sse.text)[-1] == ("done", {"status": "complete"})

        # Reject 12-page PDF (> 10 page cap)
        writer = PdfWriter()
        for _ in range(12):
            writer.add_blank_page(width=200, height=200)
        long_buf = io.BytesIO()
        writer.write(long_buf)
        too_long = client.post(
            "/api/resume/match",
            files={"file": ("long.pdf", long_buf.getvalue(), "application/pdf")},
        )
        assert too_long.status_code == 400

        # 5. /api/copilot/stream without LLM key (template SSE fallback)
        sse_resp = client.post(
            "/api/copilot/stream",
            json={
                "demo_persona": "ai_ml_engineer",
                "question": "Which roles fit me best?",
            },
        )
        assert sse_resp.status_code == 200
        assert "text/event-stream" in sse_resp.headers["content-type"]
        events = _parse_sse_events(sse_resp.text)
        assert events[0][0] == "context"
        assert any(name == "token" for name, _ in events)
        assert events[-1] == ("done", {"status": "complete"})


def test_copilot_stream_with_mock_llm_sends_only_redacted_text(tmp_path: Path) -> None:
    """Verify configured LLM path streams OpenAI chunks and never receives unredacted PII."""
    captured_messages: list[list[dict[str, str]]] = []

    class _FakeCompletions:
        async def create(self, **kwargs):
            captured_messages.append(kwargs["messages"])

            async def _gen():
                for word in ("Target ", "VectorAI ", "roles."):
                    yield SimpleNamespace(
                        choices=[SimpleNamespace(delta=SimpleNamespace(content=word))]
                    )

            return _gen()

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    cfg, embedder = _setup_api_fixture_env(tmp_path, llm_api_key="test-key")
    state = load_app_state(cfg, embedding_backend=embedder, llm_client=fake_openai)
    app = create_app(settings=cfg, app_state=state)

    with TestClient(app) as client:
        resp = client.post(
            "/api/copilot/stream",
            json={
                "resume_text": (
                    "Meera Nair\nmeera.secret@example.org | +91 98200 11223\n"
                    "https://github.com/meeranair\n"
                    "AI Engineer specializing in Python, PyTorch, LLMs, and FastAPI."
                ),
                "question": "What should Meera Nair focus on?",
            },
        )
        assert resp.status_code == 200
        events = _parse_sse_events(resp.text)
        token_text = "".join(data["delta"] for name, data in events if name == "token")
        assert token_text == "Target VectorAI roles."

    assert len(captured_messages) == 1
    prompt_blob = json.dumps(captured_messages[0])
    assert "Meera Nair" not in prompt_blob
    assert "meera.secret@example.org" not in prompt_blob
    assert "98200" not in prompt_blob
    assert "github.com/meeranair" not in prompt_blob
    assert "[CANDIDATE_NAME]" in prompt_blob
    assert "[EMAIL]" in prompt_blob


def test_open_llm_base_url_enables_client_without_api_key(tmp_path: Path) -> None:
    """Verify local OpenAI-compatible URLs (e.g. Ollama) configure without requiring an API key."""
    from app.services.llm_client import CopilotLLMClient

    local_cfg = Settings(
        DATA_DIR=tmp_path / "data",
        LLM_BASE_URL="http://localhost:11434/v1",
        LLM_MODEL="qwen2.5:7b",
        _env_file=tmp_path / "none.env",
    )
    client = CopilotLLMClient(local_cfg)
    assert client.is_configured is True
    assert client._get_client().api_key == "local-open-llm"


def test_rate_limit_429_and_body_size_cap_413(tmp_path: Path) -> None:
    """Verify per-IP rate limiting returns 429 and oversized requests return 413."""
    cfg, embedder = _setup_api_fixture_env(
        tmp_path,
        rate_limit_default="10/minute",
        rate_limit_heavy="2/minute",
        max_body_bytes=4096,
    )
    state = load_app_state(cfg, embedding_backend=embedder)
    app = create_app(settings=cfg, app_state=state)

    with TestClient(app) as client:
        payload = {"demo_persona": "ai_ml_engineer"}
        assert client.post("/api/resume/match", json=payload).status_code == 200
        assert client.post("/api/resume/match", json=payload).status_code == 200
        third = client.post("/api/resume/match", json=payload)
        assert third.status_code == 429

        oversized = client.post(
            "/api/ghost/analyze",
            json={"title": "SWE", "description": "x" * 5000},
            headers={"Origin": "http://localhost:3000"},
        )
        assert oversized.status_code == 413
        assert oversized.headers.get("access-control-allow-origin") == "http://localhost:3000"
