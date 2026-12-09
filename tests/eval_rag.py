"""Offline RAG retrieval benchmark on the frozen eval_jobs.parquet snapshot.

Evaluates dense FastEmbed retrieval (BAAI/bge-small-en-v1.5), lexical BM25, and
symmetric Skill-Cosine + Dense + BM25 Hybrid RRF against the hand-labeled
persona -> relevant job pairs in ``tests/fixtures/rag_labels.jsonl``.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pipeline.ml.embedder import (
    build_embedding_document,
    build_resume_query,
    get_embedding_backend,
    normalize_vectors,
)
from pipeline.ml.skill_extractor import get_skill_extractor

DEFAULT_EVAL_JOBS_PATH = Path("tests/fixtures/eval_jobs.parquet")
DEFAULT_LABELS_PATH = Path("tests/fixtures/rag_labels.jsonl")


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_+#.-]{2,}", text.lower())


def _bm25_scores(query: str, corpus_tokens: list[list[str]]) -> np.ndarray:
    n_docs = len(corpus_tokens)
    avgdl = sum(len(doc) for doc in corpus_tokens) / max(1, n_docs)
    df_counts: Counter[str] = Counter()
    for tokens in corpus_tokens:
        for tok in set(tokens):
            df_counts[tok] += 1

    query_tokens = _tokenize(query)
    k1, b = 1.5, 0.75
    scores = np.zeros(n_docs, dtype=np.float64)
    for idx, doc_tokens in enumerate(corpus_tokens):
        tf = Counter(doc_tokens)
        dl = len(doc_tokens)
        score = 0.0
        for q in query_tokens:
            if q not in tf:
                continue
            df = df_counts[q]
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            freq = tf[q]
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((freq * (k1 + 1.0)) / denom)
        scores[idx] = score
    return scores


def _skill_cosine_scores(
    resume_skills: set[str],
    job_skill_sets: list[set[str]],
) -> np.ndarray:
    if not resume_skills:
        return np.zeros(len(job_skill_sets), dtype=np.float64)
    scores = np.zeros(len(job_skill_sets), dtype=np.float64)
    r_len = len(resume_skills)
    for idx, j_skills in enumerate(job_skill_sets):
        if not j_skills:
            continue
        overlap = len(resume_skills & j_skills)
        if overlap:
            scores[idx] = overlap / math.sqrt(r_len * len(j_skills))
    return scores


def _rrf_combine(
    dense_order: list[int],
    lexical_order: list[int],
    skill_order: list[int] | None = None,
    *,
    k: int = 60,
) -> list[int]:
    scores: dict[int, float] = defaultdict(float)
    for rank, idx in enumerate(dense_order, start=1):
        scores[idx] += 1.0 / (k + rank)
    for rank, idx in enumerate(lexical_order, start=1):
        scores[idx] += 1.0 / (k + rank)
    if skill_order is not None:
        for rank, idx in enumerate(skill_order, start=1):
            scores[idx] += 0.5 / (k + rank)
    return [idx for idx, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def _compute_metrics(
    ranked_keys: list[tuple[str, str]],
    relevant_keys: set[tuple[str, str]],
    k: int = 10,
) -> tuple[float, float]:
    top_k = ranked_keys[:k]
    hits = sum(1 for item in top_k if item in relevant_keys)
    recall_k = hits / max(1, len(relevant_keys))
    mrr = 0.0
    for rank, item in enumerate(ranked_keys, start=1):
        if item in relevant_keys:
            mrr = 1.0 / rank
            break
    return recall_k, mrr


def evaluate_rag(
    *,
    eval_jobs_path: Path = DEFAULT_EVAL_JOBS_PATH,
    labels_path: Path = DEFAULT_LABELS_PATH,
    top_k: int = 10,
) -> dict[str, Any]:
    """Run offline Recall@10 and MRR evaluation across labeled personas."""
    df_jobs = pd.read_parquet(eval_jobs_path)
    labels = [
        json.loads(line)
        for line in labels_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    by_persona: dict[str, dict[str, Any]] = {}
    for row in labels:
        pid = str(row["persona_id"])
        entry = by_persona.setdefault(
            pid,
            {"resume_path": Path(row["resume_path"]), "relevant": set()},
        )
        if int(row.get("relevance", 1)) > 0:
            entry["relevant"].add((str(row["source"]), str(row["source_job_id"])))

    job_keys = [(str(r.source), str(r.source_job_id)) for r in df_jobs.itertuples(index=False)]
    missing_refs = {
        key
        for meta in by_persona.values()
        for key in meta["relevant"]
        if key not in set(job_keys)
    }
    if missing_refs:
        raise AssertionError(f"Labels reference jobs absent from {eval_jobs_path}: {missing_refs}")

    job_skill_sets = [{str(s) for s in r.skills} for r in df_jobs.itertuples(index=False)]
    docs = [
        build_embedding_document(
            r.title_raw,
            [str(s) for s in r.skills],
            r.description_text,
            max_desc_chars=900,
        )
        for r in df_jobs.itertuples(index=False)
    ]
    corpus_tokens = [_tokenize(doc) for doc in docs]

    extractor = get_skill_extractor()
    embedder = get_embedding_backend()
    doc_vecs = normalize_vectors(np.vstack(list(embedder.embed(docs, batch_size=32))))

    personas_report: list[dict[str, Any]] = []
    for pid, meta in by_persona.items():
        resume_text = meta["resume_path"].read_text(encoding="utf-8")
        resume_skills = [skill for skill, _ in extractor.extract(None, resume_text)]
        query_doc = build_resume_query(resume_text, resume_skills)

        q_vec = normalize_vectors(np.vstack(list(embedder.embed([query_doc], batch_size=1))))[0]
        dense_scores = doc_vecs @ q_vec
        dense_order = np.argsort(-dense_scores).tolist()

        bm25 = _bm25_scores(resume_text, corpus_tokens)
        lexical_order = np.argsort(-bm25).tolist()

        skill_scores = _skill_cosine_scores(set(resume_skills), job_skill_sets)
        skill_order = np.argsort(-skill_scores).tolist()

        rrf_order = _rrf_combine(dense_order, lexical_order, skill_order)

        d_recall, d_mrr = _compute_metrics(
            [job_keys[i] for i in dense_order], meta["relevant"], k=top_k
        )
        l_recall, l_mrr = _compute_metrics(
            [job_keys[i] for i in lexical_order], meta["relevant"], k=top_k
        )
        h_recall, h_mrr = _compute_metrics(
            [job_keys[i] for i in rrf_order], meta["relevant"], k=top_k
        )

        personas_report.append(
            {
                "persona_id": pid,
                "n_relevant": len(meta["relevant"]),
                "dense_recall_at_10": round(d_recall, 4),
                "dense_mrr": round(d_mrr, 4),
                "bm25_recall_at_10": round(l_recall, 4),
                "bm25_mrr": round(l_mrr, 4),
                "hybrid_rrf_recall_at_10": round(h_recall, 4),
                "hybrid_rrf_mrr": round(h_mrr, 4),
            }
        )

    return {
        "n_eval_jobs": len(df_jobs),
        "n_personas": len(personas_report),
        "n_labeled_pairs": len(labels),
        "dense_recall_at_10": round(
            float(np.mean([r["dense_recall_at_10"] for r in personas_report])), 4
        ),
        "dense_mrr": round(float(np.mean([r["dense_mrr"] for r in personas_report])), 4),
        "bm25_recall_at_10": round(
            float(np.mean([r["bm25_recall_at_10"] for r in personas_report])), 4
        ),
        "bm25_mrr": round(float(np.mean([r["bm25_mrr"] for r in personas_report])), 4),
        "hybrid_rrf_recall_at_10": round(
            float(np.mean([r["hybrid_rrf_recall_at_10"] for r in personas_report])), 4
        ),
        "hybrid_rrf_mrr": round(
            float(np.mean([r["hybrid_rrf_mrr"] for r in personas_report])), 4
        ),
        "per_persona": personas_report,
    }


if __name__ == "__main__":
    result = evaluate_rag()
    print(json.dumps(result, indent=2))
