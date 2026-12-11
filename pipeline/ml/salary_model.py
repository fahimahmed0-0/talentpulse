"""Salary explanation and what-if simulation model (Ridge vs LightGBM).

Trains regularized linear regression (Ridge) and gradient-boosted trees (LightGBM)
to predict ``log(salary_mid_usd)`` from multi-hot skills plus seniority, role family,
region, and work mode, evaluated strictly under ``GroupKFold`` by ``company_domain``.

Outputs:
- ``frontend/public/data/salary_model.json`` (both models' grouped-CV metrics,
  chosen model, controlled per-skill percentage associations, segment baselines).
- ``data/artifacts/salary_model.joblib`` (serialized model bundle for Phase 4 simulation).
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.linear_model import RidgeCV
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold

from config.settings import Settings, get_settings

CATEGORICAL_FEATURES: tuple[str, ...] = ("role_family", "seniority", "region", "work_mode")
METHODOLOGY_NOTE = (
    "Controlled partial effects are associations measured within observed disclosed salaries "
    "(controlled for role family, seniority, region, and work mode), evaluated under "
    "company-grouped cross-validation (GroupKFold by company_domain). They show statistical "
    "association, not causal wage premium."
)


def _compute_regression_metrics(
    y_true_log: np.ndarray,
    y_pred_log: np.ndarray,
) -> dict[str, float]:
    """Compute log-scale and USD-scale CV error metrics from out-of-fold predictions."""
    clipped_pred_log = np.clip(y_pred_log, 7.0, 15.0)
    y_true_usd = np.exp(y_true_log)
    y_pred_usd = np.exp(clipped_pred_log)
    return {
        "rmse_log": round(float(root_mean_squared_error(y_true_log, y_pred_log)), 4),
        "mae_log": round(float(mean_absolute_error(y_true_log, y_pred_log)), 4),
        "r2_log": round(float(r2_score(y_true_log, y_pred_log)), 4),
        "rmse_usd": round(float(root_mean_squared_error(y_true_usd, y_pred_usd)), 2),
        "mae_usd": round(float(mean_absolute_error(y_true_usd, y_pred_usd)), 2),
    }


def _build_design_matrix(
    df_jobs: pd.DataFrame,
    skill_map: dict[tuple[str, str], set[str]],
    selected_skills: list[str],
    categorical_levels: dict[str, list[str]],
) -> tuple[np.ndarray, list[dict[str, str]]]:
    """Build numeric feature matrix and ordered feature specifications."""
    feature_specs: list[dict[str, str]] = []
    columns: list[np.ndarray] = []

    for cat_col in CATEGORICAL_FEATURES:
        series = df_jobs[cat_col].fillna("Other / Unknown").astype(str)
        levels = categorical_levels[cat_col]
        # Drop first level as reference baseline for cleaner linear conditioning.
        for level in levels[1:]:
            feature_specs.append({"kind": "category", "column": cat_col, "value": level})
            columns.append((series == level).to_numpy(dtype=np.float64))

    keys = list(
        zip(df_jobs["source"].astype(str), df_jobs["source_job_id"].astype(str), strict=True)
    )
    for skill in selected_skills:
        feature_specs.append({"kind": "skill", "column": "skill", "value": skill})
        columns.append(
            np.fromiter(
                (1.0 if skill in skill_map.get(k, ()) else 0.0 for k in keys),
                dtype=np.float64,
                count=len(keys),
            )
        )

    if not columns:
        return np.zeros((len(df_jobs), 1), dtype=np.float64), [
            {"kind": "constant", "column": "bias", "value": "1"}
        ]

    return np.column_stack(columns), feature_specs


def _compute_skill_effects(
    *,
    chosen_model: str,
    fitted_model: RidgeCV | LGBMRegressor,
    ridge_model: RidgeCV,
    X: np.ndarray,
    feature_specs: list[dict[str, str]],
    df_jobs: pd.DataFrame,
    skill_map: dict[tuple[str, str], set[str]],
    skill_categories: dict[str, str],
    skill_total_counts: dict[str, int],
    min_segment_n: int,
) -> tuple[list[dict[str, Any]], str]:
    """Extract controlled per-skill % associations from the winning model."""
    y_usd = df_jobs["salary_mid_usd"].to_numpy(dtype=np.float64)
    keys = list(
        zip(df_jobs["source"].astype(str), df_jobs["source_job_id"].astype(str), strict=True)
    )
    ridge_coefs = [float(ridge_model.coef_[idx]) for idx in range(len(feature_specs))]

    if chosen_model == "ridge":
        method = "ridge_log_coef"
        raw_log_effects = list(ridge_coefs)
    else:
        import shap

        method = "shap_mean_diff"
        explainer = shap.TreeExplainer(fitted_model)
        shap_vals = np.asarray(explainer.shap_values(X), dtype=np.float64)
        raw_log_effects = []
        for idx in range(len(feature_specs)):
            mask = X[:, idx] > 0.5
            if mask.any() and (~mask).any():
                diff = float(shap_vals[mask, idx].mean() - shap_vals[~mask, idx].mean())
            else:
                diff = 0.0
            raw_log_effects.append(diff)

    effects: list[dict[str, Any]] = []
    for idx, spec in enumerate(feature_specs):
        if spec["kind"] != "skill":
            continue
        skill = spec["value"]
        has_skill_mask = np.fromiter(
            (skill in skill_map.get(k, ()) for k in keys),
            dtype=bool,
            count=len(keys),
        )
        n_salaried = int(has_skill_mask.sum())
        if n_salaried == 0:
            continue
        log_coef = raw_log_effects[idx]
        ridge_log = ridge_coefs[idx]
        pct = (math.expm1(max(min(log_coef, 1.5), -1.5))) * 100.0
        ridge_pct = (math.expm1(max(min(ridge_log, 1.5), -1.5))) * 100.0
        raw_median = (
            float(np.median(y_usd[has_skill_mask])) if n_salaried >= min_segment_n else None
        )
        effects.append(
            {
                "canonical_skill": skill,
                "skill_category": skill_categories.get(skill, "Other"),
                "association_pct": round(pct, 2),
                "ridge_association_pct": round(ridge_pct, 2),
                "log_effect": round(log_coef, 4),
                "n_salaried_jobs": n_salaried,
                "open_job_count": int(skill_total_counts.get(skill, n_salaried)),
                "raw_median_usd": round(raw_median, 2) if raw_median is not None else None,
            }
        )

    effects.sort(key=lambda row: abs(row["association_pct"]), reverse=True)
    return effects, method


def train_and_evaluate_salary_model(
    df_jobs: pd.DataFrame,
    df_job_skills: pd.DataFrame,
    *,
    skill_categories: dict[str, str] | None = None,
    skill_total_counts: dict[str, int] | None = None,
    min_skill_count: int | None = None,
    min_segment_n: int = 30,
    n_splits: int = 5,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Train Ridge vs LightGBM under GroupKFold by company_domain and build outputs."""
    if df_jobs.empty:
        raise ValueError("Cannot train salary model on an empty job dataset.")

    df = df_jobs.copy()
    df = df[df["salary_mid_usd"].notna() & (df["salary_mid_usd"] > 0)].reset_index(drop=True)
    if len(df) < 10:
        raise ValueError(f"Need at least 10 salaried jobs to train model; got {len(df)}.")

    df["company_group"] = (
        df["company_domain"]
        .fillna(df["company_raw"])
        .fillna(df["source_job_id"])
        .astype(str)
        .str.strip()
        .str.lower()
    )
    df.loc[df["company_group"] == "", "company_group"] = df["source_job_id"].astype(str)

    skill_categories_map = dict(skill_categories or {})
    skill_map: dict[tuple[str, str], set[str]] = {}
    for row in df_job_skills.itertuples(index=False):
        key = (str(row.source), str(row.source_job_id))
        skill = str(row.canonical_skill)
        skill_map.setdefault(key, set()).add(skill)
        if (
            hasattr(row, "skill_category")
            and row.skill_category
            and skill not in skill_categories_map
        ):
            skill_categories_map[skill] = str(row.skill_category)

    salaried_keys = set(zip(df["source"].astype(str), df["source_job_id"].astype(str), strict=True))
    salaried_skill_counts: dict[str, int] = {}
    for key in salaried_keys:
        for skill in skill_map.get(key, ()):
            salaried_skill_counts[skill] = salaried_skill_counts.get(skill, 0) + 1

    resolved_min_skill = (
        min_skill_count
        if min_skill_count is not None
        else (20 if len(df) >= 300 else max(2, len(df) // 25))
    )
    selected_skills = sorted(
        skill for skill, cnt in salaried_skill_counts.items() if cnt >= resolved_min_skill
    )

    categorical_levels: dict[str, list[str]] = {}
    for col in CATEGORICAL_FEATURES:
        vals = sorted(df[col].fillna("Other / Unknown").astype(str).unique().tolist())
        categorical_levels[col] = vals or ["Other / Unknown"]

    X, feature_specs = _build_design_matrix(df, skill_map, selected_skills, categorical_levels)
    y_log = np.log(df["salary_mid_usd"].to_numpy(dtype=np.float64))
    groups = df["company_group"].to_numpy()
    unique_groups = int(df["company_group"].nunique())
    effective_splits = max(2, min(n_splits, unique_groups))

    cv = GroupKFold(n_splits=effective_splits)
    oof_ridge = np.empty_like(y_log)
    oof_lgbm = np.empty_like(y_log)
    min_child = max(5, min(20, len(df) // 25))

    for train_idx, val_idx in cv.split(X, y_log, groups):
        ridge_cv = RidgeCV(alphas=(1.0, 5.0, 10.0, 25.0, 50.0))
        ridge_cv.fit(X[train_idx], y_log[train_idx])
        oof_ridge[val_idx] = ridge_cv.predict(X[val_idx])

        lgbm_cv = LGBMRegressor(
            n_estimators=220,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=min_child,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_alpha=0.1,
            reg_lambda=1.0,
            random_state=42,
            verbose=-1,
            n_jobs=1,
        )
        lgbm_cv.fit(X[train_idx], y_log[train_idx])
        oof_lgbm[val_idx] = lgbm_cv.predict(X[val_idx])

    ridge_metrics = _compute_regression_metrics(y_log, oof_ridge)
    lgbm_metrics = _compute_regression_metrics(y_log, oof_lgbm)

    # Prefer Ridge unless LightGBM reduces OOF RMSE meaningfully (> 0.002 log points).
    chosen_model = (
        "lightgbm" if lgbm_metrics["rmse_log"] + 0.002 < ridge_metrics["rmse_log"] else "ridge"
    )

    full_ridge = RidgeCV(alphas=(1.0, 5.0, 10.0, 25.0, 50.0))
    full_ridge.fit(X, y_log)

    if chosen_model == "lightgbm":
        final_model: RidgeCV | LGBMRegressor = LGBMRegressor(
            n_estimators=220,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=min_child,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_alpha=0.1,
            reg_lambda=1.0,
            random_state=42,
            verbose=-1,
            n_jobs=1,
        )
        final_model.fit(X, y_log)
        chosen_oof = oof_lgbm
    else:
        final_model = full_ridge
        chosen_oof = oof_ridge

    chosen_rmse_log = float(root_mean_squared_error(y_log, chosen_oof))
    residual_iqr_half_log = float(np.percentile(np.abs(y_log - chosen_oof), 50))

    effects, effect_method = _compute_skill_effects(
        chosen_model=chosen_model,
        fitted_model=final_model,
        ridge_model=full_ridge,
        X=X,
        feature_specs=feature_specs,
        df_jobs=df,
        skill_map=skill_map,
        skill_categories=skill_categories_map,
        skill_total_counts=skill_total_counts or salaried_skill_counts,
        min_segment_n=min_segment_n,
    )

    segment_baselines: dict[str, list[dict[str, Any]]] = {}
    for col in ("role_family", "seniority", "region", "work_mode"):
        rows: list[dict[str, Any]] = []
        for val, grp in df.groupby(col, dropna=False):
            n = int(len(grp))
            if n >= min_segment_n:
                vals = grp["salary_mid_usd"].to_numpy(dtype=np.float64)
                q10, q25, q50, q75, q90 = np.percentile(vals, [10, 25, 50, 75, 90])
                quantiles = {
                    "p10_usd": round(float(q10), 2),
                    "p25_usd": round(float(q25), 2),
                    "median_usd": round(float(q50), 2),
                    "p75_usd": round(float(q75), 2),
                    "p90_usd": round(float(q90), 2),
                }
            else:
                quantiles = {
                    "p10_usd": None,
                    "p25_usd": None,
                    "median_usd": None,
                    "p75_usd": None,
                    "p90_usd": None,
                }
            rows.append({"segment": str(val), "n_salaries": n, **quantiles})
        rows.sort(key=lambda r: r["n_salaries"], reverse=True)
        segment_baselines[col] = rows

    positive_top = [e for e in effects if e["association_pct"] > 0][:20]
    negative_top = [e for e in effects if e["association_pct"] < 0][:15]
    baseline_median_usd = round(float(df["salary_mid_usd"].median()), 2)

    json_payload: dict[str, Any] = {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "target": "log(salary_mid_usd)",
        "cv_strategy": f"GroupKFold(n_splits={effective_splits}, group=company_domain)",
        "n_training_rows": int(len(df)),
        "n_company_groups": unique_groups,
        "n_skill_features": len(selected_skills),
        "baseline_median_usd": baseline_median_usd,
        "chosen_model": chosen_model,
        "effect_method": effect_method,
        "methodology_note": METHODOLOGY_NOTE,
        "models": {
            "ridge": ridge_metrics,
            "lightgbm": lgbm_metrics,
        },
        "categories": categorical_levels,
        "top_skills": selected_skills,
        "skill_associations": effects,
        "top_positive_skills": positive_top,
        "top_negative_skills": negative_top,
        "segment_baselines": segment_baselines,
    }

    model_bundle: dict[str, Any] = {
        "chosen_model": chosen_model,
        "model": final_model,
        "feature_specs": feature_specs,
        "categorical_levels": categorical_levels,
        "selected_skills": selected_skills,
        "skill_associations": {e["canonical_skill"]: e for e in effects},
        "cv_rmse_log": round(chosen_rmse_log, 4),
        "interval_half_log": round(max(residual_iqr_half_log, 0.12), 4),
        "baseline_median_usd": baseline_median_usd,
        "n_training_rows": int(len(df)),
    }
    return json_payload, model_bundle


def predict_salary_whatif(
    bundle: dict[str, Any],
    *,
    role_family: str,
    seniority: str,
    region: str,
    work_mode: str,
    skills: list[str] | None = None,
) -> dict[str, Any]:
    """Predict controlled expected USD salary and empirical interval from the saved bundle."""
    skill_set = {s.strip() for s in (skills or []) if s and s.strip()}
    selected_lookup = {s.lower(): s for s in bundle["selected_skills"]}
    matched_skills: list[str] = []
    normalized_skills: set[str] = set()
    for skill in sorted(skill_set):
        canonical = selected_lookup.get(skill.lower())
        if canonical is not None:
            matched_skills.append(canonical)
            normalized_skills.add(canonical)

    cat_inputs = {
        "role_family": role_family,
        "seniority": seniority,
        "region": region,
        "work_mode": work_mode,
    }

    vec = np.zeros((1, len(bundle["feature_specs"])), dtype=np.float64)
    for idx, spec in enumerate(bundle["feature_specs"]):
        if spec["kind"] == "category":
            if cat_inputs.get(spec["column"]) == spec["value"]:
                vec[0, idx] = 1.0
        elif spec["kind"] == "skill" and spec["value"] in normalized_skills:
            vec[0, idx] = 1.0

    pred_log = float(bundle["model"].predict(vec)[0])
    half_log = float(bundle.get("interval_half_log", 0.22))
    point_usd = round(float(math.exp(pred_log)), 2)
    low_usd = round(float(math.exp(pred_log - half_log)), 2)
    high_usd = round(float(math.exp(pred_log + half_log)), 2)

    assoc_map = bundle.get("skill_associations", {})
    matched_effects = [
        {
            "canonical_skill": s,
            "association_pct": assoc_map[s]["association_pct"],
        }
        for s in matched_skills
        if s in assoc_map
    ]
    matched_effects.sort(key=lambda row: abs(row["association_pct"]), reverse=True)

    return {
        "point_estimate_usd": point_usd,
        "low_estimate_usd": low_usd,
        "high_estimate_usd": high_usd,
        "chosen_model": bundle["chosen_model"],
        "cv_rmse_log": bundle["cv_rmse_log"],
        "n_training_rows": bundle["n_training_rows"],
        "matched_skills": matched_skills,
        "matched_skill_associations": matched_effects,
        "disclaimer": "Controlled salary association from disclosed jobs; not a guaranteed offer.",
    }


def run_salary_model(
    *,
    settings: Settings | None = None,
    output_json_path: Path = Path("frontend/public/data/salary_model.json"),
    output_model_path: Path | None = None,
) -> dict[str, Any]:
    """Load salaried DuckDB data, train Ridge vs LightGBM, and persist JSON + model artifact."""
    cfg = settings or get_settings()
    model_path = output_model_path or (cfg.artifacts_dir / "salary_model.joblib")

    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        df_jobs = con.execute(
            """
            SELECT
                j.source,
                j.source_job_id,
                j.company_raw,
                j.company_domain,
                j.role_family,
                j.seniority,
                j.region,
                j.work_mode,
                s.salary_mid_usd
            FROM main.int_deduped_jobs AS j
            INNER JOIN main.int_salaries_fx AS s
                ON j.source = s.source
                AND j.source_job_id = s.source_job_id
            WHERE j.is_open = true
              AND s.salary_mid_usd IS NOT NULL
              AND s.salary_mid_usd > 0
            """
        ).df()

        df_skills = con.execute(
            """
            SELECT source, source_job_id, canonical_skill, skill_category
            FROM main.int_job_skills
            """
        ).df()

        demand_rows = con.execute(
            """
            SELECT canonical_skill, skill_category, job_count
            FROM main.mart_skill_demand
            """
        ).fetchall()
    finally:
        con.close()

    skill_categories = {str(r[0]): str(r[1]) for r in demand_rows}
    skill_total_counts = {str(r[0]): int(r[2]) for r in demand_rows}

    payload, bundle = train_and_evaluate_salary_model(
        df_jobs,
        df_skills,
        skill_categories=skill_categories,
        skill_total_counts=skill_total_counts,
        min_segment_n=cfg.MIN_SEGMENT_N,
    )

    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, model_path, compress=3)
    return payload


if __name__ == "__main__":
    summary = run_salary_model()
    print(
        f"Chosen model: {summary['chosen_model']} | "
        f"Ridge RMSE(log)={summary['models']['ridge']['rmse_log']} | "
        f"LGBM RMSE(log)={summary['models']['lightgbm']['rmse_log']} | "
        f"R2={summary['models'][summary['chosen_model']]['r2_log']}"
    )
