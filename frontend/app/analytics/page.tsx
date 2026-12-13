"use client";

import { BarChart3, ClipboardEdit, RefreshCw, TrendingDown, TrendingUp } from "lucide-react";
import { useState } from "react";
import { AreaSeries, BarSeries } from "@/components/Charts";
import { Badge, Button, Card, Empty, Field, Input, Modal, Notice, PageHeader, Skeleton, Stat, Tabs, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";

export default function Analytics() {
  const { data: s, reload } = useData<any>("/api/analytics/summary");
  const [dim, setDim] = useState("by_territory");
  const [entry, setEntry] = useState<any>(null);
  const [syncing, setSyncing] = useState(false);
  if (!s) return <Skeleton className="h-96" />;
  const groups = (s[dim] || []).map((g: any) => ({ ...g, key: String(g.key).slice(0, 40) }));
  const pct = (v: number | null) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

  return (
    <>
      <PageHeader eyebrow="Performance & virality analytics" title="Analytics"
        subtitle="Every published video, compared against your own historical baseline. Unavailable metrics stay blank — never estimated."
        actions={<Button loading={syncing} onClick={async () => { setSyncing(true); try { const r = await api("/api/analytics/sync", { method: "POST" }); toast.ok(r.status === "ok" ? `Synced ${r.updated} videos` : "TikTok not connected"); reload(); } catch (e: any) { toast.error(e.message); } finally { setSyncing(false); } }}><RefreshCw className="h-4 w-4" />Sync from TikTok</Button>} />

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Published" value={s.published_count} hint={`${s.with_metrics} with metrics`} />
        <Stat label="Total views" value={s.with_metrics ? fmt.n(s.total_views) : "—"} accent="teal" />
        <Stat label="Baseline (median views)" value={s.with_metrics ? fmt.n(s.baseline_median_views) : "—"} />
        <Stat label="Shares" value={s.with_metrics ? fmt.n(s.total_shares) : "—"} />
        <Stat label="Followers gained" value={s.followers_gained === null ? "—" : `+${fmt.n(s.followers_gained)}`} accent="amber" />
      </div>

      {s.published_count === 0 ? (
        <div className="mt-6"><Empty title="No published videos yet" icon={<BarChart3 className="h-6 w-6" />}>Once videos are published (via API or manually linked), their performance appears here.</Empty></div>
      ) : (
        <>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Card title="Views by publish date">{s.views_timeline.length ? <AreaSeries data={s.views_timeline} x="date" y="views" fmt={(v) => fmt.n(v)} /> : <Empty title="No metrics yet" />}</Card>
            <Card title="Median views by…" action={<Tabs value={dim} onChange={setDim} tabs={[{ id: "by_territory", label: "Topic" }, { id: "by_visual_style", label: "Visual" }, { id: "by_duration", label: "Duration" }, { id: "by_edit_style", label: "Edit" }, { id: "by_pacing", label: "Pacing" }, { id: "by_video_mode", label: "Mode" }]} />}>
              {groups.length ? <BarSeries data={groups} x="key" y="median_views" horizontal height={Math.max(160, groups.length * 34)} fmt={(v) => fmt.n(v)} /> : <Empty title="Not enough data in this dimension" />}
            </Card>
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <Card title={<span className="flex items-center gap-1.5"><TrendingUp className="h-4 w-4 text-teal" />Unusually high (≥2× baseline)</span>}>
              {s.high_performers.length ? s.high_performers.map((r: any) => <Row key={r.publication_id} r={r} />) : <div className="text-xs text-muted">None yet.</div>}
            </Card>
            <Card title={<span className="flex items-center gap-1.5"><TrendingDown className="h-4 w-4 text-rose" />Underperformers (≤0.5× baseline)</span>}>
              {s.low_performers.length ? s.low_performers.map((r: any) => <Row key={r.publication_id} r={r} />) : <div className="text-xs text-muted">None yet.</div>}
            </Card>
            <Card title="Poor retention (<25% completion)">
              {s.poor_retention.length ? s.poor_retention.map((r: any) => <Row key={r.publication_id} r={r} />) : <div className="text-xs text-muted">Needs completion-rate data from TikTok Studio.</div>}
            </Card>
          </div>

          <Card title="A/B hook tests (same story, different first line)" className="mt-4">
            {s.ab_tests?.length ? (
              <div className="space-y-2 text-xs">
                {s.ab_tests.map((t: any) => (
                  <div key={t.script_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-black/20 px-3 py-2">
                    <span className="text-soft">{t.title}</span>
                    <span className="text-muted">variant <b className="text-cream">{t.winner}</b> {fmt.n(t.winner_views)} vs <b className="text-cream">{t.loser}</b> {fmt.n(t.loser_views)} views{t.lift ? ` · ${t.lift}×` : ""}</span>
                    <span className={t.significant ? "text-teal" : "text-muted"}>{t.significant ? "clear winner → saved as a strategy lesson" : "too close / too few views to call"}</span>
                  </div>
                ))}
              </div>
            ) : <div className="text-xs text-muted">Publish two hook variants (A + B) of the same script to compare them here. Results feed the strategy loop and future hooks.</div>}
          </Card>

          <Card title="All published videos" className="mt-4" pad={false}>
            <div className="overflow-x-auto px-5 pb-4">
              <table className="w-full min-w-[900px] text-sm">
                <thead><tr className="text-left text-[11px] uppercase tracking-wider text-muted">
                  {["Video", "Published", "Views", "vs base", "Likes", "Comments", "Shares", "Saves", "Avg watch", "Completion", "Eng. rate", "Source", ""].map((h) => <th key={h} className="pb-2 pr-3">{h}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-line">
                  {s.videos.map((r: any) => (
                    <tr key={r.publication_id} className="hover:bg-white/[0.02]">
                      <td className="py-2 pr-3"><div className="flex items-center gap-2">{r.thumbnail_url && <img src={r.thumbnail_url} className="h-10 w-6 rounded object-cover" alt="" />}<div className="max-w-56 truncate">{r.title}</div></div></td>
                      <td className="pr-3 text-xs text-muted">{fmt.date(r.published_at)}</td>
                      <td className="pr-3 tabular-nums">{fmt.n(r.views)}</td>
                      <td className="pr-3">{r.vs_baseline ? <Badge tone={r.vs_baseline >= 1.5 ? "teal" : r.vs_baseline < 0.7 ? "rose" : "gray"}>{r.vs_baseline}×</Badge> : "—"}</td>
                      <td className="pr-3 tabular-nums">{fmt.n(r.likes)}</td><td className="pr-3 tabular-nums">{fmt.n(r.comments)}</td>
                      <td className="pr-3 tabular-nums">{fmt.n(r.shares)}</td><td className="pr-3 tabular-nums">{fmt.n(r.saves)}</td>
                      <td className="pr-3 tabular-nums">{r.avg_watch_time_s ? `${r.avg_watch_time_s}s` : "—"}</td><td className="pr-3 tabular-nums">{pct(r.completion_rate)}</td>
                      <td className="pr-3 tabular-nums">{r.engagement_rate !== null ? `${r.engagement_rate}%` : "—"}</td>
                      <td className="pr-3"><Badge>{r.metrics_source || "none"}</Badge></td>
                      <td><Button size="sm" variant="ghost" onClick={() => setEntry(r)}><ClipboardEdit className="h-3.5 w-3.5" />Enter</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
      <div className="mt-4 space-y-2">{s.data_notes.map((n: string) => <Notice key={n}>{n}</Notice>)}</div>
      <EntryModal r={entry} onClose={() => { setEntry(null); reload(); }} />
    </>
  );
}

function Row({ r }: { r: any }) {
  return <div className="flex items-center justify-between gap-2 py-1.5 text-xs"><span className="truncate text-soft">{r.title}</span><Badge>{fmt.n(r.views)} · {r.vs_baseline ?? "—"}×</Badge></div>;
}

function EntryModal({ r, onClose }: { r: any; onClose: () => void }) {
  const [f, setF] = useState<any>({});
  if (!r) return null;
  const num = (k: string, label: string, hint?: string) => (
    <Field label={label} hint={hint}><Input type="number" step="any" defaultValue={r[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value === "" ? null : Number(e.target.value) })} /></Field>
  );
  return (
    <Modal open onClose={onClose} title={`Enter metrics from TikTok Studio — ${r.title}`}>
      <div className="grid grid-cols-2 gap-3">
        {num("views", "Views")}{num("likes", "Likes")}{num("comments", "Comments")}{num("shares", "Shares")}{num("saves", "Saves")}
        {num("avg_watch_time_s", "Average watch time (s)")}{num("completion_rate", "Completion rate (0–1)", "e.g. 0.34 for 34% watched full video")}{num("followers_gained", "Followers gained")}
      </div>
      <div className="mt-4 flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" onClick={async () => { try { await api(`/api/analytics/manual/${r.publication_id}`, { body: { ...Object.fromEntries(["views", "likes", "comments", "shares", "saves", "avg_watch_time_s", "completion_rate", "followers_gained"].map((k) => [k, r[k] ?? null])), ...f } }); toast.ok("Saved"); onClose(); } catch (e: any) { toast.error(e.message); } }}>Save snapshot</Button></div>
    </Modal>
  );
}
