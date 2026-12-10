import { DEFAULT_FX_INR_PER_USD, formatINR, formatSalary } from "@/lib/formatters";
import type {
  CurrencyCode,
  MarketRegion,
  RoleFamily,
  SalaryModelPayload,
  SegmentBaselineItem,
} from "@/types/market";

export type OfferInputUnit = "USD" | "INR_LPA" | "INR";

export interface OfferBenchmarkResult {
  offerUsd: number;
  offerInr: number;
  offerLpa: number;
  benchmarkDimension: "seniority" | "role_family";
  benchmarkSegment: string | null;
  benchmarkN: number;
  percentile: number | null;
  bandPositionPct: number | null;
  quantiles: {
    p10Usd: number;
    p25Usd: number;
    medianUsd: number;
    p75Usd: number;
    p90Usd: number;
  } | null;
  gapToMedianUsd: number | null;
  gapToP75Usd: number | null;
  tierLabel: string;
  sparseRegionWarning: string | null;
}

type QuantileBaseline = SegmentBaselineItem & {
  p10_usd: number;
  p25_usd: number;
  median_usd: number;
  p75_usd: number;
  p90_usd: number;
};

function hasCompleteQuantiles(row: SegmentBaselineItem | undefined): row is QuantileBaseline {
  return Boolean(
    row &&
      row.p10_usd != null &&
      row.p25_usd != null &&
      row.median_usd != null &&
      row.p75_usd != null &&
      row.p90_usd != null
  );
}

export function convertOfferInput(
  amount: number,
  unit: OfferInputUnit,
  fxRate = DEFAULT_FX_INR_PER_USD
): { offerUsd: number; offerInr: number; offerLpa: number } {
  const safeAmount = Number.isFinite(amount) && amount > 0 ? amount : 0;
  const safeFx = fxRate > 0 ? fxRate : DEFAULT_FX_INR_PER_USD;
  if (unit === "INR_LPA") {
    const offerInr = safeAmount * 100_000;
    return {
      offerUsd: offerInr / safeFx,
      offerInr,
      offerLpa: safeAmount,
    };
  }
  if (unit === "INR") {
    return {
      offerUsd: safeAmount / safeFx,
      offerInr: safeAmount,
      offerLpa: safeAmount / 100_000,
    };
  }
  const offerInr = safeAmount * safeFx;
  return {
    offerUsd: safeAmount,
    offerInr,
    offerLpa: offerInr / 100_000,
  };
}

function interpolatePercentile(value: number, anchors: Array<[number, number]>): number {
  if (value <= anchors[0][1]) {
    const ratio = Math.max(0, value / Math.max(anchors[0][1], 1));
    return Math.max(1, Math.min(9, Math.round(anchors[0][0] * ratio)));
  }
  for (let i = 0; i < anchors.length - 1; i += 1) {
    const [pLo, vLo] = anchors[i];
    const [pHi, vHi] = anchors[i + 1];
    if (value <= vHi) {
      const span = Math.max(vHi - vLo, 1);
      return Math.round(pLo + ((value - vLo) / span) * (pHi - pLo));
    }
  }
  const [lastP, lastV] = anchors[anchors.length - 1];
  const extra = Math.min(9, ((value - lastV) / Math.max(lastV, 1)) * 25);
  return Math.min(99, Math.round(lastP + extra));
}

export function formatOrdinal(n: number): string {
  const mod100 = n % 100;
  if (mod100 >= 11 && mod100 <= 13) return `${n}th`;
  switch (n % 10) {
    case 1:
      return `${n}st`;
    case 2:
      return `${n}nd`;
    case 3:
      return `${n}rd`;
    default:
      return `${n}th`;
  }
}

export function benchmarkOfferAgainstMarket(
  salaryModel: SalaryModelPayload,
  opts: {
    amount: number;
    unit: OfferInputUnit;
    roleFamily: RoleFamily;
    seniority: string;
    region: MarketRegion;
    fxRate?: number;
    minSegmentN?: number;
  }
): OfferBenchmarkResult {
  const fxRate = opts.fxRate ?? DEFAULT_FX_INR_PER_USD;
  const minN = opts.minSegmentN ?? 30;
  const { offerUsd, offerInr, offerLpa } = convertOfferInput(opts.amount, opts.unit, fxRate);

  const senRow = (salaryModel.segment_baselines.seniority ?? []).find(
    (r) => r.segment === opts.seniority
  );
  const roleRow = (salaryModel.segment_baselines.role_family ?? []).find(
    (r) => r.segment === opts.roleFamily
  );
  const regionRow = (salaryModel.segment_baselines.region ?? []).find(
    (r) => r.segment === opts.region
  );

  const chosen: QuantileBaseline | null = hasCompleteQuantiles(senRow)
    ? senRow
    : hasCompleteQuantiles(roleRow)
      ? roleRow
      : null;
  const dimension: "seniority" | "role_family" =
    chosen && chosen === senRow ? "seniority" : "role_family";

  let percentile: number | null = null;
  let bandPositionPct: number | null = null;
  let quantiles: OfferBenchmarkResult["quantiles"] = null;
  let gapToMedianUsd: number | null = null;
  let gapToP75Usd: number | null = null;
  let tierLabel = "Insufficient segment data";

  if (chosen && hasCompleteQuantiles(chosen)) {
    const anchors: Array<[number, number]> = [
      [10, chosen.p10_usd],
      [25, chosen.p25_usd],
      [50, chosen.median_usd],
      [75, chosen.p75_usd],
      [90, chosen.p90_usd],
    ];
    percentile = interpolatePercentile(offerUsd, anchors);
    const span = Math.max(chosen.p90_usd - chosen.p10_usd, 1);
    bandPositionPct = Math.max(0, Math.min(100, ((offerUsd - chosen.p10_usd) / span) * 100));
    quantiles = {
      p10Usd: chosen.p10_usd,
      p25Usd: chosen.p25_usd,
      medianUsd: chosen.median_usd,
      p75Usd: chosen.p75_usd,
      p90Usd: chosen.p90_usd,
    };
    gapToMedianUsd = offerUsd - chosen.median_usd;
    gapToP75Usd = offerUsd - chosen.p75_usd;

    if (percentile >= 75) tierLabel = "Upper Quartile (P75+)";
    else if (percentile >= 50) tierLabel = "At / Above Median";
    else if (percentile >= 25) tierLabel = "Lower-Mid Quartile";
    else tierLabel = "Below P25 Band";
  }

  const regionN = regionRow?.n_salaries ?? 0;
  const sparseRegionWarning =
    opts.region === "India" && regionN < minN
      ? `India pay disclosures are sparse (n=${regionN} < ${minN}); percentile maps nominal FX value against predominantly global postings.`
      : null;

  return {
    offerUsd,
    offerInr,
    offerLpa,
    benchmarkDimension: dimension,
    benchmarkSegment: chosen?.segment ?? null,
    benchmarkN: chosen?.n_salaries ?? 0,
    percentile,
    bandPositionPct,
    quantiles,
    gapToMedianUsd,
    gapToP75Usd,
    tierLabel,
    sparseRegionWarning,
  };
}

export function buildOfferNegotiationBrief(
  result: OfferBenchmarkResult,
  currency: CurrencyCode,
  fxRate: number
): string {
  const offerLabel =
    currency === "INR"
      ? `${formatINR(result.offerInr, true)} (${formatINR(result.offerInr, false)})`
      : formatSalary(result.offerUsd, "USD", fxRate);
  if (!result.quantiles || result.percentile == null) {
    return `Offer of ${offerLabel} benchmarked against TalentPulse public postings (insufficient sample in segment).`;
  }
  const medLabel = formatSalary(result.quantiles.medianUsd, currency, fxRate);
  const p75Label = formatSalary(result.quantiles.p75Usd, currency, fxRate);
  const deltaMed =
    result.gapToMedianUsd != null && result.gapToMedianUsd >= 0
      ? `+${formatSalary(result.gapToMedianUsd, currency, fxRate)}`
      : `-${formatSalary(Math.abs(result.gapToMedianUsd ?? 0), currency, fxRate)}`;

  return [
    `TalentPulse Market Offer Benchmark (${result.benchmarkSegment}, n=${result.benchmarkN} disclosed salaries)`,
    `• Offer Value: ${offerLabel} (~${formatOrdinal(result.percentile)} percentile · ${result.tierLabel})`,
    `• Disclosed Segment Median (P50): ${medLabel} (Offer delta: ${deltaMed})`,
    `• Disclosed Upper Quartile Target (P75): ${p75Label}`,
    result.sparseRegionWarning ? `• Sample Caveat: ${result.sparseRegionWarning}` : null,
  ]
    .filter(Boolean)
    .join("\n");
}
