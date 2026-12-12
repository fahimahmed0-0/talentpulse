"use client";

import { useEffect, useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ChevronLeft, ChevronRight, ExternalLink, Loader2, Search } from "lucide-react";

import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { queryJobsWithDuckDB } from "@/lib/duckdb";
import { DEFAULT_FX_INR_PER_USD, formatSalary } from "@/lib/formatters";
import type { JobExplorerRow } from "@/types/market";

interface JobExplorerPanelProps {
  fxRate?: number | null;
}

const columnHelper = createColumnHelper<JobExplorerRow>();

export function JobExplorerPanel({ fxRate }: JobExplorerPanelProps) {
  const { role, region, currency } = useGlobalFilters();
  const [searchInput, setSearchInput] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const [workMode, setWorkMode] = useState<string>("All");
  const [skillFilter, setSkillFilter] = useState("");
  const [pageIndex, setPageIndex] = useState(0);
  const pageSize = 15;

  const [rows, setRows] = useState<JobExplorerRow[]>([]);
  const [total, setTotal] = useState(0);
  const [elapsedMs, setElapsedMs] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQ(searchInput);
      setPageIndex(0);
    }, 220);
    return () => clearTimeout(timer);
  }, [searchInput]);

  useEffect(() => {
    setPageIndex(0);
  }, [role, region, workMode, skillFilter]);

  useEffect(() => {
    let active = true;

    queryJobsWithDuckDB({
      q: debouncedQ,
      roleFamily: role,
      region,
      workMode,
      skill: skillFilter,
      limit: pageSize,
      offset: pageIndex * pageSize,
    })
      .then((res) => {
        if (!active) return;
        setRows(res.rows);
        setTotal(res.total);
        setElapsedMs(res.elapsedMs);
        setError(null);
        setLoading(false);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to initialize DuckDB-Wasm");
        setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [debouncedQ, pageIndex, region, role, skillFilter, workMode]);

  const resolvedFx = fxRate ?? DEFAULT_FX_INR_PER_USD;

  const columns = useMemo(
    () => [
      columnHelper.accessor("company_raw", {
        header: "Company",
        cell: (info) => {
          const item = info.row.original;
          const domain = item.company_domain;
          return (
            <div className="flex items-center gap-2 min-w-[140px]">
              {domain ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={`https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=32`}
                  alt=""
                  width={16}
                  height={16}
                  className="size-4 rounded-xs object-contain"
                />
              ) : (
                <span className="size-4 rounded-xs bg-muted" />
              )}
              <span className="font-medium text-foreground">{item.company_raw}</span>
            </div>
          );
        },
      }),
      columnHelper.accessor("title_raw", {
        header: "Role & Location",
        cell: (info) => {
          const item = info.row.original;
          const locationText =
            item.city || item.country || (item.work_mode === "remote" ? "Remote" : item.region);
          return (
            <div className="min-w-[220px]">
              <div className="font-medium text-foreground">{item.title_raw}</div>
              <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                <span>{item.role_family}</span>
                <span>·</span>
                <span>{item.seniority}</span>
                <span>·</span>
                <span>{locationText}</span>
                <Badge variant="outline" className="h-4 px-1 text-[10px] capitalize">
                  {item.work_mode}
                </Badge>
              </div>
            </div>
          );
        },
      }),
      columnHelper.accessor("skills", {
        header: "Extracted Skills",
        cell: (info) => {
          const skills = info.getValue() ?? [];
          return (
            <div className="flex max-w-[240px] flex-wrap gap-1">
              {skills.slice(0, 4).map((sk) => (
                <button
                  key={sk}
                  type="button"
                  onClick={() => setSkillFilter((prev) => (prev === sk ? "" : sk))}
                  className="rounded bg-secondary px-1.5 py-0.5 text-[10px] text-foreground hover:bg-primary hover:text-primary-foreground"
                  title={`Filter by ${sk}`}
                >
                  {sk}
                </button>
              ))}
              {skills.length > 4 && (
                <span className="text-[10px] text-muted-foreground">+{skills.length - 4}</span>
              )}
            </div>
          );
        },
      }),
      columnHelper.accessor("salary_mid_usd", {
        header: "Disclosed Mid",
        cell: (info) => {
          const item = info.row.original;
          const origCurr = item.salary_currency_orig?.toUpperCase();
          const showOrigTag =
            item.salary_mid_usd != null && origCurr && origCurr !== currency;
          return (
            <div className="flex flex-col font-mono text-xs tabular-nums">
              <span>
                {item.salary_mid_usd != null
                  ? formatSalary(item.salary_mid_usd, currency, resolvedFx, item.salary_mid_inr)
                  : "Undisclosed"}
              </span>
              {showOrigTag && (
                <span className="text-[10px] text-muted-foreground">
                  {origCurr} &rarr; FX
                </span>
              )}
            </div>
          );
        },
      }),
      columnHelper.accessor("staleness_score", {
        header: "Freshness",
        cell: (info) => {
          const item = info.row.original;
          const score = info.getValue();
          const tone =
            score >= 50
              ? "text-rose-700 border-rose-500/40 dark:text-rose-300 dark:border-rose-500/30"
              : score >= 25
                ? "text-amber-700 border-amber-500/40 dark:text-amber-300 dark:border-amber-500/30"
                : "text-teal-700 border-teal-500/40 dark:text-teal-300 dark:border-teal-500/30";
          return (
            <div className="flex items-center gap-1.5 text-xs tabular-nums">
              <Badge variant="outline" className={`font-mono text-[10px] ${tone}`}>
                {score}/100
              </Badge>
              <span className="text-[11px] text-muted-foreground">{item.days_open}d</span>
            </div>
          );
        },
      }),
      columnHelper.accessor("apply_url", {
        header: "Apply",
        cell: (info) => {
          const item = info.row.original;
          return (
            <a
              href={item.apply_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
            >
              <span>{item.source}</span>
              <ExternalLink className="size-3" />
            </a>
          );
        },
      }),
    ],
    [currency, resolvedFx]
  );

  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
    manualPagination: true,
    pageCount: Math.max(1, Math.ceil(total / pageSize)),
  });

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <Card data-testid="duckdb-job-explorer">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-base">In-Browser DuckDB-Wasm Job Explorer</CardTitle>
            <CardDescription>
              Querying derived <code className="font-mono text-xs">/data/jobs.parquet</code>{" "}
              locally in your browser (zero JD descriptions stored publicly).
            </CardDescription>
          </div>
          {elapsedMs != null && !loading && (
            <Badge variant="outline" className="font-mono text-[11px]">
              {total.toLocaleString()} matches · {elapsedMs} ms
            </Badge>
          )}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
            <input
              type="search"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search title or company (e.g. OpenAI, Staff, ML)…"
              aria-label="Search open jobs by title or company"
              className="h-8 w-full rounded-md border border-input bg-background pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-ring"
            />
          </div>

          <div className="flex items-center gap-1 rounded-md border border-border/70 bg-background p-0.5">
            {["All", "remote", "hybrid", "onsite"].map((wm) => (
              <Button
                key={wm}
                type="button"
                size="sm"
                variant={workMode === wm ? "default" : "ghost"}
                onClick={() => setWorkMode(wm)}
                className="h-6 px-2 text-[11px] capitalize"
              >
                {wm}
              </Button>
            ))}
          </div>

          {skillFilter && (
            <Badge variant="secondary" className="gap-1 text-xs">
              Skill: {skillFilter}
              <button
                type="button"
                onClick={() => setSkillFilter("")}
                className="ml-1 text-muted-foreground hover:text-foreground"
                aria-label="Clear skill filter"
              >
                ×
              </button>
            </Badge>
          )}
        </div>
      </CardHeader>

      <CardContent>
        {error ? (
          <div className="rounded-md border border-destructive/40 bg-destructive/10 p-4 text-xs text-destructive">
            {error}
          </div>
        ) : loading ? (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
            <span>Running SQL query inside DuckDB-Wasm…</span>
          </div>
        ) : (
          <>
            <div className="overflow-x-auto rounded-md border border-border/60">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-border/60 bg-muted/40 text-muted-foreground">
                  {table.getHeaderGroups().map((hg) => (
                    <tr key={hg.id}>
                      {hg.headers.map((header) => (
                        <th key={header.id} className="px-3 py-2 font-medium">
                          {flexRender(header.column.columnDef.header, header.getContext())}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody className="divide-y divide-border/50">
                  {table.getRowModel().rows.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-3 py-8 text-center text-muted-foreground">
                        No open jobs match the current filters.
                      </td>
                    </tr>
                  ) : (
                    table.getRowModel().rows.map((row) => (
                      <tr key={row.id} className="hover:bg-muted/25">
                        {row.getVisibleCells().map((cell) => (
                          <td key={cell.id} className="px-3 py-2.5 align-top">
                            {flexRender(cell.column.columnDef.cell, cell.getContext())}
                          </td>
                        ))}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
              <span>
                Page {pageIndex + 1} of {totalPages}
              </span>
              <div className="flex items-center gap-1.5">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={pageIndex === 0}
                  onClick={() => setPageIndex((p) => Math.max(0, p - 1))}
                  className="h-7 px-2 text-xs"
                >
                  <ChevronLeft className="size-3.5" /> Prev
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={pageIndex + 1 >= totalPages}
                  onClick={() => setPageIndex((p) => Math.min(totalPages - 1, p + 1))}
                  className="h-7 px-2 text-xs"
                >
                  Next <ChevronRight className="size-3.5" />
                </Button>
              </div>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
