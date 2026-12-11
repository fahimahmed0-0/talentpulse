import type {
  ApiHealthResponse,
  GhostAnalyzeRequest,
  GhostAnalyzeResponse,
  ResumeMatchResponse,
  SalarySimulateRequest,
  SalarySimulateResponse,
} from "@/types/market";

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }
  return "http://127.0.0.1:8000";
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    return body.detail || `Request failed with HTTP ${res.status}`;
  } catch {
    return `Request failed with HTTP ${res.status}`;
  }
}

export async function fetchApiHealth(timeoutMs = 5000): Promise<ApiHealthResponse> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${getApiBaseUrl()}/api/health`, {
      method: "GET",
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new ApiError(res.status, await parseErrorDetail(res));
    }
    return (await res.json()) as ApiHealthResponse;
  } finally {
    clearTimeout(timer);
  }
}

export async function waitForBackendReady(
  onStatus?: (msg: string) => void,
  maxAttempts = 8
): Promise<ApiHealthResponse> {
  let delayMs = 1500;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    onStatus?.(
      attempt === 1
        ? "Waking up the backend (about 1–2 min)…"
        : `Waking up the backend (about 1–2 min)… Retry ${attempt - 1}/${maxAttempts - 1}`
    );
    await new Promise((resolve) => setTimeout(resolve, delayMs));
    try {
      const health = await fetchApiHealth(5000);
      return health;
    } catch {
      if (attempt === maxAttempts) {
        throw new Error(
          "Backend API is unreachable. Start the FastAPI server or wait for cold start to complete."
        );
      }
      delayMs = Math.min(8000, Math.round(delayMs * 1.4));
    }
  }
  throw new Error("Backend health probe failed");
}

export async function simulateSalary(
  payload: SalarySimulateRequest
): Promise<SalarySimulateResponse> {
  const res = await fetch(`${getApiBaseUrl()}/api/salary/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return (await res.json()) as SalarySimulateResponse;
}

export async function analyzeGhostPosting(
  payload: GhostAnalyzeRequest
): Promise<GhostAnalyzeResponse> {
  const res = await fetch(`${getApiBaseUrl()}/api/ghost/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return (await res.json()) as GhostAnalyzeResponse;
}

export async function matchResume(input: {
  file?: File;
  resumeText?: string;
  demoPersona?: string;
  region?: string;
  roleFamily?: string;
  workMode?: string;
  seniority?: string;
  topK?: number;
}): Promise<ResumeMatchResponse> {
  let res: Response;
  if (input.file) {
    const form = new FormData();
    form.append("file", input.file);
    if (input.region && input.region !== "All") form.append("region", input.region);
    if (input.roleFamily && input.roleFamily !== "All") form.append("role_family", input.roleFamily);
    if (input.workMode && input.workMode !== "All") form.append("work_mode", input.workMode);
    if (input.seniority && input.seniority !== "All") form.append("seniority", input.seniority);
    if (input.topK) form.append("top_k", String(input.topK));
    res = await fetch(`${getApiBaseUrl()}/api/resume/match`, {
      method: "POST",
      body: form,
    });
  } else {
    res = await fetch(`${getApiBaseUrl()}/api/resume/match`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        resume_text: input.resumeText,
        demo_persona: input.demoPersona,
        region: input.region === "All" ? undefined : input.region,
        role_family: input.roleFamily === "All" ? undefined : input.roleFamily,
        work_mode: input.workMode === "All" ? undefined : input.workMode,
        seniority: input.seniority === "All" ? undefined : input.seniority,
        top_k: input.topK ?? 8,
      }),
    });
  }

  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }
  return (await res.json()) as ResumeMatchResponse;
}

export async function streamCopilot(
  payload: {
    resume_text?: string;
    demo_persona?: string;
    question: string;
    region?: string;
    role_family?: string;
    work_mode?: string;
    seniority?: string;
    top_k?: number;
  },
  handlers: {
    onContext?: (context: ResumeMatchResponse) => void;
    onToken?: (delta: string) => void;
    onDone?: () => void;
  }
): Promise<void> {
  const res = await fetch(`${getApiBaseUrl()}/api/copilot/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload,
      region: payload.region === "All" ? undefined : payload.region,
      role_family: payload.role_family === "All" ? undefined : payload.role_family,
      work_mode: payload.work_mode === "All" ? undefined : payload.work_mode,
    }),
  });
  if (!res.ok || !res.body) {
    throw new ApiError(res.status, await parseErrorDetail(res));
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";

    for (const block of blocks) {
      if (!block.trim()) continue;
      let eventName = "message";
      let dataStr = "{}";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataStr = line.slice(5).trim();
        }
      }
      const parsed = JSON.parse(dataStr) as Record<string, unknown>;
      if (eventName === "context") {
        handlers.onContext?.(parsed as unknown as ResumeMatchResponse);
      } else if (eventName === "token" && typeof parsed.delta === "string") {
        handlers.onToken?.(parsed.delta);
      } else if (eventName === "done") {
        handlers.onDone?.();
      }
    }
  }
}
