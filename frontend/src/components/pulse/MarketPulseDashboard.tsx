"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  ArrowRight,
  Briefcase,
  Building2,
  CalendarClock,
  Database,
  DollarSign,
  Globe2,
  Loader2,
} from "lucide-react";

import { EChartBox } from "@/components/charts/EChartBox";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DEFAULT_FX_INR_PER_USD, formatPct, formatSalary } from "@/lib/formatters";
import type {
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
}

const ROLE_COLORS: Record<RoleFamily, string> = {
  "SWE / Full-Stack": "#38bdf8",
  "AI / ML": "#34d399",
  "Data / Cloud": "#a78bfa",
};

export function MarketPulseDashboard({
  pulse,
  syncMeta,
  skillDemand,
}: MarketPulseDashboardProps) {
  const { role, region, currency, theme, buildHref } = useGlobalFilters();
  const [explorerOpen, setExplorerOpen] = useState(false);

  const fxRate = syncMeta.fx?.inr_per_usd ?? DEFAULT_FX_INR_PER_USD;
  const minSegmentN = pulse.min_segment_n ?? 30;
  const axisColor = theme === "dark" ? "#94a3b8" : "#475569";
  const splitColor = theme === "dark" ? "#1e293b" : "#e2e8f0";
  const labelColor = theme === "dark" ? "#e2e8f0" : "#0f172a";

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
    const companiesEstimate =
      role === "All" && region === "All"
        ? pulse.summary.companies_count
        : latestPoints.reduce((maxVal, p) => Math.max(maxVal, p.companies_count), 0);

    return {
      totalOpen,
      totalRemote,
      remotePct,
      companiesCount: companiesEstimate,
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
      itemStyle: { color: ROLE_COLORS[rf], borderRadius: dates.length === 1 ? [4, 4, 0, 0] : 0 },
      areaStyle: dates.length > 1 ? { opacity: 0.18 } : undefined,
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
  }, [axisColor, filteredSeries, role, splitColor]);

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
          itemStyle: { color: "#38bdf8" },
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
          itemStyle: { color: "#f59e0b", borderRadius: [0, 4, 4, 0] },
          data: rolesToShow.map((rf) =>
            latestPoints
              .filter((p) => p.role_family === rf && p.region === "India")
              .reduce((sum, p) => sum + p.open_jobs, 0)
          ),
        },
      ],
    };
  }, [axisColor, filteredSeries, labelColor, pulse.run_date, splitColor]);

  const daysCollected = useMemo(
    () => new Set(pulse.daily_series.map((p) => p.metric_date)).size,
    [pulse.daily_series]
  );

  const topSkillsForFilter = useMemo(() => {
    return skillDemand.skills
      .map((s) => {
        const count =
          region === "India"
            ? s.india_jobs
            : role === "SWE / Full-Stack"
              ? s.swe_jobs
              : role === "AI / ML"
                ? s.ai_ml_jobs
                : role === "Data / Cloud"
                  ? s.data_cloud_jobs
                  : s.job_count;
        return { ...s, activeCount: count };
      })
      .sort((a, b) => b.activeCount - a.activeCount)
      .slice(0, 8);
  }, [region, role, skillDemand.skills]);

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">
            Market Pulse
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Live ATS and public board telemetry across engineering, AI/ML, and data roles.
          </p>
        </div>

        <Button
          type="button"
          onClick={() => setExplorerOpen((prev) => !prev)}
          variant={explorerOpen ? "secondary" : "default"}
          className="gap-2"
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

      {/* KPI Ribbon */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Open Target Roles</span>
              <Briefcase className="size-4 text-sky-400" />
            </CardDescription>
            <CardTitle className="text-3xl font-bold tabular-nums">
              {latestMetrics.totalOpen.toLocaleString()}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            Filtered from {syncMeta.total_bronze_rows.toLocaleString()} raw ATS rows
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Disclosed Median ({currency})</span>
              <DollarSign className="size-4 text-emerald-400" />
            </CardDescription>
            <CardTitle
              data-testid="kpi-median-salary"
              className="text-2xl font-bold tabular-nums"
            >
              {latestMetrics.salaryMasked || latestMetrics.medianUsd == null
                ? "Not enough data"
                : formatSalary(
                    latestMetrics.medianUsd,
                    currency,
                    fxRate,
                    latestMetrics.medianInr
                  )}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {latestMetrics.salaryMasked
              ? `Masked: n=${latestMetrics.nSalaries} < ${minSegmentN} (${formatPct(
                  latestMetrics.disclosureRate
                )} disclosed)`
              : `n=${latestMetrics.nSalaries.toLocaleString()} salaries (${formatPct(
                  latestMetrics.disclosureRate
                )} disclosed)`}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Remote Role Share</span>
              <Globe2 className="size-4 text-emerald-400" />
            </CardDescription>
            <CardTitle className="text-3xl font-bold tabular-nums">
              {latestMetrics.remotePct}%
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {latestMetrics.totalRemote.toLocaleString()} remote listings in slice
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Active Companies & History</span>
              <Building2 className="size-4 text-violet-400" />
            </CardDescription>
            <CardTitle className="text-3xl font-bold tabular-nums">
              {latestMetrics.companiesCount.toLocaleString()}
            </CardTitle>
          </CardHeader>
          <CardContent className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <CalendarClock className="size-3.5" />
            <span>
              {daysCollected} {daysCollected === 1 ? "day" : "days"} since {pulse.history_start_date}
            </span>
          </CardContent>
        </Card>
      </section>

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
              Active ATS openings across major engineering tracks (`min_segment_n={minSegmentN}`).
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
                Sample-guarded disclosed salaries alongside open job demand.
              </CardDescription>
            </div>
            <Link
              href={buildHref("/skills")}
              className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:underline"
            >
              <span>Open Skill Constellation</span>
              <ArrowRight className="size-3.5" />
            </Link>
          </CardHeader>
          <CardContent className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {topSkillsForFilter.map((sk) => (
              <div
                key={sk.canonical_skill}
                className="flex items-center justify-between rounded-md border border-border/60 bg-background/50 px-3 py-2 text-xs"
              >
                <div>
                  <div className="font-medium text-foreground">{sk.canonical_skill}</div>
                  <div className="text-[11px] text-muted-foreground">{sk.skill_category}</div>
                </div>
                <div className="text-right font-mono tabular-nums">
                  <div className="font-semibold text-foreground">
                    {sk.activeCount.toLocaleString()} jobs
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    {sk.n_salaries >= minSegmentN && sk.median_salary_usd != null
                      ? formatSalary(sk.median_salary_usd, currency, fxRate, sk.median_salary_inr)
                      : `n=${sk.n_salaries} (<${minSegmentN})`}
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Source Feed Telemetry</CardTitle>
            <CardDescription>Direct ATS boards & attributed aggregators</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {Object.entries(syncMeta.sources).map(([src, info]) => (
              <div
                key={src}
                className="flex items-center justify-between rounded-md border border-border/60 px-2.5 py-1.5 text-xs"
              >
                <span className="capitalize text-foreground">{src}</span>
                <div className="flex items-center gap-2 font-mono">
                  <span>{info.row_count.toLocaleString()}</span>
                  <Badge
                    variant={info.status === "ok" ? "secondary" : "outline"}
                    className="h-4 px-1.5 text-[10px]"
                  >
                    {info.status}
                  </Badge>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
