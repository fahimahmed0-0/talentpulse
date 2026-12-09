"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { fetchApiHealth, waitForBackendReady } from "@/lib/api";
import type { ApiHealthResponse } from "@/types/market";

interface BackendStatusBannerProps {
  onReady?: (health: ApiHealthResponse) => void;
}

export function BackendStatusBanner({ onReady }: BackendStatusBannerProps) {
  const [status, setStatus] = useState<"checking" | "waking" | "ready" | "error">("checking");
  const [message, setMessage] = useState("Checking API connection…");
  const [health, setHealth] = useState<ApiHealthResponse | null>(null);
  const [retryToken, setRetryToken] = useState(0);

  const handleRetry = useCallback(() => {
    setStatus("checking");
    setMessage("Checking API connection…");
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
          err instanceof Error ? err.message : "Backend API unavailable; check FastAPI server."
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
        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300"
      >
        <div className="flex items-center gap-2">
          <CheckCircle2 className="size-4 shrink-0" />
          <span>
            API Connected · Artifact Date <strong>{health.artifact_date ?? "N/A"}</strong> ·{" "}
            {health.loaded_jobs.toLocaleString()} indexed postings
          </span>
        </div>
        <Badge variant="outline" className="font-mono text-[10px]">
          {health.llm_configured ? "LLM Connected" : "Template Fallback Mode"}
        </Badge>
      </div>
    );
  }

  return (
    <div
      data-testid="backend-status-banner"
      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300"
    >
      <div className="flex items-center gap-2">
        {status === "error" ? (
          <AlertCircle className="size-4 shrink-0" />
        ) : (
          <Loader2 className="size-4 shrink-0 animate-spin" />
        )}
        <span>{message}</span>
      </div>
      {status === "error" && (
        <Button type="button" size="sm" variant="outline" onClick={handleRetry} className="h-6 text-[11px]">
          Retry Health Check
        </Button>
      )}
    </div>
  );
}
