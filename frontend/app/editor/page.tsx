"use client";

import { CalendarPlus, Check, Clapperboard, Download, Film, Loader2, ThumbsDown, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import ScheduleModal from "@/components/ScheduleModal";
import { Badge, Button, Card, Empty, Field, Notice, PageHeader, Select, Skeleton, StatusBadge, Textarea, Toggle, toast } from "@/components/ui";
import { api, fmt, paid, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

export default function Editor() {
  const qScript = useQueryParam("script");
  const qVideo = useQueryParam("video");
  const qAnimate = useQueryParam("animate");
  const { data: scripts } = useData<any[]>("/api/scripts");
  const { data: videos, reload } = useData<any[]>("/api/videos", 4000);
  const [sel, setSel] = useState<number | null>(null);
  useEffect(() => { if (qVideo) setSel(Number(qVideo)); }, [qVideo]);
  const current = videos?.find((v) => v.id === sel) || null;

  return (
    <>
      <PageHeader eyebrow="Automated production pipeline" title="Video Editor"
        subtitle="Render 1080×1920 H.264/AAC videos with motion, transitions, colour grade, animated word-level captions, sound design and loudness normalisation. Then review, compare A/B variants, and approve." />
      <div className="grid gap-4 xl:grid-cols-[380px_1fr]">
        <RenderPanel scripts={scripts || []} initialScript={qScript} initialAnimate={qAnimate} onQueued={(ids) => { reload(); setSel(ids[0]); }} />
        <Card title="Render queue & review">
          {!videos ? <Skeleton className="h-60" /> : !videos.length ? <Empty title="No videos yet" icon={<Film className="h-6 w-6" />}>Pick a script and render your first video.</Empty> : (
            <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-4 content-start">
                {videos.map((v) => (
                  <button key={v.id} onClick={() => setSel(v.id)} className={`rounded-xl border p-2 text-left transition ${sel === v.id ? "border-violet/60 bg-violet/[0.07]" : "border-line bg-black/20 hover:border-white/20"}`}>
                    <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-white/[0.03]">
                      {v.thumbnail_url ? <img src={v.thumbnail_url} alt="" className="h-full w-full object-cover" /> : (
                        <div className="flex h-full flex-col items-center justify-center gap-2 p-2 text-center text-[11px] text-muted">
                          {["queued", "rendering"].includes(v.status) && <Loader2 className="h-5 w-5 animate-spin text-teal" />}
                          {v.job?.progress || v.status}
                        </div>
                      )}
                      <div className="absolute left-1.5 top-1.5 flex gap-1"><Badge tone="violet">{v.variant}</Badge></div>
                    </div>
                    <div className="mt-1.5 truncate text-xs">{v.title}</div>
                    <div className="mt-1 flex items-center justify-between"><StatusBadge status={v.status} /><span className="text-[10px] text-muted">{v.edit_style}</span></div>
                  </button>
                ))}
              </div>
              <div>{current ? <Review v={current} onChange={reload} /> : <Empty title="Select a video to review" />}</div>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}

function RenderPanel({ scripts, initialScript, initialAnimate, onQueued }: { scripts: any[]; initialScript: string | null; initialAnimate: string | null; onQueued: (ids: number[]) => void }) {
  const { data: settings } = useData<any>("/api/settings");
  const { data: music } = useData<any[]>("/api/assets?kind=music");
  const [scriptId, setScriptId] = useState("");
  const [styles, setStyles] = useState<string[]>(["cinematic"]);
  const [variants, setVariants] = useState(1);
  const [mode, setMode] = useState("free");
  const [voice, setVoice] = useState("calm_narrator_m");
  const [musicId, setMusicId] = useState("");
  const [fps, setFps] = useState(30);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (initialScript) setScriptId(initialScript); else if (!scriptId && scripts.length) setScriptId(String(scripts[0].id)); }, [initialScript, scripts, scriptId]);
  useEffect(() => { if (initialAnimate) setMode(({ none: "free", hook: "hero", all: "full" } as any)[initialAnimate] || initialAnimate); }, [initialAnimate]);
  const { data: est } = useData<any>(scriptId ? `/api/scripts/${scriptId}/render-estimate?video_mode=${mode}` : null);
  const n = styles.length * variants;

  return (
    <Card title="New render">
      {!scripts.length ? <Empty title="No scripts">Write a script in Script Studio first.</Empty> : (
        <div className="space-y-4">
          <Field label="Script"><Select value={scriptId} onChange={(e) => setScriptId(e.target.value)}>{scripts.map((s) => <option key={s.id} value={s.id}>{s.title} (v{s.version}, {s.duration_s}s)</option>)}</Select></Field>
          <Field label="Editing styles (one video per style)">
            <div className="space-y-1.5">
              {settings && Object.entries(settings.edit_styles).map(([k, label]: any) => (
                <label key={k} className={`flex cursor-pointer gap-2 rounded-xl border p-2.5 text-xs transition ${styles.includes(k) ? "border-violet/50 bg-violet/[0.07]" : "border-line"}`}>
                  <input type="checkbox" className="accent-[#7c5cff]" checked={styles.includes(k)} onChange={(e) => setStyles(e.target.checked ? [...styles, k] : styles.filter((x) => x !== k))} />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Hook A/B variants"><Select value={variants} onChange={(e) => setVariants(Number(e.target.value))}><option value={1}>A only</option><option value={2}>A + B</option><option value={3}>A + B + C</option></Select></Field>
            <Field label="Frame rate"><Select value={fps} onChange={(e) => setFps(Number(e.target.value))}>{[24, 30, 60].map((f) => <option key={f} value={f}>{f} fps</option>)}</Select></Field>
          </div>
          <Field label="Voice">
            <Select value={voice} onChange={(e) => setVoice(e.target.value)}>
              {settings && Object.entries(settings.voice_styles).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}
            </Select>
          </Field>
          <Field label="Music" hint="Default is an original generated ambient bed. Upload licensed tracks in Content Library.">
            <Select value={musicId} onChange={(e) => setMusicId(e.target.value)}>
              <option value="">Generated ambient bed (original)</option>
              {music?.map((m) => <option key={m.id} value={m.id}>{m.meta?.filename || m.prompt} — {m.license}</option>)}
            </Select>
          </Field>
          <Field label="Video mode" hint={<>Shots come from the script's storyboard — <a className="underline" href={`/video-studio?script=${scriptId}`}>review or edit it</a> before a paid render.</>}>
            <Select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="free">Animatic / free — image motion + motion graphics</option>
              <option value="hero">Hero shots — AI video for the hook + key shots</option>
              <option value="full">Full AI video — every live-action shot</option>
            </Select>
          </Field>
          {est && (
            <div className="rounded-xl border border-line bg-black/20 p-3 text-xs">
              <div className="flex justify-between"><span className="text-muted">Providers</span><span>{est.image_provider} · {est.voice_provider} · {est.video_provider}</span></div>
              <div className="mt-1 flex justify-between"><span className="text-muted">Shots</span><span>{est.shot_count} ({est.animated_scenes} AI video)</span></div>
              {mode !== "free" && est.video_provider === "local" && <div className="mt-1 text-[10px] text-amber">No AI video provider configured — AI shots will fall back to camera moves.</div>}
              <div className="mt-1 flex justify-between"><span className="text-muted">Estimated cost</span><span className="font-semibold">{fmt.usd(est.total_usd, 3)}</span></div>
              <div className="mt-1 text-[10px] text-muted">Assets are shared across variants, so extra variants add rendering time, not cost.</div>
            </div>
          )}
          <Button variant="primary" className="w-full" loading={busy} disabled={!styles.length || !scriptId} onClick={async () => {
            setBusy(true);
            try {
              const r = await paid(`/api/scripts/${scriptId}/render`, { edit_styles: styles, hook_variants: variants, video_mode: mode, voice_style: voice, music_asset_id: musicId ? Number(musicId) : null, fps });
              toast.ok(`${r.video_ids.length} video(s) queued`);
              onQueued(r.video_ids);
            } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
          }}><Clapperboard className="h-4 w-4" />Render {n} video{n > 1 ? "s" : ""}</Button>
          <p className="text-[11px] text-muted">Rendering runs locally with FFmpeg (~1–2 min per 30s video on a typical laptop).</p>
        </div>
      )}
    </Card>
  );
}

function Review({ v, onChange }: { v: any; onChange: () => void }) {
  const [notes, setNotes] = useState(v.review_notes || "");
  const [sched, setSched] = useState(false);
  const [checks, setChecks] = useState({ facts: false, rights: false, disclosure: false, quality: false });
  const allChecked = Object.values(checks).every(Boolean);
  const review = async (action: string) => {
    try { await api(`/api/videos/${v.id}/review`, { body: { action, notes } }); toast.ok(action === "approve" ? "Approved" : "Rejected"); onChange(); } catch (e: any) { toast.error(e.message); }
  };
  if (["queued", "rendering"].includes(v.status)) {
    return <div className="flex flex-col items-center gap-2 rounded-xl border border-line p-8 text-center text-sm text-muted"><Loader2 className="h-6 w-6 animate-spin text-teal" />{v.job?.progress || "Waiting in queue…"}</div>;
  }
  if (v.status === "failed") {
    return <Notice tone="error">Render failed: {v.job?.error || v.render_log || "unknown error"}</Notice>;
  }
  return (
    <div className="space-y-3">
      <video key={v.url} src={v.url} controls playsInline className="aspect-[9/16] w-full rounded-xl bg-black" />
      <div className="flex flex-wrap gap-1.5 text-[11px]">
        <StatusBadge status={v.status} /><Badge>{fmt.dur(v.duration_s)}</Badge><Badge>{v.width}×{v.height} · {v.fps}fps</Badge>
        <Badge>{((v.size_bytes || 0) / 1048576).toFixed(1)} MB</Badge><Badge tone={v.validation?.ok ? "teal" : "rose"}>{v.validation?.ok ? "specs OK" : "specs failed"}</Badge>
        {v.uses_placeholder_media && <Badge tone="amber">placeholder visuals</Badge>}<Badge>{fmt.usd(v.cost_usd, 3)}</Badge>
      </div>
      {v.edit_profile && (
        <div className="rounded-xl border border-line bg-black/20 p-2.5 text-[11px] text-muted">
          <div><span className="text-soft">{v.edit_profile.shots} shots</span> · avg {v.edit_profile.avg_shot_s}s · mode {v.edit_profile.mode} · {v.edit_profile.ai_video_seconds}s AI video</div>
          <div className="mt-0.5">{Object.entries(v.edit_profile.methods).map(([k, n]: any) => `${n}× ${k}`).join(" · ")}</div>
          <div className="mt-0.5">transitions: {v.edit_profile.transitions.join(", ")}</div>
        </div>
      )}
      {v.validation?.checks && (
        <div className="grid grid-cols-2 gap-1 text-[10px] text-muted">{Object.entries(v.validation.checks).map(([k, ok]: any) => <span key={k}>{ok ? "✓" : "✗"} {k.replaceAll("_", " ")}</span>)}</div>
      )}
      <div className="space-y-1.5 rounded-xl border border-line bg-black/20 p-3">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Pre-publish checklist</div>
        {[["facts", "Every factual claim verified"], ["rights", "Visuals, voice & music are licensed for TikTok"], ["disclosure", "AI-content disclosure decided"], ["quality", "Hook lands in the first 2 seconds"]].map(([k, l]) => (
          <Toggle key={k} checked={(checks as any)[k]} onChange={(x) => setChecks({ ...checks, [k]: x })} label={<span className="text-xs">{l}</span>} />
        ))}
      </div>
      <Field label="Review notes"><Textarea value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="What to improve next time…" /></Field>
      <div className="grid grid-cols-2 gap-2">
        <Button variant="teal" disabled={!allChecked} onClick={() => review("approve")}><Check className="h-4 w-4" />Approve</Button>
        <Button variant="danger" onClick={() => review("reject")}><ThumbsDown className="h-4 w-4" />Reject</Button>
        <Button variant="primary" disabled={!["approved", "rendered"].includes(v.status)} onClick={() => setSched(true)} className="col-span-2"><CalendarPlus className="h-4 w-4" />Schedule / publish</Button>
        <a href={v.url} download className="contents"><Button><Download className="h-4 w-4" />Download</Button></a>
        <Button variant="ghost" onClick={async () => { if (!confirm("Delete this video file?")) return; try { await api(`/api/videos/${v.id}`, { method: "DELETE" }); onChange(); } catch (e: any) { toast.error(e.message); } }}><Trash2 className="h-4 w-4" />Delete</Button>
      </div>
      <ScheduleModal video={v} open={sched} onClose={(c) => { setSched(false); if (c) onChange(); }} />
    </div>
  );
}
