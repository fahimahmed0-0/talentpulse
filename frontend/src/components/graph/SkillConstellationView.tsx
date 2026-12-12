"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import type { EChartsOption } from "echarts";
import { Network, Search, Sparkles } from "lucide-react";

import { EChartBox } from "@/components/charts/EChartBox";
import { useGlobalFilters } from "@/components/layout/FilterContext";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { DEFAULT_FX_INR_PER_USD, formatPct, formatSalary } from "@/lib/formatters";
import { getSkillSliceMetrics } from "@/lib/skillSlice";
import type {
  HypeQuadrant,
  HypeVsHiringPayload,
  SkillDemandPayload,
  SkillGraphNode,
  SkillGraphPayload,
  SyncMetaPayload,
} from "@/types/market";

interface SkillConstellationViewProps {
  graph: SkillGraphPayload;
  skillDemand: SkillDemandPayload;
  hypeVsHiring: HypeVsHiringPayload;
  syncMeta: SyncMetaPayload;
}

const CLUSTER_COLORS = ["#1D4ED8", "#0F766E", "#6366F1", "#D97706", "#475569", "#0284C7"];
const QUADRANT_COLORS: Record<HypeQuadrant, string> = {
  "Core Standard": "#0F766E",
  "Silent Workhorse": "#1D4ED8",
  "Early Hype": "#D97706",
  "Niche Specialist": "#6366F1",
};

const QUADRANT_DESCRIPTIONS: Record<HypeQuadrant, string> = {
  "Core Standard": "High OSS stars/downloads & high employer hiring share",
  "Silent Workhorse": "High enterprise hiring volume relative to OSS hype",
  "Early Hype": "High developer mindshare, still ramping in ATS volume",
  "Niche Specialist": "Targeted engineering niche across OSS & open jobs",
};

const CLUSTER_LABELS: Record<number, string> = {
  0: "Cloud & Infrastructure",
  1: "Full-Stack & Storage",
  2: "Data Engineering",
  3: "AI / ML & LLM Systems",
  4: "Product & Telemetry",
};

export function SkillConstellationView({
  graph,
  skillDemand,
  hypeVsHiring,
  syncMeta,
}: SkillConstellationViewProps) {
  const searchParams = useSearchParams();
  const { role, region, currency, theme } = useGlobalFilters();
  const fxRate = syncMeta.fx?.inr_per_usd ?? DEFAULT_FX_INR_PER_USD;
  const labelColor = theme === "dark" ? "#F1F3F5" : "#14171F";

  const initialSkillParam = searchParams.get("skill");
  const matchedInitialSkill =
    initialSkillParam &&
    graph.nodes.some((n) => n.id.toLowerCase() === initialSkillParam.toLowerCase())
      ? (graph.nodes.find((n) => n.id.toLowerCase() === initialSkillParam.toLowerCase())?.id ??
        graph.nodes[0]?.id ??
        "Python")
      : (graph.nodes[0]?.id ?? "Python");

  const [nodeCap, setNodeCap] = useState<number>(85);
  const [selectedCluster, setSelectedCluster] = useState<number | null>(null);
  const [selectedQuadrant, setSelectedQuadrant] = useState<HypeQuadrant | "All">("All");
  const [selectedSkillId, setSelectedSkillId] = useState<string>(matchedInitialSkill);
  const [skillQuery, setSkillQuery] = useState(initialSkillParam ?? "");

  const visibleSubgraph = useMemo(() => {
    const filteredNodes = graph.nodes
      .filter((n) => selectedCluster === null || n.cluster === selectedCluster)
      .slice(0, nodeCap);
    const idSet = new Set(filteredNodes.map((n) => n.id));
    const filteredLinks = graph.links.filter(
      (l) => idSet.has(l.source) && idSet.has(l.target) && l.npmi >= 0.12
    );
    return { nodes: filteredNodes, links: filteredLinks };
  }, [graph.links, graph.nodes, nodeCap, selectedCluster]);

  const maxJobCount = useMemo(
    () => Math.max(1, ...visibleSubgraph.nodes.map((n) => n.job_count)),
    [visibleSubgraph.nodes]
  );

  const graphOption: EChartsOption = useMemo(() => {
    const clusters = Array.from(new Set(graph.nodes.map((n) => n.cluster))).sort((a, b) => a - b);

    return {
      backgroundColor: "transparent",
      tooltip: { trigger: "item" },
      legend: [
        {
          bottom: 0,
          textStyle: { color: labelColor, fontSize: 11 },
          data: clusters.map((cid) => CLUSTER_LABELS[cid] ?? `Cluster ${cid}`),
        },
      ],
      series: [
        {
          name: "Skill Co-Occurrence",
          type: "graph",
          layout: "force",
          roam: true,
          draggable: true,
          force: {
            repulsion: 185,
            gravity: 0.08,
            edgeLength: [40, 140],
          },
          categories: clusters.map((cid) => ({
            name: CLUSTER_LABELS[cid] ?? `Cluster ${cid}`,
            itemStyle: { color: CLUSTER_COLORS[cid % CLUSTER_COLORS.length] },
          })),
          data: visibleSubgraph.nodes.map((node) => ({
            id: node.id,
            name: node.label,
            value: node.job_count,
            category: CLUSTER_LABELS[node.cluster] ?? `Cluster ${node.cluster}`,
            symbolSize: Math.max(12, Math.min(48, 10 + Math.sqrt(node.job_count / maxJobCount) * 38)),
            itemStyle: {
              color: CLUSTER_COLORS[node.cluster % CLUSTER_COLORS.length],
              borderColor:
                node.id === selectedSkillId
                  ? theme === "dark"
                    ? "#FFFFFF"
                    : "#111827"
                  : "transparent",
              borderWidth: node.id === selectedSkillId ? 2 : 0,
            },
            label: {
              show: node.job_count >= maxJobCount * 0.14 || node.id === selectedSkillId,
              color: labelColor,
              fontSize: 11,
            },
          })),
          links: visibleSubgraph.links.map((link) => ({
            source: link.source,
            target: link.target,
            value: link.npmi,
            lineStyle: {
              width: Math.max(0.6, Math.min(3.5, link.npmi * 4)),
              opacity: 0.25,
              color: theme === "dark" ? "#64748b" : "#94a3b8",
            },
          })),
          emphasis: {
            focus: "adjacency",
            lineStyle: { width: 3, opacity: 0.85 },
          },
        },
      ],
    };
  }, [graph.nodes, labelColor, maxJobCount, selectedSkillId, theme, visibleSubgraph]);

  const activeNode: SkillGraphNode | undefined = useMemo(
    () => graph.nodes.find((n) => n.id === selectedSkillId) ?? graph.nodes[0],
    [graph.nodes, selectedSkillId]
  );

  const activeNodeSlice = useMemo(() => {
    if (!activeNode) return null;
    const item = skillDemand.skills.find((s) => s.canonical_skill === activeNode.id);
    return item ? getSkillSliceMetrics(item, skillDemand, role, region) : null;
  }, [activeNode, region, role, skillDemand]);

  const connectedNeighbors = useMemo(() => {
    if (!activeNode) return [];
    return graph.links
      .filter((l) => l.source === activeNode.id || l.target === activeNode.id)
      .sort((a, b) => b.npmi - a.npmi)
      .slice(0, 8)
      .map((l) => ({
        neighbor: l.source === activeNode.id ? l.target : l.source,
        npmi: l.npmi,
        co_count: l.co_count,
      }));
  }, [activeNode, graph.links]);

  const topBridges = useMemo(
    () => [...graph.nodes].sort((a, b) => b.centrality - a.centrality).slice(0, 10),
    [graph.nodes]
  );

  const demandRows = useMemo(() => {
    const q = skillQuery.trim().toLowerCase();
    return skillDemand.skills
      .map((s) => ({
        ...s,
        slice: getSkillSliceMetrics(s, skillDemand, role, region),
      }))
      .filter((s) => s.slice.jobs > 0 && (!q || s.canonical_skill.toLowerCase().includes(q)))
      .sort((a, b) => b.slice.jobs - a.slice.jobs)
      .slice(0, 40);
  }, [region, role, skillDemand, skillQuery]);

  const hypeItems = useMemo(
    () =>
      hypeVsHiring.items.filter(
        (item) =>
          (item.github_stars !== null || item.ecosystem_downloads_30d > 0) &&
          (selectedQuadrant === "All" || item.quadrant === selectedQuadrant)
      ),
    [hypeVsHiring.items, selectedQuadrant]
  );

  const hypeOption: EChartsOption = useMemo(() => {
    const quadrants: HypeQuadrant[] = [
      "Core Standard",
      "Silent Workhorse",
      "Early Hype",
      "Niche Specialist",
    ];
    const axisSplit = theme === "dark" ? "rgba(148,163,184,0.16)" : "rgba(15,23,42,0.12)";
    const maxJobs = Math.max(1, ...hypeItems.map((i) => i.open_jobs));

    return {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "item",
        formatter: (params: unknown) => {
          const p = params as {
            data?: {
              name: string;
              quadrant: HypeQuadrant;
              openJobs: number;
              downloads30d: number;
              stars: number | null;
            };
          };
          if (!p.data) return "";
          const dlText =
            p.data.downloads30d > 0 ? `${(p.data.downloads30d / 1_000_000).toFixed(1)}M / 30d` : "N/A";
          const starsText =
            p.data.stars != null ? `${(p.data.stars / 1000).toFixed(1)}k stars` : "Rate-limited";
          return [
            `<strong>${p.data.name}</strong> (${p.data.quadrant})`,
            `Open jobs: ${p.data.openJobs.toLocaleString()}`,
            `30d PyPI/npm: ${dlText}`,
            `GitHub: ${starsText}`,
          ].join("<br/>");
        },
      },
      legend: {
        bottom: 0,
        textStyle: { color: labelColor, fontSize: 11 },
        data: quadrants,
      },
      grid: { left: 52, right: 32, top: 28, bottom: 72 },
      xAxis: {
        name: "OSS Mindshare Score",
        nameLocation: "middle",
        nameGap: 26,
        min: (value: { min: number }) => Math.max(0, Math.floor((value.min - 4) / 5) * 5),
        max: 103,
        axisLabel: { color: labelColor, fontSize: 11 },
        nameTextStyle: { color: labelColor, fontSize: 11 },
        splitLine: { lineStyle: { color: axisSplit } },
      },
      yAxis: {
        name: "Employer Hiring (0-100)",
        min: -4,
        max: 106,
        axisLabel: { color: labelColor, fontSize: 11 },
        nameTextStyle: { color: labelColor, fontSize: 11 },
        splitLine: { lineStyle: { color: axisSplit } },
      },
      series: quadrants.map((quad, idx) => ({
        name: quad,
        type: "scatter",
        itemStyle: { color: QUADRANT_COLORS[quad], opacity: 0.9 },
        label: {
          show: true,
          position: "top",
          formatter: "{b}",
          color: labelColor,
          fontSize: 10,
        },
        labelLayout: { hideOverlap: true },
        symbolSize: (val: number[]) => {
          const jobs = val[2] ?? 1;
          return Math.max(11, Math.min(34, 9 + Math.sqrt(jobs / maxJobs) * 25));
        },
        markLine:
          idx === 0
            ? {
                silent: true,
                symbol: "none",
                label: { show: false },
                lineStyle: { type: "dashed", color: axisSplit, width: 1.5 },
                data: [
                  { xAxis: hypeVsHiring.hype_median },
                  { yAxis: hypeVsHiring.hiring_median },
                ],
              }
            : undefined,
        data: hypeItems
          .filter((item) => item.quadrant === quad)
          .map((item) => ({
            name: item.canonical_skill,
            value: [item.hype_score, item.hiring_score, item.open_jobs],
            quadrant: item.quadrant,
            openJobs: item.open_jobs,
            downloads30d: item.ecosystem_downloads_30d,
            stars: item.github_stars,
          })),
      })),
    };
  }, [hypeItems, hypeVsHiring.hiring_median, hypeVsHiring.hype_median, labelColor, theme]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl font-medium tracking-tight text-foreground">
            Skill Constellation &amp; Demand Graph
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {graph.node_count} skills connected by {graph.edge_count.toLocaleString()} NPMI
            co-occurrence edges across {graph.community_count} Louvain ecosystems.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {[60, 85, graph.node_count].map((cap) => (
            <Button
              key={cap}
              type="button"
              size="sm"
              variant={nodeCap === cap ? "default" : "outline"}
              onClick={() => setNodeCap(cap)}
              className="h-7 text-xs"
            >
              {cap === graph.node_count ? `All (${cap})` : `Top ${cap}`}
            </Button>
          ))}
        </div>
      </div>

      {/* Cluster Pills */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          type="button"
          size="sm"
          variant={selectedCluster === null ? "default" : "outline"}
          onClick={() => setSelectedCluster(null)}
          className="h-7 text-xs"
        >
          All Communities
        </Button>
        {Object.entries(CLUSTER_LABELS).map(([cidStr, title]) => {
          const cid = Number(cidStr);
          if (!graph.nodes.some((n) => n.cluster === cid)) return null;
          return (
            <Button
              key={cid}
              type="button"
              size="sm"
              variant={selectedCluster === cid ? "default" : "outline"}
              onClick={() => setSelectedCluster(selectedCluster === cid ? null : cid)}
              className="h-7 text-xs"
            >
              {title}
            </Button>
          );
        })}
      </div>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 font-sans text-base font-semibold">
              <Network className="size-4 text-primary" />
              <span>Interactive Co-Occurrence Network</span>
            </CardTitle>
            <CardDescription>
              Scroll to zoom, drag nodes, or click any skill to inspect NPMI pairs (all open
              postings combined).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EChartBox
              option={graphOption}
              height={460}
              onNodeClick={(params) => {
                const obj = params as { dataType?: string; name?: string };
                if (obj?.dataType === "node" && obj.name) {
                  setSelectedSkillId(obj.name);
                }
              }}
            />
          </CardContent>
        </Card>

        <div className="flex flex-col gap-4">
          {activeNode && (
            <Card data-testid="selected-skill-inspector">
              <CardHeader>
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-base">{activeNode.label}</CardTitle>
                  <Badge variant="outline">
                    {CLUSTER_LABELS[activeNode.cluster] ?? `Cluster ${activeNode.cluster}`}
                  </Badge>
                </div>
                <CardDescription>
                  {activeNode.category}
                  {role !== "All" || region !== "All" ? ` · ${role} (${region})` : ""}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3 text-xs">
                <div className="grid grid-cols-2 gap-2 rounded-md border border-border/60 bg-background/40 p-2.5 font-mono">
                  <div>
                    <div className="text-[10px] text-muted-foreground">OPEN JOBS (SLICE)</div>
                    <div className="font-semibold">
                      {(activeNodeSlice?.jobs ?? activeNode.job_count).toLocaleString()}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-muted-foreground">
                      MEDIAN PAY ({currency})
                    </div>
                    <div className="font-semibold">
                      {activeNodeSlice
                        ? !activeNodeSlice.salaryMasked && activeNodeSlice.medianUsd != null
                          ? formatSalary(
                              activeNodeSlice.medianUsd,
                              currency,
                              fxRate,
                              activeNodeSlice.medianInr
                            )
                          : `Masked (n=${activeNodeSlice.nSalaries} < ${skillDemand.min_segment_n})`
                        : activeNode.median_salary_usd != null
                          ? formatSalary(activeNode.median_salary_usd, currency, fxRate)
                          : `Masked (<${skillDemand.min_segment_n})`}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-muted-foreground">CENTRALITY</div>
                    <div className="font-semibold">{activeNode.centrality}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-muted-foreground">DEGREE</div>
                    <div className="font-semibold">{activeNode.degree}</div>
                  </div>
                </div>

                <div>
                  <div className="mb-1.5 font-medium text-foreground">Strongest NPMI Neighbors</div>
                  <div className="flex flex-col gap-1">
                    {connectedNeighbors.map((item) => (
                      <button
                        key={item.neighbor}
                        type="button"
                        onClick={() => setSelectedSkillId(item.neighbor)}
                        className="flex items-center justify-between rounded px-2 py-1 text-left hover:bg-muted/50"
                      >
                        <span>{item.neighbor}</span>
                        <span className="font-mono text-[11px] text-muted-foreground">
                          NPMI {item.npmi.toFixed(2)} ({item.co_count})
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="size-4 text-amber-400" />
                <span>Top Bridge Skills (Centrality)</span>
              </CardTitle>
              <CardDescription>Skills linking distinct engineering stacks</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-1.5">
              {topBridges.map((bridge) => (
                <Button
                  key={bridge.id}
                  type="button"
                  size="sm"
                  variant={selectedSkillId === bridge.id ? "default" : "outline"}
                  onClick={() => setSelectedSkillId(bridge.id)}
                  className="h-7 text-xs"
                >
                  {bridge.label} ({bridge.centrality.toFixed(3)})
                </Button>
              ))}
            </CardContent>
          </Card>
        </div>
      </section>

      {/* Hype vs Hiring Quadrant */}
      <Card data-testid="hype-vs-hiring-card">
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <CardTitle className="text-base">Hype vs. Hiring Matrix (Open-Source vs. ATS Demand)</CardTitle>
            <CardDescription>
              Correlates overall open ATS job share against 30-day PyPI/npm installs &amp; GitHub
              stars across {hypeItems.length} skills. Dashed lines mark cohort medians.
            </CardDescription>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(
              ["All", "Core Standard", "Silent Workhorse", "Early Hype", "Niche Specialist"] as const
            ).map((q) => (
              <Button
                key={q}
                type="button"
                size="sm"
                variant={selectedQuadrant === q ? "default" : "outline"}
                onClick={() => setSelectedQuadrant(q)}
                className="h-7 text-xs"
              >
                {q}
              </Button>
            ))}
          </div>
        </CardHeader>
        <CardContent className="grid grid-cols-1 gap-4 lg:grid-cols-4">
          <div className="lg:col-span-3">
            <EChartBox
              option={hypeOption}
              height={360}
              onNodeClick={(params) => {
                const obj = params as { name?: string };
                if (obj?.name) setSelectedSkillId(obj.name);
              }}
            />
          </div>
          <div className="flex flex-col justify-between gap-3 rounded-md border border-border/60 bg-background/40 p-3 text-xs">
            <div className="flex flex-col gap-2">
              <div className="font-medium text-foreground">Quadrant Guide</div>
              {(Object.entries(QUADRANT_DESCRIPTIONS) as Array<[HypeQuadrant, string]>).map(
                ([quad, desc]) => (
                  <div key={quad} className="flex flex-col gap-0.5">
                    <div className="flex items-center gap-1.5 font-medium">
                      <span
                        className="inline-block size-2 rounded-full"
                        style={{ backgroundColor: QUADRANT_COLORS[quad] }}
                      />
                      <span>{quad}</span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">{desc}</p>
                  </div>
                )
              )}
            </div>
            <p className="text-[10px] text-muted-foreground">
              Sources: {hypeVsHiring.telemetry_sources.join(", ")}
            </p>
          </div>
        </CardContent>
      </Card>

      {/* Searchable Skill Demand Table */}
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="text-base">Market Skill Demand Leaderboard</CardTitle>
            <CardDescription>
              Showing {role === "All" ? "all tracks" : role} ({region === "All" ? "all regions" : region}) ·
              Medians masked below n={skillDemand.min_segment_n}
              {currency === "INR" ? " · USD figures converted at nominal FX" : ""}.
            </CardDescription>
          </div>
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
            <input
              type="search"
              value={skillQuery}
              onChange={(e) => setSkillQuery(e.target.value)}
              placeholder="Search skills…"
              aria-label="Search market skill demand"
              className="h-8 w-full rounded-md border border-input bg-background pl-8 pr-3 text-xs text-foreground"
            />
          </div>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto rounded-md border border-border/60">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border/60 bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="px-3 py-2 font-medium">Skill</th>
                  <th className="px-3 py-2 font-medium">Category</th>
                  <th className="px-3 py-2 text-right font-medium">Open Jobs</th>
                  <th className="px-3 py-2 text-right font-medium">Slice Share</th>
                  <th className="px-3 py-2 text-right font-medium">Disclosed n</th>
                  <th className="px-3 py-2 text-right font-medium">Median ({currency})</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50 font-mono">
                {demandRows.map((row) => (
                  <tr key={row.canonical_skill} className="hover:bg-muted/25">
                    <td className="px-3 py-2 font-sans font-medium text-foreground">
                      <button
                        type="button"
                        onClick={() => setSelectedSkillId(row.canonical_skill)}
                        className="hover:underline"
                      >
                        {row.canonical_skill}
                      </button>
                    </td>
                    <td className="px-3 py-2 font-sans text-muted-foreground">{row.skill_category}</td>
                    <td className="px-3 py-2 text-right">{row.slice.jobs.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right">{formatPct(row.slice.sharePct)}</td>
                    <td className="px-3 py-2 text-right">
                      {row.slice.nSalaries.toLocaleString()}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {!row.slice.salaryMasked && row.slice.medianUsd != null
                        ? formatSalary(
                            row.slice.medianUsd,
                            currency,
                            fxRate,
                            row.slice.medianInr
                          )
                        : `Masked (<${skillDemand.min_segment_n})`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
