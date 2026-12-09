"use client";

import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Loader2, SlidersHorizontal, Sparkles } from "lucide-react";

import { EChartBox } from "@/components/charts/EChartBox";
import { BackendStatusBanner } from "@/components/layout/BackendStatusBanner";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { simulateSalary } from "@/lib/api";
import { DEFAULT_FX_INR_PER_USD, formatINR, formatSalary, formatSignedPct } from "@/lib/formatters";
import type {
  MarketRegion,
  RoleFamily,
  SalaryModelPayload,
  SalarySimulateResponse,
  SyncMetaPayload,
} from "@/types/market";

interface SalaryStudioProps {
  salaryModel: SalaryModelPayload;
  syncMeta: SyncMetaPayload;
}

export function SalaryStudio({ salaryModel, syncMeta }: SalaryStudioProps) {
  const { role, region, currency, setCurrency, theme } = useGlobalFilters();
  const fxRate = syncMeta.fx?.inr_per_usd ?? DEFAULT_FX_INR_PER_USD;
  const axisColor = theme === "dark" ? "#949BA8" : "#5C6270";
  const splitColor = theme === "dark" ? "#262932" : "#E5E3DC";
  const labelColor = theme === "dark" ? "#F1F3F5" : "#14171F";

  const [simRole, setSimRole] = useState<RoleFamily>(role === "All" ? "AI / ML" : role);
  const [simSeniority, setSimSeniority] = useState<string>("Senior");
  const [simRegion, setSimRegion] = useState<MarketRegion>(region === "All" ? "Global" : region);
  const [simWorkMode, setSimWorkMode] = useState<string>("remote");
  const [selectedSkills, setSelectedSkills] = useState<string[]>([
    "Python",
    "PyTorch",
    "LLMs",
    "Kubernetes",
  ]);
  const [skillSearch, setSkillSearch] = useState("");
  const [simResult, setSimResult] = useState<SalarySimulateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const visibleSkillOptions = useMemo(() => {
    const q = skillSearch.trim().toLowerCase();
    return salaryModel.top_skills
      .filter((s) => !q || s.toLowerCase().includes(q))
      .slice(0, 36);
  }, [salaryModel.top_skills, skillSearch]);

  const toggleSkill = (sk: string) => {
    setSelectedSkills((prev) =>
      prev.includes(sk) ? prev.filter((item) => item !== sk) : [...prev.slice(0, 14), sk]
    );
  };

  const handleSimulate = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await simulateSalary({
        role_family: simRole,
        seniority: simSeniority,
        region: simRegion,
        work_mode: simWorkMode,
        skills: selectedSkills,
      });
      setSimResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run simulation.");
    } finally {
      setLoading(false);
    }
  };

  const associationsOption: EChartsOption = useMemo(() => {
    const topPos = [...salaryModel.top_positive_skills].slice(0, 10);
    const topNeg = [...salaryModel.top_negative_skills].slice(0, 8);
    const combined = [...topNeg.reverse(), ...topPos.reverse()];

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 160, right: 28, top: 16, bottom: 28 },
      xAxis: {
        type: "value",
        axisLabel: { color: axisColor, formatter: "{value}%" },
        splitLine: { lineStyle: { color: splitColor } },
      },
      yAxis: {
        type: "category",
        data: combined.map((c) => `${c.canonical_skill} (n=${c.n_salaried_jobs})`),
        axisLabel: { color: labelColor, fontSize: 11 },
        axisLine: { lineStyle: { color: splitColor } },
      },
      series: [
        {
          name: "Controlled Association (%)",
          type: "bar",
          data: combined.map((c) => ({
            value: c.association_pct,
            itemStyle: {
              color:
                c.association_pct >= 0
                  ? theme === "dark"
                    ? "#2DD4BF"
                    : "#0F766E"
                  : theme === "dark"
                    ? "#F87171"
                    : "#C2410C",
              borderRadius: c.association_pct >= 0 ? [0, 3, 3, 0] : [3, 0, 0, 3],
            },
          })),
        },
      ],
    };
  }, [axisColor, labelColor, salaryModel.top_negative_skills, salaryModel.top_positive_skills, splitColor, theme]);

  const boxplotOption: EChartsOption = useMemo(() => {
    const segRows = [
      ...(salaryModel.segment_baselines.role_family ?? []),
      ...(salaryModel.segment_baselines.seniority ?? []),
    ].filter(
      (r) =>
        r.segment !== "unknown" &&
        r.p10_usd != null &&
        r.p25_usd != null &&
        r.median_usd != null &&
        r.p75_usd != null &&
        r.p90_usd != null
    );

    const scale = currency === "INR" ? fxRate / 100_000 : 1 / 1000;
    const unitLabel = currency === "INR" ? "LPA (₹)" : "USD ($k)";

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "item" },
      grid: { left: 64, right: 24, top: 24, bottom: 56 },
      xAxis: {
        type: "category",
        data: segRows.map((r) => `${r.segment}\n(n=${r.n_salaries})`),
        axisLabel: { color: axisColor, fontSize: 10, interval: 0, rotate: 15 },
        axisLine: { lineStyle: { color: splitColor } },
      },
      yAxis: {
        type: "value",
        name: unitLabel,
        nameTextStyle: { color: axisColor, fontSize: 11 },
        axisLabel: {
          color: axisColor,
          formatter: (val: number) => (currency === "INR" ? `₹${Math.round(val)}L` : `$${Math.round(val)}k`),
        },
        splitLine: { lineStyle: { color: splitColor } },
      },
      series: [
        {
          name: `Disclosed Band (${unitLabel})`,
          type: "boxplot",
          itemStyle: {
            color: theme === "dark" ? "rgba(96, 165, 250, 0.20)" : "rgba(29, 78, 216, 0.14)",
            borderColor: theme === "dark" ? "#60A5FA" : "#1D4ED8",
            borderWidth: 1.5,
          },
          data: segRows.map((r) => [
            Math.round((r.p10_usd ?? 0) * scale),
            Math.round((r.p25_usd ?? 0) * scale),
            Math.round((r.median_usd ?? 0) * scale),
            Math.round((r.p75_usd ?? 0) * scale),
            Math.round((r.p90_usd ?? 0) * scale),
          ]),
        },
      ],
    };
  }, [axisColor, currency, fxRate, salaryModel.segment_baselines, splitColor, theme]);

  const seniorities = salaryModel.categories.seniority.filter((s) => s !== "unknown");

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl font-medium tracking-tight text-foreground">
            Salary Intelligence &amp; Simulator
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Evaluated on {salaryModel.n_training_rows.toLocaleString()} disclosed salaries across{" "}
            {salaryModel.n_company_groups} employers using company-grouped cross-validation.
          </p>
        </div>
        <BackendStatusBanner />
      </section>

      <p className="border-l-2 border-primary/40 pl-3.5 text-xs text-muted-foreground">
        <strong className="font-medium text-foreground">Association, not cause:</strong>{" "}
        {salaryModel.methodology_note}
      </p>

      {/* Interactive Simulator */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 font-sans text-base font-semibold">
              <SlidersHorizontal className="size-4 text-primary" />
              <span>What-If Compensation Simulator</span>
            </CardTitle>
            <CardDescription>
              Select role attributes and up to 15 technical skills to query the{" "}
              <strong className="uppercase">{salaryModel.chosen_model}</strong> model.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-muted-foreground">Role Family</span>
                <select
                  value={simRole}
                  onChange={(e) => setSimRole(e.target.value as RoleFamily)}
                  className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground"
                >
                  {salaryModel.categories.role_family.map((rf) => (
                    <option key={rf} value={rf}>
                      {rf}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-muted-foreground">Seniority</span>
                <select
                  value={simSeniority}
                  onChange={(e) => setSimSeniority(e.target.value)}
                  className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground"
                >
                  {[...seniorities, "unknown"].map((sen) => (
                    <option key={sen} value={sen}>
                      {sen}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-muted-foreground">Region</span>
                <select
                  value={simRegion}
                  onChange={(e) => setSimRegion(e.target.value as MarketRegion)}
                  className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground"
                >
                  {salaryModel.categories.region.map((reg) => (
                    <option key={reg} value={reg}>
                      {reg}
                    </option>
                  ))}
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-muted-foreground">Work Mode</span>
                <select
                  value={simWorkMode}
                  onChange={(e) => setSimWorkMode(e.target.value)}
                  className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground"
                >
                  {salaryModel.categories.work_mode.map((wm) => (
                    <option key={wm} value={wm}>
                      {wm}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-muted-foreground">
                  Selected Stack ({selectedSkills.length}/15)
                </span>
                <input
                  type="search"
                  value={skillSearch}
                  onChange={(e) => setSkillSearch(e.target.value)}
                  placeholder="Filter model skills…"
                  aria-label="Filter model skills"
                  className="h-7 rounded-md border border-input bg-background px-2.5 text-xs text-foreground"
                />
              </div>
              <div className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto rounded-md border border-border/60 bg-background/40 p-2.5">
                {visibleSkillOptions.map((sk) => {
                  const active = selectedSkills.includes(sk);
                  return (
                    <button
                      key={sk}
                      type="button"
                      onClick={() => toggleSkill(sk)}
                      className={
                        active
                          ? "rounded-full border border-primary bg-primary/10 px-2.5 py-1 text-xs font-medium text-primary"
                          : "rounded-full border border-border bg-background px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                      }
                    >
                      {sk}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex items-center justify-between gap-2">
              <Button
                type="button"
                onClick={() => void handleSimulate()}
                disabled={loading}
                data-testid="run-salary-sim"
                className="gap-2"
              >
                {loading ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
                <span>{loading ? "Predicting…" : "Estimate Salary Range"}</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setSelectedSkills([])}
              >
                Clear skills
              </Button>
            </div>

            {error && (
              <div className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
                {error}
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2" data-testid="salary-sim-output">
          <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <CardTitle className="text-base">Predicted Compensation Band</CardTitle>
              <CardDescription>
                Empirical IQR in {currency === "INR" ? "Indian Rupees (₹)" : "US Dollars ($)"}{" "}
                (FX ₹{fxRate.toFixed(2)}/$).
              </CardDescription>
            </div>
            <div
              className="flex shrink-0 items-center gap-0.5 rounded-md border border-border bg-muted/60 p-0.5 text-[11px]"
              role="group"
              aria-label="Switch salary prediction currency"
              data-testid="salary-currency-switch"
            >
              <button
                type="button"
                onClick={() => setCurrency("USD")}
                className={`rounded px-2 py-1 font-medium transition-colors ${
                  currency === "USD"
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                Dollars ($)
              </button>
              <button
                type="button"
                onClick={() => setCurrency("INR")}
                className={`rounded px-2 py-1 font-medium transition-colors ${
                  currency === "INR"
                    ? "bg-card text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                Rupees (₹)
              </button>
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {simResult ? (
              <>
                <div className="rounded-lg border border-border bg-muted/40 p-4">
                  <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                    Model Point Estimate
                  </div>
                  <div className="mt-1 font-serif text-4xl font-medium tabular-nums text-foreground">
                    {formatSalary(
                      simResult.point_estimate_usd,
                      currency,
                      fxRate,
                      simResult.point_estimate_inr
                    )}
                  </div>
                  <div className="mt-1 font-mono text-xs text-muted-foreground">
                    {currency === "INR"
                      ? `${formatINR(simResult.point_estimate_inr ?? simResult.point_estimate_usd * fxRate, false)} / yr · ≈ ${formatSalary(simResult.point_estimate_usd, "USD", fxRate)}`
                      : `≈ ${formatSalary(simResult.point_estimate_usd, "INR", fxRate, simResult.point_estimate_inr)} (${formatINR(simResult.point_estimate_inr ?? simResult.point_estimate_usd * fxRate, false)})`}
                  </div>
                  <div className="mt-1.5 font-mono text-xs text-muted-foreground">
                    IQR Band:{" "}
                    {formatSalary(
                      simResult.low_estimate_usd,
                      currency,
                      fxRate,
                      simResult.low_estimate_inr
                    )}{" "}
                    –{" "}
                    {formatSalary(
                      simResult.high_estimate_usd,
                      currency,
                      fxRate,
                      simResult.high_estimate_inr
                    )}
                  </div>
                </div>

                <div className="flex flex-col gap-1.5">
                  <span className="text-xs font-medium text-foreground">
                    Matched Skill Associations
                  </span>
                  {simResult.matched_skill_associations.length === 0 ? (
                    <span className="text-xs text-muted-foreground">
                      No selected skills matched top model features.
                    </span>
                  ) : (
                    simResult.matched_skill_associations.map((item) => (
                      <div
                        key={item.canonical_skill}
                        className="flex items-center justify-between text-xs"
                      >
                        <span>{item.canonical_skill}</span>
                        <Badge variant="outline" className="font-mono">
                          {formatSignedPct(item.association_pct)}
                        </Badge>
                      </div>
                    ))
                  )}
                </div>

                <div className="space-y-1 border-t border-border/60 pt-3 text-[11px] text-muted-foreground">
                  <p>{simResult.sample_size_note}</p>
                  <p className="italic">{simResult.disclaimer}</p>
                </div>
              </>
            ) : (
              <div className="flex flex-1 flex-col items-center justify-center gap-2 py-12 text-center text-xs text-muted-foreground">
                <p>
                  Choose role parameters and click <strong>Estimate Salary Range</strong> to run a
                  live prediction.
                </p>
                <p className="font-mono">
                  Baseline disclosed median:{" "}
                  {formatSalary(salaryModel.baseline_median_usd, currency, fxRate)}
                </p>
              </div>
            )}
          </CardContent>
        </Card>
      </section>

      {/* Salary Boxplot Across Tracks & Seniority */}
      <Card data-testid="salary-boxplot-card">
        <CardHeader>
          <CardTitle className="text-base">
            Disclosed Compensation Distribution Boxplots (P10 / P25 / Median / P75 / P90)
          </CardTitle>
          <CardDescription>
            Empirical quantiles across role families and seniorities with disclosed sample size n
            (segments below n=30 masked; association, not cause).
          </CardDescription>
        </CardHeader>
        <CardContent>
          <EChartBox option={boxplotOption} height={320} />
        </CardContent>
      </Card>

      {/* Association Chart + Model Benchmarks */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">
              Controlled Skill Associations vs. Sample Size
            </CardTitle>
            <CardDescription>
              SHAP / Ridge controlled log-dollar associations holding role, seniority, region, and
              work mode constant.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox option={associationsOption} height={420} />
          </CardContent>
        </Card>

        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">GroupKFold Model Benchmark</CardTitle>
              <CardDescription>Held out strictly by company_domain</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3 text-xs">
              {(["lightgbm", "ridge"] as const).map((modelKey) => {
                const m = salaryModel.models[modelKey];
                const isWinner = salaryModel.chosen_model === modelKey;
                return (
                  <div
                    key={modelKey}
                    className={`rounded-md border p-3 ${
                      isWinner ? "border-primary/40 bg-primary/5" : "border-border"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold uppercase">{modelKey}</span>
                      {isWinner && <Badge>Chosen Model</Badge>}
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-1.5 font-mono text-[11px]">
                      <span>RMSE (log): {m.rmse_log}</span>
                      <span>R² (log): {m.r2_log}</span>
                      <span>
                        MAE ({currency}): {formatSalary(m.mae_usd, currency, fxRate)}
                      </span>
                      <span>
                        RMSE ({currency}): {formatSalary(m.rmse_usd, currency, fxRate)}
                      </span>
                    </div>
                  </div>
                );
              })}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Seniority Medians (Masked &lt; 30)</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-1.5 text-xs">
              {(salaryModel.segment_baselines.seniority ?? []).map((row) => (
                <div key={row.segment} className="flex items-center justify-between">
                  <span className="text-muted-foreground">
                    {row.segment} <span className="font-mono">(n={row.n_salaries})</span>
                  </span>
                  <span className="font-mono font-medium">
                    {row.median_usd != null
                      ? formatSalary(row.median_usd, currency, fxRate)
                      : "Not enough data"}
                  </span>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      </section>
    </div>
  );
}
