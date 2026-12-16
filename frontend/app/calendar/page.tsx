"use client";

import { CalendarClock, Check, Copy, Download, ExternalLink, RotateCw, Send, X } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, Empty, Input, Modal, Notice, PageHeader, Skeleton, StatusBadge, Tabs, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";

export default function Calendar() {
  const { data, reload } = useData<any>("/api/calendar", 10000);
  const [tab, setTab] = useState("queue");
  const [manual, setManual] = useState<any>(null);
  if (!data) return <Skeleton className="h-96" />;
  const pubs: any[] = data.publications;
  const awaiting = pubs.filter((p) => p.status === "awaiting_approval");
  const active = pubs.filter((p) => ["scheduled", "publishing", "processing", "manual_pending", "sent_to_drafts"].includes(p.status));
  const history = pubs.filter((p) => ["published", "failed", "cancelled"].includes(p.status));

  const act = async (path: string, msg: string) => {
    try { await api(path, { method: "POST" }); toast.ok(msg); reload(); } catch (e: any) { toast.error(e.message); }
  };

  const days = Array.from({ length: 7 }).map((_, i) => {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    d.setDate(d.getDate() + i);
    return d;
  });
  const sameDay = (iso: string | null, d: Date) => {
    if (!iso) return false;
    const x = new Date(iso.endsWith("Z") ? iso : iso + "Z");
    return x.toDateString() === d.toDateString();
  };

  return (
    <>
      <PageHeader eyebrow="Content calendar & automation" title="Publishing Calendar"
        subtitle={`Target ${data.publishing.videos_per_day_target}/day, hard cap ${data.publishing.max_videos_per_day}/day. ${data.publishing.require_approval ? "Every post requires your approval." : "Auto-publish is enabled."} Quality over quota — empty slots are fine.`} />

      <Card title="Next 7 days" className="mb-4">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-7">
          {days.map((d) => {
            const items = pubs.filter((p) => sameDay(p.scheduled_at, d) && p.status !== "cancelled");
            const slots = data.plan.filter((s: any) => sameDay(s.slot, d));
            return (
              <div key={d.toISOString()} className="min-h-36 rounded-xl border border-line bg-black/20 p-2">
                <div className="mb-2 text-[11px] font-medium text-muted">{d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}</div>
                <div className="space-y-1.5">
                  {items.map((p) => (
                    <div key={p.id} className="rounded-lg bg-violet/10 p-1.5 text-[11px]">
                      <div className="truncate text-cream">{p.title || p.caption}</div>
                      <div className="mt-0.5 flex items-center justify-between text-muted">{new Date(p.scheduled_at + "Z").toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}<StatusBadge status={p.status} /></div>
                    </div>
                  ))}
                  {slots.filter((s: any) => !s.taken).map((s: any) => (
                    <div key={s.slot} className="rounded-lg border border-dashed border-line p-1.5 text-[10px] text-muted">Open slot · {new Date(s.slot + "Z").toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-3 text-[11px] text-muted">Recommended times: {data.best_times.hours.map((h: number) => `${h}:00 UTC`).join(", ")} — <span className="italic">{data.best_times.note}</span></div>
      </Card>

      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[
        { id: "queue", label: `Awaiting approval (${awaiting.length})` }, { id: "active", label: `Scheduled & in progress (${active.length})` }, { id: "history", label: `History (${history.length})` },
      ]} /></div>

      {tab === "queue" && (awaiting.length === 0 ? <Empty title="Nothing awaiting approval" icon={<CalendarClock className="h-6 w-6" />}>Queue a rendered video from the Video Editor.</Empty> : (
        <div className="grid gap-3 lg:grid-cols-2">
          {awaiting.map((p) => (
            <Card key={p.id}>
              <div className="flex gap-4">
                <video src={p.video_url} controls className="aspect-[9/16] w-36 shrink-0 rounded-xl bg-black" />
                <div className="min-w-0 flex-1 space-y-2 text-sm">
                  <div className="font-medium">{p.title}</div>
                  <div className="text-xs text-soft">{p.caption} <span className="text-teal">{(p.hashtags || []).join(" ")}</span></div>
                  <div className="flex flex-wrap gap-1.5"><Badge tone="violet">{p.mode}</Badge><Badge>{p.privacy_level}</Badge>{p.ai_disclosure && <Badge tone="teal">AI-labelled</Badge>}{p.uses_placeholder_media && <Badge tone="amber">placeholder visuals</Badge>}</div>
                  <div className="text-xs text-muted">Scheduled: {fmt.date(p.scheduled_at)}</div>
                  <div className="flex gap-2 pt-1">
                    <Button variant="teal" size="sm" onClick={() => act(`/api/publications/${p.id}/approve`, "Approved")}><Check className="h-3.5 w-3.5" />Approve</Button>
                    <Button variant="danger" size="sm" onClick={() => act(`/api/publications/${p.id}/cancel`, "Cancelled")}><X className="h-3.5 w-3.5" />Cancel</Button>
                  </div>
                </div>
              </div>
            </Card>
          ))}
        </div>
      ))}

      {tab === "active" && (active.length === 0 ? <Empty title="Nothing scheduled" /> : (
        <Card pad={false}>
          <div className="divide-y divide-line">
            {active.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
                {p.thumbnail_url && <img src={p.thumbnail_url} alt="" className="h-14 w-8 rounded object-cover" />}
                <div className="min-w-0 flex-1"><div className="truncate">{p.title}</div><div className="text-[11px] text-muted">{fmt.date(p.scheduled_at)} · {p.mode}{p.last_error ? ` · ${p.last_error}` : ""}</div></div>
                <StatusBadge status={p.status} />
                {p.status === "manual_pending" && <Button size="sm" variant="primary" onClick={() => setManual(p)}>Publish manually</Button>}
                {p.status === "sent_to_drafts" && <Button size="sm" onClick={() => setManual(p)}>Link live video</Button>}
                {p.status === "processing" && <Button size="sm" onClick={() => act(`/api/publications/${p.id}/poll`, "Status refreshed")}><RotateCw className="h-3.5 w-3.5" />Check status</Button>}
                {p.status === "scheduled" && <Button size="sm" variant="primary" onClick={() => act(`/api/publications/${p.id}/post-now`, "Sending to TikTok now")}><Send className="h-3.5 w-3.5" />Post now</Button>}
                {p.status === "scheduled" && <Button size="sm" variant="ghost" onClick={() => act(`/api/publications/${p.id}/cancel`, "Cancelled")}>Cancel</Button>}
              </div>
            ))}
          </div>
        </Card>
      ))}

      {tab === "history" && (history.length === 0 ? <Empty title="No history yet" /> : (
        <Card pad={false}>
          <div className="divide-y divide-line">
            {history.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
                <div className="min-w-0 flex-1"><div className="truncate">{p.title}</div><div className="text-[11px] text-muted">{fmt.date(p.published_at || p.scheduled_at)}{p.last_error ? ` · ${p.last_error}` : ""}</div></div>
                <StatusBadge status={p.status} />
                {p.share_url && <a href={p.share_url} target="_blank" rel="noreferrer" className="text-teal"><ExternalLink className="h-4 w-4" /></a>}
                {p.status === "failed" && p.approved && <Button size="sm" onClick={() => act(`/api/publications/${p.id}/retry`, "Retry scheduled")}>Retry</Button>}
              </div>
            ))}
          </div>
        </Card>
      ))}
      <ManualModal p={manual} onClose={() => { setManual(null); reload(); }} />
    </>
  );
}

function ManualModal({ p, onClose }: { p: any; onClose: () => void }) {
  const [url, setUrl] = useState("");
  if (!p) return null;
  const caption = `${p.caption} ${(p.hashtags || []).join(" ")}`.trim();
  return (
    <Modal open onClose={onClose} title="Manual publishing workflow">
      <ol className="space-y-3 text-sm">
        <li><b>1.</b> Download the video <a href={p.video_url} download><Button size="sm" className="ml-2"><Download className="h-3.5 w-3.5" />MP4</Button></a></li>
        <li><b>2.</b> Copy the caption <Button size="sm" className="ml-2" onClick={() => { navigator.clipboard.writeText(caption); toast.ok("Caption copied"); }}><Copy className="h-3.5 w-3.5" />Copy</Button>
          <div className="mt-1 rounded-lg bg-black/30 p-2 text-xs text-soft">{caption}</div></li>
        <li><b>3.</b> Upload in the TikTok app or tiktok.com/upload. {p.ai_disclosure && <span className="text-amber">Turn on “AI-generated content” in the post settings.</span>}</li>
        <li><b>4.</b> Paste the live video link so analytics can track it:
          <Input className="mt-2" placeholder="https://www.tiktok.com/@you/video/…" value={url} onChange={(e) => setUrl(e.target.value)} /></li>
      </ol>
      <Notice>Your TikTok password is never needed here — you post from your own TikTok app.</Notice>
      <div className="mt-4 flex justify-end gap-2"><Button variant="ghost" onClick={onClose}>Later</Button>
        <Button variant="primary" disabled={!url.includes("tiktok.com")} onClick={async () => {
          try { await api(`/api/publications/${p.id}/manual-published`, { body: { share_url: url } }); toast.ok("Marked as published"); onClose(); } catch (e: any) { toast.error(e.message); }
        }}>Mark as published</Button></div>
    </Modal>
  );
}
