"""Unit tests for structured and regex salary parsing + FX normalization."""

from __future__ import annotations

import json

from pipeline.ingestion.salary_parser import parse_salary

FX_RATES = {
    "USD": 1.0,
    "INR": 84.5,
    "EUR": 0.92,
    "GBP": 0.79,
    "CAD": 1.40,
}


def test_greenhouse_pay_input_ranges_in_cents() -> None:
    """Greenhouse pay_input_ranges divide min_cents/max_cents by 100."""
    raw = json.dumps([{"min_cents": 15000000, "max_cents": 20000000, "currency_type": "USD"}])
    res = parse_salary(raw, "", FX_RATES)
    assert res is not None
    assert res.salary_source == "structured"
    assert res.salary_min_usd == 150_000.0
    assert res.salary_max_usd == 200_000.0
    assert res.salary_mid_usd == 175_000.0
    assert res.salary_mid_inr == round(175_000.0 * 84.5, 2)


def test_ashby_and_lever_and_himalayas_structured() -> None:
    """Ashby summaryComponents, Lever salaryRange, and Himalayas EUR convert cleanly."""
    ashby_raw = json.dumps(
        {
            "summaryComponents": [
                {
                    "compensationType": "Salary",
                    "currencyCode": "USD",
                    "interval": "1 YEAR",
                    "minValue": 180000,
                    "maxValue": 220000,
                }
            ]
        }
    )
    res_a = parse_salary(ashby_raw, "", FX_RATES)
    assert res_a is not None
    assert res_a.salary_mid_usd == 200_000.0

    lever_raw = json.dumps(
        {"min": 2112500, "max": 2535000, "currency": "INR", "interval": "per-year-salary"}
    )
    res_l = parse_salary(lever_raw, "", FX_RATES)
    assert res_l is not None
    assert res_l.salary_currency_orig == "INR"
    assert 27_000.0 <= res_l.salary_mid_usd <= 28_000.0

    him_eur = json.dumps({"min": 80000, "max": 100000, "currency": "EUR", "period": "year"})
    res_h = parse_salary(him_eur, "", FX_RATES)
    assert res_h is not None
    assert res_h.salary_currency_orig == "EUR"
    assert round(90_000 / 0.92, 2) == res_h.salary_mid_usd


def test_adzuna_predicted_salary_dropped() -> None:
    """Adzuna postings with salary_is_predicted=true must be dropped."""
    pred_raw = json.dumps(
        {
            "min": 1800000,
            "max": 2400000,
            "currency": "INR",
            "period": "year",
            "salary_is_predicted": True,
        }
    )
    assert parse_salary(pred_raw, "Compensation $150k - $180k", FX_RATES) is None

    explicit_raw = json.dumps(
        {
            "min": 1800000,
            "max": 2400000,
            "currency": "INR",
            "period": "year",
            "salary_is_predicted": False,
        }
    )
    res = parse_salary(explicit_raw, "", FX_RATES)
    assert res is not None
    assert res.salary_source == "structured"


def test_text_salary_lpa_inr_usd_hourly_and_monthly() -> None:
    """Text parser handles LPA, ₹ commas, $k shorthand, hourly, and monthly figures."""
    lpa = parse_salary(None, "Package: 12-18 LPA based on experience.", FX_RATES)
    assert lpa is not None
    assert lpa.salary_source == "parsed"
    assert lpa.salary_currency_orig == "INR"
    assert round(lpa.salary_mid_inr) == 1_500_000

    inr_commas = parse_salary(None, "Base pay ₹15,00,000 - ₹21,00,000 per year.", FX_RATES)
    assert inr_commas is not None
    assert round(inr_commas.salary_mid_inr) == 1_800_000

    usd_k = parse_salary(None, "Salary range: $120k-$150k plus equity.", FX_RATES)
    assert usd_k is not None
    assert usd_k.salary_mid_usd == 135_000.0

    shorthand = parse_salary(None, "Base compensation: $130-160k annually.", FX_RATES)
    assert shorthand is not None
    assert shorthand.salary_mid_usd == 145_000.0

    hourly = parse_salary(None, "Contract rate: $65 - $85 / hour.", FX_RATES)
    assert hourly is not None
    assert hourly.salary_mid_usd == 75.0 * 2_080.0

    monthly = parse_salary(None, "Compensation: $8,000 - $10,000 per month.", FX_RATES)
    assert monthly is not None
    assert monthly.salary_mid_usd == 9_000.0 * 12.0


def test_rejects_noise_and_out_of_bounds_figures() -> None:
    """Funding rounds, 401k, stipends, and extreme bounds are rejected."""
    assert parse_salary(None, "We raised $150M Series B and offer 401(k) match.", FX_RATES) is None
    assert parse_salary(None, "Includes $2,000 annual learning stipend.", FX_RATES) is None
    assert parse_salary(None, "Compensation $500/year", FX_RATES) is None
    assert parse_salary(None, "Compensation $5,000,000/year", FX_RATES) is None
    assert (
        parse_salary(
            None,
            "New hire equity: $24,000 - $36,000 USD. Annual Refresh: $7,500.",
            FX_RATES,
        )
        is None
    )


def test_preceding_and_structured_monthly_hourly_periods() -> None:
    """Monthly/hourly cues before ranges, after gross/word separators, or in JSON titles work."""
    zoox = parse_salary(
        None,
        "Compensation: The monthly salary range for this position is $5,500 to $9,500.",
        FX_RATES,
    )
    assert zoox is not None
    assert zoox.salary_mid_usd == 7_500.0 * 12.0

    salland = parse_salary(
        None,
        "A competitive salary ranging from $3,500 to $4,500 gross per month.",
        FX_RATES,
    )
    assert salland is not None
    assert salland.salary_mid_usd == 4_000.0 * 12.0

    affirm_hr = parse_salary(
        None,
        "USA hourly base pay: $60.58. Remote-first benefits.",
        FX_RATES,
    )
    assert affirm_hr is not None
    assert round(affirm_hr.salary_mid_usd, 2) == round(60.58 * 2_080.0, 2)

    doordash_fellow = json.dumps(
        [
            {
                "title": "Base Pay (Monthly)",
                "blurb": "<p>The fellow starting pay will fall within the monthly pay range.</p>",
                "currency_type": "USD",
                "min_cents": 850_000,
                "max_cents": 1_600_000,
            }
        ]
    )
    dd_res = parse_salary(doordash_fellow, "", FX_RATES)
    assert dd_res is not None
    assert dd_res.salary_mid_usd == 12_250.0 * 12.0

    # Annual range whose PTO bullet mentions "hours/month" must remain annualized.
    doordash_annual = json.dumps(
        [
            {
                "title": "The national base pay range for this position within the United States",
                "blurb": "<p>For hourly roles: accrued at about 6.7 hours/month.</p>",
                "currency_type": "USD",
                "min_cents": 10_740_000,
                "max_cents": 15_800_000,
            }
        ]
    )
    dd_ann = parse_salary(doordash_annual, "", FX_RATES)
    assert dd_ann is not None
    assert dd_ann.salary_mid_usd == 132_700.0
