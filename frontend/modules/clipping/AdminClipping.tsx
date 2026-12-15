"use client";

import { RefreshCw, RotateCcw, Square, X } from "lucide-react";
import { useState } from "react";
import { api, useData } from "@/lib/api";
import { Badge, Button, Card, Empty, Field, Input, Skeleton, Stat, Toggle, toast } from "@/components/ui";

const TONE: Record<string, any> = { done: "green", failed: "rose", running: "amber", queued: "gray" };
const when = (iso?: string | null) => (iso ? new Date(iso + (iso.endsWith("Z") ? "" : "Z")).toLocaleString() : "—");
const mb = (x: number) => (x >= 1024 ? `${(x / 1024).toFixed(1)} GB` : `${x.toFixed(0)} MB`);

/** Admin → Clipping: jobs, failures, usage, AI cost, storage, sources and live-recorder limits. */
export default function AdminClipping() {
  const [days, setDays] = useState(30);
  const { data: o, reload } = useData<any>(`/api/admin/clipping/overview?days=${days}`, 15000);
  if (!o) return <Skeleton className="h-96" />;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        {[7, 30, 90].map((d) => <Button key={d} size="sm" variant={d === days ? "primary" : "subtle"} onClick={() => setDays(d)}>{d} days</Button>)}
        <Button size="sm" variant="ghost" onClick={reload}><RefreshCw className="h-3.5 w-3.5" />Refresh</Button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Stat label="Sources" value={o.totals.sources.toLocaleString()} hint={`${o.totals.source_minutes.toLocaleString()} min of video`} />
        <Stat label="Storage" value={mb(o.totals.storage_mb)} hint="sources + rendered clips" />
        <Stat label={`Credits used (${days} d)`} value={o.totals.credits_used.toLocaleString()} hint="analysis + renders" />
        <Stat label={`Claude cost (${days} d)`} value={`$${o.totals.ai_cost_usd.toFixed(3)}`} hint="clip ranking & copy" />
        <Stat label="Live recordings" value={String(o.live_running)} hint="running now" />
      </div>
      <Jobs />
      <div className="grid gap-6 lg:grid-cols-2">
        <Failures title="Failed imports & analyses" rows={o.failed_imports} kind="import" />
        <Failures title="Failed exports (renders)" rows={o.failed_exports} kind="export" />
      </div>
      <Card title="Clipping usage by workspace" pad={false}>
        {!o.workspaces.length ? <div className="p-5 text-xs text-muted">No clipping activity yet.</div> : (
          <div className="overflow-auto px-5 pb-4">
            <table className="w-full text-xs">
              <thead><tr className="text-left text-muted">{["Workspace", "Sources", "Minutes", "Source files", "Clip files", "Renders", "Analysis credits", "Render credits", "Claude"].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
              <tbody>{o.workspaces.map((w: any) => (
                <tr key={String(w.workspace_id)} className="border-t border-line">
                  <td className="py-2 pr-3 text-soft">{w.workspace}</td><td className="pr-3">{w.sources}</td><td className="pr-3">{w.minutes.toFixed(1)}</td>
                  <td className="pr-3">{mb(w.source_mb)}</td><td className="pr-3">{mb(w.clip_mb)}</td><td className="pr-3">{w.renders}</td>
                  <td className="pr-3">{w.credits_analysis}</td><td className="pr-3">{w.credits_render}</td>
                  <td className="pr-3">${w.ai_usd.toFixed(3)}<span className="text-muted"> · {w.ai_calls}</span></td>
                </tr>
              ))}</tbody>
            </table>
            <p className="mt-3 text-[11px] text-muted">Credits are from the shared wallet (analysis per source minute, renders per output minute; rates in Plans &amp; pricing). Claude cost is the real Anthropic spend on optional clip ranking. Transcription, signal analysis and rendering run on this server.</p>
          </div>
        )}
      </Card>
      <LiveAdmin />
      <SourcesAdmin />
    </div>
  );
}

function Jobs() {
  const [status, setStatus] = useState("");
  const { data: jobs, reload } = useData<any[]>(`/api/admin/clipping/jobs?limit=60${status ? `&status=${status}` : ""}`, 10000);
  const [busy, setBusy] = useState<string>("");
  const act = async (id: number, what: "retry" | "cancel") => {
    if (what === "retry" && !window.confirm("Retry this job? Its credits were refunded when it failed, so the workspace is charged again.")) return;
    setBusy(`${what}${id}`);
    try { await api(`/api/admin/clipping/jobs/${id}/${what}`, { method: "POST" }); toast.ok(what === "retry" ? "Queued again" : "Cancelled and refunded"); reload(); }
    catch (e: any) { toast.error(e.message); } finally { setBusy(""); }
  };
  return (
    <Card title="Processing jobs" action={
      <div className="flex gap-1">{["", "queued", "running", "failed", "done"].map((s) => (
        <Button key={s || "all"} size="sm" variant={s === status ? "primary" : "subtle"} onClick={() => setStatus(s)}>{s || "All"}</Button>))}</div>} pad={false}>
      {!jobs ? <div className="p-5"><Skeleton className="h-24" /></div> : !jobs.length ? <div className="p-5 text-xs text-muted">No jobs{status ? ` with status “${status}”` : ""}.</div> : (
        <div className="overflow-auto px-5 pb-4">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-muted">{["#", "Kind", "Status", "Workspace", "Source", "Credits", "Progress / error", "Updated", ""].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
            <tbody>{jobs.map((j) => (
              <tr key={j.id} className="border-t border-line align-top">
                <td className="py-2 pr-3 text-muted">{j.id}</td>
                <td className="pr-3 text-soft">{j.kind.replace("clip_", "")}</td>
                <td className="pr-3"><Badge tone={TONE[j.status] || "gray"}>{j.status}</Badge></td>
                <td className="pr-3 text-soft">{j.workspace}</td>
                <td className="max-w-[180px] truncate pr-3" title={j.title}>{j.title || `#${j.project_id}`}{j.clip_id ? <span className="text-muted"> · clip {j.clip_id}</span> : null}</td>
                <td className="pr-3">{j.credits || 0}</td>
                <td className={`max-w-[320px] pr-3 ${j.error ? "text-rose" : "text-muted"}`}><div className="line-clamp-2" title={j.error || j.progress}>{j.error || j.progress || "—"}</div></td>
                <td className="whitespace-nowrap pr-3 text-muted">{when(j.updated_at)}</td>
                <td className="whitespace-nowrap">
                  {j.status === "failed" && <Button size="sm" loading={busy === `retry${j.id}`} onClick={() => act(j.id, "retry")}><RotateCcw className="h-3 w-3" />Retry</Button>}
                  {j.status === "queued" && <Button size="sm" variant="ghost" loading={busy === `cancel${j.id}`} onClick={() => act(j.id, "cancel")}><X className="h-3 w-3" />Cancel</Button>}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Failures({ title, rows, kind }: { title: string; rows: any[]; kind: "import" | "export" }) {
  return (
    <Card title={title} action={<span className="text-xs text-muted">{rows.length} recent</span>}>
      {!rows.length ? <Empty title="Nothing failed">No failed {kind === "import" ? "imports" : "renders"} recently.</Empty> : (
        <ul className="space-y-2 text-xs">{rows.map((r) => (
          <li key={r.id} className="rounded-lg bg-black/20 px-3 py-2">
            <div className="flex justify-between gap-2"><span className="truncate text-soft">{r.title || `#${r.id}`}</span><span className="shrink-0 text-muted">{r.workspace} · {when(r.updated_at)}</span></div>
            <div className="mt-0.5 line-clamp-2 text-rose" title={r.error}>{r.error || "No error recorded"}</div>
          </li>
        ))}</ul>
      )}
    </Card>
  );
}

function LiveAdmin() {
  const { data: rows, reload } = useData<any[]>("/api/admin/clipping/live", 10000);
  const stop = async (id: number) => {
    if (!window.confirm("Stop this live recording? What was recorded so far is kept as a source.")) return;
    try { await api(`/api/admin/clipping/live/${id}/stop`, { method: "POST" }); toast.ok("Stopping"); reload(); } catch (e: any) { toast.error(e.message); }
  };
  return (
    <Card title="Live recordings" pad={false}>
      {!rows ? <div className="p-5"><Skeleton className="h-16" /></div> : !rows.length ? <div className="p-5 text-xs text-muted">No live recordings yet.</div> : (
        <div className="overflow-auto px-5 pb-4">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-muted">{["#", "Title", "Workspace", "Stream host", "Status", "Recorded", "Highlights", "Ended", ""].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id} className="border-t border-line">
                <td className="py-2 pr-3 text-muted">{r.id}</td><td className="pr-3 text-soft">{r.title}</td><td className="pr-3">{r.workspace}</td>
                <td className="pr-3 text-muted">{r.host}</td><td className="pr-3"><Badge tone={r.status === "recording" ? "rose" : r.status === "failed" ? "rose" : "green"}>{r.status}</Badge></td>
                <td className="pr-3">{r.recorded_s ? `${(r.recorded_s / 60).toFixed(1)} min` : "—"}</td><td className="pr-3">{r.markers}</td>
                <td className="max-w-[240px] truncate pr-3 text-muted" title={r.ended_reason}>{r.ended_reason || "—"}</td>
                <td>{r.status === "recording" && <Button size="sm" variant="danger" onClick={() => stop(r.id)}><Square className="h-3 w-3" />Stop</Button>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function SourcesAdmin() {
  const { data: s, reload } = useData<any>("/api/admin/clipping/settings");
  const [lim, setLim] = useState<any>(null);
  if (!s) return <Skeleton className="h-48" />;
  const l = lim ?? { live_max_concurrent: s.platform.live_max_concurrent, live_segment_s: s.platform.live_segment_s };
  const save = async (body: any) => {
    try { await api("/api/admin/clipping/settings", { method: "PUT", body }); toast.ok("Saved"); setLim(null); reload(); }
    catch (e: any) { toast.error(e.message); }
  };
  return (
    <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
      <Card title="Video sources">
        <ul className="divide-y divide-line text-xs">{s.sources.map((src: any) => (
          <li key={src.key} className="flex items-start justify-between gap-3 py-2.5">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5"><span className="text-soft">{src.name}</span>
                {src.status === "available" ? <Badge tone={src.enabled ? "green" : "gray"}>{src.enabled ? "On" : "Off"}</Badge> : <Badge tone="amber">Export & upload</Badge>}</div>
              <div className="mt-0.5 text-muted">{src.detail}</div>
            </div>
            {src.status === "available" && <Toggle checked={src.enabled} onChange={(x) => save({ sources: { [src.key]: x } })} label="" />}
          </li>
        ))}</ul>
        <p className="mt-3 text-[11px] text-muted">“Export &amp; upload” platforms don’t permit other apps to download their videos and offer no official media API for it, so their links are refused and people are shown that platform’s own export steps. A new source is added as one entry in the backend’s clipping/sources.py.</p>
      </Card>
      <Card title="Live recorder">
        <div className="space-y-3">
          <Field label="Recordings at once (whole platform)"><Input type="number" min={0} max={20} value={l.live_max_concurrent} onChange={(e) => setLim({ ...l, live_max_concurrent: Number(e.target.value) })} /></Field>
          <Field label="Highlight scan interval (seconds)" hint="30–300"><Input type="number" min={30} max={300} value={l.live_segment_s} onChange={(e) => setLim({ ...l, live_segment_s: Number(e.target.value) })} /></Field>
          <Button variant="primary" disabled={!lim} onClick={() => save(l)}>Save</Button>
          <p className="text-[11px] text-muted">Each recording uses one CPU-heavy transcription per interval on this server. Per-plan limits (longest source, sources per month, storage, live clipping and logo features) are in Plans &amp; pricing. API keys stay in Integrations.</p>
        </div>
      </Card>
    </div>
  );
}
