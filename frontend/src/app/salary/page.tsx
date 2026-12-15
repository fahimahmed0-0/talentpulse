import { SalaryStudio } from "@/components/salary/SalaryStudio";
import { loadIndiaSurveyBenchmark, loadSalaryModel, loadSyncMeta } from "@/lib/data";

export default async function SalaryPage() {
  const [salaryModel, syncMeta, indiaSurvey] = await Promise.all([
    loadSalaryModel(),
    loadSyncMeta(),
    loadIndiaSurveyBenchmark(),
  ]);
  return <SalaryStudio salaryModel={salaryModel} syncMeta={syncMeta} indiaSurvey={indiaSurvey} />;
}
