"use client";

import { createContext, useCallback, useContext, useEffect, useSyncExternalStore } from "react";
import { usePathname, useSearchParams } from "next/navigation";

import type { CurrencyCode, MarketRegion, RoleFamily } from "@/types/market";

export type FilterRole = "All" | RoleFamily;
export type FilterRegion = "All" | MarketRegion;

interface FilterContextValue {
  role: FilterRole;
  region: FilterRegion;
  currency: CurrencyCode;
  theme: "dark" | "light";
  setRole: (role: FilterRole) => void;
  setRegion: (region: FilterRegion) => void;
  setCurrency: (currency: CurrencyCode) => void;
  toggleTheme: () => void;
  buildHref: (path: string, extra?: Record<string, string>) => string;
}

const VALID_ROLES = new Set<FilterRole>(["All", "SWE / Full-Stack", "AI / ML", "Data / Cloud"]);
const VALID_REGIONS = new Set<FilterRegion>(["All", "India", "Global"]);

function subscribeTheme(onStoreChange: () => void): () => void {
  window.addEventListener("tp-theme-change", onStoreChange);
  window.addEventListener("storage", onStoreChange);
  return () => {
    window.removeEventListener("tp-theme-change", onStoreChange);
    window.removeEventListener("storage", onStoreChange);
  };
}

function getThemeSnapshot(): "dark" | "light" {
  const saved = window.localStorage.getItem("tp-theme");
  return saved === "dark" ? "dark" : "light";
}

function getServerThemeSnapshot(): "dark" | "light" {
  return "light";
}

const FilterContext = createContext<FilterContextValue | null>(null);

export function FilterProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const rawRole = searchParams.get("role") as FilterRole | null;
  const rawRegion = searchParams.get("region") as FilterRegion | null;
  const rawCurrency = searchParams.get("currency")?.toUpperCase();

  const role: FilterRole = rawRole && VALID_ROLES.has(rawRole) ? rawRole : "All";
  const region: FilterRegion = rawRegion && VALID_REGIONS.has(rawRegion) ? rawRegion : "All";
  const currency: CurrencyCode = rawCurrency === "INR" ? "INR" : "USD";

  const theme = useSyncExternalStore(
    subscribeTheme,
    getThemeSnapshot,
    getServerThemeSnapshot
  );

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  const toggleTheme = useCallback(() => {
    const next = theme === "dark" ? "light" : "dark";
    window.localStorage.setItem("tp-theme", next);
    window.dispatchEvent(new Event("tp-theme-change"));
  }, [theme]);

  const updateParam = useCallback(
    (key: string, value: string, defaultVal: string) => {
      const params = new URLSearchParams(window.location.search);
      if (value === defaultVal) {
        params.delete(key);
      } else {
        params.set(key, value);
      }
      const qs = params.toString();
      const targetUrl = qs ? `${pathname}?${qs}` : pathname;
      window.history.replaceState(null, "", targetUrl);
    },
    [pathname]
  );

  const setRole = useCallback(
    (nextRole: FilterRole) => updateParam("role", nextRole, "All"),
    [updateParam]
  );
  const setRegion = useCallback(
    (nextRegion: FilterRegion) => updateParam("region", nextRegion, "All"),
    [updateParam]
  );
  const setCurrency = useCallback(
    (nextCurrency: CurrencyCode) => updateParam("currency", nextCurrency, "USD"),
    [updateParam]
  );

  const buildHref = useCallback(
    (targetPath: string, extra?: Record<string, string>) => {
      const params = new URLSearchParams();
      if (role !== "All") params.set("role", role);
      if (region !== "All") params.set("region", region);
      if (currency !== "USD") params.set("currency", currency);
      if (extra) {
        for (const [k, v] of Object.entries(extra)) {
          if (v) params.set(k, v);
        }
      }
      const qs = params.toString();
      return qs ? `${targetPath}?${qs}` : targetPath;
    },
    [currency, region, role]
  );

  return (
    <FilterContext.Provider
      value={{
        role,
        region,
        currency,
        theme,
        setRole,
        setRegion,
        setCurrency,
        toggleTheme,
        buildHref,
      }}
    >
      {children}
    </FilterContext.Provider>
  );
}

export function useGlobalFilters(): FilterContextValue {
  const ctx = useContext(FilterContext);
  if (!ctx) {
    throw new Error("useGlobalFilters must be used inside FilterProvider");
  }
  return ctx;
}
