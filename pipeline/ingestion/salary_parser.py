"""Salary extraction, period normalization, and FX conversion to USD / INR.

Priority:
1. Structured compensation JSON (Greenhouse pay_input_ranges in cents, Lever salaryRange,
   Ashby compensation, Recruitee salary, Himalayas min/maxSalary, Adzuna salary_min/max).
   Adzuna postings flagged with salary_is_predicted=true are dropped.
2. Regex text extraction from Remotive salary strings or job description text
   (LPA, INR/₹ Indian commas, $k / €k / £k ranges, hourly, and monthly).

All amounts are normalized to annualized USD and nominal INR, enforcing outlier
bounds [$3,000, $1,500,000] annualized USD.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

MIN_ANNUAL_USD = 3_000.0
MAX_ANNUAL_USD = 1_500_000.0
HOURS_PER_YEAR = 2_080.0
WEEKS_PER_YEAR = 52.0
MONTHS_PER_YEAR = 12.0

_PERIOD_MULTIPLIER = {
    "year": 1.0,
    "yr": 1.0,
    "annual": 1.0,
    "annually": 1.0,
    "per-year-salary": 1.0,
    "month": MONTHS_PER_YEAR,
    "mo": MONTHS_PER_YEAR,
    "monthly": MONTHS_PER_YEAR,
    "per-month-salary": MONTHS_PER_YEAR,
    "week": WEEKS_PER_YEAR,
    "weekly": WEEKS_PER_YEAR,
    "day": 260.0,
    "daily": 260.0,
    "hour": HOURS_PER_YEAR,
    "hr": HOURS_PER_YEAR,
    "hourly": HOURS_PER_YEAR,
    "per-hour-wage": HOURS_PER_YEAR,
}

_CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "us$": "USD",
    "usd": "USD",
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
    "c$": "CAD",
    "cad": "CAD",
    "a$": "AUD",
    "aud": "AUD",
    "s$": "SGD",
    "sgd": "SGD",
}

_LPA_RANGE_RE = re.compile(
    r"(?:(?:₹|rs\.?|inr)\s*)?"
    r"(\d+(?:\.\d+)?)\s*(?:[-–—to]+\s*(\d+(?:\.\d+)?)\s*)?"
    r"(?:lpa|lakhs?\s*(?:per\s*annum|p\.?a\.?)?)\b",
    re.IGNORECASE,
)

_SYMBOL_RANGE_RE = re.compile(
    r"(?P<curr>US\$|C\$|A\$|S\$|[$₹€£]|(?:USD|INR|EUR|GBP|CAD|AUD|SGD|Rs\.?)\s+)"
    r"(?P<min>\d[\d,]*(?:\.\d+)?)(?P<min_k>[kK])?"
    r"(?:\s*(?:[-–—]|to)\s*"
    r"(?:US\$|C\$|A\$|S\$|[$₹€£]|(?:USD|INR|EUR|GBP|CAD|AUD|SGD|Rs\.?)\s+)?"
    r"(?P<max>\d[\d,]*(?:\.\d+)?)(?P<max_k>[kK])?)?"
    r"(?:\s*(?:/|per\s+)?(?P<period>year|yr|annum|annually|month|mo|week|wk|hour|hr))?",
    re.IGNORECASE,
)

# Trailing ISO currency ranges such as "120000 - 150000 USD" or "800,000 - 1,600,000 INR"
_TRAILING_ISO_RANGE_RE = re.compile(
    r"(?P<min>\d[\d,]*(?:\.\d+)?)(?P<min_k>[kK])?"
    r"(?:\s*(?:[-–—]|to)\s*"
    r"(?P<max>\d[\d,]*(?:\.\d+)?)(?P<max_k>[kK])?)?"
    r"\s+(?P<curr>USD|INR|EUR|GBP|CAD|AUD|SGD)\b"
    r"(?:\s*(?:/|per\s+)?(?P<period>year|yr|annum|annually|month|mo|week|wk|hour|hr))?",
    re.IGNORECASE,
)

_NON_COMP_CONTEXT_RE = re.compile(
    r"\b(funding|raised|valuation|revenue|arr|gmv|series\s+[a-f]|stipend|reimbursement|"
    r"credit|budget|allowance|401\s*\(?k\)?|bonus|equity\s+(?:grant|award|value|package)|"
    r"new\s+hire\s+equity|reward\s+equity|annual\s+refresh|sign[-\s]?on\s+bonus|relocation)\b"
    r"|\bequity\s*:",
    re.IGNORECASE,
)

_TRAILING_PERIOD_RE = re.compile(
    r"^(?:[^.!?\n]{0,20}?)\b(?P<unit>per\s+month|/\s*mo(?:nth)?|monthly|per\s+hour|/\s*hr|"
    r"hourly|per\s+week|/\s*wk|weekly|per\s+year|per\s+annum|/\s*yr|annually|yearly)\b",
    re.IGNORECASE,
)

_LEADING_PERIOD_RE = re.compile(
    r"\b(?P<unit>monthly|per\s+month|hourly|per\s+hour|weekly|per\s+week|"
    r"annual(?:ly)?|per\s+year|per\s+annum)\b(?:[^.!?\n]{0,48})$",
    re.IGNORECASE,
)


def _infer_surrounding_period(pre_ctx: str, post_ctx: str) -> str | None:
    """Detect pay period in adjacent text (e.g. 'monthly base pay: $X' or 'gross per month')."""
    post_match = _TRAILING_PERIOD_RE.search(post_ctx)
    raw = post_match.group("unit").lower() if post_match else None
    if raw is None:
        pre_match = _LEADING_PERIOD_RE.search(pre_ctx)
        raw = pre_match.group("unit").lower() if pre_match else None
    if raw is None:
        return None
    if "month" in raw or raw.endswith("mo"):
        return "month"
    if "hour" in raw or raw.endswith("hr"):
        return "hour"
    if "week" in raw or raw.endswith("wk"):
        return "week"
    return "year"


@dataclass(frozen=True, slots=True)
class ParsedSalary:
    """Normalized salary result in both USD and nominal INR."""

    salary_min_usd: float
    salary_max_usd: float
    salary_mid_usd: float
    salary_mid_inr: float
    salary_currency_orig: str
    salary_source: str  # "structured" | "parsed"


def _normalize_period_factor(period: str | None, amount: float) -> float:
    if period:
        key = period.strip().lower()
        if key in _PERIOD_MULTIPLIER:
            return _PERIOD_MULTIPLIER[key]
        if "hour" in key or key == "hr":
            return HOURS_PER_YEAR
        if "month" in key or key == "mo":
            return MONTHS_PER_YEAR
        if "week" in key or key == "wk":
            return WEEKS_PER_YEAR
    # Conservative inference only for unambiguously hourly figures (< 300)
    if 10.0 <= amount <= 250.0:
        return HOURS_PER_YEAR
    return 1.0


def _convert_and_validate(
    *,
    min_orig: float | None,
    max_orig: float | None,
    currency: str,
    period: str | None,
    fx_rates: dict[str, float],
    salary_source: str,
) -> ParsedSalary | None:
    vals = [float(v) for v in (min_orig, max_orig) if v is not None and float(v) > 0]
    if not vals:
        return None
    low = min(vals)
    high = max(vals)
    curr = currency.strip().upper()
    rate_per_usd = fx_rates.get(curr)
    if not rate_per_usd or rate_per_usd <= 0:
        return None

    # Infer period using USD equivalent if period omitted
    mid_orig = (low + high) / 2.0
    factor = _normalize_period_factor(period, mid_orig / rate_per_usd)
    ann_low_usd = (low * factor) / rate_per_usd
    ann_high_usd = (high * factor) / rate_per_usd
    mid_usd = (ann_low_usd + ann_high_usd) / 2.0

    if not (MIN_ANNUAL_USD <= mid_usd <= MAX_ANNUAL_USD):
        return None
    if ann_high_usd > ann_low_usd * 5.0 and ann_low_usd > 0:
        # Reject absurd mismatched ranges like "$50 - $150k"
        return None

    inr_rate = fx_rates.get("INR", 84.5)
    return ParsedSalary(
        salary_min_usd=round(ann_low_usd, 2),
        salary_max_usd=round(ann_high_usd, 2),
        salary_mid_usd=round(mid_usd, 2),
        salary_mid_inr=round(mid_usd * inr_rate, 2),
        salary_currency_orig=curr,
        salary_source=salary_source,
    )


def _parse_text_salary(
    text: str,
    fx_rates: dict[str, float],
    *,
    salary_source: str = "parsed",
) -> ParsedSalary | None:
    if not text:
        return None

    # 1. Check Indian LPA expressions first (e.g. "12-18 LPA", "15 LPA")
    lpa_match = _LPA_RANGE_RE.search(text)
    if lpa_match:
        low_lpa = float(lpa_match.group(1))
        high_lpa = float(lpa_match.group(2) or lpa_match.group(1))
        if 1.0 <= low_lpa <= 300.0 and high_lpa <= 300.0:
            res = _convert_and_validate(
                min_orig=low_lpa * 100_000.0,
                max_orig=high_lpa * 100_000.0,
                currency="INR",
                period="year",
                fx_rates=fx_rates,
                salary_source=salary_source,
            )
            if res is not None:
                return res

    # 2. Scan currency-prefixed or trailing-ISO ranges, rejecting non-comp context
    for pattern in (_SYMBOL_RANGE_RE, _TRAILING_ISO_RANGE_RE):
        for m in pattern.finditer(text):
            parsed = _evaluate_currency_match(text, m, fx_rates, salary_source)
            if parsed is not None:
                return parsed

    return None


def _evaluate_currency_match(
    text: str,
    m: re.Match[str],
    fx_rates: dict[str, float],
    salary_source: str,
) -> ParsedSalary | None:
    start, end = m.span()
    window = text[max(0, start - 35) : min(len(text), end + 35)]
    if "401k" in m.group(0).lower() or _NON_COMP_CONTEXT_RE.search(window):
        return None

    raw_curr = m.group("curr").strip().lower()
    currency = _CURRENCY_SYMBOL_MAP.get(raw_curr)
    if not currency:
        return None

    min_num = float(m.group("min").replace(",", ""))
    max_raw = m.group("max")
    max_num = float(max_raw.replace(",", "")) if max_raw else min_num

    min_has_k = bool(m.group("min_k"))
    max_has_k = bool(m.group("max_k"))
    if min_has_k:
        min_num *= 1_000.0
    if max_has_k:
        max_num *= 1_000.0
    if max_has_k and not min_has_k and min_num < 1_000.0:
        min_num *= 1_000.0

    period = m.group("period")
    if period == "wk":
        period = "week"
    elif period == "annum":
        period = "year"
    if period is None:
        pre_ctx = text[max(0, start - 55) : start]
        post_ctx = text[end : min(len(text), end + 30)]
        period = _infer_surrounding_period(pre_ctx, post_ctx)

    # Single bare small numbers without period (e.g. "$50" or "2026 USD") are risky
    if max_raw is None and period is None and (min_num / fx_rates.get(currency, 1.0)) < 10_000:
        return None

    return _convert_and_validate(
        min_orig=min_num,
        max_orig=max_num,
        currency=currency,
        period=period,
        fx_rates=fx_rates,
        salary_source=salary_source,
    )


def _parse_structured_salary(
    salary_raw: str,
    fx_rates: dict[str, float],
) -> tuple[ParsedSalary | None, bool]:
    """Parse structured JSON salary_raw. Returns (ParsedSalary | None, blocked_predicted)."""
    try:
        payload: Any = json.loads(salary_raw)
    except (json.JSONDecodeError, TypeError):
        return _parse_text_salary(str(salary_raw), fx_rates, salary_source="structured"), False

    # Remotive: {"text": "..."}
    if isinstance(payload, dict) and "text" in payload and len(payload) == 1:
        return _parse_text_salary(str(payload["text"]), fx_rates, salary_source="parsed"), False

    # Adzuna: {"min": ..., "max": ..., "currency": ..., "salary_is_predicted": bool}
    if isinstance(payload, dict) and payload.get("salary_is_predicted") is True:
        return None, True

    # Greenhouse pay_input_ranges: [{"min_cents": ..., "max_cents": ..., "currency_type": "USD"}]
    if isinstance(payload, list):
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            min_c = entry.get("min_cents")
            max_c = entry.get("max_cents")
            curr = entry.get("currency_type") or "USD"
            if min_c is not None or max_c is not None:
                title = (entry.get("title") or "").lower()
                blurb = (entry.get("blurb") or "").lower()
                if "hour" in title or re.search(
                    r"\bhourly\s+(?:pay|base\s+pay|salary|wage)\s+range\b", blurb
                ):
                    period = "hour"
                elif "month" in title or re.search(
                    r"\bmonthly\s+(?:pay|base\s+pay|salary|compensation)\s+range\b", blurb
                ):
                    period = "month"
                elif "week" in title or re.search(
                    r"\bweekly\s+(?:pay|base\s+pay|salary|wage)\s+range\b", blurb
                ):
                    period = "week"
                else:
                    period = "year"
                res = _convert_and_validate(
                    min_orig=(float(min_c) / 100.0) if min_c is not None else None,
                    max_orig=(float(max_c) / 100.0) if max_c is not None else None,
                    currency=curr,
                    period=period,
                    fx_rates=fx_rates,
                    salary_source="structured",
                )
                if res is not None:
                    return res, False
        return None, False

    if isinstance(payload, dict):
        # Ashby compensation dict
        for comp in payload.get("summaryComponents") or []:
            if not isinstance(comp, dict):
                continue
            if (comp.get("compensationType") or "").lower() not in {"", "salary"}:
                continue
            res = _convert_and_validate(
                min_orig=comp.get("minValue"),
                max_orig=comp.get("maxValue"),
                currency=comp.get("currencyCode") or "USD",
                period=comp.get("interval") or "year",
                fx_rates=fx_rates,
                salary_source="structured",
            )
            if res is not None:
                return res, False

        for summary_key in (
            "scrapeableCompensationSalarySummary",
            "compensationTierSummary",
        ):
            summary_text = payload.get(summary_key)
            if isinstance(summary_text, str) and summary_text.strip():
                res = _parse_text_salary(summary_text, fx_rates, salary_source="structured")
                if res is not None:
                    return res, False

        # Lever / Recruitee / Himalayas / Adzuna non-predicted dict
        if any(k in payload for k in ("min", "max")):
            res = _convert_and_validate(
                min_orig=payload.get("min"),
                max_orig=payload.get("max"),
                currency=payload.get("currency") or "USD",
                period=payload.get("period") or payload.get("interval") or "year",
                fx_rates=fx_rates,
                salary_source="structured",
            )
            if res is not None:
                return res, False

    return None, False


def parse_salary(
    salary_raw: str | None,
    description_text: str | None,
    fx_rates: dict[str, float],
) -> ParsedSalary | None:
    """Extract and normalize compensation using structured pay first, then JD text."""
    if salary_raw:
        structured, blocked_predicted = _parse_structured_salary(salary_raw, fx_rates)
        if structured is not None:
            return structured
        if blocked_predicted:
            return None

    if description_text:
        return _parse_text_salary(description_text, fx_rates, salary_source="parsed")
    return None
