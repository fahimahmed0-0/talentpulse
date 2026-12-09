import { VelocityDashboard } from "@/components/radar/VelocityDashboard";
import { loadCompanyVelocity } from "@/lib/data";

export default async function VelocityPage() {
  const velocity = await loadCompanyVelocity();
  return <VelocityDashboard velocity={velocity} />;
}
