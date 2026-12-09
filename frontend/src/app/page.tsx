import { MarketPulseDashboard } from "@/components/pulse/MarketPulseDashboard";
import { loadMarketPulse, loadSkillDemand, loadSyncMeta } from "@/lib/data";

export default async function HomePage() {
  const [pulse, syncMeta, skillDemand] = await Promise.all([
    loadMarketPulse(),
    loadSyncMeta(),
    loadSkillDemand(),
  ]);

  return (
    <MarketPulseDashboard
      pulse={pulse}
      syncMeta={syncMeta}
      skillDemand={skillDemand}
    />
  );
}
