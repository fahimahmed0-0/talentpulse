import { Activity, CheckCircle2, AlertTriangle, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { SyncMetaPayload } from "@/types/market";

interface TopNavProps {
  syncMeta: SyncMetaPayload;
}

const UPCOMING_TABS = [
  "Salary Simulator",
  "Skill Constellation",
  "Velocity & Stale Roles",
  "Resume Copilot",
];

export function TopNav({ syncMeta }: TopNavProps) {
  const sourceEntries = Object.entries(syncMeta.sources);
  const allOk = sourceEntries.every(([, info]) => info.status === "ok");
  const anyError = sourceEntries.some(([, info]) => info.status === "error");

  return (
    <header className="sticky top-0 z-30 border-b border-border/60 bg-background/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-8">
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2.5">
            <div className="flex size-9 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
              <Activity className="size-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-semibold tracking-tight text-foreground">
                  TalentPulse
                </span>
                <Badge variant="outline" className="text-[10px] font-mono">
                  v0.1 · Phase 1
                </Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                Live ATS Job Market Intelligence
              </p>
            </div>
          </div>

          <nav className="hidden items-center gap-1.5 md:flex" aria-label="Dashboard sections">
            <span className="rounded-md bg-secondary px-3 py-1.5 text-xs font-medium text-foreground">
              Market Pulse
            </span>
            {UPCOMING_TABS.map((label) => (
              <span
                key={label}
                title="Planned in Phases 3–5"
                className="rounded-md px-2.5 py-1.5 text-xs text-muted-foreground/60"
              >
                {label}
              </span>
            ))}
          </nav>
        </div>

        <div className="flex items-center gap-2.5">
          <div
            data-testid="sync-badge"
            className="flex items-center gap-2 rounded-full border border-border/80 bg-card px-3 py-1 text-xs"
          >
            {anyError ? (
              <AlertTriangle className="size-3.5 text-amber-400" />
            ) : allOk ? (
              <CheckCircle2 className="size-3.5 text-emerald-400" />
            ) : (
              <XCircle className="size-3.5 text-amber-400" />
            )}
            <span className="font-medium text-foreground">
              Synced {syncMeta.run_date}
            </span>
            <span className="hidden text-muted-foreground sm:inline">
              · {syncMeta.total_open_target_jobs.toLocaleString()} target jobs
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}
