"use client";

import { useMemo, useState } from "react";
import { ExternalLink, Loader2, Radar, Search, ShieldAlert } from "lucide-react";

import { BackendStatusBanner } from "@/components/layout/BackendStatusBanner";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { analyzeGhostPosting } from "@/lib/api";
import { formatPct } from "@/lib/formatters";
import type { CompanyVelocityPayload, GhostAnalyzeResponse } from "@/types/market";

const REASON_LABELS: Record<string, string> = {
  thin_description: "Brief description (< 60 words)",
  no_salary_disclosed: "Salary not disclosed",
  low_skill_specificity: "Few concrete technical skills",
  long_duration_45d: "Open 45+ days",
  watch_duration_21d: "Open 21+ days",
  repeated_repost: "Reposted multiple times",
  multiple_edits: "Edited multiple times",
  boilerplate_heavy: "High recruiter boilerplate",
};

function formatReasonLabel(code: string): string {
  if (REASON_LABELS[code]) return REASON_LABELS[code];
  const readable = code.replace(/_/g, " ");
  return readable.charAt(0).toUpperCase() + readable.slice(1);
}

interface VelocityDashboardProps {
  velocity: CompanyVelocityPayload;
}

const SAMPLE_JDS = [
  {
    label: "Sample 1: Specific ML Engineer (OpenAI)",
    title: "Applied AI Engineer",
    company: "OpenAI",
    description:
      "Build production Python, FastAPI, and Kubernetes workflows powering tool-calling AI Agents and LLMs with automated eval harnesses, observability, and PostgreSQL.",
    salaryDisclosed: true,
    daysOpen: 7,
    repostCount: 0,
  },
  {
    label: "Sample 2: Aged Vague Posting",
    title: "Software Ninja",
    company: "",
    description:
      "Fast-paced environment! Looking for a self-starter rockstar who wears many hats and hits the ground running with synergy across teams.",
    salaryDisclosed: false,
    daysOpen: 72,
    repostCount: 2,
  },
];

export function VelocityDashboard({ velocity }: VelocityDashboardProps) {
  const { region } = useGlobalFilters();
  const [companyQuery, setCompanyQuery] = useState("");
  const [sortKey, setSortKey] = useState<"open_roles" | "avg_staleness_score" | "avg_days_open">(
    "open_roles"
  );

  // Paste-a-JD Analyzer State
  const [jdTitle, setJdTitle] = useState(SAMPLE_JDS[0].title);
  const [jdCompany, setJdCompany] = useState(SAMPLE_JDS[0].company);
  const [jdText, setJdText] = useState(SAMPLE_JDS[0].description);
  const [salaryDisclosed, setSalaryDisclosed] = useState(SAMPLE_JDS[0].salaryDisclosed);
  const [daysOpen, setDaysOpen] = useState(SAMPLE_JDS[0].daysOpen);
  const [repostCount, setRepostCount] = useState(SAMPLE_JDS[0].repostCount);
  const [analysis, setAnalysis] = useState<GhostAnalyzeResponse | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const activeSummary = useMemo(
    () => velocity.region_summaries?.[region] ?? velocity.summary,
    [region, velocity.region_summaries, velocity.summary]
  );

  const filteredCompanies = useMemo(() => {
    const q = companyQuery.trim().toLowerCase();
    return velocity.companies
      .filter((c) => {
        if (region === "India" && c.india_roles === 0) return false;
        if (region === "Global" && c.global_roles === 0) return false;
        return !q || c.company_raw.toLowerCase().includes(q) || c.company_domain.toLowerCase().includes(q);
      })
      .map((c) => {
        const regSlice = region === "All" ? undefined : c.by_region?.[region];
        const sliceRoles =
          regSlice?.open_roles ??
          (region === "India" ? c.india_roles : region === "Global" ? c.global_roles : c.open_roles);
        return {
          ...c,
          active: {
            open_roles: sliceRoles,
            avg_days_open: regSlice?.avg_days_open ?? c.avg_days_open,
            repost_rate: regSlice?.repost_rate ?? c.repost_rate,
            pct_missing_salary: regSlice?.pct_missing_salary ?? c.pct_missing_salary,
            avg_skill_count: regSlice?.avg_skill_count ?? c.avg_skill_count,
            avg_staleness_score: regSlice?.avg_staleness_score ?? c.avg_staleness_score,
          },
        };
      })
      .sort((a, b) => b.active[sortKey] - a.active[sortKey])
      .slice(0, 60);
  }, [companyQuery, region, sortKey, velocity.companies]);

  const titleValid = jdTitle.trim().length >= 2;
  const textValid = jdText.trim().length >= 10;

  const handleAnalyze = async () => {
    if (!titleValid || !textValid) return;
    setAnalyzing(true);
    setError(null);
    try {
      const res = await analyzeGhostPosting({
        title: jdTitle.trim(),
        company: jdCompany.trim() || undefined,
        description: jdText,
        salary_disclosed: salaryDisclosed,
        days_open: Math.max(0, Math.min(3650, Math.round(Number(daysOpen) || 0))),
        repost_count: Math.max(0, Math.min(100, Math.round(Number(repostCount) || 0))),
        edit_count: 0,
      });
      setAnalysis(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to score posting.");
    } finally {
      setAnalyzing(false);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl font-medium tracking-tight text-foreground">
            Hiring Velocity &amp; Stale Roles
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {velocity.methodology_note}
          </p>
        </div>
        <BackendStatusBanner />
      </section>

      {/* Unified Velocity Ledger Strip */}
      <section className="grid grid-cols-2 divide-y divide-border rounded-lg border border-border bg-card shadow-[0_1px_2px_rgba(15,23,42,0.03)] sm:grid-cols-4 sm:divide-y-0 sm:divide-x">
        <div className="flex flex-col gap-1 px-5 py-3.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Fresh Roles {region !== "All" ? `(${region})` : ""}
          </span>
          <span
            data-testid="velocity-fresh-roles"
            className="font-serif text-2xl font-medium tabular-nums text-foreground"
          >
            {activeSummary.fresh_roles.toLocaleString()}
          </span>
          <span className="text-[11px] text-muted-foreground">Recent &amp; high specificity</span>
        </div>
        <div className="flex flex-col gap-1 px-5 py-3.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Watch List {region !== "All" ? `(${region})` : ""}
          </span>
          <span
            data-testid="velocity-watch-roles"
            className="font-serif text-2xl font-medium tabular-nums text-foreground"
          >
            {activeSummary.watch_roles.toLocaleString()}
          </span>
          <span className="text-[11px] text-muted-foreground">Aging or missing pay</span>
        </div>
        <div className="flex flex-col gap-1 px-5 py-3.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Stale Signals {region !== "All" ? `(${region})` : ""}
          </span>
          <span
            data-testid="velocity-stale-roles"
            className="font-serif text-2xl font-medium tabular-nums text-foreground"
          >
            {activeSummary.stale_roles.toLocaleString()}
          </span>
          <span className="text-[11px] text-muted-foreground">Open &ge; 45d or vague text</span>
        </div>
        <div className="flex flex-col gap-1 px-5 py-3.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
            Observation Window
          </span>
          <span className="font-serif text-2xl font-medium tabular-nums text-foreground">
            {velocity.history_days} / 30d
          </span>
          <span className="text-[11px] text-muted-foreground">
            Collecting history since {velocity.history_start_date ?? "N/A"}
          </span>
        </div>
      </section>

      {/* Paste-a-JD Checker */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 font-sans text-base font-semibold">
              <Radar className="size-4 text-primary" />
              <span>Paste-a-JD Staleness &amp; History Checker</span>
            </CardTitle>
            <CardDescription>
              Score posting specificity (0–100) and check whether the role appears in active ATS
              history.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-1.5">
              {SAMPLE_JDS.map((sample) => (
                <Button
                  key={sample.label}
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setJdTitle(sample.title);
                    setJdCompany(sample.company);
                    setJdText(sample.description);
                    setSalaryDisclosed(sample.salaryDisclosed);
                    setDaysOpen(sample.daysOpen);
                    setRepostCount(sample.repostCount);
                  }}
                  className="h-7 text-xs"
                >
                  {sample.label}
                </Button>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs">
                <span className="text-muted-foreground">Job Title</span>
                <input
                  type="text"
                  value={jdTitle}
                  onChange={(e) => setJdTitle(e.target.value)}
                  className="h-8 rounded-md border border-input bg-background px-2.5 text-xs text-foreground"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs">
                <span className="text-muted-foreground">Company (for history lookup)</span>
                <input
                  type="text"
                  value={jdCompany}
                  onChange={(e) => setJdCompany(e.target.value)}
                  placeholder="Optional"
                  className="h-8 rounded-md border border-input bg-background px-2.5 text-xs text-foreground"
                />
              </label>
            </div>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">Job Description Text</span>
              <textarea
                rows={4}
                value={jdText}
                onChange={(e) => setJdText(e.target.value)}
                className="rounded-md border border-input bg-background p-2.5 text-xs text-foreground"
              />
            </label>

            <div className="flex flex-wrap items-center gap-4 text-xs">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={salaryDisclosed}
                  onChange={(e) => setSalaryDisclosed(e.target.checked)}
                />
                <span>Salary disclosed</span>
              </label>
              <label className="flex items-center gap-1.5">
                <span>Days open:</span>
                <input
                  type="number"
                  min={0}
                  max={1000}
                  value={daysOpen}
                  onChange={(e) => setDaysOpen(Number(e.target.value) || 0)}
                  className="h-7 w-16 rounded border border-input bg-background px-2 text-xs"
                />
              </label>
              <label className="flex items-center gap-1.5">
                <span>Reposts:</span>
                <input
                  type="number"
                  min={0}
                  max={50}
                  value={repostCount}
                  onChange={(e) => setRepostCount(Number(e.target.value) || 0)}
                  className="h-7 w-14 rounded border border-input bg-background px-2 text-xs"
                />
              </label>
            </div>

            <Button
              type="button"
              onClick={() => void handleAnalyze()}
              disabled={analyzing || !titleValid || !textValid}
              data-testid="run-ghost-analyze"
              className="w-fit gap-2"
            >
              {analyzing ? <Loader2 className="size-4 animate-spin" /> : <ShieldAlert className="size-4" />}
              <span>{analyzing ? "Analyzing…" : "Score Posting & Check History"}</span>
            </Button>
            {(!titleValid || !textValid) && (
              <p className="text-[11px] text-muted-foreground">
                Enter a role title (&ge;2 chars) and description (&ge;10 chars) to score.
              </p>
            )}

            {error && (
              <div className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
                {error}
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2" data-testid="ghost-analyze-output">
          <CardHeader>
            <CardTitle className="text-base">Posting Signal Result</CardTitle>
            <CardDescription>Observable lifecycle & technical specificity signals</CardDescription>
          </CardHeader>
          <CardContent>
            {analysis ? (
              <div className="flex flex-col gap-3 text-xs">
                <div className="flex items-center justify-between rounded-lg border border-border/70 bg-background/50 p-3">
                  <div>
                    <div className="text-[11px] text-muted-foreground">Staleness Score</div>
                    <div className="text-3xl font-bold font-mono">{analysis.staleness_score}/100</div>
                  </div>
                  <Badge variant="outline" className="uppercase font-mono">
                    {analysis.staleness_band}
                  </Badge>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {analysis.reasons.map((r) => (
                    <Badge key={r} variant="secondary" className="text-[11px] font-normal">
                      {formatReasonLabel(r)}
                    </Badge>
                  ))}
                  {analysis.reasons.length === 0 && (
                    <span className="text-teal-700 dark:text-teal-300">
                      No staleness warnings triggered.
                    </span>
                  )}
                </div>

                <div>
                  <div className="mb-1 font-medium">
                    Extracted Tech Skills ({analysis.extracted_skills.length})
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {analysis.extracted_skills.slice(0, 10).map((s) => (
                      <Badge key={s} variant="outline" className="text-[10px]">
                        {s}
                      </Badge>
                    ))}
                  </div>
                </div>

                <div className="border-t border-border/60 pt-2">
                  <div className="mb-1 font-medium">
                    Seen in Live History: {analysis.seen_before_count} match(es)
                  </div>
                  {analysis.history_matches.slice(0, 3).map((m) => (
                    <div
                      key={`${m.source}-${m.source_job_id}`}
                      className="flex items-center justify-between py-1 text-[11px]"
                    >
                      <span className="truncate pr-2">
                        {m.company_raw} · {m.title_raw} ({m.days_open}d)
                      </span>
                      <a
                        href={m.apply_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex shrink-0 items-center gap-0.5 font-medium text-primary hover:underline"
                      >
                        link <ExternalLink className="size-3" />
                      </a>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="py-12 text-center text-xs text-muted-foreground">
                Paste any job posting or pick a sample above to run a live staleness & history check.
              </p>
            )}
          </CardContent>
        </Card>
      </section>

      {/* Company Velocity Table */}
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="text-base">Company Velocity & Evidence Breakdown</CardTitle>
            <CardDescription>
              Every staleness average shows underlying days open, repost rate, missing salary %,
              and skill specificity.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
              <input
                type="search"
                value={companyQuery}
                onChange={(e) => setCompanyQuery(e.target.value)}
                placeholder="Search company…"
                aria-label="Search company velocity"
                className="h-8 w-44 rounded-md border border-input bg-background pl-8 pr-2 text-xs text-foreground"
              />
            </div>
            {(
              [
                ["open_roles", "Open Roles"],
                ["avg_staleness_score", "Staleness"],
                ["avg_days_open", "Days Open"],
              ] as const
            ).map(([key, label]) => (
              <Button
                key={key}
                type="button"
                size="sm"
                variant={sortKey === key ? "default" : "outline"}
                onClick={() => setSortKey(key)}
                className="h-7 text-xs"
              >
                Sort: {label}
              </Button>
            ))}
          </div>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto rounded-md border border-border/60">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border/60 bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">Company</th>
                  <th className="px-3 py-2 text-right font-medium">
                    Open Roles {region !== "All" ? `(${region})` : ""}
                  </th>
                  <th className="px-3 py-2 text-right font-medium">Avg Days Open</th>
                  <th className="px-3 py-2 text-right font-medium">Repost Rate</th>
                  <th className="px-3 py-2 text-right font-medium">No-Salary %</th>
                  <th className="px-3 py-2 text-right font-medium">Avg Skills</th>
                  <th className="px-3 py-2 text-right font-medium">Staleness Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50 font-mono">
                {filteredCompanies.map((c) => (
                  <tr key={`${c.company_raw}-${c.company_domain}`} className="hover:bg-muted/25">
                    <td className="px-3 py-2 font-sans font-medium text-foreground">
                      <div className="flex items-center gap-2">
                        <span className="inline-flex size-5 shrink-0 items-center justify-center rounded bg-secondary text-[10px] font-semibold text-foreground">
                          {c.company_raw.slice(0, 1).toUpperCase()}
                        </span>
                        <span>{c.company_raw}</span>
                        <Badge variant="outline" className="h-4 px-1 text-[10px]">
                          {c.primary_region}
                        </Badge>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right">{c.active.open_roles}</td>
                    <td className="px-3 py-2 text-right">{c.active.avg_days_open.toFixed(1)}d</td>
                    <td className="px-3 py-2 text-right">{formatPct(c.active.repost_rate)}</td>
                    <td className="px-3 py-2 text-right">
                      {c.active.pct_missing_salary.toFixed(1)}%
                    </td>
                    <td className="px-3 py-2 text-right">{c.active.avg_skill_count.toFixed(1)}</td>
                    <td className="px-3 py-2 text-right font-semibold">
                      {c.active.avg_staleness_score}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
