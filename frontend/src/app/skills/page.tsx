import { SkillConstellationView } from "@/components/graph/SkillConstellationView";
import { loadSkillDemand, loadSkillGraph, loadSyncMeta } from "@/lib/data";

export default async function SkillsPage() {
  const [graph, skillDemand, syncMeta] = await Promise.all([
    loadSkillGraph(),
    loadSkillDemand(),
    loadSyncMeta(),
  ]);

  return (
    <SkillConstellationView
      graph={graph}
      skillDemand={skillDemand}
      syncMeta={syncMeta}
    />
  );
}
