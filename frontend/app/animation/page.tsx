"use client";

import { Clapperboard, Play, Save, Wand2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Field, Notice, PageHeader, Select, Skeleton, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

const CAMERA_CSS: Record<string, string> = {
  push_in: "vm-push", pull_out: "vm-pull", drift_left: "vm-left", drift_right: "vm-right", static: "vm-static",
};
const CAMERA_DESC: Record<string, string> = {
  push_in: "Slow push-in: builds tension toward a reveal",
  pull_out: "Pull-out: reveals context / scale at a payoff",
  drift_left: "Lateral drift left: calm exploration",
  drift_right: "Lateral drift right: forward momentum",
  static: "Near-static: lets text or a question breathe",
};

export default function AnimationStudio() {
  const router = useRouter();
  const qs = useQueryParam("script");
  const { data: scripts } = useData<any[]>("/api/scripts");
  const [id, setId] = useState<string>("");
  useEffect(() => { if (qs) setId(qs); else if (!id && scripts?.length) setId(String(scripts[0].id)); }, [qs, scripts, id]);
  const { data: s, reload } = useData<any>(id ? `/api/scripts/${id}` : null);
  const { data: assets } = useData<any[]>(id ? `/api/assets?kind=image&script_id=${id}` : null);
  const [scenes, setScenes] = useState<any[]>([]);
  const [playing, setPlaying] = useState<number | null>(null);
  const [animate, setAnimate] = useState("none");
  const { data: est } = useData<any>(id ? `/api/scripts/${id}/render-estimate?animate=${animate}` : null);
  useEffect(() => { if (s) setScenes(structuredClone(s.scenes)); }, [s]);

  const save = async () => {
    await api(`/api/scripts/${id}`, { method: "PATCH", body: { scenes } });
    toast.ok("Motion plan saved");
    reload();
  };
  const playAll = async () => {
    for (let i = 0; i < scenes.length; i++) {
      setPlaying(i);
      await new Promise((r) => setTimeout(r, Math.min(4000, scenes[i].duration * 1000)));
    }
    setPlaying(null);
  };

  return (
    <>
      <style>{`
        @keyframes vm-push { from { transform: scale(1) } to { transform: scale(1.15) } }
        @keyframes vm-pull { from { transform: scale(1.15) } to { transform: scale(1) } }
        @keyframes vm-left { from { transform: scale(1.1) translateX(4%) } to { transform: scale(1.1) translateX(-4%) } }
        @keyframes vm-right { from { transform: scale(1.1) translateX(-4%) } to { transform: scale(1.1) translateX(4%) } }
        @keyframes vm-static { from { transform: scale(1) } to { transform: scale(1.03) } }
        .vm-anim { animation-duration: var(--d); animation-timing-function: linear; animation-fill-mode: both; }
      `}</style>
      <PageHeader eyebrow="Motion design" title="Animation Studio"
        subtitle="Plan camera movement, transitions and which scenes get true AI animation. Preview motion live before rendering."
        actions={<>
          <Select value={id} onChange={(e) => setId(e.target.value)} className="h-10 w-72">
            {scripts?.map((x) => <option key={x.id} value={x.id}>{x.title} (v{x.version})</option>)}
          </Select>
          <Button onClick={save} disabled={!s}><Save className="h-4 w-4" />Save</Button>
          <Button variant="primary" disabled={!s} onClick={async () => { await save(); router.push(`/editor?script=${id}&animate=${animate}`); }}><Clapperboard className="h-4 w-4" />Render</Button>
        </>} />
      {!scripts?.length ? <Empty title="No scripts yet">Write a script first.</Empty> : !s ? <Skeleton className="h-96" /> : (
        <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
          <Card title="Shot list" action={<Button size="sm" onClick={playAll}><Play className="h-3.5 w-3.5" />Preview sequence</Button>}>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-4">
              {scenes.map((sc, i) => {
                const a = assets?.find((x) => x.scene_index === i);
                return (
                  <div key={i} className={`rounded-xl border p-2 transition ${playing === i ? "border-teal/60 bg-teal/[0.05]" : "border-line bg-black/20"}`}>
                    <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-gradient-to-b from-[#1b1b2f] to-ink" onMouseEnter={() => setPlaying(i)} onMouseLeave={() => setPlaying(null)}>
                      {a ? <img key={`${i}-${playing === i}-${sc.camera}`} src={a.url} alt="" style={{ ["--d" as any]: `${sc.duration}s` }}
                        className={`h-full w-full object-cover ${playing === i ? `vm-anim ${CAMERA_CSS[sc.camera]}` : ""}`} />
                        : <div className="flex h-full items-center justify-center p-3 text-center text-[10px] text-muted">No still yet — generate in AI Video Studio (render will create it)</div>}
                      <div className="absolute left-2 top-2"><Badge tone="violet">{i + 1}</Badge></div>
                      <div className="absolute bottom-2 right-2"><Badge>{fmt.dur(sc.duration)}</Badge></div>
                    </div>
                    <div className="mt-2 space-y-1.5">
                      <Select value={sc.camera} onChange={(e) => setScenes(scenes.map((x, j) => (j === i ? { ...x, camera: e.target.value } : x)))} className="h-7 py-0 text-xs">
                        {Object.keys(CAMERA_CSS).map((c) => <option key={c}>{c}</option>)}
                      </Select>
                      <Select value={sc.transition} onChange={(e) => setScenes(scenes.map((x, j) => (j === i ? { ...x, transition: e.target.value } : x)))} className="h-7 py-0 text-xs">
                        {["cut", "fade", "whip", "zoom"].map((c) => <option key={c} value={c}>in: {c}</option>)}
                      </Select>
                      <div className="text-[10px] leading-snug text-muted">{CAMERA_DESC[sc.camera]}</div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
          <div className="space-y-4">
            <Card title="AI animation">
              <Field label="Which scenes get true image-to-video?" hint="Everything else uses smooth camera motion rendered locally (free).">
                <Select value={animate} onChange={(e) => setAnimate(e.target.value)}>
                  <option value="none">None — camera motion only (free)</option>
                  <option value="hook">Hook scene only (best value)</option>
                  <option value="all">All scenes (premium)</option>
                </Select>
              </Field>
              {est && (
                <div className="mt-4 space-y-1.5 rounded-xl border border-line bg-black/20 p-3 text-xs">
                  <Row l={`Images (${est.image_provider})`} v={fmt.usd(est.image_usd, 3)} />
                  <Row l={`Voice (${est.voice_provider})`} v={fmt.usd(est.voice_usd, 3)} />
                  <Row l={`Animation (${est.video_provider}, ${est.animated_scenes} scene${est.animated_scenes === 1 ? "" : "s"})`} v={fmt.usd(est.video_usd, 3)} />
                  <div className="border-t border-line pt-1.5"><Row l="Estimated total" v={<span className="font-semibold text-cream">{fmt.usd(est.total_usd, 3)}</span>} /></div>
                  <div className="pt-1 text-[10px] text-muted">{est.note}</div>
                </div>
              )}
              {est && animate !== "none" && est.animated_scenes === 0 && <div className="mt-3"><Notice tone="warn">No image-to-video provider is configured, so all scenes will use camera motion. Add a fal.ai or Replicate key in Settings.</Notice></div>}
            </Card>
            <Card title="Motion principles">
              <ul className="space-y-2 text-xs leading-relaxed text-muted">
                <li><Wand2 className="mr-1 inline h-3 w-3 text-teal" />Open with a <b className="text-soft">hard cut</b> — no fade-in on frame one.</li>
                <li><Wand2 className="mr-1 inline h-3 w-3 text-teal" />Use one <b className="text-soft">whip</b> as the pattern interrupt around 40%.</li>
                <li><Wand2 className="mr-1 inline h-3 w-3 text-teal" />Push in before reveals, pull out on the payoff.</li>
                <li><Wand2 className="mr-1 inline h-3 w-3 text-teal" />Keep the closing question card near-static.</li>
              </ul>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}

function Row({ l, v }: { l: string; v: React.ReactNode }) {
  return <div className="flex justify-between gap-2"><span className="text-muted">{l}</span><span>{v}</span></div>;
}
