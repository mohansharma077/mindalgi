"use client";

import { ArrowLeft, Clock, Scissors, Sparkles, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ClipCard, ClipEditor, MomentMap, registerEditorOpener, SourceIntake, SourcePlayer, tc } from "@/modules/clipping/components";
import { LiveHighlights, LiveStatus } from "@/modules/clipping/Live";
import { CreditPill } from "@/components/CreditsPanel";
import { Badge, Button, Card, Empty, Field, Input, Notice, PageHeader, Skeleton, StatusBadge, Toggle, toast } from "@/components/ui";
import { api, fmt, paid, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

function go(project: number | null) {
  const url = project ? `/clipping?project=${project}` : "/clipping";
  window.history.pushState(null, "", url);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export default function ClippingStudio() {
  const q = useQueryParam("project");
  const pid = q ? Number(q) : null;
  const { data: credits, reload: reloadCredits } = useData<any>("/api/credits", 15000);
  return (
    <>
      <PageHeader eyebrow="Long-form & live → shorts" title="AI Video Clipper"
        subtitle="Upload a podcast, interview, talk or recording, or record a live stream. The clipper transcribes it, listens for energy and reactions, watches for faces and scene changes, and ranks only the moments that stand on their own. It then cuts, reframes, captions and brands them as vertical, square or landscape clips."
        actions={<CreditPill balance={credits?.balance} allowance={credits?.monthly_allowance} plan={credits?.plan} />} />
      {pid ? <ProjectView id={pid} onCredits={reloadCredits} /> : <Home />}
    </>
  );
}

// ---------------------------------------------------------------- home: intake + projects
function Home() {
  const { data: projects, reload } = useData<any[]>("/api/clipping/projects", 4000);
  return (
    <div className="grid gap-4 lg:grid-cols-[420px_1fr]">
      <Card title="New source">
        <SourceIntake onCreated={(p) => { reload(); go(p.id); }} />
      </Card>
      <Card title="Your sources" action={<span className="text-xs text-muted">{projects?.length ?? 0} video(s)</span>}>
        {!projects ? <Skeleton className="h-48" /> : projects.length === 0 ? (
          <Empty title="No long videos yet" icon={<Scissors className="h-6 w-6" />}>Upload a recording to get clip suggestions. A 30-minute episode usually takes 3–6 minutes to analyse on this machine.</Empty>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {projects.map((p) => (
              <button key={p.id} onClick={() => go(p.id)} className="group overflow-hidden rounded-xl border border-line bg-black/20 text-left transition hover:border-white/20">
                <div className="relative aspect-video bg-black">
                  {p.thumbnail_url && <img src={p.thumbnail_url} alt="" className="h-full w-full object-cover opacity-80 transition group-hover:opacity-100" />}
                  {p.duration_s && <span className="absolute bottom-1.5 right-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[10px]">{tc(p.duration_s)}</span>}
                </div>
                <div className="p-3">
                  <div className="truncate text-sm font-medium">{p.title}</div>
                  <div className="mt-1 flex items-center gap-1.5 text-[11px] text-muted">
                    <StatusBadge status={p.status} />
                    {p.status === "analysed" && <span>{p.clip_count} clip(s) · {p.rendered_count} rendered</span>}
                    {["ingesting", "analysing", "recording"].includes(p.status) && <span className="truncate">{p.progress}</span>}
                  </div>
                </div>
              </button>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- one project
function ProjectView({ id, onCredits }: { id: number; onCredits: () => void }) {
  const [poll, setPoll] = useState(3000);
  const { data: p, reload, error } = useData<any>(`/api/clipping/projects/${id}`, poll);
  const [selected, setSelected] = useState<number | null>(null);
  const [range, setRange] = useState<[number, number] | null>(null);
  const [seek, setSeek] = useState<number | null>(null);
  const [editor, setEditor] = useState<number | null>(null);
  const clipQ = useQueryParam("clip");
  useEffect(() => { registerEditorOpener((cid) => setEditor(cid)); return () => registerEditorOpener(null); }, []);
  useEffect(() => { if (clipQ) setEditor(Number(clipQ)); }, [clipQ]);
  const busy = (p && (["ingesting", "analysing", "recording"].includes(p.status) || (p.clips || []).some((c: any) => c.status === "rendering"))) || p?.preview_state === "pending";
  useEffect(() => { setPoll(busy ? 2500 : 0); }, [busy]);
  const prevBusy = useMemo(() => ({ v: false }), []);
  useEffect(() => { if (prevBusy.v && !busy) onCredits(); prevBusy.v = !!busy; }, [busy, prevBusy, onCredits]);

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!p) return <Skeleton className="h-96" />;
  const originals = (p.clips || []).filter((c: any) => !c.variant_of && c.status !== "discarded");
  const variantsOf = (cid: number) => (p.clips || []).filter((c: any) => c.variant_of === cid);
  const discarded = (p.clips || []).filter((c: any) => c.status === "discarded");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button onClick={() => go(null)} className="flex items-center gap-1.5 text-xs text-muted hover:text-cream"><ArrowLeft className="h-3.5 w-3.5" />All sources</button>
        <div className="flex items-center gap-2">
          <StatusBadge status={p.status} />
          <Button size="sm" variant="ghost" onClick={async () => {
            if (!window.confirm(`Delete “${p.title}”? The source file and un-rendered suggestions are removed. Rendered clips stay in the Content Library.`)) return;
            try { await api(`/api/clipping/projects/${p.id}`, { method: "DELETE" }); toast.ok("Source deleted"); go(null); } catch (e: any) { toast.error(e.message); }
          }}><Trash2 className="h-3.5 w-3.5" />Delete source</Button>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.25fr_1fr]">
        <Card title={<span className="truncate">{p.title}</span>} action={<span className="flex items-center gap-1 text-xs text-muted"><Clock className="h-3.5 w-3.5" />{p.duration_s ? tc(p.duration_s) : "—"}{p.width ? ` · ${p.width}×${p.height}` : ""}</span>}>
          {p.preview_state === "pending" && <div className="mb-3"><Notice>Your browser can&apos;t play this video format, so Mindalgi is making a preview copy. Until it&apos;s ready the player may show sound only. Analysis and clips use your original file either way.</Notice></div>}
          {p.preview_state === "failed" && <div className="mb-3"><Notice tone="warn">Mindalgi couldn&apos;t make a preview of this video, so the player may show sound only. Analysis and clips still use your original file.</Notice></div>}
          {p.source_url_media ? <SourcePlayer key={p.source_url_media} src={p.source_url_media} range={range} seekTo={seek} />
            : <div className="flex aspect-video items-center justify-center rounded-xl bg-black/40 text-xs text-muted">{p.status === "recording" ? "The player appears when the recording finishes." : p.progress || "Waiting for the file…"}</div>}
          {p.status === "analysed" && (
            <div className="mt-4"><MomentMap project={p} selected={selected} onSelect={(cid) => { setSelected(cid); const c = p.clips.find((x: any) => x.id === cid); if (c) setRange([c.start_s, c.end_s]); }} onSeek={(t) => { setRange(null); setSeek(t); }} /></div>
          )}
        </Card>
        {p.status === "recording" ? <LiveStatus p={p} onChanged={reload} /> : <AnalysePanel p={p} onStarted={() => { reload(); onCredits(); }} />}
      </div>
      {p.source_type === "live" && <LiveHighlights p={p} onSeek={(t) => { setRange(null); setSeek(t); window.scrollTo({ top: 0, behavior: "smooth" }); }}
        onClip={(cid) => { reload(); setEditor(cid); }} />}

      {p.status === "analysed" && (
        <>
          {(p.analysis?.notes || []).map((n: string, i: number) => <Notice key={i} tone="warn">{n}</Notice>)}
          {originals.length === 0 ? (
            <Empty title="No clips cleared the quality bar" icon={<Scissors className="h-6 w-6" />}>Lower the quality bar or widen the length range and analyse again (charged again for the source minutes).</Empty>
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {originals.map((c: any) => (
                <ClipCard key={c.id} clip={c} active={selected === c.id} variants={variantsOf(c.id)} onChanged={reload}
                  onPreview={() => { setSelected(c.id); setRange([c.start_s, c.end_s]); window.scrollTo({ top: 0, behavior: "smooth" }); }}
                  onOpen={() => setEditor(c.id)} />
              ))}
            </div>
          )}
          {discarded.length > 0 && (
            <div className="text-xs text-muted">Discarded: {discarded.map((c: any) => (
              <button key={c.id} className="mr-2 text-violet hover:underline" onClick={async () => { await api(`/api/clipping/clips/${c.id}`, { method: "PATCH", body: { status: "candidate" } }); reload(); }}>#{c.rank} restore</button>
            ))}</div>
          )}
        </>
      )}
      <ClipEditor clipId={editor} project={p} open={editor != null} onClose={() => setEditor(null)} onChanged={() => { reload(); onCredits(); }} />
    </div>
  );
}

// ---------------------------------------------------------------- analysis panel
function AnalysePanel({ p, onStarted }: { p: any; onStarted: () => void }) {
  const ready = ["ready", "analysed", "failed"].includes(p.status) && p.source_url_media;
  const [useAi, setUseAi] = useState(true); // Claude ranking is on by default (about 2p a video); only sent when AI is available
  const { data: est } = useData<any>(ready ? `/api/clipping/projects/${p.id}/estimate?use_ai=${useAi}` : null);
  const [f, setF] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (est && !f) setF({ ...est.defaults, ...(p.analysis?.settings || {}) }); }, [est, f, p.analysis]);
  if (p.status === "ingesting") return <Card title="Preparing source"><Progress text={p.progress} /><p className="mt-2 text-xs text-muted">Downloading and checking the file.</p></Card>;
  if (p.status === "analysing") {
    return (
      <Card title="Analysing">
        <Progress text={p.progress} />
        <ol className="mt-3 space-y-1 text-xs text-muted">
          <li>1. Transcribe speech with word timings (local Whisper)</li>
          <li>2. Measure loudness against the speaker&apos;s baseline, detect reactions and pauses</li>
          <li>3. Scan frames for faces, lip movement, motion and scene cuts</li>
          <li>4. Score every complete-thought window and keep the best non-overlapping ones</li>
        </ol>
      </Card>
    );
  }
  const num = (k: string, label: string, min: number, max: number) => (
    <Field label={label}><Input type="number" min={min} max={max} value={f?.[k] ?? ""} onChange={(e) => setF({ ...f, [k]: Number(e.target.value) })} /></Field>
  );
  const start = async (rescore = false) => {
    setBusy(true);
    try {
      await paid(`/api/clipping/projects/${p.id}/analyse`, { use_ai: useAi, rescore, ...f });
      toast.ok(rescore ? "Re-scoring with the new settings" : "Analysis started");
      onStarted();
    } catch (e: any) {
      toast.error(e?.detail?.message || e.message);
    } finally { setBusy(false); }
  };
  return (
    <Card title={p.status === "analysed" ? "Re-analyse" : "Find the best moments"} action={p.analysis && <Badge tone="teal">{p.analysis.method}</Badge>}>
      {p.status === "failed" && p.error && <div className="mb-3"><Notice tone="error">{p.error}</Notice></div>}
      {p.analysis && (
        <div className="mb-3 grid grid-cols-3 gap-2 text-center text-xs">
          <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{p.clip_count}</div><div className="text-muted">clips</div></div>
          <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{p.analysis.windows_scored}</div><div className="text-muted">windows scored</div></div>
          <div className="rounded-lg bg-black/20 py-2"><div className="text-lg font-semibold">{Math.round((p.analysis.face_ratio || 0) * 100)}%</div><div className="text-muted">frames w/ faces</div></div>
        </div>
      )}
      {!f ? <Skeleton className="h-40" /> : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            {num("min_len", "Shortest clip (s)", 8, 120)}{num("max_len", "Longest clip (s)", 12, 180)}
            {num("max_clips", "Max clips", 1, 20)}{num("min_score", "Quality bar", 0, 95)}
          </div>
          <div className="rounded-xl border border-line bg-black/20 p-3">
            <Toggle checked={useAi && !!est?.ai_available} onChange={setUseAi} label={<span className="flex items-center gap-1.5"><Sparkles className="h-3.5 w-3.5 text-violet" />Let Claude re-rank and write titles</span>} />
            <div className="mt-1 text-[11px] text-muted">{est?.ai_available ? (useAi ? `Claude picks the strongest moments and explains why. Adds up to ${est.ai_credits} credits; unused credits aren't taken.` : "Off: clips are scored by Mindalgi's own rules, with no extra credits.") : "Not available right now, so clips are scored by Mindalgi's own rules."}</div>
          </div>
          {est && !est.whisper_installed && <Notice tone="warn">The Whisper model “{est.whisper_model}” is not installed, so speech can’t be transcribed.</Notice>}
          <div className="flex items-center justify-between rounded-xl bg-amber/[0.06] px-3 py-2 text-xs">
            <span className="text-muted">{est?.minutes} min of footage</span>
            <span className="text-amber">{p.status === "analysed" ? "re-score: free · full re-analysis: " : ""}{est?.credits} credits · balance {est?.balance}</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {p.status === "analysed" && <Button variant="primary" loading={busy} onClick={() => start(true)}><Scissors className="h-4 w-4" />Re-score with these settings (free)</Button>}
            <Button variant={p.status === "analysed" ? "subtle" : "primary"} loading={busy} disabled={!ready} onClick={() => start(false)}>
              {p.status === "analysed" ? `Full re-analysis (${est?.credits} credits)` : <><Scissors className="h-4 w-4" />Analyse video</>}</Button>
          </div>
          <p className="text-[11px] leading-relaxed text-muted">Runs locally: transcription ({est?.whisper_model}, English), loudness and reaction detection, face/lip-movement and scene-cut scanning. Clips always start on a usable opener and end on a sentence boundary.</p>
        </div>
      )}
    </Card>
  );
}

function Progress({ text }: { text?: string | null }) {
  const pct = Number((text || "").match(/^(\d+)%/)?.[1] || 0);
  return (
    <div>
      <div className="h-2 overflow-hidden rounded-full bg-white/[0.06]"><div className="h-full rounded-full bg-gradient-to-r from-violet to-teal transition-all" style={{ width: `${Math.max(4, pct)}%` }} /></div>
      <div className="mt-1.5 text-xs text-soft">{text || "Queued"}</div>
    </div>
  );
}
