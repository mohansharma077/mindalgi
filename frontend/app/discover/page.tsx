"use client";

import { ExternalLink, Globe, Loader2, Radar } from "lucide-react";
import { useState } from "react";
import { useJob } from "@/components/useJob";
import { Badge, Button, Card, Empty, Notice, PageHeader, Select, StatusBadge, Tabs, toast } from "@/components/ui";
import { fmt, paid, useData } from "@/lib/api";

const MANUAL = [
  ["TikTok Creative Center — trends", "https://ads.tiktok.com/business/creativecenter/inspiration/popular/hashtag/pc/en"],
  ["TikTok Creative Center — top songs", "https://ads.tiktok.com/business/creativecenter/inspiration/popular/music/pc/en"],
  ["Google Trends — explore", "https://trends.google.com/trends/explore"],
  ["Wikipedia — most read today", "https://en.wikipedia.org/wiki/Special:Search?search=Wikipedia%3ATop+25+Report"],
];

export default function Discover() {
  const { data: cycles, reload: reloadCycles } = useData<any[]>("/api/research/cycles", 0);
  const { data: est } = useData<any>("/api/research/estimate");
  const [source, setSource] = useState("");
  const { data: signals, reload: reloadSignals } = useData<any[]>(`/api/research/signals${source ? `?source=${source}` : ""}`);
  const [jobId, setJobId] = useState<number | null>(null);
  const [tab, setTab] = useState("signals");
  const job = useJob(jobId, (j) => {
    setJobId(null);
    reloadCycles();
    reloadSignals();
    if (j.status === "done") toast.ok(`Research complete — ${j.result?.ideas ?? 0} new ideas`);
    else toast.error(j.last_error || "Research failed");
  });

  const run = async () => {
    try {
      const r = await paid("/api/research/run", {});
      setJobId(r.job_id);
    } catch (e: any) {
      toast.error(e.message);
    }
  };

  const last = cycles?.[0];
  return (
    <>
      <PageHeader eyebrow="Trend research engine" title="Discover"
        subtitle="Pulls real signals from legitimate APIs, then turns them into scored, original ideas. Sources that aren’t configured are shown as such — nothing is fabricated."
        actions={
          <Button variant="primary" onClick={run} loading={!!jobId}>
            <Radar className="h-4 w-4" />{jobId ? job?.progress || "Researching…" : "Run research cycle"}
          </Button>
        } />

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Next cycle">
          <div className="text-xs text-muted">Generator</div>
          <div className="mt-1 font-medium">{est?.mode ?? "…"}</div>
          <div className="mt-3 text-xs text-muted">Estimated cost (upper bound)</div>
          <div className="mt-1 text-2xl font-semibold">{fmt.usd(est?.usd, 3)}</div>
          <p className="mt-2 text-[11px] leading-relaxed text-muted">{est?.note}</p>
        </Card>
        <Card title="Source health (last cycle)" className="lg:col-span-2">
          {!last ? <Empty title="No research yet">Run your first cycle to see which sources respond.</Empty> : (
            <div className="grid gap-2 sm:grid-cols-2">
              {(last.sources || []).map((s: any) => (
                <div key={s.source} className="rounded-xl border border-line bg-black/20 p-3">
                  <div className="flex items-center justify-between"><span className="text-sm font-medium">{s.source}</span><StatusBadge status={s.status} /></div>
                  <div className="mt-1 text-[11px] text-muted">{s.count} signals{s.note ? ` · ${s.note}` : ""}</div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      <div className="mt-6 mb-4"><Tabs value={tab} onChange={setTab} tabs={[{ id: "signals", label: "Signals" }, { id: "cycles", label: "Cycle history" }, { id: "manual", label: "Manual research" }]} /></div>

      {tab === "signals" && (
        <Card title={`Signals${last ? ` · cycle #${last.id}` : ""}`} action={
          <Select value={source} onChange={(e) => setSource(e.target.value)} className="h-8 w-40 py-0 text-xs">
            <option value="">All sources</option>
            {["wikipedia", "hackernews", "youtube", "newsapi"].map((s) => <option key={s}>{s}</option>)}
          </Select>}>
          {!signals?.length ? <Empty title="No signals" icon={<Globe className="h-6 w-6" />} /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted"><th className="pb-2">Signal</th><th className="pb-2">Source</th><th className="pb-2 text-right">Metric</th><th className="pb-2">What it measures</th></tr></thead>
                <tbody className="divide-y divide-line">
                  {signals.map((s) => (
                    <tr key={s.id} className="hover:bg-white/[0.02]">
                      <td className="py-2 pr-3"><a href={s.url} target="_blank" rel="noreferrer" className="hover:text-teal">{s.title}</a></td>
                      <td className="py-2"><Badge>{s.source}</Badge></td>
                      <td className="py-2 text-right tabular-nums">{s.metric_value === null ? "n/a" : fmt.n(s.metric_value)}</td>
                      <td className="py-2 pl-3 text-[11px] text-muted">{s.metric_label}{s.is_estimated ? " (estimated)" : ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {tab === "cycles" && (
        <Card title="Research cycles">
          {!cycles?.length ? <Empty title="No cycles yet" /> : (
            <div className="divide-y divide-line">
              {cycles.map((c) => (
                <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                  <div><span className="font-medium">Cycle #{c.id}</span> <span className="text-muted">· {fmt.date(c.started_at)}</span>
                    {c.notes && <div className="mt-0.5 max-w-2xl text-[11px] text-muted">{c.notes}</div>}</div>
                  <div className="flex items-center gap-2"><Badge tone="violet">{c.idea_count} ideas</Badge><Badge>{c.generated_by || "—"}</Badge><StatusBadge status={c.status} /></div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {tab === "manual" && (
        <Card title="Manual research shortlist">
          <Notice>TikTok’s own trend lists have no public API, and scraping them would break TikTok’s terms — so they’re linked here for you to review by eye. If TikTok grants you Research API access, add the token in Settings.</Notice>
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            {MANUAL.map(([l, u]) => (
              <a key={u} href={u} target="_blank" rel="noreferrer" className="flex items-center justify-between rounded-xl border border-line bg-black/20 p-3 text-sm hover:border-teal/40 hover:text-teal">
                {l}<ExternalLink className="h-4 w-4" />
              </a>
            ))}
          </div>
        </Card>
      )}
      {jobId && <div className="fixed bottom-5 left-1/2 z-40 flex -translate-x-1/2 items-center gap-2 rounded-full border border-line bg-panel px-4 py-2 text-xs shadow-xl"><Loader2 className="h-3.5 w-3.5 animate-spin text-teal" />{job?.progress || "Collecting signals and generating ideas…"}</div>}
    </>
  );
}
