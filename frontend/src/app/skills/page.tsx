import { SkillConstellationView } from "@/components/graph/SkillConstellationView";
import { loadHypeVsHiring, loadSkillDemand, loadSkillGraph, loadSyncMeta } from "@/lib/data";

export default async function SkillsPage() {
  const [graph, skillDemand, hypeVsHiring, syncMeta] = await Promise.all([
    loadSkillGraph(),
    loadSkillDemand(),
    loadHypeVsHiring(),
    loadSyncMeta(),
  ]);

  return (
    <SkillConstellationView
      graph={graph}
      skillDemand={skillDemand}
      hypeVsHiring={hypeVsHiring}
      syncMeta={syncMeta}
    />
  );
}
