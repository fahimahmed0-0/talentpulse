import companyVelocityData from "../../public/data/mart_company_velocity.json";
import pulseData from "../../public/data/mart_market_pulse.json";
import skillDemandData from "../../public/data/mart_skill_demand.json";
import skillGraphData from "../../public/data/mart_skill_graph.json";
import salaryModelData from "../../public/data/salary_model.json";
import syncMetaData from "../../public/data/sync_meta.json";
import type {
  CompanyVelocityPayload,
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
