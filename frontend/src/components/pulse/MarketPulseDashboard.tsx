"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  ArrowRight,
  Database,
  Loader2,
} from "lucide-react";

import { EChartBox } from "@/components/charts/EChartBox";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DEFAULT_FX_INR_PER_USD, formatPct, formatSalary } from "@/lib/formatters";
import { getSkillSliceMetrics } from "@/lib/skillSlice";
import type {
  IndiaSurveyBenchmarkPayload,
  MarketPulsePayload,
  RoleFamily,
  SkillDemandPayload,
  SyncMetaPayload,
} from "@/types/market";

const LazyJobExplorerPanel = dynamic(
  () => import("@/components/pulse/JobExplorerPanel").then((m) => m.JobExplorerPanel),
  {
    ssr: false,
    loading: () => (
      <Card>
        <CardContent className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" />
          <span>Loading DuckDB-Wasm browser SQL engine…</span>
        </CardContent>
      </Card>
    ),
  }
);

interface MarketPulseDashboardProps {
  pulse: MarketPulsePayload;
  syncMeta: SyncMetaPayload;
  skillDemand: SkillDemandPayload;
  indiaSurvey?: IndiaSurveyBenchmarkPayload;
}

const ROLE_COLORS_LIGHT: Record<RoleFamily, string> = {
  "SWE / Full-Stack": "#1D4ED8",
  "AI / ML": "#0F766E",
  "Data / Cloud": "#6366F1",
};

const ROLE_COLORS_DARK: Record<RoleFamily, string> = {
  "SWE / Full-Stack": "#60A5FA",
  "AI / ML": "#2DD4BF",
  "Data / Cloud": "#818CF8",
};

export function MarketPulseDashboard({
  pulse,
  syncMeta,
  skillDemand,
  indiaSurvey,
}: MarketPulseDashboardProps) {
  const { role, region, currency, theme, buildHref } = useGlobalFilters();
  const [explorerOpen, setExplorerOpen] = useState(false);

  const fxRate = syncMeta.fx?.inr_per_usd ?? DEFAULT_FX_INR_PER_USD;
  const minSegmentN = pulse.min_segment_n ?? 30;
  const axisColor = theme === "dark" ? "#949BA8" : "#5C6270";
  const splitColor = theme === "dark" ? "#262932" : "#E5E3DC";
  const labelColor = theme === "dark" ? "#F1F3F5" : "#14171F";
  const roleColors = theme === "dark" ? ROLE_COLORS_DARK : ROLE_COLORS_LIGHT;

  const filteredSeries = useMemo(() => {
    return pulse.daily_series.filter((point) => {
      const roleOk = role === "All" || point.role_family === role;
      const regionOk = region === "All" || point.region === region;
      return roleOk && regionOk;
    });
  }, [pulse.daily_series, region, role]);

  const latestMetrics = useMemo(() => {
    const latestPoints = filteredSeries.filter((point) => point.metric_date === pulse.run_date);
    const totalOpen = latestPoints.reduce((acc, p) => acc + p.open_jobs, 0);
    const totalRemote = latestPoints.reduce((acc, p) => acc + p.remote_jobs, 0);
    const remotePct = totalOpen > 0 ? Math.round((totalRemote / totalOpen) * 100) : 0;

    // Exact aggregate when unfiltered or single role/region match cleanly
    let nSalaries = latestPoints.reduce((acc, p) => acc + (p.n_salaries ?? 0), 0);
    let medianUsd: number | null | undefined = null;
    let medianInr: number | null | undefined = null;

    if (role === "All" && region === "All") {
      nSalaries = pulse.summary.n_salaries ?? nSalaries;
      medianUsd = pulse.summary.median_salary_usd;
      medianInr = pulse.summary.median_salary_inr;
    } else if (role !== "All" && region === "All") {
      const match = pulse.summary.by_role_family.find((r) => r.role_family === role);
      nSalaries = match?.n_salaries ?? nSalaries;
      medianUsd = match?.median_salary_usd;
      medianInr = match?.median_salary_inr;
    } else if (role === "All" && region !== "All") {
      const match = pulse.summary.by_region.find((r) => r.region === region);
      nSalaries = match?.n_salaries ?? nSalaries;
      medianUsd = match?.median_salary_usd;
      medianInr = match?.median_salary_inr;
    } else if (latestPoints.length === 1) {
      nSalaries = latestPoints[0].n_salaries ?? 0;
      medianUsd = latestPoints[0].median_salary_usd;
      medianInr = latestPoints[0].median_salary_inr;
    }

    const disclosureRate = totalOpen > 0 ? nSalaries / totalOpen : 0;
    let companiesCount = latestPoints.reduce((maxVal, p) => Math.max(maxVal, p.companies_count), 0);
    if (role === "All" && region === "All") {
      companiesCount = pulse.summary.companies_count;
    } else if (role !== "All" && region === "All") {
      companiesCount =
        pulse.summary.by_role_family.find((r) => r.role_family === role)?.companies_count ??
        companiesCount;
    } else if (role === "All" && region !== "All") {
      companiesCount =
        pulse.summary.by_region.find((r) => r.region === region)?.companies_count ?? companiesCount;
    } else {
      companiesCount =
        pulse.summary.by_role_region?.find(
          (r) => r.role_family === role && r.region === region
        )?.companies_count ??
        (latestPoints.length === 1 ? latestPoints[0].companies_count : companiesCount);
    }

    return {
      totalOpen,
      totalRemote,
      remotePct,
      companiesCount,
      nSalaries,
      disclosureRate,
      medianUsd,
      medianInr,
      salaryMasked: nSalaries < minSegmentN,
    };
  }, [filteredSeries, minSegmentN, pulse, region, role]);

  const trendOption: EChartsOption = useMemo(() => {
    const dates = Array.from(new Set(filteredSeries.map((point) => point.metric_date))).sort();
    const activeRoles: RoleFamily[] =
      role === "All" ? ["SWE / Full-Stack", "AI / ML", "Data / Cloud"] : [role];

    const series = activeRoles.map((rf) => ({
      name: rf,
      type: dates.length > 1 ? ("line" as const) : ("bar" as const),
      stack: "total",
      smooth: true,
      barMaxWidth: 44,
      itemStyle: { color: roleColors[rf], borderRadius: dates.length === 1 ? [3, 3, 0, 0] : 0 },
      areaStyle: dates.length > 1 ? { opacity: 0.14 } : undefined,
      data: dates.map((d) =>
        filteredSeries
          .filter((p) => p.metric_date === d && p.role_family === rf)
          .reduce((sum, p) => sum + p.open_jobs, 0)
      ),
    }));

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: { bottom: 0, textStyle: { color: axisColor, fontSize: 12 } },
      grid: { left: 48, right: 20, top: 20, bottom: 44 },
      xAxis: {
        type: "category",
        data: dates,
        axisLabel: { color: axisColor },
        axisLine: { lineStyle: { color: splitColor } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: axisColor },
        splitLine: { lineStyle: { color: splitColor } },
      },
      series,
    };
  }, [axisColor, filteredSeries, role, roleColors, splitColor]);

  const breakdownOption: EChartsOption = useMemo(() => {
    const latestPoints = filteredSeries.filter((point) => point.metric_date === pulse.run_date);
    const rolesToShow: RoleFamily[] = ["SWE / Full-Stack", "AI / ML", "Data / Cloud"];

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      legend: { bottom: 0, textStyle: { color: axisColor, fontSize: 12 } },
      grid: { left: 120, right: 24, top: 16, bottom: 44 },
      xAxis: {
        type: "value",
        axisLabel: { color: axisColor },
        splitLine: { lineStyle: { color: splitColor } },
      },
      yAxis: {
        type: "category",
        data: rolesToShow,
        axisLabel: { color: labelColor, fontSize: 12 },
        axisLine: { lineStyle: { color: splitColor } },
      },
      series: [
        {
          name: "Global",
          type: "bar",
          stack: "region",
          itemStyle: { color: theme === "dark" ? "#60A5FA" : "#1D4ED8" },
          data: rolesToShow.map((rf) =>
            latestPoints
              .filter((p) => p.role_family === rf && p.region === "Global")
              .reduce((sum, p) => sum + p.open_jobs, 0)
          ),
        },
        {
          name: "India",
          type: "bar",
          stack: "region",
          itemStyle: {
            color: theme === "dark" ? "#F59E0B" : "#D97706",
            borderRadius: [0, 3, 3, 0],
          },
          data: rolesToShow.map((rf) =>
            latestPoints
              .filter((p) => p.role_family === rf && p.region === "India")
              .reduce((sum, p) => sum + p.open_jobs, 0)
          ),
        },
      ],
    };
  }, [axisColor, filteredSeries, labelColor, pulse.run_date, splitColor, theme]);

  const daysCollected = useMemo(
    () => new Set(pulse.daily_series.map((p) => p.metric_date)).size,
    [pulse.daily_series]
  );

  const sourceEntries = useMemo(() => Object.entries(syncMeta.sources), [syncMeta.sources]);
  const activeSources = useMemo(
    () => sourceEntries.filter(([, info]) => info.status !== "skipped" || info.row_count > 0),
    [sourceEntries]
  );
  const skippedSourceNames = useMemo(
    () =>
      sourceEntries
        .filter(([, info]) => info.status === "skipped" && info.row_count === 0)
        .map(([src]) => src.replace("_", " ")),
    [sourceEntries]
  );
  const isGlobalFxInr = currency === "INR" && region !== "India";

  const topSkillsForFilter = useMemo(() => {
    return skillDemand.skills
      .map((s) => {
        const slice = getSkillSliceMetrics(s, skillDemand, role, region);
        return { ...s, slice };
      })
      .filter((s) => s.slice.jobs > 0)
      .sort((a, b) => b.slice.jobs - a.slice.jobs)
      .slice(0, 8);
  }, [region, role, skillDemand]);

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl font-medium tracking-tight text-foreground">
            Market Pulse
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Live ATS and hiring board benchmark across software, AI/ML, and data engineering roles.
          </p>
        </div>

        <Button
          type="button"
          onClick={() => setExplorerOpen((prev) => !prev)}
          variant={explorerOpen ? "secondary" : "default"}
          className="w-fit gap-2"
          data-testid="toggle-job-explorer"
        >
          <Database className="size-4" />
          <span>
            {explorerOpen
              ? "Hide Job Explorer"
              : `Explore All ${pulse.summary.total_open_jobs.toLocaleString()} Open Jobs`}
          </span>
        </Button>
      </section>

      {/* Unified Editorial Metric Strip */}
      <section className="grid grid-cols-1 divide-y divide-border rounded-lg border border-border bg-card shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
        <div className="flex flex-col gap-1.5 px-5 py-4">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Open Target Roles
          </span>
          <span className="font-serif text-3xl font-medium tabular-nums text-foreground">
            {latestMetrics.totalOpen.toLocaleString()}
          </span>
          <span className="text-xs text-muted-foreground">
            From {syncMeta.total_bronze_rows.toLocaleString()} ingested postings
          </span>
        </div>

        <div className="flex flex-col gap-1.5 px-5 py-4">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Disclosed Median ({currency})
          </span>
          <span
            data-testid="kpi-median-salary"
            className="font-serif text-3xl font-medium tabular-nums text-foreground"
          >
            {latestMetrics.salaryMasked || latestMetrics.medianUsd == null
              ? "Not enough data"
              : formatSalary(
                  latestMetrics.medianUsd,
                  currency,
                  fxRate,
                  latestMetrics.medianInr
                )}
          </span>
          <span className="text-xs text-muted-foreground">
            {latestMetrics.salaryMasked
              ? `Masked: n=${latestMetrics.nSalaries} < ${minSegmentN} (${formatPct(
                  latestMetrics.disclosureRate
                )} disclosed)`
              : `n=${latestMetrics.nSalaries.toLocaleString()} ${
                  isGlobalFxInr ? "Global USD roles at FX" : "salaries"
                } (${formatPct(latestMetrics.disclosureRate)} disclosed)`}
          </span>
        </div>

        <div className="flex flex-col gap-1.5 px-5 py-4">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Remote Role Share
          </span>
          <span className="font-serif text-3xl font-medium tabular-nums text-foreground">
            {latestMetrics.remotePct}%
          </span>
          <span className="text-xs text-muted-foreground">
            {latestMetrics.totalRemote.toLocaleString()} remote listings in slice
          </span>
        </div>

        <div className="flex flex-col gap-1.5 px-5 py-4">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Active Employers
          </span>
          <span className="font-serif text-3xl font-medium tabular-nums text-foreground">
            {latestMetrics.companiesCount.toLocaleString()}
          </span>
          <span className="text-xs text-muted-foreground">
            {daysCollected} {daysCollected === 1 ? "day" : "days"} observed since{" "}
            {pulse.history_start_date}
          </span>
        </div>
      </section>

      {/* Clarify Global USD->INR FX conversion & surface real India domestic pay when INR or India is selected */}
      {(isGlobalFxInr || region === "India") && indiaSurvey && (
        <section
          data-testid="india-pulse-reference"
          className={`flex flex-col gap-2 rounded-lg border px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between ${
            isGlobalFxInr
              ? "border-amber-500/35 bg-amber-500/10 text-amber-900 dark:text-amber-200"
              : "border-border bg-card text-foreground"
          }`}
        >
          <div className="flex flex-col gap-1">
            {isGlobalFxInr ? (
              <span>
                <strong>Why INR shows ~₹190–220 LPA above:</strong> <strong>Region</strong> is set
                to <strong>{region}</strong>, so live pay cards convert US/Global USD salaries (
                <code>$200k+ × ₹{fxRate}</code>).
              </span>
            ) : (
              <span>
                <strong>Live India ATS salaries ({latestMetrics.nSalaries} &lt; {minSegmentN}) are masked above</strong>{" "}
                because Indian ATS boards rarely publish CTC.
              </span>
            )}
            <span className="font-mono text-[11px] text-muted-foreground">
              Domestic India Reference ({indiaSurvey.source_name}, n={indiaSurvey.overall.n_responses}):{" "}
              {indiaSurvey.by_experience
                .filter((row) => !row.masked && row.p50_lpa != null)
                .map((row) => `${row.segment.split(" (")[0]} ₹${row.p50_lpa!.toFixed(1)}L`)
                .join(" · ")}
            </span>
          </div>
          <Link
            href={buildHref("/salary")}
            className="inline-flex shrink-0 items-center gap-1 font-medium text-primary hover:underline"
          >
            <span>India Pay Breakdown</span>
            <ArrowRight className="size-3.5" />
          </Link>
        </section>
      )}

      {/* Lazy DuckDB-Wasm Job Table */}
      {explorerOpen && <LazyJobExplorerPanel fxRate={fxRate} />}

      {/* Charts */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Open Job Volume by Role Family</CardTitle>
            <CardDescription>
              {daysCollected < 7
                ? `Collecting daily snapshots since ${pulse.history_start_date} (${daysCollected} day recorded).`
                : "Daily open posting trend."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox option={trendOption} height={290} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">India vs. Global Distribution</CardTitle>
            <CardDescription>
              Active ATS openings across major engineering tracks (min. sample n={minSegmentN}).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox option={breakdownOption} height={290} />
          </CardContent>
        </Card>
      </section>

      {/* Top Skills Preview + Source Health */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base">Top Extracted Technical Skills</CardTitle>
              <CardDescription>
                Sample-guarded disclosed salaries alongside open job demand
                {currency === "INR" ? " (USD converted at nominal FX)" : ""}.
              </CardDescription>
            </div>
            <Link
              href={buildHref("/skills")}
              className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              <span>Explore Skill Ecosystem</span>
              <ArrowRight className="size-3.5" />
            </Link>
          </CardHeader>
          <CardContent className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {topSkillsForFilter.map((sk) => (
              <div
                key={sk.canonical_skill}
                className="flex items-center justify-between rounded-md border border-border bg-muted/40 px-3 py-2.5 text-xs"
              >
                <div>
                  <div className="font-medium text-foreground">{sk.canonical_skill}</div>
                  <div className="text-[11px] text-muted-foreground">{sk.skill_category}</div>
                </div>
                <div className="text-right font-mono tabular-nums">
                  <div className="font-semibold text-foreground">
                    {sk.slice.jobs.toLocaleString()} jobs
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    {!sk.slice.salaryMasked && sk.slice.medianUsd != null
                      ? `${formatSalary(sk.slice.medianUsd, currency, fxRate, sk.slice.medianInr)}${
                          isGlobalFxInr ? " (Global FX)" : ""
                        }`
                      : `Masked · n=${sk.slice.nSalaries} (<${minSegmentN})`}
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Source Feed Health</CardTitle>
            <CardDescription>Direct ATS boards &amp; attributed feeds</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col divide-y divide-border/70">
            {activeSources.map(([src, info]) => (
              <div
                key={src}
                className="flex items-center justify-between py-2 text-xs first:pt-0 last:pb-0"
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`size-1.5 rounded-full ${
                      info.status === "ok" ? "bg-teal-600" : "bg-muted-foreground/50"
                    }`}
                  />
                  <span className="capitalize text-foreground">{src.replace("_", " ")}</span>
                </div>
                <span className="font-mono text-muted-foreground">
                  {info.row_count > 0 ? info.row_count.toLocaleString() : info.status}
                </span>
              </div>
            ))}
            {skippedSourceNames.length > 0 && (
              <p className="pt-2.5 text-[11px] capitalize text-muted-foreground">
                Optional API feeds inactive (keys unset): {skippedSourceNames.join(", ")}
              </p>
            )}
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
