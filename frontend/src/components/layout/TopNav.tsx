"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  Clock4,
  FileSearch,
  Moon,
  Scale,
  Share2,
  Sun,
} from "lucide-react";

import {
  useGlobalFilters,
  type FilterRegion,
  type FilterRole,
} from "@/components/layout/FilterContext";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { SyncMetaPayload } from "@/types/market";

interface TopNavProps {
  syncMeta: SyncMetaPayload;
}

const NAV_TABS = [
  { href: "/", label: "Market Pulse", icon: BarChart3 },
  { href: "/salary", label: "Salary Simulator", icon: Scale },
  { href: "/skills", label: "Skill Constellation", icon: Share2 },
  { href: "/velocity", label: "Velocity & Stale Roles", icon: Clock4 },
  { href: "/copilot", label: "Resume Copilot", icon: FileSearch },
];

const ROLE_OPTIONS: FilterRole[] = ["All", "SWE / Full-Stack", "AI / ML", "Data / Cloud"];
const REGION_OPTIONS: FilterRegion[] = ["All", "India", "Global"];

export function WorkspaceSidebar({ syncMeta }: TopNavProps) {
  const pathname = usePathname();
  const { theme, toggleTheme, buildHref } = useGlobalFilters();

  const sourceEntries = Object.entries(syncMeta.sources);
  const okCount = sourceEntries.filter(([, info]) => info.status === "ok").length;
  const anyError = sourceEntries.some(([, info]) => info.status === "error");

  return (
    <aside className="hidden lg:flex lg:w-[244px] lg:shrink-0 lg:flex-col lg:justify-between lg:border-r lg:border-sidebar-border lg:bg-sidebar lg:px-4 lg:py-5 lg:sticky lg:top-0 lg:h-screen">
      <div className="flex flex-col gap-7">
        <Link href={buildHref("/")} className="group flex flex-col gap-0.5 px-2 focus:outline-none">
          <div className="flex items-center gap-2">
            <span className="inline-block size-2 rounded-full bg-primary" />
            <span className="font-serif text-[21px] font-medium tracking-tight text-sidebar-foreground">
              TalentPulse
            </span>
          </div>
          <span className="pl-4 text-[11px] font-medium tracking-wide text-muted-foreground">
            Market Observatory
          </span>
        </Link>

        <nav className="flex flex-col gap-1" aria-label="Primary sections">
          {NAV_TABS.map((tab) => {
            const active = pathname === tab.href;
            const Icon = tab.icon;
            return (
              <Link
                key={tab.href}
                href={buildHref(tab.href)}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[13px] transition-colors",
                  active
                    ? "border border-border bg-card font-medium text-foreground shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
                    : "border border-transparent text-muted-foreground hover:bg-background/60 hover:text-foreground"
                )}
              >
                <Icon
                  className={cn(
                    "size-4 shrink-0 stroke-[1.75]",
                    active ? "text-primary" : "text-muted-foreground"
                  )}
                />
                <span>{tab.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="flex flex-col gap-3 border-t border-sidebar-border pt-4 text-xs">
        <div
          data-testid="sync-badge"
          className="flex flex-col gap-1 rounded-md border border-border/70 bg-card/70 px-2.5 py-2 text-[11px]"
        >
          <div className="flex items-center gap-1.5 font-medium text-foreground">
            <span
              className={cn(
                "size-1.5 rounded-full",
                anyError ? "bg-amber-500" : okCount > 0 ? "bg-teal-600" : "bg-amber-500"
              )}
            />
            <span>Synced {syncMeta.run_date}</span>
          </div>
          <div className="text-muted-foreground">
            {syncMeta.total_open_target_jobs.toLocaleString()} active roles · {okCount} feeds
          </div>
          {syncMeta.fx?.inr_per_usd && (
            <div className="font-mono text-[10px] text-muted-foreground">
              FX: $1 = ₹{syncMeta.fx.inr_per_usd.toFixed(2)} ({syncMeta.fx.date})
            </div>
          )}
        </div>

        <div className="flex items-center justify-between px-1">
          <span className="text-[11px] text-muted-foreground">Appearance</span>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            aria-label="Toggle color theme"
            onClick={toggleTheme}
            title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
            className="h-7 w-7 bg-card"
          >
            {theme === "dark" ? <Sun className="size-3.5" /> : <Moon className="size-3.5" />}
          </Button>
        </div>
      </div>
    </aside>
  );
}

export function TopNav({ syncMeta }: TopNavProps) {
  const pathname = usePathname();
  const { role, region, currency, theme, setRole, setRegion, setCurrency, toggleTheme, buildHref } =
    useGlobalFilters();

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-background/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1360px] flex-col gap-2 px-4 py-3 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:px-6">
        {/* Mobile Brand + Nav Row */}
        <div className="flex flex-wrap items-center justify-between gap-2 lg:hidden">
          <Link href={buildHref("/")} className="flex items-center gap-2">
            <span className="inline-block size-2 rounded-full bg-primary" />
            <span className="font-serif text-lg font-medium tracking-tight text-foreground">
              TalentPulse
            </span>
          </Link>

          <div className="flex items-center gap-2">
            <div
              className="flex items-center rounded-md border border-border bg-card p-0.5 lg:hidden"
              role="group"
              aria-label="Mobile currency toggle"
            >
              {(["USD", "INR"] as const).map((code) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setCurrency(code)}
                  className={cn(
                    "rounded px-1.5 py-0.5 font-mono text-[10px]",
                    currency === code
                      ? "bg-secondary font-medium text-foreground"
                      : "text-muted-foreground"
                  )}
                >
                  {code}
                </button>
              ))}
            </div>
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Toggle mobile color theme"
              onClick={toggleTheme}
              className="h-7 w-7"
            >
              {theme === "dark" ? <Sun className="size-3.5" /> : <Moon className="size-3.5" />}
            </Button>
          </div>
        </div>

        <nav className="flex flex-wrap items-center gap-1 lg:hidden" aria-label="Mobile sections">
          {NAV_TABS.map((tab) => {
            const active = pathname === tab.href;
            return (
              <Link
                key={tab.href}
                href={buildHref(tab.href)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs",
                  active
                    ? "bg-card font-medium text-foreground ring-1 ring-border"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {tab.label}
              </Link>
            );
          })}
        </nav>

        {/* Global Slice Controls */}
        <div
          className="flex flex-wrap items-center gap-2.5 text-xs"
          role="group"
          aria-label="Global market filters"
        >
          <span className="hidden text-[11px] font-medium uppercase tracking-wider text-muted-foreground sm:inline">
            Track
          </span>
          <div className="flex flex-wrap items-center gap-0.5 rounded-md border border-border bg-card p-0.5">
            {ROLE_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setRole(opt)}
                className={cn(
                  "whitespace-nowrap rounded-[5px] px-2 py-1 text-[11px] transition-colors",
                  role === opt
                    ? "bg-primary font-medium text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {opt}
              </button>
            ))}
          </div>

          <span className="hidden pl-1 text-[11px] font-medium uppercase tracking-wider text-muted-foreground sm:inline">
            Region
          </span>
          <div className="flex shrink-0 items-center gap-0.5 rounded-md border border-border bg-card p-0.5">
            {REGION_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setRegion(opt)}
                className={cn(
                  "whitespace-nowrap rounded-[5px] px-2.5 py-1 text-[11px] transition-colors",
                  region === opt
                    ? "bg-primary font-medium text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {opt}
              </button>
            ))}
          </div>
        </div>

        <div className="hidden shrink-0 items-center gap-2 text-[11px] text-muted-foreground lg:flex">
          <span className="hidden font-medium uppercase tracking-wider xl:inline">Currency</span>
          <div
            className="flex shrink-0 items-center gap-0.5 rounded-md border border-border bg-card p-0.5"
            role="group"
            aria-label="Currency display toggle"
          >
            {(["USD", "INR"] as const).map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setCurrency(code)}
                className={cn(
                  "whitespace-nowrap rounded-[5px] px-2.5 py-1 font-mono text-[11px] transition-colors",
                  currency === code
                    ? "bg-primary font-medium text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {code === "USD" ? "USD ($k)" : "INR (LPA)"}
              </button>
            ))}
          </div>
          <span className="text-border">|</span>
          <span className="whitespace-nowrap">{syncMeta.registry_health?.ok_boards ?? 0} boards</span>
        </div>
      </div>
    </header>
  );
}
