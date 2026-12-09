"use client";

import { Suspense } from "react";

import { AttributionFooter } from "@/components/layout/AttributionFooter";
import { FilterProvider } from "@/components/layout/FilterContext";
import { TopNav } from "@/components/layout/TopNav";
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
          Loading TalentPulse workspace…
        </div>
      }
    >
      <FilterProvider>
        <div className="flex min-h-screen flex-col">
          <TopNav syncMeta={syncMeta} />
          <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-6 sm:px-6 lg:px-8">
            {children}
          </main>
          <AttributionFooter syncMeta={syncMeta} />
        </div>
      </FilterProvider>
    </Suspense>
  );
}
