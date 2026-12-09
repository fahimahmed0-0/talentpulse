import type { JobExplorerRow, MarketRegion, RoleFamily } from "@/types/market";

export interface JobQueryFilters {
  q?: string;
  roleFamily?: "All" | RoleFamily;
  region?: "All" | MarketRegion;
  workMode?: string;
  skill?: string;
  limit?: number;
  offset?: number;
}

export interface JobQueryResult {
  total: number;
  rows: JobExplorerRow[];
  elapsedMs: number;
}

type DuckDBInstance = {
  db: import("@duckdb/duckdb-wasm").AsyncDuckDB;
  worker: Worker;
};

let cachedDuckDB: Promise<DuckDBInstance> | null = null;

async function initDuckDBWithJobsParquet(): Promise<DuckDBInstance> {
  const duckdb = await import("@duckdb/duckdb-wasm");
  const bundles = duckdb.getJsDelivrBundles();
  const bundle = await duckdb.selectBundle(bundles);

  if (!bundle.mainWorker) {
    throw new Error("DuckDB-Wasm worker bundle unavailable in this browser.");
  }

  const workerBlobUrl = URL.createObjectURL(
    new Blob([`importScripts("${bundle.mainWorker}");`], {
      type: "text/javascript",
    })
  );

  const worker = new Worker(workerBlobUrl);
  const logger = new duckdb.VoidLogger();
  const db = new duckdb.AsyncDuckDB(logger, worker);
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker ?? undefined);
  URL.revokeObjectURL(workerBlobUrl);

  const parquetRes = await fetch("/data/jobs.parquet");
  if (!parquetRes.ok) {
    throw new Error(`Failed to fetch /data/jobs.parquet (HTTP ${parquetRes.status})`);
  }
  const buf = new Uint8Array(await parquetRes.arrayBuffer());
  await db.registerFileBuffer("jobs.parquet", buf);

  return { db, worker };
}

function escapeSqlLiteral(val: string): string {
  return val.replace(/'/g, "''");
}

function buildWhereClause(filters: JobQueryFilters): string {
  const clauses: string[] = ["1 = 1"];
  if (filters.roleFamily && filters.roleFamily !== "All") {
    clauses.push(`role_family = '${escapeSqlLiteral(filters.roleFamily)}'`);
  }
  if (filters.region && filters.region !== "All") {
    clauses.push(`region = '${escapeSqlLiteral(filters.region)}'`);
  }
  if (filters.workMode && filters.workMode !== "All") {
    clauses.push(`lower(work_mode) = lower('${escapeSqlLiteral(filters.workMode)}')`);
  }
  if (filters.skill && filters.skill.trim()) {
    clauses.push(`list_contains(skills, '${escapeSqlLiteral(filters.skill.trim())}')`);
  }
  if (filters.q && filters.q.trim()) {
    const q = escapeSqlLiteral(filters.q.trim().toLowerCase());
    clauses.push(`(lower(title_raw) LIKE '%${q}%' OR lower(company_raw) LIKE '%${q}%')`);
  }
  return clauses.join(" AND ");
}

export async function queryJobsWithDuckDB(
  filters: JobQueryFilters
): Promise<JobQueryResult> {
  const t0 = performance.now();
  if (!cachedDuckDB) {
    cachedDuckDB = initDuckDBWithJobsParquet().catch((err) => {
      cachedDuckDB = null;
      throw err;
    });
  }
  const { db } = await cachedDuckDB;
  const conn = await db.connect();

  try {
    const whereSql = buildWhereClause(filters);
    const limit = Math.max(1, Math.min(100, filters.limit ?? 25));
    const offset = Math.max(0, filters.offset ?? 0);

    const countTable = await conn.query(
      `SELECT COUNT(*)::INTEGER AS total FROM read_parquet('jobs.parquet') WHERE ${whereSql}`
    );
    const total = Number(countTable.toArray()[0]?.total ?? 0);

    const rowsTable = await conn.query(`
      SELECT
        source,
        source_job_id,
        company_raw,
        company_domain,
        title_raw,
        role_family,
        seniority,
        region,
        country,
        city,
        work_mode,
        remote_eligible_india,
        salary_mid_usd,
        salary_mid_inr,
        salary_currency_orig,
        skills,
        skill_count,
        days_open,
        repost_count,
        staleness_score,
        apply_url
      FROM read_parquet('jobs.parquet')
      WHERE ${whereSql}
      ORDER BY days_open ASC, company_raw ASC, title_raw ASC
      LIMIT ${limit} OFFSET ${offset}
    `);

    const rows: JobExplorerRow[] = rowsTable.toArray().map((rec) => {
      const obj = rec.toJSON() as Record<string, unknown>;
      const rawSkills = obj.skills;
      const skillList = Array.isArray(rawSkills)
        ? rawSkills.map(String)
        : rawSkills && typeof rawSkills === "object" && "toArray" in rawSkills
          ? Array.from((rawSkills as { toArray: () => unknown[] }).toArray(), String)
          : [];
      return {
        source: String(obj.source ?? ""),
        source_job_id: String(obj.source_job_id ?? ""),
        company_raw: String(obj.company_raw ?? ""),
        company_domain: String(obj.company_domain ?? ""),
        title_raw: String(obj.title_raw ?? ""),
        role_family: (obj.role_family as RoleFamily) ?? "SWE / Full-Stack",
        seniority: String(obj.seniority ?? "unknown"),
        region: (obj.region as MarketRegion) ?? "Global",
        country: obj.country ? String(obj.country) : null,
        city: obj.city ? String(obj.city) : null,
        work_mode: String(obj.work_mode ?? "onsite"),
        remote_eligible_india: String(obj.remote_eligible_india ?? "unknown"),
        salary_mid_usd: obj.salary_mid_usd != null ? Number(obj.salary_mid_usd) : null,
        salary_mid_inr: obj.salary_mid_inr != null ? Number(obj.salary_mid_inr) : null,
        salary_currency_orig: obj.salary_currency_orig
          ? String(obj.salary_currency_orig)
          : null,
        skills: skillList,
        skill_count: Number(obj.skill_count ?? skillList.length),
        days_open: Number(obj.days_open ?? 0),
        repost_count: Number(obj.repost_count ?? 0),
        staleness_score: Number(obj.staleness_score ?? 0),
        apply_url: String(obj.apply_url ?? ""),
      };
    });

    return {
      total,
      rows,
      elapsedMs: Math.round(performance.now() - t0),
    };
  } finally {
    await conn.close();
  }
}
