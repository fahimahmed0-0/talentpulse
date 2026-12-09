import { TopNav } from "@/components/layout/TopNav";
import { MarketPulseDashboard } from "@/components/pulse/MarketPulseDashboard";
import { loadMarketPulse, loadSyncMeta } from "@/lib/data";

export default async function HomePage() {
  const [pulse, syncMeta] = await Promise.all([
    loadMarketPulse(),
    loadSyncMeta(),
  ]);

  return (
    <div className="flex min-h-screen flex-col">
      <TopNav syncMeta={syncMeta} />
      <MarketPulseDashboard pulse={pulse} syncMeta={syncMeta} />
    </div>
  );
}
