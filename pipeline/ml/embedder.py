"""Incremental job embedding builder using FastEmbed (BAAI/bge-small-en-v1.5).

Computes 384-dimensional L2-normalized semantic vectors only for unseen
``content_hash`` values, reusing cached vectors across daily runs, and writes
``data/artifacts/job_embeddings.parquet`` + ``data/artifacts/rag_snippets.parquet``.
"""

from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Any, Protocol

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384
MAX_EMBED_DESC_CHARS = 900
MAX_DESC_CHARS = 1500


class EmbeddingBackend(Protocol):
    """Minimal protocol satisfied by fastembed.TextEmbedding and test doubles."""

    def embed(self, documents: list[str], batch_size: int = 64) -> Any:
        """Yield 1D embedding arrays matching the order of ``documents``."""


def get_embedding_backend(model_name: str = EMBEDDING_MODEL_NAME) -> EmbeddingBackend:
    """Load FastEmbed ONNX CPU model cleanly without PyTorch."""
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=model_name)


def _clean_text(raw: str | None) -> str:
    return " ".join(html.unescape(raw or "").replace("\xa0", " ").split())


def build_embedding_document(
    title_raw: str | None,
    skills: list[str] | tuple[str, ...],
    description_text: str | None,
    *,
    max_desc_chars: int = MAX_EMBED_DESC_CHARS,
) -> str:
    """Format concise job document string combining title, extracted skills, and JD snippet."""
    title = (title_raw or "").strip()
    skills_str = ", ".join(skills) if skills else "General Software Engineering"
    desc = _clean_text(description_text)[:max_desc_chars]
    return f"Role: {title}\nCore Skills: {skills_str}\nSummary: {desc}".strip()


def build_resume_query(
    resume_text: str,
    extracted_skills: list[str] | tuple[str, ...],
    *,
    max_chars: int = 1600,
) -> str:
    """Format a candidate resume symmetrically with job documents for dense retrieval."""
    cleaned = _clean_text(resume_text)
    headline = " | ".join(line.strip() for line in resume_text.splitlines()[:3] if line.strip())
    skills_str = (
        ", ".join(extracted_skills) if extracted_skills else "General Software Engineering"
    )
    return (
        f"Role: {headline[:180]}\nCore Skills: {skills_str}\nSummary: {cleaned[:max_chars]}"
    ).strip()


def normalize_vectors(vectors: np.ndarray) -> np.ndarray:
    """Return float32 L2-normalized vectors safely."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.size == 0:
        return arr.reshape(0, EMBEDDING_DIM)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    return (arr / norms).astype(np.float32, copy=False)


def load_cached_embeddings(embeddings_path: Path) -> dict[str, np.ndarray]:
    """Load cached content_hash -> float32[384] map from disk if present."""
    if not embeddings_path.exists():
        return {}
    table = pq.read_table(embeddings_path)
    hashes = table.column("content_hash").to_pylist()
    vectors = table.column("embedding").to_pylist()
    cached: dict[str, np.ndarray] = {}
    for chash, vec in zip(hashes, vectors, strict=True):
        if chash and vec and len(vec) == EMBEDDING_DIM:
            cached[str(chash)] = np.asarray(vec, dtype=np.float32)
    return cached


def sync_embeddings_incremental(
    df_jobs: pd.DataFrame,
    *,
    artifacts_dir: Path,
    backend: EmbeddingBackend | None = None,
    score_map: dict[tuple[str, str], int] | None = None,
    batch_size: int = 32,
) -> dict[str, Any]:
    """Embed only unseen content_hash rows and write embeddings + RAG snippets Parquets."""
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    embeddings_path = artifacts_dir / "job_embeddings.parquet"
    snippets_path = artifacts_dir / "rag_snippets.parquet"

    if df_jobs.empty:
        empty_emb = pa.table(
            {
                "content_hash": pa.array([], type=pa.string()),
                "embedding": pa.array([], type=pa.list_(pa.float32(), EMBEDDING_DIM)),
            }
        )
        pq.write_table(empty_emb, embeddings_path, compression="zstd")
        df_jobs.to_parquet(snippets_path, index=False)
        return {"total_open_jobs": 0, "unique_hashes": 0, "newly_embedded": 0, "cached_reused": 0}

    df = df_jobs.copy()
    df["content_hash"] = df["content_hash"].fillna("").astype(str)
    df = df[df["content_hash"] != ""].reset_index(drop=True)

    # Deduplicate by content_hash for vector computation (many jobs share identical normalized JDs).
    unique_hash_rows: dict[str, tuple[str, list[str], str]] = {}
    for row in df.itertuples(index=False):
        chash = str(row.content_hash)
        if chash not in unique_hash_rows:
            skills_val = getattr(row, "skills", None)
            skills_list = (
                [str(s) for s in skills_val]
                if isinstance(skills_val, (list, tuple, np.ndarray))
                else []
            )
            unique_hash_rows[chash] = (
                str(row.title_raw or ""),
                skills_list,
                str(getattr(row, "description_text", "") or ""),
            )

    cached = load_cached_embeddings(embeddings_path)
    missing_hashes = [chash for chash in unique_hash_rows if chash not in cached]
    reused_count = len(unique_hash_rows) - len(missing_hashes)

    if missing_hashes:
        embedder = backend or get_embedding_backend()
        docs = [build_embedding_document(*unique_hash_rows[chash]) for chash in missing_hashes]
        # Length-sort minimizes ONNX sequence padding overhead while preserving order.
        order = sorted(range(len(docs)), key=lambda idx: len(docs[idx]))
        sorted_docs = [docs[idx] for idx in order]
        raw_vecs_list: list[np.ndarray] = []
        chunk_size = 512
        for start in range(0, len(sorted_docs), chunk_size):
            chunk = sorted_docs[start : start + chunk_size]
            raw_vecs_list.extend(embedder.embed(chunk, batch_size=batch_size))
            logger.info(
                "Embedded %d / %d unseen job hashes",
                min(start + chunk_size, len(sorted_docs)),
                len(sorted_docs),
            )
        norm_vecs_sorted = normalize_vectors(np.vstack(raw_vecs_list))
        for sorted_pos, orig_idx in enumerate(order):
            cached[missing_hashes[orig_idx]] = norm_vecs_sorted[sorted_pos]

    active_hashes = list(unique_hash_rows.keys())
    active_vecs = [cached[chash].tolist() for chash in active_hashes]
    emb_table = pa.table(
        {
            "content_hash": pa.array(active_hashes, type=pa.string()),
            "embedding": pa.array(active_vecs, type=pa.list_(pa.float32(), EMBEDDING_DIM)),
        }
    )
    pq.write_table(emb_table, embeddings_path, compression="zstd")

    scores = score_map or {}
    snippet_rows: list[dict[str, Any]] = []
    for row in df.itertuples(index=False):
        key = (str(row.source), str(row.source_job_id))
        skills_val = getattr(row, "skills", None)
        skills_list = (
            [str(s) for s in skills_val]
            if isinstance(skills_val, (list, tuple, np.ndarray))
            else []
        )
        desc_clean = _clean_text(str(getattr(row, "description_text", "") or ""))[:MAX_DESC_CHARS]
        snippet_rows.append(
            {
                "source": key[0],
                "source_job_id": key[1],
                "content_hash": str(row.content_hash),
                "company_raw": str(row.company_raw),
                "company_domain": str(row.company_domain or ""),
                "title_raw": str(row.title_raw),
                "role_family": str(row.role_family),
                "seniority": str(row.seniority),
                "region": str(row.region),
                "country": str(row.country or ""),
                "city": str(row.city or ""),
                "work_mode": str(row.work_mode),
                "remote_eligible_india": str(getattr(row, "remote_eligible_india", "") or ""),
                "salary_mid_usd": float(row.salary_mid_usd)
                if pd.notna(row.salary_mid_usd)
                else None,
                "salary_mid_inr": float(row.salary_mid_inr)
                if pd.notna(row.salary_mid_inr)
                else None,
                "days_open": int(getattr(row, "days_open", 0) or 0),
                "repost_count": int(getattr(row, "repost_count", 0) or 0),
                "staleness_score": int(scores.get(key, 0)),
                "skills": skills_list,
                "apply_url": str(row.apply_url or ""),
                "snippet_text": desc_clean,
            }
        )

    snippets_schema = pa.schema(
        [
            ("source", pa.string()),
            ("source_job_id", pa.string()),
            ("content_hash", pa.string()),
            ("company_raw", pa.string()),
            ("company_domain", pa.string()),
            ("title_raw", pa.string()),
            ("role_family", pa.string()),
            ("seniority", pa.string()),
            ("region", pa.string()),
            ("country", pa.string()),
            ("city", pa.string()),
            ("work_mode", pa.string()),
            ("remote_eligible_india", pa.string()),
            ("salary_mid_usd", pa.float64()),
            ("salary_mid_inr", pa.float64()),
            ("days_open", pa.int32()),
            ("repost_count", pa.int32()),
            ("staleness_score", pa.int32()),
            ("skills", pa.list_(pa.string())),
            ("apply_url", pa.string()),
            ("snippet_text", pa.string()),
        ]
    )
    pq.write_table(
        pa.Table.from_pylist(snippet_rows, schema=snippets_schema),
        snippets_path,
        compression="zstd",
    )

    logger.info(
        "Embeddings synced: %d open jobs (%d unique hashes: %d cached, %d newly embedded)",
        len(snippet_rows),
        len(active_hashes),
        reused_count,
        len(missing_hashes),
    )
    return {
        "model": EMBEDDING_MODEL_NAME,
        "dimension": EMBEDDING_DIM,
        "total_open_jobs": len(snippet_rows),
        "unique_hashes": len(active_hashes),
        "cached_reused": reused_count,
        "newly_embedded": len(missing_hashes),
        "embeddings_path": str(embeddings_path),
        "snippets_path": str(snippets_path),
    }


def run_embedder(
    *,
    settings: Settings | None = None,
    score_map: dict[tuple[str, str], int] | None = None,
    backend: EmbeddingBackend | None = None,
) -> dict[str, Any]:
    """Query open DuckDB jobs + extracted skills + JDs and sync embeddings incrementally."""
    cfg = settings or get_settings()
    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        df_jobs = con.execute(
            """
            WITH skill_lists AS (
                SELECT
                    source,
                    source_job_id,
                    LIST(canonical_skill ORDER BY canonical_skill) AS skills
                FROM main.int_job_skills
                GROUP BY source, source_job_id
            )
            SELECT
                j.source,
                j.source_job_id,
                j.content_hash,
                j.company_raw,
                j.company_domain,
                j.title_raw,
                j.role_family,
                j.seniority,
                j.region,
                j.country,
                j.city,
                j.work_mode,
                j.remote_eligible_india,
                s.salary_mid_usd,
                s.salary_mid_inr,
                j.days_open,
                j.repost_count,
                COALESCE(k.skills, CAST([] AS VARCHAR[])) AS skills,
                j.apply_url,
                d.description_text
            FROM main.int_deduped_jobs AS j
            LEFT JOIN main.int_salaries_fx AS s
                ON j.source = s.source
                AND j.source_job_id = s.source_job_id
            LEFT JOIN skill_lists AS k
                ON j.source = k.source
                AND j.source_job_id = k.source_job_id
            LEFT JOIN main.int_job_descriptions AS d
                ON j.content_hash = d.content_hash
            WHERE j.is_open = true
            """
        ).df()
    finally:
        con.close()

    return sync_embeddings_incremental(
        df_jobs,
        artifacts_dir=cfg.artifacts_dir,
        backend=backend,
        score_map=score_map,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    summary = run_embedder()
    print(summary)
