"use client";

import clsx from "clsx";
import { Download, Film, Link2, Play, Radio, Scissors, Send, Sparkles, Trash2, Upload, Wand2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, fmt, useData } from "@/lib/api";
import Timeline from "./Timeline";
import ScheduleModal from "@/components/ScheduleModal";
import { Badge, Button, Field, Input, Modal, Notice, ScoreRing, Select, StatusBadge, Tabs, Textarea, Toggle, toast } from "@/components/ui";

export const tc = (t: number) => {
  const s = Math.max(0, t);
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
};
const TYPE_TONE: Record<string, any> = { Hook: "violet", "Q&A": "teal", Story: "amber", Insight: "teal", Reaction: "rose", Highlight: "amber" };

// ---------------------------------------------------------------- source intake
// Large files go up in 8 MB chunks through the site's own address (Cloudflare refuses single requests over 100 MB).
// The server remembers how much arrived, so a dropped connection retries and a reloaded page resumes.
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const fmtBytes = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);
const fmtEta = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : s >= 60 ? `${Math.round(s / 60)} min` : `${Math.max(1, Math.round(s))} s`);

function putChunk(url: string, blob: Blob, onProgress: (loaded: number) => void): Promise<any> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("PUT", url);
    const t = localStorage.getItem("vm_token");
    if (t) x.setRequestHeader("Authorization", `Bearer ${t}`);
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = (e) => onProgress(e.loaded);
    x.onload = () => {
      let d: any = null;
      try { d = JSON.parse(x.responseText); } catch { d = x.responseText; }
      if (x.status >= 200 && x.status < 300) resolve(d);
      else reject(new ApiError(x.status, d?.detail ?? d));
    };
    x.onerror = () => reject(new ApiError(0, "network"));
    x.send(blob);
  });
}

type UpState = { sent: number; total: number; rate: number; note?: string };

async function resumableUpload(file: File, title: string, onState: (s: UpState) => void, cancelled: () => boolean): Promise<any> {
  const key = `mindalgi.upload:${file.name}:${file.size}:${file.lastModified}`;
  let id = localStorage.getItem(key);
  let sent = 0;
  let chunk = 8 * 1024 * 1024;
  if (id) {
    try {
      const st = await api(`/api/clipping/uploads/${id}`);
      sent = st.received; chunk = st.chunk_size;
    } catch { id = null; }
  }
  if (!id) {
    const st = await api("/api/clipping/uploads", { body: { filename: file.name, size: file.size, title, rights_confirmed: true } });
    id = st.upload_id as string; chunk = st.chunk_size;
    localStorage.setItem(key, id);
  }
  const t0 = Date.now(), start = sent;
  const report = (now: number, note?: string) => {
    const secs = (Date.now() - t0) / 1000;
    onState({ sent: now, total: file.size, rate: secs > 1 ? (now - start) / secs : 0, note });
  };
  report(sent, sent ? "Resuming where it stopped" : undefined);
  let failures = 0;
  while (sent < file.size) {
    if (cancelled()) throw new Error("Upload cancelled");
    try {
      const r = await putChunk(`/api/clipping/uploads/${id}?offset=${sent}`, file.slice(sent, sent + chunk), (l) => report(sent + l));
      sent = r.received; failures = 0;
      report(sent);
    } catch (e: any) {
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 408 && e.status !== 429) {
        if (e.status === 404) localStorage.removeItem(key);
        throw e;
      }
      if (++failures > 8) throw new Error("The connection keeps dropping. Click Upload again to carry on from where it stopped.");
      const wait = Math.min(30, 2 ** failures);
      report(sent, `Connection lost, retrying in ${wait} s…`);
      await sleep(wait * 1000);
      try { sent = (await api(`/api/clipping/uploads/${id}`)).received; } catch { /* retry the same chunk */ }
    }
  }
  onState({ sent: file.size, total: file.size, rate: 0, note: "Reading video…" });
  const p = await api(`/api/clipping/uploads/${id}/complete`, { method: "POST" });
  localStorage.removeItem(key);
  return p;
}

function PlatformGuide({ info, onUpload }: { info: any; onUpload: () => void }) {
  return (
    <div className="rounded-2xl border border-amber/30 bg-amber/[0.05] p-4">
      <div className="flex gap-3">
        {info.thumbnail_url && <img src={info.thumbnail_url} alt="" referrerPolicy="no-referrer" className="h-16 w-28 shrink-0 rounded-lg object-cover" />}
        <div className="min-w-0">
          <div className="text-[11px] uppercase tracking-wider text-amber">{info.name.split(" (")[0]} link</div>
          <div className="truncate text-sm font-semibold text-cream">{info.title || "We recognised this link"}</div>
          {info.author && <div className="text-xs text-muted">{info.author}</div>}
        </div>
      </div>
      <p className="mt-3 text-xs text-soft">{info.name.split(" (")[0]} doesn&apos;t let other apps download its videos, so Mindalgi can&apos;t fetch this link. If it&apos;s your video, it takes 3 clicks:</p>
      <ol className="mt-2 space-y-1.5 text-xs text-muted">
        {info.steps.map((s: string, i: number) => (
          <li key={i} className="flex gap-2"><span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-white/[0.08] text-[10px] text-cream">{i + 1}</span>{s}</li>
        ))}
      </ol>
      <div className="mt-3 flex flex-wrap gap-2">
        {info.open_url && <a href={info.open_url} target="_blank" rel="noopener noreferrer"><Button size="sm" variant="primary"><Link2 className="h-3.5 w-3.5" />{info.action || `Open ${info.name}`}</Button></a>}
        <Button size="sm" onClick={onUpload}><Upload className="h-3.5 w-3.5" />I have the file, upload it</Button>
      </div>
      <p className="mt-2 text-[11px] text-muted">Not your video? You&apos;ll need the owner&apos;s permission and their original file.</p>
    </div>
  );
}

export function SourceIntake({ onCreated }: { onCreated: (p: any) => void }) {
  const [mode, setMode] = useState("upload");
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [rights, setRights] = useState(false);
  const [up, setUp] = useState<UpState | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [info, setInfo] = useState<any>(null);
  const cancel = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const { data: sources } = useData<any[]>("/api/clipping/sources");
  const on = (k: string) => !sources || !!sources.find((s) => s.key === k)?.enabled;
  const exportOnly = (sources || []).filter((s) => s.status === "export_upload");

  // Recognise pasted links (no download happens here: platform links just get their export guide).
  useEffect(() => {
    setInfo(null);
    const u = url.trim();
    if (!/^https?:\/\/\S+\.\S+/.test(u)) return;
    const t = setTimeout(() => { api(`/api/clipping/link-info?url=${encodeURIComponent(u)}`).then(setInfo).catch(() => setInfo(null)); }, 350);
    return () => clearTimeout(t);
  }, [url]);
  const platform = mode !== "upload" && info?.kind === "platform";

  const pick = (f: File | null | undefined) => { if (f) { setFile(f); setMode("upload"); } };

  const submit = async () => {
    if (!rights) return toast.error(mode === "live" ? "Please confirm you're authorised to record this stream." : "Please confirm you have the rights to clip this video.");
    setBusy(true);
    cancel.current = false;
    try {
      if (mode === "upload") {
        if (!file) throw new Error("Choose a video file first");
        const p = await resumableUpload(file, title, setUp, () => cancel.current);
        toast.ok("Uploaded — ready to analyse");
        onCreated(p);
      } else if (mode === "live") {
        const p = await api("/api/clipping/live", { body: { url, title, rights_confirmed: true } });
        toast.ok("Recording — highlights appear every minute");
        onCreated(p);
      } else {
        const p = await api("/api/clipping/projects/link", { body: { url, title, rights_confirmed: true } });
        toast.ok("Link accepted — downloading in the background");
        onCreated(p);
      }
      setFile(null); setUrl(""); setTitle(""); setRights(false);
    } catch (e: any) {
      toast.error(e?.detail?.message || (typeof e?.detail === "string" ? e.detail : null) || e.message || String(e));
    } finally {
      setBusy(false);
      setUp(null);
    }
  };

  const pct = up ? up.sent / up.total : 0;
  return (
    <div className="space-y-4"
      onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrag(true); } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDrag(false); }}
      onDrop={(e) => { if (e.dataTransfer.files?.length) { e.preventDefault(); setDrag(false); pick(e.dataTransfer.files[0]); } }}>
      <Tabs value={mode} onChange={setMode} tabs={[{ id: "upload", label: <span className="flex items-center gap-1.5"><Upload className="h-3.5 w-3.5" />Upload file</span> },
        ...(on("direct_url") || on("hls") ? [{ id: "link", label: <span className="flex items-center gap-1.5"><Link2 className="h-3.5 w-3.5" />Paste a link</span> }] : []),
        ...(on("hls") ? [{ id: "live", label: <span className="flex items-center gap-1.5"><Radio className="h-3.5 w-3.5" />Live stream</span> }] : [])]} />
      {mode === "upload" ? (
        <div onClick={() => !busy && input.current?.click()}
          className={clsx("flex cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed px-6 py-10 text-center transition",
            drag ? "border-teal/60 bg-teal/[0.05]" : "border-line hover:border-white/20")}>
          <Film className="mb-2 h-7 w-7 text-muted" />
          <div className="text-sm text-soft">{file ? file.name : drag ? "Drop it here" : "Drop a long video here, or click to choose"}</div>
          <div className="mt-1 text-xs text-muted">{file ? fmtBytes(file.size) : "MP4, MOV, MKV, WEBM up to 4 GB · podcasts, interviews, talks, streams, vlogs"}</div>
          {!file && <div className="mt-1 text-[11px] text-muted">Big files are fine: if the connection drops, the upload carries on where it stopped.</div>}
          <input ref={input} type="file" accept="video/*,.mkv" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
        </div>
      ) : mode === "live" ? (
        <div className="space-y-2">
          <Field label="Live stream link (HLS)" hint="https://…/live/index.m3u8">
            <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://stream.example.com/live/show.m3u8" />
          </Field>
          {platform ? <PlatformGuide info={info} onUpload={() => setMode("upload")} /> :
            <Notice>Records an unencrypted HLS stream you own or are authorised to record (your own streaming server, encoder or CDN). Every minute is transcribed and scanned, and highlights appear with timestamps while it runs. When the stream ends or you stop it, the recording becomes a source with ready-made clips. Uses analysis credits per minute recorded. Encrypted (DRM) streams and platform links are refused.</Notice>}
        </div>
      ) : (
        <div className="space-y-2">
          <Field label="Paste a link" hint="a video file, a finished .m3u8 stream, or a YouTube / TikTok / Vimeo / Twitch link">
            <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://youtu.be/… or https://cdn.example.com/podcast-ep12.mp4" />
          </Field>
          {platform ? <PlatformGuide info={info} onUpload={() => setMode("upload")} /> :
            <Notice>Links that return the video itself are downloaded for you: your CDN, cloud storage &ldquo;direct download&rdquo; links, a podcast host&apos;s media URL, or a finished .m3u8 stream. Paste a YouTube or other platform link to see how to get your file.</Notice>}
        </div>
      )}
      {mode !== "upload" && !platform && exportOnly.length > 0 && (
        <details className="rounded-xl border border-line bg-black/10 px-3 py-2 text-xs">
          <summary className="cursor-pointer text-soft">Video on YouTube, Twitch, TikTok, Instagram or Facebook?</summary>
          <p className="mt-2 text-muted">These platforms don’t let other apps download their videos, so their links can’t be imported. Export your own video with the platform’s own tool, then upload the file:</p>
          <ul className="mt-2 space-y-1.5">
            {exportOnly.map((s) => <li key={s.key}><span className="text-cream">{s.name}:</span> <span className="text-muted">{s.detail}</span></li>)}
          </ul>
        </details>
      )}
      {!platform && <>
        <Field label="Title (optional)"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Podcast ep. 12 — sleep science" /></Field>
        <label className="flex items-start gap-2 text-xs text-soft">
          <input type="checkbox" className="mt-0.5 accent-violet-500" checked={rights} onChange={(e) => setRights(e.target.checked)} />
          {mode === "live" ? "I own this stream or am authorised to record, clip and repost it." : "I own this video or have permission to clip and repost it."}
        </label>
      </>}
      {up && (
        <div>
          <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full bg-teal transition-all" style={{ width: `${Math.round(pct * 100)}%` }} /></div>
          <div className="mt-1 flex justify-between gap-2 text-[11px] text-muted">
            <span>{up.note || (pct < 1 ? `Uploading ${fmtBytes(up.sent)} of ${fmtBytes(up.total)} (${Math.floor(pct * 100)}%)` : "Reading video…")}</span>
            {pct < 1 && up.rate > 0 && <span>{fmtBytes(up.rate)}/s · about {fmtEta((up.total - up.sent) / up.rate)} left</span>}
          </div>
        </div>
      )}
      {!platform && (
        <div className="flex gap-2">
          <Button variant="primary" loading={busy} onClick={submit} disabled={mode === "upload" ? !file : url.length < 8}>
            {mode === "live" ? <Radio className="h-4 w-4" /> : <Scissors className="h-4 w-4" />}{mode === "upload" ? "Upload & prepare" : mode === "live" ? "Start recording" : "Fetch video"}
          </Button>
          {busy && mode === "upload" && <Button onClick={() => { cancel.current = true; }}>Pause</Button>}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- moment map
export function MomentMap({ project, selected, onSelect, onSeek }: { project: any; selected?: number | null; onSelect: (id: number) => void; onSeek: (t: number) => void }) {
  const dur = project.duration_s || 1;
  const curve: number[] = project.energy_curve || [];
  const step = project.energy_step_s || 1;
  const Wd = 1000, Ht = 70;
  const pts = curve.map((z, i) => [((i * step) / dur) * Wd, Ht - Math.max(2, Math.min(Ht - 4, ((z + 2.5) / 5) * Ht))]);
  const area = pts.length ? `M0,${Ht} ${pts.map((p) => `L${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ")} L${Wd},${Ht} Z` : "";
  const clips = (project.clips || []).filter((c: any) => !c.variant_of && c.status !== "discarded");
  const ticks = Array.from({ length: 7 }, (_, i) => (dur * i) / 6);
  return (
    <div className="select-none">
      <div className="relative h-[92px] cursor-crosshair overflow-hidden rounded-xl border border-line bg-black/30"
        onClick={(e) => { const r = (e.currentTarget as HTMLDivElement).getBoundingClientRect(); onSeek(((e.clientX - r.left) / r.width) * dur); }}>
        <svg viewBox={`0 0 ${Wd} ${Ht}`} preserveAspectRatio="none" className="absolute inset-x-0 top-2 h-[70px] w-full">
          <path d={area} fill="rgba(124,92,255,0.22)" stroke="rgba(124,92,255,0.7)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          {(project.scene_cuts || []).map((t: number, i: number) => <line key={i} x1={(t / dur) * Wd} x2={(t / dur) * Wd} y1={0} y2={6} stroke="rgba(255,255,255,0.25)" vectorEffect="non-scaling-stroke" />)}
        </svg>
        {clips.map((c: any) => (
          <button key={c.id} title={`#${c.rank} ${c.title} (${tc(c.start_s)}–${tc(c.end_s)})`}
            onClick={(e) => { e.stopPropagation(); onSelect(c.id); }}
            className={clsx("absolute bottom-1.5 top-1.5 rounded-md border transition",
              selected === c.id ? "border-teal bg-teal/25" : "border-teal/40 bg-teal/10 hover:bg-teal/20")}
            style={{ left: `${(c.start_s / dur) * 100}%`, width: `${Math.max(0.6, ((c.end_s - c.start_s) / dur) * 100)}%` }}>
            <span className="absolute left-1 top-0.5 text-[10px] font-semibold text-teal">#{c.rank}</span>
          </button>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-muted">{ticks.map((t, i) => <span key={i}>{tc(t)}</span>)}</div>
      <div className="mt-1 text-[11px] text-muted">Purple: loudness vs. the speaker&apos;s own baseline · teal blocks: suggested clips · ticks: scene cuts. Click anywhere to jump the source player there.</div>
    </div>
  );
}

// ---------------------------------------------------------------- clip card
export function ClipCard({ clip, active, onOpen, onPreview, onChanged, variants }: { clip: any; active: boolean; onOpen: () => void; onPreview: () => void; onChanged: () => void; variants: any[] }) {
  const [busy, setBusy] = useState("");
  const parts = clip.score_breakdown?.parts || {};
  const act = async (what: string, fn: () => Promise<any>) => {
    setBusy(what);
    try { await fn(); onChanged(); } catch (e: any) { toast.error(e.message); } finally { setBusy(""); }
  };
  return (
    <div className={clsx("glass rounded-2xl p-4 transition", active && "ring-1 ring-teal/50")}>
      <div className="flex gap-3">
        <ScoreRing score={clip.score} size={48} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge tone="gray">#{clip.rank}</Badge>
            {clip.moment_type && <Badge tone={TYPE_TONE[clip.moment_type] || "gray"}>{clip.moment_type}</Badge>}
            <span className="text-[11px] text-muted">{tc(clip.start_s)}–{tc(clip.end_s)} · {clip.duration_s.toFixed(0)}s</span>
            {clip.score_breakdown?.percentile != null && <span className="text-[11px] text-muted">· top {Math.max(1, Math.round(100 - clip.score_breakdown.percentile))}% of windows</span>}
            {clip.status !== "candidate" && <StatusBadge status={clip.status} />}
            {clip.copy_source === "ai" && <Badge tone="violet"><Sparkles className="h-3 w-3" />Claude</Badge>}
          </div>
          <div className="mt-1 truncate text-sm font-medium text-cream">{clip.title}</div>
          <ul className="mt-1.5 space-y-0.5 text-[11px] text-muted">
            {(clip.reasons || []).slice(0, 3).map((r: string, i: number) => <li key={i} className="truncate">• {r}</li>)}
          </ul>
          <div className="mt-2 grid grid-cols-4 gap-x-3 gap-y-1">
            {["hook", "payoff", "energy", "substance"].map((k) => parts[k] != null && (
              <div key={k}><div className="text-[9px] uppercase tracking-wider text-muted">{k}</div>
                <div className="h-1 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full bg-violet" style={{ width: `${Math.round(parts[k] * 100)}%` }} /></div></div>
            ))}
          </div>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-1.5">
        <Button size="sm" onClick={onPreview}><Play className="h-3.5 w-3.5" />Preview</Button>
        <Button size="sm" variant="primary" onClick={onOpen}><Wand2 className="h-3.5 w-3.5" />Edit & render</Button>
        {!clip.variant_of && <Button size="sm" loading={busy === "var"} onClick={() => act("var", async () => { const v = await api(`/api/clipping/clips/${clip.id}/variations`, { method: "POST" }); toast.ok(`${v.length} variation(s) created`); })}>Variations</Button>}
        <Button size="sm" variant="ghost" loading={busy === "del"} onClick={() => act("del", () => clip.variant_of ? api(`/api/clipping/clips/${clip.id}`, { method: "DELETE" }) : api(`/api/clipping/clips/${clip.id}`, { method: "PATCH", body: { status: "discarded" } }))}>
          <Trash2 className="h-3.5 w-3.5" />{clip.variant_of ? "Delete" : "Discard"}
        </Button>
      </div>
      {variants.length > 0 && (
        <div className="mt-3 space-y-1.5 border-t border-line pt-3">
          {variants.map((v) => (
            <div key={v.id} className="flex items-center justify-between gap-2 rounded-lg bg-black/20 px-3 py-1.5 text-xs">
              <span className="truncate"><span className="text-teal">{v.variant_label}</span> · {tc(v.start_s)}–{tc(v.end_s)} ({v.duration_s.toFixed(0)}s) · {v.edit?.caption_style} captions</span>
              <span className="flex shrink-0 items-center gap-1.5">{v.status !== "candidate" && <StatusBadge status={v.status} />}
                <VariantOpen clip={v} /></span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

let openEditor: ((id: number) => void) | null = null;
export function registerEditorOpener(f: typeof openEditor) { openEditor = f; }
function VariantOpen({ clip }: { clip: any }) {
  return <button className="text-violet hover:underline" onClick={() => openEditor?.(clip.id)}>open</button>;
}

// ---------------------------------------------------------------- source preview player
export function SourcePlayer({ src, range, seekTo, onTime }: { src: string; range: [number, number] | null; seekTo: number | null; onTime?: (t: number) => void }) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const v = ref.current;
    if (!v || !range) return;
    v.currentTime = range[0];
    v.play().catch(() => {});
  }, [range]);
  useEffect(() => {
    const v = ref.current;
    if (v && seekTo != null) v.currentTime = seekTo;
  }, [seekTo]);
  return (
    <video ref={ref} src={src} controls preload="metadata" className="aspect-video w-full rounded-xl bg-black"
      onTimeUpdate={(e) => {
        const t = (e.target as HTMLVideoElement).currentTime;
        onTime?.(t);
        if (range && t >= range[1]) (e.target as HTMLVideoElement).pause();
      }} />
  );
}

// ---------------------------------------------------------------- clip editor
const FORMATS = [["9:16", "TikTok, Reels, Shorts", "Vertical 1080×1920"], ["1:1", "Feed posts", "Square 1080×1080"], ["16:9", "YouTube, X", "Landscape 1920×1080"]];
const ASPECT_CLASS: Record<string, string> = { "9:16": "aspect-[9/16] max-w-[340px]", "1:1": "aspect-square max-w-[420px]", "16:9": "aspect-video" };

/** Logo overlay: the workspace's logo (uploaded once), its corner, size and opacity. */
function BrandControls({ e, setE }: { e: any; setE: (k: string, v: any) => void }) {
  const { data: brand, reload } = useData<any>("/api/clipping/brand");
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const upload = async (f: File) => {
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", f);
      await api("/api/clipping/brand/logo", { method: "POST", form });
      toast.ok("Logo saved for this workspace");
      reload();
    } catch (err: any) {
      toast.error(err?.detail?.message || err?.detail || err.message);
    } finally { setBusy(false); }
  };
  return (
    <div className="rounded-xl border border-line bg-black/10 p-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex h-10 w-20 items-center justify-center overflow-hidden rounded-md border border-line bg-[repeating-conic-gradient(#222_0%_25%,#333_0%_50%)] bg-[length:12px_12px]">
          {brand?.logo_url ? <img src={brand.logo_url} alt="Workspace logo" className="max-h-full max-w-full object-contain" /> : <span className="text-[10px] text-muted">No logo</span>}
        </div>
        <Toggle checked={!!e.logo} onChange={(x) => { if (x && !brand?.logo_url) { toast.error("Upload your logo first"); return; } setE("logo", x); }} label="Logo overlay" />
        <Button size="sm" loading={busy} onClick={() => file.current?.click()}><Upload className="h-3.5 w-3.5" />{brand?.logo_url ? "Replace logo" : "Upload logo"}</Button>
        <input ref={file} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(x) => { const f = x.target.files?.[0]; if (f) upload(f); x.target.value = ""; }} />
      </div>
      {e.logo && (
        <div className="mt-3 grid grid-cols-3 gap-3">
          <Field label="Corner">
            <Select value={e.logo_position || "top-right"} onChange={(x) => setE("logo_position", x.target.value)}>
              <option value="top-left">Top left</option><option value="top-right">Top right</option>
              <option value="bottom-left">Bottom left</option><option value="bottom-right">Bottom right</option>
            </Select>
          </Field>
          <Field label={`Size ${Math.round((e.logo_size || 0.16) * 100)}%`}><input type="range" min={0.06} max={0.35} step={0.01} value={e.logo_size || 0.16} onChange={(x) => setE("logo_size", Number(x.target.value))} className="mt-3 w-full accent-violet-500" /></Field>
          <Field label={`Opacity ${Math.round((e.logo_opacity || 0.9) * 100)}%`}><input type="range" min={0.2} max={1} step={0.05} value={e.logo_opacity || 0.9} onChange={(x) => setE("logo_opacity", Number(x.target.value))} className="mt-3 w-full accent-violet-500" /></Field>
        </div>
      )}
      <div className="mt-2 text-[11px] text-muted">PNG with a transparent background works best. One logo per workspace; included from the Starter plan.</div>
    </div>
  );
}

const CAPTION_STYLES = [["pop", "Pop", "Bold caps, current word pops in yellow"], ["clean", "Clean", "Boxed sentence case, violet highlight"],
  ["karaoke", "Karaoke", "Words fill as they are spoken"], ["none", "None", "No captions"]];

export function ClipEditor({ clipId, project, open, onClose, onChanged }: { clipId: number | null; project: any; open: boolean; onClose: () => void; onChanged: () => void }) {
  const clip = (project?.clips || []).find((c: any) => c.id === clipId);
  const [tab, setTab] = useState("edit");
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState("");
  const [schedule, setSchedule] = useState(false);
  const { data: plan, reload: reloadPlan } = useData<any>(open && clipId ? `/api/clipping/clips/${clipId}/plan` : null);
  useEffect(() => {
    if (clip && (!f || f.id !== clip.id)) {
      setF({ id: clip.id, title: clip.title || "", description: clip.description || "", hashtags: (clip.hashtags || []).join(" "),
        hook_text: clip.hook_text || "", edit: { ...(clip.edit || {}) } });
    }
  }, [clip, f]);
  if (!clip || !f) return null;
  const e = f.edit;
  const setE = (k: string, v: any) => setF({ ...f, edit: { ...e, [k]: v } });
  const saveAll = async (quiet = false) => {
    await api(`/api/clipping/clips/${clip.id}`, { method: "PATCH", body: {
      title: f.title, description: f.description, hook_text: f.hook_text,
      hashtags: f.hashtags.split(/[\s,]+/).filter(Boolean), edit: { ...e, hook_text: f.hook_text } } });
    if (!quiet) toast.ok("Saved");
    onChanged();
    reloadPlan();
  };
  const render = async () => {
    setBusy("render");
    try {
      await saveAll(true);
      await api(`/api/clipping/clips/${clip.id}/render`, { method: "POST" });
      toast.ok("Rendering — this takes about a minute per 30 s of clip");
      onChanged();
    } catch (err: any) {
      toast.error(err?.detail?.message || err.message);
    } finally { setBusy(""); }
  };
  const nudge = (k: "trim_start" | "trim_end", d: number) => setE(k, Math.round(((e[k] || 0) + d) * 10) / 10);
  const v = clip.video;
  const rendering = clip.status === "rendering";
  return (
    <Modal open={open} onClose={onClose} title={`Clip #${clip.rank}${clip.variant_label ? ` · ${clip.variant_label}` : ""} — ${tc(clip.start_s)}–${tc(clip.end_s)}`} wide>
      <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
        <div className="space-y-3">
          {v?.url ? (
            <>
              <video key={v.url} src={v.url} controls className={clsx("mx-auto max-h-[64vh] w-full rounded-xl bg-black", ASPECT_CLASS[v.edit_profile?.aspect || "9:16"])} />
              <div className="flex flex-wrap gap-1.5">
                <a href={v.url} download><Button size="sm"><Download className="h-3.5 w-3.5" />Download MP4</Button></a>
                <Button size="sm" variant="primary" onClick={() => setSchedule(true)} disabled={!v.validation?.ok}><Send className="h-3.5 w-3.5" />Publish to TikTok</Button>
              </div>
              <div className="text-[11px] text-muted">{v.duration_s?.toFixed(1)}s · {(v.edit_profile?.size || [1080, 1920]).join("×")} · {v.validation?.ok ? "passed checks" : "failed checks"} · {v.edit_profile?.reframe} reframe · {v.edit_profile?.jump_cuts} jump cuts · {v.edit_profile?.removed_s}s of pauses removed</div>
            </>
          ) : (
            <div className="mx-auto flex aspect-[9/16] max-h-[64vh] w-full max-w-[340px] flex-col items-center justify-center rounded-xl border border-dashed border-line bg-black/30 p-6 text-center text-xs text-muted">
              {rendering ? <><div className="mb-2 h-6 w-6 animate-spin rounded-full border-2 border-teal border-t-transparent" />Rendering… {clip.job?.progress || ""}</>
                : clip.status === "failed" ? <span className="text-rose">Render failed: {clip.error}</span>
                : <>Not rendered yet.<br />Preview the raw moment with “Preview” on the card, adjust the edit here, then render.</>}
            </div>
          )}
          {rendering && v?.url && <Notice>Re-rendering with your latest changes…</Notice>}
        </div>
        <div className="min-w-0">
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "edit", label: "Edit" }, { id: "copy", label: "Title & caption" }, { id: "why", label: "Why this clip" }]} />
          {tab === "edit" && (
            <div className="mt-4 space-y-4">
              <div>
                <div className="mb-1.5 text-xs font-medium text-soft">Format</div>
                <div className="grid grid-cols-4 gap-1.5">
                  {FORMATS.map(([id, label, hint]) => (
                    <button key={id} title={hint} onClick={() => setE("aspect", id)}
                      className={clsx("rounded-lg border px-2 py-2 text-xs", (e.aspect || "9:16") === id ? "border-violet/60 bg-violet/10 text-cream" : "border-line text-muted hover:border-white/20")}>
                      <div className="font-medium">{id}</div><div className="text-[10px] text-muted">{label}</div></button>
                  ))}
                  <Select value={e.quality || "1080p"} onChange={(x) => setE("quality", x.target.value)}>
                    <option value="1080p">1080p</option><option value="720p">720p (smaller file)</option>
                  </Select>
                </div>
              </div>
              <div>
                <div className="mb-1.5 text-xs font-medium text-soft">Captions</div>
                <div className="grid grid-cols-4 gap-1.5">
                  {CAPTION_STYLES.map(([id, label, hint]) => (
                    <button key={id} title={hint} onClick={() => setE("caption_style", id)}
                      className={clsx("rounded-lg border px-2 py-2 text-xs", e.caption_style === id ? "border-violet/60 bg-violet/10 text-cream" : "border-line text-muted hover:border-white/20")}>{label}</button>
                  ))}
                </div>
                <div className="mt-2 flex flex-wrap gap-4">
                  <Toggle checked={e.highlight_keywords} onChange={(x) => setE("highlight_keywords", x)} label="Highlight keywords" />
                  <Toggle checked={e.caption_position === "middle"} onChange={(x) => setE("caption_position", x ? "middle" : "lower")} label="Centre captions" />
                </div>
                {e.caption_style !== "none" && (
                  <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <Field label="Text colour"><input type="color" value={e.caption_color || "#FFFFFF"} onChange={(x) => setE("caption_color", x.target.value.toUpperCase())} className="h-9 w-full cursor-pointer rounded-lg border border-line bg-transparent" /></Field>
                    <Field label="Active word"><input type="color" value={e.caption_highlight || "#00E0C6"} onChange={(x) => setE("caption_highlight", x.target.value.toUpperCase())} className="h-9 w-full cursor-pointer rounded-lg border border-line bg-transparent" /></Field>
                    <Field label="Font">
                      <Select value={e.caption_font || ""} onChange={(x) => setE("caption_font", x.target.value)}>
                        <option value="">Default</option>
                        {["Arial Black", "Bahnschrift", "Segoe UI Black", "Impact", "Verdana", "Georgia", "Consolas"].map((n) => <option key={n} value={n}>{n}</option>)}
                      </Select>
                    </Field>
                    <Field label={`Size ${Math.round((e.caption_scale || 1) * 100)}%`}>
                      <input type="range" min={0.7} max={1.4} step={0.05} value={e.caption_scale || 1} onChange={(x) => setE("caption_scale", Number(x.target.value))} className="mt-3 w-full accent-violet-500" />
                    </Field>
                  </div>
                )}
              </div>
              <BrandControls e={e} setE={setE} />
              <div className="grid grid-cols-2 gap-3">
                <Field label="Framing">
                  <Select value={e.reframe} onChange={(x) => setE("reframe", x.target.value)}>
                    <option value="auto">Auto (track speaker / fit wide shots)</option>
                    <option value="track">Track speaker</option>
                    <option value="center">Centre crop</option>
                    <option value="fit">Fit with blurred background</option>
                  </Select>
                </Field>
                <Field label="Look">
                  <Select value={e.grade} onChange={(x) => setE("grade", x.target.value)}>
                    <option value="natural">Natural</option><option value="vivid">Vivid</option><option value="cinematic">Cinematic</option>
                  </Select>
                </Field>
              </div>
              <div className="space-y-2">
                <Toggle checked={e.remove_silence} onChange={(x) => setE("remove_silence", x)} label="Remove silences (jump cuts at pauses)" />
                {e.remove_silence && (
                  <div className="flex items-center gap-3 pl-1 text-xs text-muted">Keep pauses up to
                    <input type="range" min={0.15} max={1.2} step={0.05} value={e.max_pause} onChange={(x) => setE("max_pause", Number(x.target.value))} className="accent-violet-500" />
                    <span className="w-10 text-cream">{Number(e.max_pause).toFixed(2)}s</span></div>
                )}
                <Toggle checked={e.remove_fillers} onChange={(x) => setE("remove_fillers", x)} label="Cut filler words (um, uh)" />
                <Toggle checked={e.zoom_cuts} onChange={(x) => setE("zoom_cuts", x)} label="Punch-in zoom on every jump cut" />
                <Toggle checked={e.hook_overlay} onChange={(x) => setE("hook_overlay", x)} label="Hook title card (first 3 s)" />
                <Toggle checked={e.progress_bar} onChange={(x) => setE("progress_bar", x)} label="Progress bar" />
              </div>
              <div>
                <div className="mb-1.5 text-xs font-medium text-soft">Timeline</div>
                <Timeline clipId={clip.id} start={clip.start_s} end={clip.end_s} maxDur={project.duration_s || clip.end_s + 30}
                  onChange={async (a, b) => {
                    try {
                      await api(`/api/clipping/clips/${clip.id}`, { method: "PATCH", body: { start_s: a, end_s: b, edit: { trim_start: 0, trim_end: 0 } } });
                      setF({ ...f, edit: { ...e, trim_start: 0, trim_end: 0 } });
                      toast.ok("Trim applied");
                      onChanged(); reloadPlan();
                    } catch (err: any) { toast.error(err.message); }
                  }} />
              </div>
              <details className="rounded-xl border border-line bg-black/10 px-3 py-2">
                <summary className="cursor-pointer text-xs text-muted">Fine trim without moving the clip</summary>
                <div className="mt-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="w-12 text-muted">Start</span>
                  {[-2, -0.5, 0.5, 2].map((d) => <Button key={d} size="sm" onClick={() => nudge("trim_start", d)}>{d > 0 ? "+" : ""}{d}s</Button>)}
                  <span className="text-cream">{tc(clip.start_s + (e.trim_start || 0))} ({e.trim_start > 0 ? "+" : ""}{e.trim_start || 0}s)</span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
                  <span className="w-12 text-muted">End</span>
                  {[-2, -0.5, 0.5, 2].map((d) => <Button key={d} size="sm" onClick={() => nudge("trim_end", d)}>{d > 0 ? "+" : ""}{d}s</Button>)}
                  <span className="text-cream">{tc(clip.end_s + (e.trim_end || 0))} ({e.trim_end > 0 ? "+" : ""}{e.trim_end || 0}s)</span>
                </div>
                </div>
              </details>
              {plan && (
                <div className="rounded-xl border border-line bg-black/20 px-4 py-3 text-xs text-muted">
                  Cut plan (saved settings): <span className="text-cream">{plan.output_s}s</span> output from {(plan.window[1] - plan.window[0]).toFixed(1)}s ·
                  {" "}{plan.jump_cuts} jump cuts · {plan.removed_s}s of pauses removed{plan.removed_fillers ? ` · ${plan.removed_fillers} filler words cut` : ""} · framing: {plan.reframe}
                  <div className="mt-1">Render cost: <span className="text-amber">{plan.credits} credits</span> (balance {plan.balance})</div>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => saveAll()}>Save</Button>
                <Button variant="primary" loading={busy === "render"} disabled={rendering} onClick={render}><Scissors className="h-4 w-4" />{v ? "Re-render" : "Render clip"}</Button>
              </div>
            </div>
          )}
          {tab === "copy" && (
            <div className="mt-4 space-y-3">
              <Field label="Title" hint={`${f.title.length}/100`}><Input value={f.title} onChange={(x) => setF({ ...f, title: x.target.value })} /></Field>
              <Field label="On-screen hook (first 3 s)"><Input value={f.hook_text} onChange={(x) => setF({ ...f, hook_text: x.target.value })} /></Field>
              <Field label="TikTok description" hint={`${f.description.length}/2200`}><Textarea rows={4} value={f.description} onChange={(x) => setF({ ...f, description: x.target.value })} /></Field>
              <Field label="Hashtags"><Input value={f.hashtags} onChange={(x) => setF({ ...f, hashtags: x.target.value })} /></Field>
              <div className="text-[11px] text-muted">Written {clip.copy_source === "ai" ? "by Claude from the clip transcript" : clip.copy_source === "user" ? "by you" : "from the clip's own words (rule-based)"}. Check it says only what the clip actually shows.</div>
              <Button variant="primary" onClick={() => saveAll()}>Save copy</Button>
            </div>
          )}
          {tab === "why" && (
            <div className="mt-4 space-y-3 text-xs">
              <ul className="space-y-1 text-soft">{(clip.reasons || []).map((r: string, i: number) => <li key={i}>• {r}</li>)}</ul>
              <div className="grid grid-cols-3 gap-2">
                {Object.entries(clip.score_breakdown?.parts || {}).map(([k, val]: any) => (
                  <div key={k} className="rounded-lg bg-black/20 px-3 py-2"><div className="text-[10px] uppercase tracking-wider text-muted">{k}</div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full bg-teal" style={{ width: `${Math.round(val * 100)}%` }} /></div></div>
                ))}
              </div>
              {clip.score_breakdown?.ai && <Notice>Claude rated this {clip.score_breakdown.ai.virality}/10: {clip.score_breakdown.ai.why}</Notice>}
              <div className="rounded-xl border border-line bg-black/20 p-3 leading-relaxed text-muted">{clip.transcript_text}</div>
            </div>
          )}
        </div>
      </div>
      <ScheduleModal open={schedule} onClose={(created) => { setSchedule(false); if (created) toast.ok("Queued — approve it in the Publishing Calendar"); }}
        video={v ? { id: v.id, url: v.url, duration_s: v.duration_s, title: f.title, caption: f.description || f.title, hashtags: f.hashtags.split(/[\s,]+/).filter(Boolean), ai_generated: false } : null} />
    </Modal>
  );
}

export { fmt };
