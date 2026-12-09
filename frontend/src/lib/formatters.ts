import type { CurrencyCode } from "@/types/market";

export const DEFAULT_FX_INR_PER_USD = 92.54;

export function formatUSD(amount: number | null | undefined, compact = true): string {
  if (amount == null || Number.isNaN(amount)) return "N/A";
  if (compact && amount >= 1_000_000) {
    return `$${(amount / 1_000_000).toFixed(2)}M`;
  }
  if (compact && amount >= 1000) {
    return `$${Math.round(amount / 1000)}k`;
  }
  return `$${Math.round(amount).toLocaleString("en-US")}`;
}

export function formatINR(amount: number | null | undefined, asLPA = true): string {
  if (amount == null || Number.isNaN(amount)) return "N/A";
  if (asLPA && amount >= 100_000) {
    const lpa = amount / 100_000;
    return `₹${lpa >= 100 ? lpa.toFixed(0) : lpa.toFixed(1)} LPA`;
  }
  if (amount >= 1000) {
    return `₹${Math.round(amount).toLocaleString("en-IN")}`;
  }
  return `₹${Math.round(amount)}`;
}

export function formatSalary(
  usdAmount: number | null | undefined,
  currency: CurrencyCode,
  inrPerUsd = DEFAULT_FX_INR_PER_USD,
  inrAmount?: number | null
): string {
  if (usdAmount == null && inrAmount == null) {
    return "Not enough data";
  }
  if (currency === "INR") {
    const resolvedInr = inrAmount ?? (usdAmount != null ? usdAmount * inrPerUsd : null);
    return formatINR(resolvedInr, true);
  }
  return formatUSD(usdAmount, true);
}

export function formatPct(ratio: number | null | undefined, decimals = 1): string {
  if (ratio == null || Number.isNaN(ratio)) return "—";
  return `${(ratio * 100).toFixed(decimals)}%`;
}

export function formatSignedPct(pctValue: number | null | undefined, decimals = 1): string {
  if (pctValue == null || Number.isNaN(pctValue)) return "—";
  const prefix = pctValue > 0 ? "+" : "";
  return `${prefix}${pctValue.toFixed(decimals)}%`;
}
