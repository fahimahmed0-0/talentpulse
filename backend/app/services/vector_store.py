"""Hybrid RAG vector & BM25 store serving in-memory semantic search."""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any

import bm25s
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from pipeline.ml.embedder import (
    EMBEDDING_DIM,
    EmbeddingBackend,
    build_embedding_document,
    build_resume_query,
    get_embedding_backend,
    normalize_vectors,
)


class HybridVectorStore:
    """In-memory normalized dense embeddings + bm25s + Skill-Cosine Hybrid RRF retriever."""

    def __init__(
        self,
        snippets_df: pd.DataFrame,
        embeddings_matrix: np.ndarray,
        *,
        embedding_backend: EmbeddingBackend | None = None,
    ) -> None:
        self.df = snippets_df.reset_index(drop=True)
        self.embeddings = normalize_vectors(embeddings_matrix)
        self._embedder = embedding_backend
        self._embed_lock = threading.Lock()

        self._job_skills: list[set[str]] = [
            {str(s) for s in (row_skills if row_skills is not None else [])}
            for row_skills in self.df["skills"].tolist()
        ]

        docs = [
            build_embedding_document(
                r.title_raw,
                list(self._job_skills[idx]),
                getattr(r, "snippet_text", ""),
                max_desc_chars=900,
            )
            for idx, r in enumerate(self.df.itertuples(index=False))
        ]
        self._bm25: bm25s.BM25 | None = None
        if docs:
            retriever = bm25s.BM25()
            corpus_tokens = bm25s.tokenize(docs, stopwords="en", show_progress=False)
            retriever.index(corpus_tokens, show_progress=False)
            self._bm25 = retriever

    @classmethod
    def from_artifacts(
        cls,
        artifacts_dir: Path,
        *,
        embedding_backend: EmbeddingBackend | None = None,
    ) -> HybridVectorStore:
        """Load job_embeddings.parquet and rag_snippets.parquet from artifacts_dir."""
        emb_path = artifacts_dir / "job_embeddings.parquet"
        snip_path = artifacts_dir / "rag_snippets.parquet"
        if not emb_path.exists() or not snip_path.exists():
            empty = pd.DataFrame(
                columns=[
                    "source",
                    "source_job_id",
                    "content_hash",
                    "company_raw",
                    "company_domain",
                    "title_raw",
                    "role_family",
                    "seniority",
                    "region",
                    "country",
                    "city",
                    "work_mode",
                    "remote_eligible_india",
                    "salary_mid_usd",
                    "salary_mid_inr",
                    "days_open",
                    "repost_count",
                    "staleness_score",
                    "skills",
                    "apply_url",
                    "snippet_text",
                ]
            )
            return cls(
                empty,
                np.zeros((0, EMBEDDING_DIM), dtype=np.float32),
                embedding_backend=embedding_backend,
            )

        snippets_df = pd.read_parquet(snip_path)
        emb_table = pq.read_table(emb_path)
        hash_to_vec = {
            str(h): np.asarray(v, dtype=np.float32)
            for h, v in zip(
                emb_table.column("content_hash").to_pylist(),
                emb_table.column("embedding").to_pylist(),
                strict=True,
            )
            if h and v and len(v) == EMBEDDING_DIM
        }

        if snippets_df.empty:
            matrix = np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        else:
            zero_vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
            rows = [
                hash_to_vec.get(str(chash), zero_vec)
                for chash in snippets_df["content_hash"].fillna("").astype(str)
            ]
            matrix = np.vstack(rows).astype(np.float32)

        del emb_table, hash_to_vec
        return cls(snippets_df, matrix, embedding_backend=embedding_backend)

    def _get_embedder(self) -> EmbeddingBackend:
        with self._embed_lock:
            if self._embedder is None:
                self._embedder = get_embedding_backend()
            return self._embedder

    def _mask_indices(
        self,
        *,
        region: str | None = None,
        role_family: str | None = None,
        work_mode: str | None = None,
        seniority: str | None = None,
    ) -> np.ndarray:
        mask = np.ones(len(self.df), dtype=bool)
        if region and region.lower() != "all":
            mask &= self.df["region"].astype(str).str.lower() == region.lower()
        if role_family and role_family.lower() != "all":
            mask &= self.df["role_family"].astype(str).str.lower() == role_family.lower()
        if work_mode and work_mode.lower() != "all":
            mask &= self.df["work_mode"].astype(str).str.lower() == work_mode.lower()
        if seniority and seniority.lower() != "all":
            allowed = {item.strip().lower() for item in seniority.split(",") if item.strip()}
            if allowed:
                mask &= self.df["seniority"].astype(str).str.lower().isin(allowed)
        return np.flatnonzero(mask)

    def search(
        self,
        query_text: str,
        *,
        query_skills: list[str] | set[str],
        top_k: int = 8,
        region: str | None = None,
        role_family: str | None = None,
        work_mode: str | None = None,
        seniority: str | None = None,
    ) -> list[dict[str, Any]]:
        """Rank open jobs using Dense + bm25s + Skill-Cosine Reciprocal Rank Fusion."""
        if self.df.empty:
            return []

        eligible_idx = self._mask_indices(
            region=region,
            role_family=role_family,
            work_mode=work_mode,
            seniority=seniority,
        )
        if len(eligible_idx) == 0:
            return []

        skills_list = sorted({s.strip() for s in query_skills if s and s.strip()})
        skills_set = set(skills_list)
        symmetric_query = build_resume_query(query_text, skills_list)

        # 1. Dense cosine similarity
        embedder = self._get_embedder()
        q_vec = normalize_vectors(np.vstack(list(embedder.embed([symmetric_query], batch_size=1))))[
            0
        ]
        dense_all = self.embeddings @ q_vec
        dense_eligible = dense_all[eligible_idx]
        dense_order = eligible_idx[np.argsort(-dense_eligible)].tolist()

        # 2. bm25s lexical similarity across corpus mapped back to eligible indices
        bm25_scores = np.zeros(len(self.df), dtype=np.float64)
        if self._bm25 is not None:
            q_toks = bm25s.tokenize([query_text], stopwords="en", show_progress=False)
            has_tokens = bool(q_toks.ids and q_toks.ids[0])
            if has_tokens:
                res = self._bm25.retrieve(q_toks, k=len(self.df), show_progress=False)
                for doc_idx, score in zip(res.documents[0], res.scores[0], strict=True):
                    bm25_scores[int(doc_idx)] = float(score)
        bm25_eligible = bm25_scores[eligible_idx]
        lexical_order = eligible_idx[np.argsort(-bm25_eligible, kind="mergesort")].tolist()

        # 3. Skill cosine overlap
        skill_eligible = np.zeros(len(eligible_idx), dtype=np.float64)
        if skills_set:
            r_len = len(skills_set)
            for pos, doc_idx in enumerate(eligible_idx):
                j_skills = self._job_skills[doc_idx]
                if j_skills:
                    overlap = len(skills_set & j_skills)
                    if overlap:
                        skill_eligible[pos] = overlap / math.sqrt(r_len * len(j_skills))
        skill_order = eligible_idx[np.argsort(-skill_eligible, kind="mergesort")].tolist()

        # 4. Reciprocal Rank Fusion
        rrf: dict[int, float] = {}
        k_const = 60.0
        for rank, idx in enumerate(dense_order, start=1):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (k_const + rank)
        for rank, idx in enumerate(lexical_order, start=1):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (k_const + rank)
        if skills_set:
            for rank, idx in enumerate(skill_order, start=1):
                rrf[idx] = rrf.get(idx, 0.0) + 0.5 / (k_const + rank)

        ranked_indices = [
            idx for idx, _ in sorted(rrf.items(), key=lambda pair: (-pair[1], pair[0]))
        ][:top_k]

        results: list[dict[str, Any]] = []
        for idx in ranked_indices:
            row = self.df.iloc[idx]
            job_skills = self._job_skills[idx]
            matched = sorted(skills_set & job_skills)
            missing = sorted(job_skills - skills_set)
            raw_usd = row.get("salary_mid_usd")
            raw_inr = row.get("salary_mid_inr")
            results.append(
                {
                    "source": str(row["source"]),
                    "source_job_id": str(row["source_job_id"]),
                    "company_raw": str(row["company_raw"]),
                    "title_raw": str(row["title_raw"]),
                    "role_family": str(row["role_family"]),
                    "seniority": str(row["seniority"]),
                    "region": str(row["region"]),
                    "work_mode": str(row["work_mode"]),
                    "salary_mid_usd": float(raw_usd) if pd.notna(raw_usd) else None,
                    "salary_mid_inr": float(raw_inr) if pd.notna(raw_inr) else None,
                    "staleness_score": int(row.get("staleness_score") or 0),
                    "apply_url": str(row.get("apply_url") or ""),
                    "matched_skills": matched,
                    "missing_skills": missing,
                    "snippet_preview": str(row.get("snippet_text") or "")[:360],
                    "rrf_score": round(float(rrf[idx]), 5),
                    "dense_similarity": round(float(dense_all[idx]), 4),
                }
            )
        return results

    def find_company_title_matches(
        self,
        *,
        company: str | None,
        title: str,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Look up open postings matching a pasted company/title for repost checking."""
        if self.df.empty:
            return []

        title_tokens = {tok for tok in title.lower().split() if len(tok) >= 3}
        company_clean = (company or "").strip().lower()

        scored: list[tuple[float, int]] = []
        for idx, row in enumerate(self.df.itertuples(index=False)):
            row_company = str(row.company_raw).lower()
            if (
                company_clean
                and company_clean not in row_company
                and row_company not in company_clean
            ):
                continue
            row_title_tokens = {tok for tok in str(row.title_raw).lower().split() if len(tok) >= 3}
            if not title_tokens or not row_title_tokens:
                continue
            jaccard = len(title_tokens & row_title_tokens) / len(title_tokens | row_title_tokens)
            threshold = 0.25 if company_clean else 0.55
            if jaccard >= threshold:
                company_bonus = 1.0 if company_clean else 0.0
                scored.append((company_bonus + jaccard, idx))

        scored.sort(key=lambda item: (-item[0], item[1]))
        matches: list[dict[str, Any]] = []
        for _, idx in scored[:limit]:
            row = self.df.iloc[idx]
            matches.append(
                {
                    "source": str(row["source"]),
                    "source_job_id": str(row["source_job_id"]),
                    "company_raw": str(row["company_raw"]),
                    "title_raw": str(row["title_raw"]),
                    "region": str(row["region"]),
                    "days_open": int(row.get("days_open") or 0),
                    "repost_count": int(row.get("repost_count") or 0),
                    "staleness_score": int(row.get("staleness_score") or 0),
                    "apply_url": str(row.get("apply_url") or ""),
                }
            )
        return matches
