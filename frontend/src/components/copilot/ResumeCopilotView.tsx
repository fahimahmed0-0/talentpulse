"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  Bot,
  ExternalLink,
  Eye,
  EyeOff,
  FileUp,
  Loader2,
  Send,
  ShieldCheck,
  Sparkles,
  UserCheck,
  X,
} from "lucide-react";

import { BackendStatusBanner } from "@/components/layout/BackendStatusBanner";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { matchResume, streamCopilot } from "@/lib/api";
import { DEFAULT_FX_INR_PER_USD, formatPct, formatSalary, formatSignedPct } from "@/lib/formatters";
import type { ResumeMatchResponse, SyncMetaPayload } from "@/types/market";

interface ResumeCopilotViewProps {
  syncMeta: SyncMetaPayload;
}

const DEMO_PERSONAS = [
  { id: "mern_fullstack", label: "MERN Full-Stack Dev" },
  { id: "junior_data_analyst", label: "Junior Data Analyst" },
  { id: "ai_ml_engineer", label: "AI / ML Engineer" },
] as const;

const LEVEL_FILTERS = [
  { value: "All", label: "All Levels" },
  { value: "Intern,Junior / SDE-1", label: "Intern / Entry" },
  { value: "Mid / SDE-2", label: "Mid / SDE-2" },
  { value: "Senior", label: "Senior" },
  { value: "Staff+", label: "Staff+" },
] as const;

function renderInlineBoldAndCode(text: string): React.ReactNode[] {
  const cleaned = text.replace(/`([^`]+)`/g, "$1");
  return cleaned.split(/(\*\*[^*]+\*\*)/g).map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-foreground">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function FormattedCopilotResponse({ content }: { content: string }) {
  const lines = content.split(/\r?\n/);
  return (
    <div
      data-testid="copilot-stream-output"
      className="flex flex-col gap-2 rounded-lg border border-border bg-muted/40 p-4 text-[13px] leading-relaxed text-foreground/90"
    >
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <div key={idx} className="h-1" />;
        }
        if (trimmed.startsWith("### ")) {
          return (
            <h4
              key={idx}
              className="mt-1 font-serif text-base font-medium tracking-tight text-foreground"
            >
              {trimmed.slice(4)}
            </h4>
          );
        }
        if (trimmed.startsWith("## ")) {
          return (
            <h3
              key={idx}
              className="mt-1 font-serif text-lg font-medium tracking-tight text-foreground"
            >
              {trimmed.slice(3)}
            </h3>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return (
            <div key={idx} className="flex gap-2 pl-1">
              <span className="mt-1.5 size-1 shrink-0 rounded-full bg-primary/70" />
              <span>{renderInlineBoldAndCode(trimmed.slice(2))}</span>
            </div>
          );
        }
        return <p key={idx}>{renderInlineBoldAndCode(trimmed)}</p>;
      })}
    </div>
  );
}

export function ResumeCopilotView({ syncMeta }: ResumeCopilotViewProps) {
  const { role, region, currency, buildHref } = useGlobalFilters();
  const fxRate = syncMeta.fx?.inr_per_usd ?? DEFAULT_FX_INR_PER_USD;

  const [selectedPersona, setSelectedPersona] = useState<string | null>(null);
  const [resumeText, setResumeText] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadedRedactedText, setUploadedRedactedText] = useState<string | null>(null);
  const [showScrubbed, setShowScrubbed] = useState(false);
  const [seniorityFilter, setSeniorityFilter] = useState<string>("All");
  const [matchResult, setMatchResult] = useState<ResumeMatchResponse | null>(null);
  const [matching, setMatching] = useState(false);
  const [matchError, setMatchError] = useState<string | null>(null);

  const [question, setQuestion] = useState(
    "Which roles fit my background best, which skill gaps have the highest leverage, and what 2 projects should I prioritize?"
  );
  const [streamedAnswer, setStreamedAnswer] = useState("");
  const [streaming, setStreaming] = useState(false);

  const runPersonaOrText = async (opts: {
    file?: File;
    demoPersona?: string;
    resumeText?: string;
    seniority?: string;
    preservePdfContext?: boolean;
  }) => {
    setMatching(true);
    setMatchError(null);
    try {
      const res = await matchResume({
        file: opts.file,
        demoPersona: opts.demoPersona,
        resumeText: opts.resumeText,
        region,
        roleFamily: role,
        seniority: opts.seniority ?? seniorityFilter,
        topK: 8,
      });
      if (opts.file) {
        setUploadedRedactedText(res.redacted_text ?? null);
        setMatchResult(res);
      } else if (opts.preservePdfContext) {
        setMatchResult((prev) =>
          prev
            ? { ...res, redaction_counts: prev.redaction_counts, redacted_text: prev.redacted_text }
            : res
        );
      } else {
        setUploadedRedactedText(null);
        setMatchResult(res);
      }
    } catch (err) {
      setMatchError(err instanceof Error ? err.message : "Resume matching failed.");
    } finally {
      setMatching(false);
    }
  };

  const handleSelectPersona = async (personaId: string) => {
    setSelectedPersona(personaId);
    setSelectedFile(null);
    setUploadedRedactedText(null);
    setStreamedAnswer("");
    try {
      const demoRes = await fetch(`/demo/${personaId}.txt`);
      if (demoRes.ok) {
        const text = await demoRes.text();
        setResumeText(text);
        await runPersonaOrText({ demoPersona: personaId });
        return;
      }
    } catch {
      // Fallback directly to API demoPersona lookup
    }
    await runPersonaOrText({ demoPersona: personaId });
  };

  const handleUploadPdf = async (file: File) => {
    setSelectedFile(file);
    setSelectedPersona(null);
    setUploadedRedactedText(null);
    setShowScrubbed(false);
    setStreamedAnswer("");
    await runPersonaOrText({ file });
  };

  const handleClearUpload = () => {
    setSelectedFile(null);
    setSelectedPersona(null);
    setUploadedRedactedText(null);
    setResumeText("");
    setMatchResult(null);
    setStreamedAnswer("");
    setShowScrubbed(false);
  };

  const handleLevelChange = async (nextLevel: string) => {
    setSeniorityFilter(nextLevel);
    if (selectedFile && uploadedRedactedText) {
      await runPersonaOrText({
        resumeText: uploadedRedactedText,
        seniority: nextLevel,
        preservePdfContext: true,
      });
    } else if (selectedPersona) {
      await runPersonaOrText({ demoPersona: selectedPersona, seniority: nextLevel });
    } else if (resumeText.trim().length >= 20) {
      await runPersonaOrText({ resumeText, seniority: nextLevel });
    }
  };

  const handleStreamAsk = async () => {
    setStreaming(true);
    setStreamedAnswer("");
    setMatchError(null);
    const activeResumeText =
      resumeText.trim().length >= 20
        ? resumeText
        : uploadedRedactedText && uploadedRedactedText.trim().length >= 20
          ? uploadedRedactedText
          : undefined;
    try {
      await streamCopilot(
        {
          demo_persona: selectedPersona && !activeResumeText ? selectedPersona : undefined,
          resume_text: activeResumeText,
          question,
          region,
          role_family: role,
          seniority: seniorityFilter !== "All" ? seniorityFilter : undefined,
          top_k: 8,
        },
        {
          onContext: (ctx) =>
            setMatchResult((prev) =>
              selectedFile && prev
                ? {
                    ...ctx,
                    redaction_counts: prev.redaction_counts,
                    redacted_text: prev.redacted_text,
                  }
                : ctx
            ),
          onToken: (delta) => setStreamedAnswer((prev) => prev + delta),
        }
      );
    } catch (err) {
      setMatchError(err instanceof Error ? err.message : "Copilot stream failed.");
    } finally {
      setStreaming(false);
    }
  };

  const totalRedacted = matchResult
    ? Object.values(matchResult.redaction_counts).reduce((a, b) => a + b, 0)
    : 0;

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl font-medium tracking-tight text-foreground">
            Privacy-First Resume Copilot
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Hybrid Dense (bge-small-en-v1.5) + BM25 + Skill-Cosine matching processed strictly in
            RAM. Names, emails, phones, URLs, and addresses are scrubbed prior to generation.
          </p>
        </div>
        <BackendStatusBanner />
      </section>

      {/* Input & 1-Click Demo Personas */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 font-sans text-base font-semibold">
              <UserCheck className="size-4 text-primary" />
              <span>1-Click Demo Personas or Upload</span>
            </CardTitle>
            <CardDescription>
              Try immediately without uploading personal files, or drop your own PDF (&le; 2 MB, &le; 10 pages).
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <div className="flex flex-wrap gap-1.5">
              {DEMO_PERSONAS.map((persona) => (
                <Button
                  key={persona.id}
                  type="button"
                  size="sm"
                  variant={selectedPersona === persona.id ? "default" : "outline"}
                  onClick={() => void handleSelectPersona(persona.id)}
                  data-testid={`demo-persona-${persona.id}`}
                  className="h-7 text-xs"
                >
                  <Sparkles className="mr-1 size-3" />
                  {persona.label}
                </Button>
              ))}
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="flex cursor-pointer flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed border-border p-4 text-center text-xs hover:bg-muted/30">
                <FileUp className="size-5 text-muted-foreground" />
                <span className="font-medium text-foreground">
                  {selectedFile
                    ? `${selectedFile.name} (scrubbed & ready)`
                    : "Upload PDF Resume (processed in RAM only)"}
                </span>
                <input
                  type="file"
                  accept=".pdf,application/pdf"
                  className="sr-only"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.currentTarget.value = "";
                    if (f) void handleUploadPdf(f);
                  }}
                />
              </label>
              {selectedFile && (
                <button
                  type="button"
                  onClick={handleClearUpload}
                  data-testid="clear-pdf-upload"
                  className="inline-flex w-fit items-center gap-1 self-end text-[11px] text-muted-foreground hover:text-foreground"
                >
                  <X className="size-3" />
                  <span>Clear PDF</span>
                </button>
              )}
            </div>

            <div className="flex flex-col gap-1.5">
              <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                Target Level
              </span>
              <div
                className="flex flex-wrap gap-1.5"
                role="group"
                aria-label="Target seniority level"
              >
                {LEVEL_FILTERS.map((lvl) => (
                  <button
                    key={lvl.value}
                    type="button"
                    disabled={matching}
                    onClick={() => void handleLevelChange(lvl.value)}
                    data-testid={`level-filter-${lvl.value}`}
                    className={`rounded-md border px-2 py-1 text-[11px] transition-colors ${
                      seniorityFilter === lvl.value
                        ? "border-primary bg-primary font-medium text-primary-foreground"
                        : "border-border bg-background text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {lvl.label}
                  </button>
                ))}
              </div>
            </div>

            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">Or paste resume text</span>
              <textarea
                rows={6}
                value={resumeText}
                onChange={(e) => {
                  setResumeText(e.target.value);
                  setSelectedPersona(null);
                  setSelectedFile(null);
                  setUploadedRedactedText(null);
                }}
                placeholder="Paste resume summary & technical skills…"
                className="rounded-md border border-input bg-background p-2.5 text-xs text-foreground"
              />
            </label>

            <Button
              type="button"
              onClick={() => void runPersonaOrText({ resumeText })}
              disabled={matching || resumeText.trim().length < 20}
              data-testid="run-resume-match"
              className="gap-2"
            >
              {matching ? <Loader2 className="size-4 animate-spin" /> : <Bot className="size-4" />}
              <span>{matching ? "Matching…" : "Match Against Open Market"}</span>
            </Button>

            {matchError && (
              <div className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
                {matchError}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Results & SSE Career Q&A */}
        <div className="flex flex-col gap-4 lg:col-span-3">
          {matchResult ? (
            <>
              <Card data-testid="copilot-redaction-summary">
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="flex items-center gap-2 text-base">
                      <ShieldCheck className="size-4 text-teal-600 dark:text-teal-400" />
                      <span>Extracted Profile & PII Protection</span>
                    </CardTitle>
                    <Badge variant="outline" className="font-mono text-[11px]">
                      {totalRedacted} PII span(s) scrubbed
                    </Badge>
                  </div>
                  <CardDescription>
                    Inferred track: <strong>{matchResult.target_role_family ?? "All"}</strong> ·
                    Redactions: {Object.entries(matchResult.redaction_counts)
                      .map(([k, v]) => `${k}=${v}`)
                      .join(", ")}
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <div className="flex flex-wrap gap-1.5">
                    {matchResult.extracted_skills.map((sk) => (
                      <Badge key={sk} variant="secondary" className="text-xs">
                        {sk}
                      </Badge>
                    ))}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-xs">
                    {matchResult.redacted_text ? (
                      <button
                        type="button"
                        onClick={() => setShowScrubbed((v) => !v)}
                        data-testid="toggle-scrubbed-preview"
                        className="inline-flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground hover:text-foreground"
                      >
                        {showScrubbed ? (
                          <EyeOff className="size-3.5" />
                        ) : (
                          <Eye className="size-3.5" />
                        )}
                        <span>
                          {showScrubbed ? "Hide scrubbed preview" : "View scrubbed text sent to coach"}
                        </span>
                      </button>
                    ) : (
                      <span />
                    )}
                    <Link
                      href={buildHref("/salary", {
                        skills: matchResult.extracted_skills.slice(0, 15).join(","),
                        ...(matchResult.target_role_family
                          ? { role: matchResult.target_role_family }
                          : {}),
                      })}
                      data-testid="handoff-salary-sim"
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                    >
                      <span>Estimate Salary for My Profile</span>
                      <ArrowUpRight className="size-3.5" />
                    </Link>
                  </div>
                  {showScrubbed && matchResult.redacted_text && (
                    <pre
                      data-testid="scrubbed-text-preview"
                      className="max-h-40 overflow-auto whitespace-pre-wrap rounded-md border border-border/70 bg-muted/40 p-2.5 font-mono text-[11px] text-muted-foreground"
                    >
                      {matchResult.redacted_text}
                    </pre>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Interactive Career Copilot (SSE)</CardTitle>
                  <CardDescription>
                    Answers strictly cite matched postings and market skill gaps.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      type="text"
                      value={question}
                      onChange={(e) => setQuestion(e.target.value)}
                      aria-label="Ask Career Copilot"
                      className="h-9 flex-1 rounded-md border border-input bg-background px-3 text-xs text-foreground"
                    />
                    <Button
                      type="button"
                      onClick={() => void handleStreamAsk()}
                      disabled={
                        streaming ||
                        (!selectedPersona &&
                          resumeText.trim().length < 20 &&
                          (uploadedRedactedText?.trim().length ?? 0) < 20)
                      }
                      data-testid="run-copilot-stream"
                      className="gap-1.5"
                    >
                      {streaming ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Send className="size-3.5" />
                      )}
                      <span>{streaming ? "Streaming…" : "Ask Copilot"}</span>
                    </Button>
                  </div>

                  {streamedAnswer && <FormattedCopilotResponse content={streamedAnswer} />}
                </CardContent>
              </Card>
            </>
          ) : (
            <Card>
              <CardContent className="py-16 text-center text-sm text-muted-foreground">
                Select a 1-click Demo Persona or upload a resume to inspect hybrid matches, skill gaps,
                and streaming Copilot recommendations.
              </CardContent>
            </Card>
          )}
        </div>
      </section>

      {matchResult && (
        <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2" data-testid="copilot-matched-jobs">
            <CardHeader>
              <CardTitle className="text-base">
                Top Hybrid RRF Role Matches ({matchResult.matched_jobs.length})
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {matchResult.matched_jobs.map((job) => (
                <div
                  key={`${job.source}-${job.source_job_id}`}
                  className="rounded-lg border border-border/70 bg-background/40 p-3 text-xs"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="font-semibold text-foreground">{job.title_raw}</div>
                      <div className="text-muted-foreground">
                        {job.company_raw} · {job.region} · {job.work_mode} ·{" "}
                        {job.salary_mid_usd != null
                          ? `${formatSalary(job.salary_mid_usd, currency, fxRate, job.salary_mid_inr)}${
                              currency === "INR" && job.region !== "India" ? " (FX)" : ""
                            }`
                          : "Pay undisclosed"}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {job.seniority !== "unknown" && (
                        <Badge variant="secondary" className="text-[10px]">
                          {job.seniority}
                        </Badge>
                      )}
                      {job.matched_skills.length + job.missing_skills.length > 0 && (
                        <Badge variant="outline" className="font-mono text-[10px]">
                          Skills {job.matched_skills.length}/
                          {job.matched_skills.length + job.missing_skills.length} (
                          {Math.round(
                            (job.matched_skills.length /
                              (job.matched_skills.length + job.missing_skills.length)) *
                              100
                          )}
                          %)
                        </Badge>
                      )}
                      <Badge variant="outline" className="font-mono text-[10px]">
                        RRF {job.rrf_score.toFixed(3)}
                      </Badge>
                      <Badge variant="outline" className="font-mono text-[10px]">
                        Freshness {job.staleness_score}/100
                      </Badge>
                      <a
                        href={job.apply_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                      >
                        Apply <ExternalLink className="size-3" />
                      </a>
                    </div>
                  </div>
                  <p className="mt-2 line-clamp-2 text-[11px] text-muted-foreground">
                    {job.snippet_preview}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {job.matched_skills.slice(0, 5).map((s) => (
                      <Badge key={s} variant="secondary" className="text-[10px]">
                        ✓ {s}
                      </Badge>
                    ))}
                    {job.missing_skills.slice(0, 4).map((s) => (
                      <Badge
                        key={s}
                        variant="outline"
                        className="text-[10px] text-amber-700 dark:text-amber-300"
                      >
                        + {s}
                      </Badge>
                    ))}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          <Card data-testid="copilot-skill-gaps">
            <CardHeader>
              <CardTitle className="text-base">Market Skill Gap Roadmap</CardTitle>
              <CardDescription>High-demand skills missing from your profile</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              {matchResult.skill_gaps.map((gap) => (
                <Link
                  key={gap.canonical_skill}
                  href={buildHref("/skills", { skill: gap.canonical_skill })}
                  className="group flex items-center justify-between rounded-md border border-border/60 px-3 py-2 text-xs transition-colors hover:border-primary/50 hover:bg-muted/30"
                >
                  <div>
                    <div className="flex items-center gap-1 font-medium text-foreground group-hover:text-primary">
                      <span>{gap.canonical_skill}</span>
                      <ArrowUpRight className="size-3 opacity-60" />
                    </div>
                    <div className="text-[11px] text-muted-foreground">
                      {gap.open_jobs.toLocaleString()} jobs ({formatPct(gap.market_share_pct)})
                    </div>
                  </div>
                  {gap.association_pct != null && (
                    <Badge variant="outline" className="font-mono text-[10px]">
                      {formatSignedPct(gap.association_pct)}
                    </Badge>
                  )}
                </Link>
              ))}
            </CardContent>
          </Card>
        </section>
      )}
    </div>
  );
}
