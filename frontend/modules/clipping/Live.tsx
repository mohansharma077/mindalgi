"use client";

import { Radio, Scissors, Square } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { Badge, Button, Card, Notice, toast } from "@/components/ui";

const tc = (t: number) => {
  const s = Math.max(0, t);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
};
const TONE: Record<string, any> = { Hook: "violet", "Q&A": "teal", Story: "amber", Insight: "teal", Reaction: "rose", Highlight: "amber" };

/** Recording status for a live source (shown instead of the analysis panel while it records). */
export function LiveStatus({ p, onChanged }: { p: any; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const live = p.live || {};
  const stop = async () => {
    if (!window.confirm("Stop recording? The recording so far becomes a source with clips.")) return;
    setBusy(true);
    try { await api(`/api/clipping/projects/${p.id}/live/stop`, { method: "POST" }); toast.ok("Stopping — finishing the recording"); onChanged(); }
    catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
  };
  return (
    <Card title={<span className="flex items-center gap-2"><span className="relative flex h-2.5 w-2.5"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose opacity-75" /><span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-rose" /></span>Recording live</span>}
      action={<Badge tone="rose"><Radio className="h-3 w-3" />LIVE</Badge>}>
      <div className="grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{tc(live.recorded_s || 0)}</div><div className="text-muted">recorded</div></div>
        <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{(live.markers || []).length}</div><div className="text-muted">highlights</div></div>
        <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{p.credits_charged || 0}</div><div className="text-muted">credits used</div></div>
      </div>
      <div className="mt-3 text-xs text-soft">{p.progress}</div>
      <p className="mt-2 text-[11px] leading-relaxed text-muted">
        Every {Math.round((live.segment_s || 60))} seconds of stream is transcribed and scanned on this server, and its best moments appear below.
        Recording stops by itself when the stream ends, at your plan&apos;s longest-source limit, or when the wallet runs out.
      </p>
      <Button className="mt-3" variant="danger" loading={busy} onClick={stop}><Square className="h-3.5 w-3.5" />Stop recording</Button>
    </Card>
  );
}

/** Timestamped highlights found while recording; after it finishes each can become an editable clip. */
export function LiveHighlights({ p, onSeek, onClip }: { p: any; onSeek: (t: number) => void; onClip: (clipId: number) => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const live = p.live || {};
  const markers: any[] = live.markers || [];
  const finished = ["ready", "analysed"].includes(p.status) && p.source_url_media;
  const make = async (i: number) => {
    setBusy(i);
    try {
      const c = await api(`/api/clipping/projects/${p.id}/markers/${i}/clip`, { method: "POST" });
      toast.ok("Clip created from the highlight");
      onClip(c.id);
    } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  return (
    <Card title="Live highlights" action={<span className="text-xs text-muted">{markers.length} found{live.ended_reason ? ` · ${live.ended_reason}` : ""}</span>}>
      {markers.length === 0 ? (
        <div className="py-6 text-center text-xs text-muted">{p.status === "recording" ? "Highlights appear here after each recorded minute." : "No highlights were found in this stream."}</div>
      ) : (
        <ul className="divide-y divide-line">
          {[...markers].map((m, i) => ({ m, i })).sort((x, y) => x.m.t - y.m.t).map(({ m, i }) => (
            <li key={i} className="flex flex-wrap items-center gap-3 py-2.5">
              <button className="w-16 shrink-0 text-left font-mono text-xs text-teal hover:underline disabled:text-muted disabled:no-underline"
                disabled={!finished} onClick={() => onSeek(m.t)} title={finished ? "Jump the player here" : "Available once recording finishes"}>{tc(m.t)}</button>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <Badge tone={TONE[m.type] || "gray"}>{m.type}</Badge>
                  <span className="truncate text-sm text-cream">{m.title}</span>
                  <span className="text-[11px] text-muted">· {Math.round(m.end - m.t)}s · score {Math.round(m.score)}</span>
                </div>
                {m.text && <div className="mt-0.5 truncate text-[11px] text-muted">{m.text}</div>}
              </div>
              <Button size="sm" disabled={!finished} loading={busy === i} onClick={() => make(i)}><Scissors className="h-3.5 w-3.5" />Make clip</Button>
            </li>
          ))}
        </ul>
      )}
      {!finished && markers.length > 0 && p.status === "recording" && <div className="mt-2"><Notice>Clips can be made from highlights once the recording finishes.</Notice></div>}
    </Card>
  );
}
