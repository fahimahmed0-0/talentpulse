"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Coins,
  Moon,
  Sun,
  XCircle,
} from "lucide-react";

import {
  useGlobalFilters,
  type FilterRegion,
  type FilterRole,
} from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { SyncMetaPayload } from "@/types/market";

interface TopNavProps {
  syncMeta: SyncMetaPayload;
}

const NAV_TABS = [
  { href: "/", label: "Market Pulse" },
  { href: "/salary", label: "Salary Simulator" },
  { href: "/skills", label: "Skill Constellation" },
  { href: "/velocity", label: "Velocity & Stale Roles" },
  { href: "/copilot", label: "Resume Copilot" },
];

const ROLE_OPTIONS: FilterRole[] = ["All", "SWE / Full-Stack", "AI / ML", "Data / Cloud"];
const REGION_OPTIONS: FilterRegion[] = ["All", "India", "Global"];

export function TopNav({ syncMeta }: TopNavProps) {
  const pathname = usePathname();
  const { role, region, currency, theme, setRole, setRegion, setCurrency, toggleTheme, buildHref } =
    useGlobalFilters();

  const sourceEntries = Object.entries(syncMeta.sources);
  const okCount = sourceEntries.filter(([, info]) => info.status === "ok").length;
  const anyError = sourceEntries.some(([, info]) => info.status === "error");

  return (
    <header className="sticky top-0 z-30 border-b border-border/70 bg-background/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-col gap-2 px-4 py-2.5 sm:px-6 lg:px-8">
        {/* Top Row: Brand + Tabs + Status + Theme */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-5">
            <Link href={buildHref("/")} className="flex items-center gap-2.5 focus:outline-none">
              <div className="flex size-9 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-500 ring-1 ring-emerald-500/30">
                <Activity className="size-5" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-base font-semibold tracking-tight text-foreground">
                    TalentPulse
                  </span>
                  <Badge variant="outline" className="text-[10px] font-mono">
                    {okCount} sources
                  </Badge>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  Career & Job Market Intelligence
                </p>
              </div>
            </Link>

            <nav
              className="hidden items-center gap-1 lg:flex"
              aria-label="Primary sections"
            >
              {NAV_TABS.map((tab) => {
                const active = pathname === tab.href;
                return (
                  <Link
                    key={tab.href}
                    href={buildHref(tab.href)}
                    aria-current={active ? "page" : undefined}
                    className={
                      active
                        ? "rounded-md bg-secondary px-3 py-1.5 text-xs font-medium text-foreground shadow-xs"
                        : "rounded-md px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
                    }
                  >
                    {tab.label}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <div
              data-testid="sync-badge"
              className="flex items-center gap-2 rounded-full border border-border/80 bg-card px-3 py-1 text-xs"
            >
              {anyError ? (
                <AlertTriangle className="size-3.5 text-amber-400" />
              ) : okCount > 0 ? (
                <CheckCircle2 className="size-3.5 text-emerald-500" />
              ) : (
                <XCircle className="size-3.5 text-amber-400" />
              )}
              <span className="font-medium text-foreground">Synced {syncMeta.run_date}</span>
              <span className="hidden text-muted-foreground sm:inline">
                · {syncMeta.total_open_target_jobs.toLocaleString()} open roles
              </span>
            </div>

            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Toggle color theme"
              onClick={toggleTheme}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            >
              {theme === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
            </Button>
          </div>
        </div>

        {/* Mobile Tab Strip + Global Filter Bar (synced via URL search params) */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/40 pt-2">
          <nav
            className="flex flex-wrap items-center gap-1 lg:hidden"
            aria-label="Mobile sections"
          >
            {NAV_TABS.map((tab) => {
              const active = pathname === tab.href;
              return (
                <Link
                  key={tab.href}
                  href={buildHref(tab.href)}
                  className={
                    active
                      ? "rounded-md bg-secondary px-2.5 py-1 text-xs font-medium text-foreground"
                      : "rounded-md px-2 py-1 text-xs text-muted-foreground hover:text-foreground"
                  }
                >
                  {tab.label}
                </Link>
              );
            })}
          </nav>

          <div
            className="flex flex-wrap items-center gap-2 text-xs"
            role="group"
            aria-label="Global market filters"
          >
            <div className="flex flex-wrap items-center gap-1 rounded-md border border-border/70 bg-card p-0.5">
              {ROLE_OPTIONS.map((opt) => (
                <Button
                  key={opt}
                  type="button"
                  size="sm"
                  variant={role === opt ? "default" : "ghost"}
                  onClick={() => setRole(opt)}
                  className="h-6 px-2 text-[11px]"
                >
                  {opt}
                </Button>
              ))}
            </div>

            <div className="flex items-center gap-1 rounded-md border border-border/70 bg-card p-0.5">
              {REGION_OPTIONS.map((opt) => (
                <Button
                  key={opt}
                  type="button"
                  size="sm"
                  variant={region === opt ? "default" : "ghost"}
                  onClick={() => setRegion(opt)}
                  className="h-6 px-2 text-[11px]"
                >
                  {opt}
                </Button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2">
            {syncMeta.fx?.inr_per_usd && (
              <span className="hidden items-center gap-1 text-[11px] text-muted-foreground sm:flex">
                <Coins className="size-3" />1 USD = ₹{syncMeta.fx.inr_per_usd.toFixed(2)} ({syncMeta.fx.date})
              </span>
            )}
            <div
              className="flex items-center gap-0.5 rounded-md border border-border/70 bg-card p-0.5"
              role="group"
              aria-label="Currency display toggle"
            >
              {(["USD", "INR"] as const).map((code) => (
                <Button
                  key={code}
                  type="button"
                  size="sm"
                  variant={currency === code ? "default" : "ghost"}
                  onClick={() => setCurrency(code)}
                  className="h-6 px-2 text-[11px] font-mono"
                >
                  {code === "USD" ? "USD ($k)" : "INR (LPA)"}
                </Button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </header>
  );
}
