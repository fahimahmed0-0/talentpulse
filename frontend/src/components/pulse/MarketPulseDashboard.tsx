"use client";

import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Briefcase, Building2, CalendarClock, Globe2 } from "lucide-react";

import { EChartBox } from "@/components/charts/EChartBox";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type {
  MarketPulsePayload,
  MarketRegion,
  RoleFamily,
  SyncMetaPayload,
} from "@/types/market";

interface MarketPulseDashboardProps {
  pulse: MarketPulsePayload;
  syncMeta: SyncMetaPayload;
}

const ROLE_FAMILIES: Array<"All" | RoleFamily> = [
  "All",
  "SWE / Full-Stack",
  "AI / ML",
  "Data / Cloud",
];

const REGIONS: Array<"All" | MarketRegion> = ["All", "India", "Global"];

const ROLE_COLORS: Record<RoleFamily, string> = {
  "SWE / Full-Stack": "#38bdf8",
  "AI / ML": "#34d399",
  "Data / Cloud": "#a78bfa",
};

export function MarketPulseDashboard({
  pulse,
  syncMeta,
}: MarketPulseDashboardProps) {
  const [selectedRole, setSelectedRole] = useState<"All" | RoleFamily>("All");
  const [selectedRegion, setSelectedRegion] = useState<"All" | MarketRegion>("All");

  const filteredSeries = useMemo(() => {
    return pulse.daily_series.filter((point) => {
      const roleOk = selectedRole === "All" || point.role_family === selectedRole;
      const regionOk = selectedRegion === "All" || point.region === selectedRegion;
      return roleOk && regionOk;
    });
  }, [pulse.daily_series, selectedRole, selectedRegion]);

  const latestMetrics = useMemo(() => {
    const latestPoints = filteredSeries.filter(
      (point) => point.metric_date === pulse.run_date
    );
    const totalOpen = latestPoints.reduce((acc, p) => acc + p.open_jobs, 0);
    const totalRemote = latestPoints.reduce((acc, p) => acc + p.remote_jobs, 0);
    const remotePct = totalOpen > 0 ? Math.round((totalRemote / totalOpen) * 100) : 0;

    // When unfiltered, use exact company count from summary; otherwise show max segment count
    const companiesEstimate =
      selectedRole === "All" && selectedRegion === "All"
        ? pulse.summary.companies_count
        : latestPoints.reduce((maxVal, p) => Math.max(maxVal, p.companies_count), 0);

    return {
      totalOpen,
      totalRemote,
      remotePct,
      companiesCount: companiesEstimate,
    };
  }, [filteredSeries, pulse.run_date, pulse.summary.companies_count, selectedRegion, selectedRole]);

  const trendOption: EChartsOption = useMemo(() => {
    const dates = Array.from(
      new Set(filteredSeries.map((point) => point.metric_date))
    ).sort();

    const activeRoles: RoleFamily[] =
      selectedRole === "All"
        ? ["SWE / Full-Stack", "AI / ML", "Data / Cloud"]
        : [selectedRole];

    const series = activeRoles.map((role) => ({
      name: role,
      type: dates.length > 1 ? ("line" as const) : ("bar" as const),
      stack: "total",
      smooth: true,
      barMaxWidth: 44,
      itemStyle: { color: ROLE_COLORS[role], borderRadius: dates.length === 1 ? [4, 4, 0, 0] : 0 },
      areaStyle: dates.length > 1 ? { opacity: 0.18 } : undefined,
      data: dates.map((d) =>
        filteredSeries
          .filter((p) => p.metric_date === d && p.role_family === role)
          .reduce((sum, p) => sum + p.open_jobs, 0)
      ),
    }));

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis" },
      legend: {
        bottom: 0,
        textStyle: { color: "#94a3b8", fontSize: 12 },
      },
      grid: { left: 48, right: 20, top: 20, bottom: 44 },
      xAxis: {
        type: "category",
        data: dates,
        axisLabel: { color: "#94a3b8" },
        axisLine: { lineStyle: { color: "#334155" } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: "#94a3b8" },
        splitLine: { lineStyle: { color: "#1e293b" } },
      },
      series,
    };
  }, [filteredSeries, selectedRole]);

  const breakdownOption: EChartsOption = useMemo(() => {
    const latestPoints = filteredSeries.filter(
      (point) => point.metric_date === pulse.run_date
    );
    const rolesToShow: RoleFamily[] = ["SWE / Full-Stack", "AI / ML", "Data / Cloud"];

    const globalData = rolesToShow.map((role) =>
      latestPoints
        .filter((p) => p.role_family === role && p.region === "Global")
        .reduce((sum, p) => sum + p.open_jobs, 0)
    );
    const indiaData = rolesToShow.map((role) =>
      latestPoints
        .filter((p) => p.role_family === role && p.region === "India")
        .reduce((sum, p) => sum + p.open_jobs, 0)
    );

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      legend: {
        bottom: 0,
        textStyle: { color: "#94a3b8", fontSize: 12 },
      },
      grid: { left: 120, right: 24, top: 16, bottom: 44 },
      xAxis: {
        type: "value",
        axisLabel: { color: "#94a3b8" },
        splitLine: { lineStyle: { color: "#1e293b" } },
      },
      yAxis: {
        type: "category",
        data: rolesToShow,
        axisLabel: { color: "#e2e8f0", fontSize: 12 },
        axisLine: { lineStyle: { color: "#334155" } },
      },
      series: [
        {
          name: "Global",
          type: "bar",
          stack: "region",
          itemStyle: { color: "#38bdf8" },
          data: globalData,
        },
        {
          name: "India",
          type: "bar",
          stack: "region",
          itemStyle: { color: "#f59e0b", borderRadius: [0, 4, 4, 0] },
          data: indiaData,
        },
      ],
    };
  }, [filteredSeries, pulse.run_date]);

  const daysCollected = useMemo(() => {
    return new Set(pulse.daily_series.map((p) => p.metric_date)).size;
  }, [pulse.daily_series]);

  return (
    <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-6 sm:px-6 lg:px-8">
      {/* Header + Filter Controls */}
      <section className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">
            Market Pulse
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Open engineering, AI/ML, and data roles tracked directly from public
            Greenhouse, Lever, and Ashby ATS boards.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border/70 bg-card p-1">
            {ROLE_FAMILIES.map((role) => (
              <Button
                key={role}
                size="sm"
                variant={selectedRole === role ? "default" : "ghost"}
                onClick={() => setSelectedRole(role)}
                className="h-7 text-xs"
              >
                {role}
              </Button>
            ))}
          </div>

          <div className="flex items-center gap-1 rounded-lg border border-border/70 bg-card p-1">
            {REGIONS.map((region) => (
              <Button
                key={region}
                size="sm"
                variant={selectedRegion === region ? "default" : "ghost"}
                onClick={() => setSelectedRegion(region)}
                className="h-7 text-xs"
              >
                {region}
              </Button>
            ))}
          </div>
        </div>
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
            Out of {syncMeta.total_bronze_rows.toLocaleString()} total ATS postings
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Remote-Labeled Share</span>
              <Globe2 className="size-4 text-emerald-400" />
            </CardDescription>
            <CardTitle className="text-3xl font-bold tabular-nums">
              {latestMetrics.remotePct}%
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {latestMetrics.totalRemote.toLocaleString()} roles marked remote
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>Active Hiring Boards</span>
              <Building2 className="size-4 text-violet-400" />
            </CardDescription>
            <CardTitle className="text-3xl font-bold tabular-nums">
              {latestMetrics.companiesCount}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {selectedRole === "All" && selectedRegion === "All"
              ? "Tracked across India & global hubs"
              : "Active boards in selected slice"}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center justify-between text-xs">
              <span>History Collecting Since</span>
              <CalendarClock className="size-4 text-amber-400" />
            </CardDescription>
            <CardTitle className="text-2xl font-bold tabular-nums">
              {pulse.history_start_date}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {daysCollected} {daysCollected === 1 ? "day" : "days"} logged · 30d
            unlocks velocity
          </CardContent>
        </Card>
      </section>

      {/* Charts */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Daily Open Volume Trend</CardTitle>
            <CardDescription>
              Stacked role-family demand tracked daily across ATS snapshots
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox option={trendOption} height={310} />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Role Family × Region Split</CardTitle>
            <CardDescription>
              Global vs. India office/remote distribution on {pulse.run_date}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox option={breakdownOption} height={310} />
          </CardContent>
        </Card>
      </section>

      {/* Source Health + Transparency Footer */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Ingestion Source Health</CardTitle>
          <CardDescription>
            Latest Bronze snapshot telemetry from {syncMeta.run_date} (each ATS runs
            independently with fault isolation)
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {Object.entries(syncMeta.sources).map(([source, info]) => (
              <div
                key={source}
                className="flex items-center justify-between rounded-lg border border-border/70 bg-muted/20 px-4 py-3"
              >
                <div>
                  <p className="text-sm font-medium capitalize text-foreground">
                    {source}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {info.row_count.toLocaleString()} raw jobs · {info.error_count}{" "}
                    errors
                  </p>
                </div>
                <Badge
                  variant={
                    info.status === "ok"
                      ? "secondary"
                      : info.status === "skipped"
                        ? "outline"
                        : "destructive"
                  }
                  className="uppercase"
                >
                  {info.status}
                </Badge>
              </div>
            ))}
          </div>
          <div className="mt-4 flex flex-col gap-1.5 text-xs text-muted-foreground">
            <p>
              Scope note: India coverage reflects global companies&apos; Indian
              engineering offices plus VC-funded Indian tech startups on public ATS
              boards. Salary medians mask segments under{" "}
              {pulse.min_segment_n ?? 30} disclosed postings.
            </p>
            {syncMeta.attributions && syncMeta.attributions.length > 0 && (
              <p>
                Remote board feeds attributed to:{" "}
                {syncMeta.attributions.map((attr, idx) => (
                  <span key={attr.name}>
                    {idx > 0 ? " · " : ""}
                    <a
                      href={attr.url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline hover:text-foreground"
                    >
                      {attr.name}
                    </a>
                  </span>
                ))}
              </p>
            )}
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
