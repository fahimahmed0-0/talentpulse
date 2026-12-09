import pulseData from "../../public/data/mart_market_pulse.json";
import syncMetaData from "../../public/data/sync_meta.json";
import type { MarketPulsePayload, SyncMetaPayload } from "@/types/market";

export async function loadMarketPulse(): Promise<MarketPulsePayload> {
  return pulseData as MarketPulsePayload;
}

export async function loadSyncMeta(): Promise<SyncMetaPayload> {
  return syncMetaData as SyncMetaPayload;
}
