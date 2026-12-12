"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { fetchApiHealth, waitForBackendReady } from "@/lib/api";
import type { ApiHealthResponse } from "@/types/market";

interface BackendStatusBannerProps {
  onReady?: (health: ApiHealthResponse) => void;
}

export function BackendStatusBanner({ onReady }: BackendStatusBannerProps) {
  const [status, setStatus] = useState<"checking" | "waking" | "ready" | "error">("checking");
  const [message, setMessage] = useState("Connecting to prediction engine…");
  const [health, setHealth] = useState<ApiHealthResponse | null>(null);
  const [retryToken, setRetryToken] = useState(0);

  const handleRetry = useCallback(() => {
    setStatus("checking");
    setMessage("Connecting to prediction engine…");
    setRetryToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function checkConnection() {
      try {
        const quick = await fetchApiHealth(3500);
        if (cancelled) return;
        setHealth(quick);
        setStatus("ready");
        onReady?.(quick);
        return;
      } catch {
        if (cancelled) return;
        setStatus("waking");
        setMessage("Waking up the backend (about 1–2 min)…");
      }

      try {
        const awake = await waitForBackendReady((msg) => {
          if (!cancelled) setMessage(msg);
        }, 6);
        if (cancelled) return;
        setHealth(awake);
        setStatus("ready");
        onReady?.(awake);
      } catch (err) {
        if (cancelled) return;
        setStatus("error");
        setMessage(
          err instanceof Error ? err.message : "Backend API unavailable; verify server status."
        );
      }
    }

    void checkConnection();
    return () => {
      cancelled = true;
    };
  }, [onReady, retryToken]);

  if (status === "ready" && health) {
    return (
      <div
        data-testid="backend-status-ready"
        className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-2 gap-y-0.5 rounded-md border border-border bg-card px-3 py-1.5 text-[11px] text-muted-foreground shadow-2xs sm:shrink-0 sm:flex-nowrap"
      >
        <span className="size-1.5 rounded-full bg-teal-600" />
        <span className="font-medium text-foreground">Engine ready</span>
        <span>·</span>
        <span>{health.loaded_jobs.toLocaleString()} postings</span>
        <span>·</span>
        <span>{health.llm_configured ? `Open LLM · ${health.llm_model ?? "ready"}` : "Offline coach"}</span>
      </div>
    );
  }

  return (
    <div
      data-testid="backend-status-banner"
      className="inline-flex w-fit flex-wrap items-center gap-2.5 rounded-full border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-[11px] text-amber-800 dark:text-amber-300"
    >
      {status === "error" ? (
        <AlertCircle className="size-3.5 shrink-0" />
      ) : (
        <Loader2 className="size-3.5 shrink-0 animate-spin" />
      )}
      <span>{message}</span>
      {status === "error" && (
        <Button type="button" size="sm" variant="outline" onClick={handleRetry} className="h-5 px-2 text-[10px]">
          Retry
        </Button>
      )}
    </div>
  );
}
