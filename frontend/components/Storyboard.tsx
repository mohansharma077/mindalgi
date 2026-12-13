"use client";

import { Check, Clapperboard, Film, ImageIcon, Sparkles, Star, Wand2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Field, Input, Modal, Notice, Select, Skeleton, Textarea, toast } from "@/components/ui";
import { api, fmt, paid, useData } from "@/lib/api";

const METHOD_LABEL: Record<string, string> = {
  t2v: "AI text→video", i2v: "AI image→video", image_motion: "Image + camera move", motion_graphic: "Motion graphic",
};
const METHOD_TONE: Record<string, any> = { t2v: "violet", i2v: "violet", image_motion: "gray", motion_graphic: "teal" };
const SHOT_TYPES = ["extreme_close_up", "close_up", "medium", "wide", "aerial", "macro", "pov", "3d_render", "motion_graphic"];
const CAMERAS = ["push_in", "pull_out", "drift_left", "drift_right", "tilt_up", "orbit", "dolly_3d", "static"];
const TRANSITIONS = ["cut", "fade", "whip", "zoom", "slide", "glitch", "dissolve", "flash"];
const GRAPHICS = ["kinetic_text", "stat", "split", "globe3d", "title"];

export default function Storyboard({ scriptId }: { scriptId: number }) {
  const router = useRouter();
  const { data: sb, reload, setData } = useData<any>(`/api/scripts/${scriptId}/storyboard`);
  const { data: health } = useData<any>("/api/health");
  const [mode, setMode] = useState("hero");
  const { data: est } = useData<any>(`/api/scripts/${scriptId}/render-estimate?video_mode=${mode}&v=${sb?.version ?? 0}-${sb?.shots?.length ?? 0}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [edit, setEdit] = useState<any>(null);

  if (!sb) return <Skeleton className="h-72" />;
  const scenes = Array.from(new Set(sb.shots.map((s: any) => s.scene_index))) as number[];
  const estRow = (id: string) => est?.shots?.find((r: any) => r.id === id);

  const run = async (key: string, fn: () => Promise<any>, ok?: string) => {
    setBusy(key);
    try { const r = await fn(); if (r?.shots) setData(r); if (ok) toast.ok(ok); return r; }
    catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  const render = async (m: string) => {
    const r = await run(`render-${m}`, () => paid(`/api/scripts/${scriptId}/render`, { edit_styles: ["cinematic"], hook_variants: 1, video_mode: m }));
    if (r?.video_ids) { toast.ok(m === "free" ? "Animatic queued (free)" : "Final render queued"); router.push(`/editor?video=${r.video_ids[0]}`); }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <Badge tone={sb.approved ? "teal" : "amber"}>{sb.approved ? "approved" : "draft"}</Badge>
          <span>v{sb.version} · {sb.shots.length} shots · {sb.generated_by}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" loading={busy === "plan"} onClick={() => run("plan", () => paid(`/api/scripts/${scriptId}/storyboard`, {}), "Storyboard re-planned")}>
            <Sparkles className="h-3.5 w-3.5" />{health?.ai ? "Re-plan with Claude" : "Re-plan (rule-based)"}
          </Button>
          <Button size="sm" loading={busy === "kf"} onClick={() => run("kf", () => paid(`/api/scripts/${scriptId}/storyboard/keyframes`, {}), "Keyframes ready")}>
            <ImageIcon className="h-3.5 w-3.5" />Generate keyframes
          </Button>
          <Button size="sm" variant="teal" disabled={sb.approved} loading={busy === "approve"} onClick={() => run("approve", () => api(`/api/scripts/${scriptId}/storyboard/approve`, { method: "POST" }), "Storyboard approved")}>
            <Check className="h-3.5 w-3.5" />Approve
          </Button>
        </div>
      </div>
      {sb.profile && <div className="text-[11px] text-muted">Pacing target {sb.profile.target_shot_s}s/shot · learned from: {sb.profile.sources.join("; ")}</div>}

      <div className="space-y-4">
        {scenes.map((si) => {
          const shots = sb.shots.filter((s: any) => s.scene_index === si);
          return (
            <div key={si}>
              <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">Scene {si + 1} · {shots[0].scene_purpose}</div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
                {shots.map((s: any) => {
                  const r = estRow(s.id);
                  return (
                    <button key={s.id} onClick={() => setEdit(s)} className="group rounded-xl border border-line bg-black/20 p-2 text-left transition hover:border-white/25">
                      <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-white/[0.03]">
                        {s.method === "motion_graphic" ? (
                          <div className="flex h-full flex-col items-center justify-center gap-1 p-2 text-center">
                            <Wand2 className="h-5 w-5 text-teal" />
                            <span className="text-[10px] uppercase tracking-wider text-teal">{s.graphic?.type?.replace("_", " ")}</span>
                            <span className="line-clamp-4 text-[11px] text-cream">{s.graphic?.value || s.graphic?.text || [s.graphic?.left, s.graphic?.right].filter(Boolean).join(" vs ") || s.graphic?.label}</span>
                          </div>
                        ) : s.keyframe_url ? <img src={s.keyframe_url} alt="" className="h-full w-full object-cover" /> : (
                          <div className="flex h-full items-center justify-center p-2 text-center text-[10px] text-muted">{s.shot_type.replaceAll("_", " ")}<br />no keyframe yet</div>
                        )}
                        <div className="absolute left-1 top-1 flex flex-wrap gap-1">
                          <Badge tone={METHOD_TONE[s.method]}>{METHOD_LABEL[s.method]}</Badge>
                        </div>
                        {s.hero && <Star className="absolute right-1.5 top-1.5 h-3.5 w-3.5 fill-amber text-amber" />}
                        {s.keyframe_placeholder && <span className="absolute bottom-1 left-1 rounded bg-black/60 px-1 text-[9px] text-amber">placeholder</span>}
                      </div>
                      <div className="mt-1.5 line-clamp-3 text-[11px] text-soft">“{s.narration_excerpt}”</div>
                      <div className="mt-1 flex flex-wrap gap-1 text-[10px] text-muted">
                        <span>{s.camera.replaceAll("_", " ")}</span>·<span>in: {s.transition_in}</span>
                      </div>
                      {r && <div className="mt-0.5 text-[10px] text-muted">{r.produced_as}{r.usd ? ` · ${fmt.usd(r.usd, 2)}` : ""}</div>}
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      <div className="grid gap-3 rounded-xl border border-line bg-black/20 p-3 md:grid-cols-[1fr_auto] md:items-end">
        <div className="space-y-2">
          <Field label="Video mode">
            <Select value={mode} onChange={(e) => setMode(e.target.value)}>
              {Object.entries(sb.modes).map(([k, l]: any) => <option key={k} value={k}>{l}</option>)}
            </Select>
          </Field>
          {est && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
              <span className="text-muted">AI video: <span className="text-cream">{est.video_provider}</span></span>
              <span className="text-muted">Images: <span className="text-cream">{est.image_provider}</span></span>
              <span className="text-muted">Voice: <span className="text-cream">{est.voice_provider}</span></span>
              <span className="text-muted">AI shots: <span className="text-cream">{est.animated_scenes}</span></span>
              <span className="text-muted">Estimate: <span className="font-semibold text-cream">{fmt.usd(est.total_usd, 2)}</span></span>
            </div>
          )}
          {est && mode !== "free" && est.video_provider === "local" && (
            <Notice tone="warn">No AI video provider is configured, so AI shots fall back to camera moves over keyframes. Add a Runway or fal.ai key in Settings → Credentials for real generated footage.</Notice>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button loading={busy === "render-free"} onClick={() => render("free")}><Film className="h-4 w-4" />Render animatic (free)</Button>
          <Button variant="primary" disabled={mode === "free"} loading={busy === `render-${mode}`} onClick={() => render(mode)}><Clapperboard className="h-4 w-4" />Render final</Button>
        </div>
      </div>

      {edit && <ShotEditor shot={edit} scriptId={scriptId} onClose={(updated) => { setEdit(null); if (updated) { setData(updated); reload(); } }} />}
    </div>
  );
}

function ShotEditor({ shot, scriptId, onClose }: { shot: any; scriptId: number; onClose: (sb?: any) => void }) {
  const [f, setF] = useState<any>({ ...shot, graphic: shot.graphic || { type: "kinetic_text", text: shot.narration_excerpt } });
  const [saving, setSaving] = useState(false);
  const g = f.graphic || {};
  const setG = (k: string, v: string) => setF({ ...f, graphic: { ...g, [k]: v } });
  const save = async () => {
    setSaving(true);
    try {
      const body: any = { shot_type: f.shot_type, method: f.method, camera: f.camera, transition_in: f.transition_in, hero: f.hero,
        visual_prompt: f.visual_prompt, motion_prompt: f.motion_prompt };
      if (f.method === "motion_graphic") body.graphic = f.graphic;
      onClose(await api(`/api/scripts/${scriptId}/storyboard/shots/${shot.id}`, { method: "PATCH", body }));
      toast.ok("Shot updated");
    } catch (e: any) { toast.error(e.message); } finally { setSaving(false); }
  };
  return (
    <Modal open onClose={() => onClose()} title={`Shot ${shot.id}`} wide>
      <div className="space-y-3">
        <Notice>Narration during this shot: “{shot.narration_excerpt}”. The visuals should show exactly this.</Notice>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Field label="Method"><Select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value, shot_type: e.target.value === "motion_graphic" ? "motion_graphic" : f.shot_type === "motion_graphic" ? "medium" : f.shot_type })}>
            {Object.entries(METHOD_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
          <Field label="Shot type"><Select value={f.shot_type} onChange={(e) => setF({ ...f, shot_type: e.target.value })}>{SHOT_TYPES.map((x) => <option key={x} value={x}>{x.replaceAll("_", " ")}</option>)}</Select></Field>
          <Field label="Camera"><Select value={f.camera} onChange={(e) => setF({ ...f, camera: e.target.value })}>{CAMERAS.map((x) => <option key={x} value={x}>{x.replaceAll("_", " ")}</option>)}</Select></Field>
          <Field label="Transition in"><Select value={f.transition_in} onChange={(e) => setF({ ...f, transition_in: e.target.value })}>{TRANSITIONS.map((x) => <option key={x}>{x}</option>)}</Select></Field>
        </div>
        {f.method === "motion_graphic" ? (
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Graphic"><Select value={g.type} onChange={(e) => setG("type", e.target.value)}>{GRAPHICS.map((x) => <option key={x} value={x}>{x.replace("_", " ")}</option>)}</Select></Field>
            {["kinetic_text", "title"].includes(g.type) && <Field label="Text" className="md:col-span-2"><Input value={g.text || ""} onChange={(e) => setG("text", e.target.value)} /></Field>}
            {g.type === "stat" && <><Field label="Number / year"><Input value={g.value || ""} onChange={(e) => setG("value", e.target.value)} /></Field><Field label="Label"><Input value={g.label || ""} onChange={(e) => setG("label", e.target.value)} /></Field></>}
            {g.type === "split" && <><Field label="Left"><Input value={g.left || ""} onChange={(e) => setG("left", e.target.value)} /></Field><Field label="Right"><Input value={g.right || ""} onChange={(e) => setG("right", e.target.value)} /></Field><Field label="Caption" className="md:col-span-3"><Input value={g.caption || ""} onChange={(e) => setG("caption", e.target.value)} /></Field></>}
            {g.type === "globe3d" && <Field label="Label" className="md:col-span-2"><Input value={g.label || ""} onChange={(e) => setG("label", e.target.value)} /></Field>}
          </div>
        ) : (
          <>
            <Field label="Keyframe / image prompt" hint="Used for image→video and camera-move shots. No readable text — models render it badly."><Textarea value={f.visual_prompt} onChange={(e) => setF({ ...f, visual_prompt: e.target.value })} className="min-h-[90px]" /></Field>
            <Field label="Motion prompt" hint="Sent to the AI video model: camera move + subject motion + atmosphere."><Textarea value={f.motion_prompt} onChange={(e) => setF({ ...f, motion_prompt: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-xs text-soft"><input type="checkbox" className="accent-[#7c5cff]" checked={!!f.hero} onChange={(e) => setF({ ...f, hero: e.target.checked })} />Hero shot (gets AI video in “Hero shots” mode)</label>
          </>
        )}
        <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => onClose()}>Cancel</Button><Button variant="primary" loading={saving} onClick={save}>Save shot</Button></div>
      </div>
    </Modal>
  );
}
