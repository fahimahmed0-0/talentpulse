import { SalaryStudio } from "@/components/salary/SalaryStudio";
import { loadSalaryModel, loadSyncMeta } from "@/lib/data";

export default async function SalaryPage() {
  const [salaryModel, syncMeta] = await Promise.all([loadSalaryModel(), loadSyncMeta()]);
  return <SalaryStudio salaryModel={salaryModel} syncMeta={syncMeta} />;
}
