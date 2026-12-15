import { MarketPulseDashboard } from "@/components/pulse/MarketPulseDashboard";
import {
  loadIndiaSurveyBenchmark,
  loadMarketPulse,
  loadSkillDemand,
  loadSyncMeta,
} from "@/lib/data";

export default async function HomePage() {
  const [pulse, syncMeta, skillDemand, indiaSurvey] = await Promise.all([
    loadMarketPulse(),
    loadSyncMeta(),
    loadSkillDemand(),
    loadIndiaSurveyBenchmark(),
  ]);

  return (
    <MarketPulseDashboard
      pulse={pulse}
      syncMeta={syncMeta}
      skillDemand={skillDemand}
      indiaSurvey={indiaSurvey}
    />
  );
}
