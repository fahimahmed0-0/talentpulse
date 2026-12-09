"use client";

import { Suspense } from "react";

import { AttributionFooter } from "@/components/layout/AttributionFooter";
import { FilterProvider } from "@/components/layout/FilterContext";
import { TopNav, WorkspaceSidebar } from "@/components/layout/TopNav";
import type { SyncMetaPayload } from "@/types/market";

interface AppShellProps {
  syncMeta: SyncMetaPayload;
  children: React.ReactNode;
}

export function AppShell({ syncMeta, children }: AppShellProps) {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
          Loading TalentPulse observatory…
        </div>
      }
    >
      <FilterProvider>
        <div className="flex min-h-screen bg-background">
          <WorkspaceSidebar syncMeta={syncMeta} />
          <div className="flex min-w-0 flex-1 flex-col">
            <TopNav syncMeta={syncMeta} />
            <main className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-7 px-4 py-7 sm:px-6 lg:px-8">
              {children}
            </main>
            <AttributionFooter syncMeta={syncMeta} />
          </div>
        </div>
      </FilterProvider>
    </Suspense>
  );
}
