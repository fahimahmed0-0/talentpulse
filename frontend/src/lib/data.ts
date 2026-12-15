import companyVelocityData from "../../public/data/mart_company_velocity.json";
import hypeVsHiringData from "../../public/data/mart_hype_vs_hiring.json";
import indiaSurveyData from "../../public/data/india_survey_benchmark.json";
import pulseData from "../../public/data/mart_market_pulse.json";
import skillDemandData from "../../public/data/mart_skill_demand.json";
import skillGraphData from "../../public/data/mart_skill_graph.json";
import salaryModelData from "../../public/data/salary_model.json";
import syncMetaData from "../../public/data/sync_meta.json";
import type {
  CompanyVelocityPayload,
  HypeVsHiringPayload,
  IndiaSurveyBenchmarkPayload,
  MarketPulsePayload,
  SalaryModelPayload,
  SkillDemandPayload,
  SkillGraphPayload,
  SyncMetaPayload,
} from "@/types/market";

export async function loadMarketPulse(): Promise<MarketPulsePayload> {
  return pulseData as MarketPulsePayload;
}

export async function loadSyncMeta(): Promise<SyncMetaPayload> {
  return syncMetaData as SyncMetaPayload;
}

export async function loadSkillDemand(): Promise<SkillDemandPayload> {
  return skillDemandData as SkillDemandPayload;
}

export async function loadSkillGraph(): Promise<SkillGraphPayload> {
  return skillGraphData as SkillGraphPayload;
}

export async function loadCompanyVelocity(): Promise<CompanyVelocityPayload> {
  return companyVelocityData as CompanyVelocityPayload;
}

export async function loadSalaryModel(): Promise<SalaryModelPayload> {
  return salaryModelData as SalaryModelPayload;
}

export async function loadHypeVsHiring(): Promise<HypeVsHiringPayload> {
  return hypeVsHiringData as HypeVsHiringPayload;
}

export async function loadIndiaSurveyBenchmark(): Promise<IndiaSurveyBenchmarkPayload> {
  return indiaSurveyData as IndiaSurveyBenchmarkPayload;
}
