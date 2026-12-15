import { expect, test, type Page } from "@playwright/test";

async function mockApiRoutes(page: Page, opts?: { coldStartOnce?: boolean }) {
  let healthCalls = 0;

  await page.route("**/api/health", async (route) => {
    healthCalls += 1;
    if (opts?.coldStartOnce && healthCalls === 1) {
      await route.abort("failed");
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "ok",
        artifact_date: "2026-12-09",
        loaded_jobs: 5775,
        loaded_embeddings: 5775,
        salary_model_loaded: true,
        chosen_salary_model: "lightgbm",
        llm_configured: false,
      }),
    });
  });

  await page.route("**/api/salary/simulate", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        point_estimate_usd: 230514.36,
        low_estimate_usd: 185000.0,
        high_estimate_usd: 287000.0,
        point_estimate_inr: 21331798.87,
        low_estimate_inr: 17119900.0,
        high_estimate_inr: 26558980.0,
        inr_per_usd: 92.54,
        chosen_model: "lightgbm",
        cv_rmse_log: 0.4445,
        n_training_rows: 3812,
        segment_n_salaries: 1076,
        matched_skills: ["Python", "PyTorch", "LLMs", "Kubernetes"],
        matched_skill_associations: [
          { canonical_skill: "PyTorch", association_pct: 5.4 },
          { canonical_skill: "Kubernetes", association_pct: 4.1 },
          { canonical_skill: "LLMs", association_pct: 3.8 },
        ],
        sample_size_note: "Trained on 3812 disclosed USD-normalized postings (CV RMSE_log=0.4445).",
        disclaimer: "Controlled salary association from disclosed jobs; not a guaranteed offer.",
      }),
    });
  });

  await page.route("**/api/ghost/analyze", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        staleness_score: 14,
        staleness_band: "fresh",
        word_count: 112,
        reasons: ["low_skill_specificity"],
        extracted_skills: ["Python", "FastAPI", "Kubernetes", "LLMs", "AI Agents"],
        seen_before_count: 2,
        history_matches: [
          {
            source: "ashby",
            source_job_id: "oai-1",
            company_raw: "OpenAI",
            title_raw: "Applied AI Engineer",
            region: "Global",
            days_open: 7,
            repost_count: 0,
            staleness_score: 12,
            apply_url: "https://jobs.ashbyhq.com/openai/oai-1",
          },
        ],
        company_velocity: null,
        methodology_note: "Staleness scores (0-100) measure observable lifecycle signals.",
      }),
    });
  });

  await page.route("**/api/resume/match", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        redaction_counts: { name: 2, email: 1, phone: 1, url: 0, address: 0 },
        redacted_text: "[CANDIDATE_NAME]\nSenior AI Engineer building Python, PyTorch, LLMs, RAG, FastAPI.",
        extracted_skills: ["Python", "PyTorch", "LLMs", "RAG", "FastAPI", "Kubernetes"],
        target_role_family: "AI / ML",
        matched_jobs: [
          {
            source: "ashby",
            source_job_id: "ml-match-1",
            company_raw: "OpenAI",
            title_raw: "Applied AI Engineer",
            role_family: "AI / ML",
            seniority: "Senior",
            region: "Global",
            work_mode: "onsite",
            salary_mid_usd: 265000,
            salary_mid_inr: 24523100,
            staleness_score: 12,
            apply_url: "https://jobs.ashbyhq.com/openai/ml-match-1",
            matched_skills: ["Python", "PyTorch", "LLMs", "RAG"],
            missing_skills: ["AI Agents"],
            snippet_preview: "Build production agentic systems and retrieval pipelines.",
            rrf_score: 0.0395,
            dense_similarity: 0.84,
          },
        ],
        skill_gaps: [
          {
            canonical_skill: "AI Agents",
            skill_category: "AI / ML & LLM",
            open_jobs: 1778,
            market_share_pct: 0.3079,
            association_pct: 3.9,
          },
        ],
      }),
    });
  });

  await page.route("**/api/copilot/stream", async (route) => {
    const sseBody = [
      `event: context\ndata: ${JSON.stringify({
        redaction_counts: { name: 2, email: 1, phone: 0, url: 0, address: 0 },
        extracted_skills: ["Python", "PyTorch", "LLMs", "RAG", "FastAPI"],
        target_role_family: "AI / ML",
        matched_jobs: [],
        skill_gaps: [],
      })}\n\n`,
      `event: token\ndata: ${JSON.stringify({ delta: "Prioritize AI Agents and " })}\n\n`,
      `event: token\ndata: ${JSON.stringify({ delta: "production evals with OpenAI/Perplexity roles." })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ status: "complete" })}\n\n`,
    ].join("");

    await route.fulfill({
      status: 200,
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
      },
      body: sseBody,
    });
  });
}

test.describe("TalentPulse 5-tab E2E verification", () => {
  test("Market Pulse renders live stats, filters update URL, theme switches, and DuckDB-Wasm stays lazy", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    const requestedUrls: string[] = [];
    page.on("request", (req) => requestedUrls.push(req.url()));

    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Market Pulse" })).toBeVisible();
    await expect(page.getByTestId("sync-badge")).toContainText("Synced");

    // 5.10 Check: DuckDB-Wasm and jobs.parquet MUST NOT load on initial Market Pulse visit
    expect(requestedUrls.some((u) => u.includes("duckdb") || u.includes("jobs.parquet"))).toBe(
      false
    );

    // Switching to INR with Region=All labels Global FX explicitly and surfaces India survey reference
    await page.getByRole("button", { name: "INR (LPA)", exact: true }).click();
    await expect(page).toHaveURL(/currency=INR/);
    await expect(page.getByTestId("india-pulse-reference")).toBeVisible();
    await expect(page.getByTestId("india-pulse-reference")).toContainText("US/Global USD salaries");
    const topSkillsCard = page.locator("section").filter({ hasText: "Top Extracted Technical Skills" });
    await expect(topSkillsCard).toContainText("(Global FX)");

    // Filter to India and INR -> masks live ATS KPI salary AND top extracted skill salaries (< 30)
    await page.getByRole("button", { name: "India", exact: true }).click();
    await expect(page).toHaveURL(/region=India/);
    await expect(page.getByTestId("kpi-median-salary")).toHaveText("Not enough data");
    await expect(page.getByTestId("india-pulse-reference")).toContainText("₹6.0L");
    await expect(topSkillsCard).not.toContainText("LPA");
    await expect(topSkillsCard).toContainText("Masked");

    // Combined Track x Region (India + AI / ML) must filter rather than ignoring Track
    await page.getByRole("button", { name: "AI / ML", exact: true }).click();
    await expect(page).toHaveURL(/role=AI/);
    await expect(topSkillsCard).toContainText("AI Agents");
    await page.getByRole("button", { name: "All", exact: true }).first().click();
    await page.getByRole("button", { name: "All", exact: true }).nth(1).click();

    // Theme toggle switches light (default) <-> dark
    await expect(page.locator("html")).not.toHaveClass(/\bdark\b/);
    await page.getByRole("button", { name: "Toggle color theme" }).click();
    await expect(page.locator("html")).toHaveClass(/\bdark\b/);
    await page.getByRole("button", { name: "Toggle color theme" }).click();
    await expect(page.locator("html")).not.toHaveClass(/\bdark\b/);

    // Verify lazy trigger button exists (without blocking CI on external jsDelivr CDN)
    await expect(page.getByTestId("toggle-job-explorer")).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("Salary Simulator handles cold-start wake banner and runs prediction", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error" && !msg.text().includes("ERR_FAILED")) {
        errors.push(msg.text());
      }
    });

    await mockApiRoutes(page, { coldStartOnce: true });
    await page.goto("/salary");

    await expect(
      page.getByRole("heading", { name: /Salary Intelligence/i })
    ).toBeVisible();

    // First failed health probe triggers waking banner, retry succeeds automatically
    await expect(page.getByTestId("backend-status-banner")).toContainText("Waking up the backend");
    await expect(page.getByTestId("backend-status-ready")).toBeVisible({ timeout: 10_000 });

    await page.getByTestId("run-salary-sim").click();
    await expect(page.getByTestId("salary-sim-output")).toContainText("$231k");
    await expect(page.getByTestId("salary-sim-output")).toContainText("PyTorch");
    await page.getByRole("button", { name: "Rupees (₹)", exact: true }).click();
    await expect(page).toHaveURL(/currency=INR/);
    await expect(page.getByTestId("salary-sim-output")).toContainText("₹213 LPA");
    await page.getByRole("button", { name: "Dollars ($)", exact: true }).click();
    await expect(page.getByTestId("salary-sim-output")).toContainText("$231k");
    await expect(page.getByTestId("offer-comparator-card")).toBeVisible();
    await page.getByTestId("offer-amount-input").fill("250000");
    await expect(page.getByTestId("offer-benchmark-output")).toContainText("Percentile");
    await expect(page.getByTestId("india-survey-benchmark-card")).toBeVisible();
    await expect(page.getByTestId("india-survey-benchmark-card")).toContainText("Stack Overflow Developer Survey 2026");
    await expect(page.getByTestId("india-survey-benchmark-card")).toContainText("Masked");
    await expect(page.getByTestId("salary-boxplot-card")).toBeVisible();
    await expect(page.locator("canvas").first()).toBeVisible();

    // Selecting India triggers sparse-sample Global FX warning cleanly
    await page.locator("select").nth(2).selectOption("India");
    await expect(page.getByTestId("salary-india-warning")).toBeVisible();
    await page.locator("select").nth(6).selectOption("India");
    await expect(page.getByTestId("offer-benchmark-output")).toContainText("vs. Global Benchmark");
    expect(errors).toEqual([]);
  });

  test("Skill Constellation renders graph, bridge skills, and searchable demand", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await page.goto("/skills");
    await expect(page.getByRole("heading", { name: /Skill Constellation/i })).toBeVisible();
    await expect(page.getByTestId("selected-skill-inspector")).toBeVisible();
    await expect(page.getByTestId("hype-vs-hiring-card")).toBeVisible();
    await expect(page.locator("canvas").first()).toBeVisible();

    const searchBox = page.getByLabel("Search market skill demand");
    await searchBox.fill("PyTorch");
    await expect(page.getByRole("cell", { name: "PyTorch" })).toBeVisible();

    // Switching to India + INR must mask Skill Inspector & Leaderboard median pay (<30)
    await page.getByRole("button", { name: "India", exact: true }).click();
    await page.getByRole("button", { name: "INR (LPA)", exact: true }).click();
    await expect(page.getByTestId("selected-skill-inspector")).toContainText("Masked");
    await expect(page.locator("table")).toContainText("Masked");
    await expect(page.locator("table")).not.toContainText("LPA");
    expect(errors).toEqual([]);
  });

  test("Velocity & Stale Roles scores pasted JD and displays company table", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await mockApiRoutes(page);
    await page.goto("/velocity");
    await expect(
      page.getByRole("heading", { name: /Hiring Velocity & Stale/i })
    ).toBeVisible();
    await expect(page.getByText(/Collecting history since/i)).toBeVisible();

    await page.getByTestId("run-ghost-analyze").click();
    await expect(page.getByTestId("ghost-analyze-output")).toContainText("14/100");
    await expect(page.getByTestId("ghost-analyze-output")).toContainText("Seen in Live History: 2");

    // Switching Region to India updates Velocity summary strip & company counts cleanly
    const allFresh = await page.getByTestId("velocity-fresh-roles").innerText();
    await page.getByRole("button", { name: "India", exact: true }).click();
    await expect(page).toHaveURL(/region=India/);
    await expect(page.getByTestId("velocity-fresh-roles")).not.toHaveText(allFresh);

    // Clearing title disables analyze button rather than allowing HTTP 422
    await page.getByLabel("Job Title").fill("");
    await expect(page.getByTestId("run-ghost-analyze")).toBeDisabled();
    expect(errors).toEqual([]);
  });

  test("Resume Copilot runs 1-click demo persona, redaction summary, and SSE chat", async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });

    await mockApiRoutes(page);
    await page.goto("/copilot");
    await expect(page.getByRole("heading", { name: /Resume Copilot/i })).toBeVisible();

    await page.getByTestId("demo-persona-ai_ml_engineer").click();
    await expect(page.getByTestId("copilot-redaction-summary")).toContainText("PII span(s) scrubbed");
    await expect(page.getByTestId("copilot-matched-jobs")).toContainText("Applied AI Engineer");
    await expect(page.getByTestId("copilot-matched-jobs")).toContainText("Skills 4/5 (80%)");
    await expect(page.getByTestId("copilot-skill-gaps")).toContainText("AI Agents");
    await expect(page.getByTestId("handoff-salary-sim")).toHaveAttribute("href", /\/salary\?.*skills=/);

    await page.getByTestId("toggle-scrubbed-preview").click();
    await expect(page.getByTestId("scrubbed-text-preview")).toContainText("[CANDIDATE_NAME]");

    // Simulate uploading a PDF directly and ensure Ask Copilot stays enabled for PDF uploads
    await page.locator('input[type="file"]').setInputFiles({
      name: "candidate_resume.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("%PDF-1.4 mock"),
    });
    await expect(page.getByTestId("clear-pdf-upload")).toBeVisible();
    await expect(page.getByTestId("run-copilot-stream")).toBeEnabled();

    await page.getByTestId("run-copilot-stream").click();
    await expect(page.getByTestId("copilot-stream-output")).toContainText(
      "Prioritize AI Agents and production evals"
    );
    await page.getByTestId("clear-pdf-upload").click();
    await expect(page.getByTestId("clear-pdf-upload")).toBeHidden();
    expect(errors).toEqual([]);
  });
});
