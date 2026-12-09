import { ResumeCopilotView } from "@/components/copilot/ResumeCopilotView";
import { loadSyncMeta } from "@/lib/data";

export default async function CopilotPage() {
  const syncMeta = await loadSyncMeta();
  return <ResumeCopilotView syncMeta={syncMeta} />;
}
