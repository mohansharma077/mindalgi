"use client";

import { AlertTriangle, ArrowDown, ArrowUp, Clapperboard, PenLine, Plus, RefreshCw, Save, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Field, Input, Notice, PageHeader, Select, Skeleton, StatusBadge, Textarea, toast } from "@/components/ui";
import { api, fmt, paid, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

const CAMERAS = ["push_in", "pull_out", "drift_left", "drift_right", "static"];
const TRANSITIONS = ["cut", "fade", "whip", "zoom"];
const PURPOSES = ["hook", "curiosity", "development", "interrupt", "payoff", "engagement"];

export default function ScriptStudio() {
  const { data: list, reload } = useData<any[]>("/api/scripts");
  const qid = useQueryParam("id");
  const [sel, setSel] = useState<number | null>(null);
  useEffect(() => { if (qid) setSel(Number(qid)); }, [qid]);
  useEffect(() => { if (!sel && list?.length && !qid) setSel(list[0].id); }, [list, sel, qid]);

  return (
    <>
      <PageHeader eyebrow="Advanced scriptwriting engine" title="Script Studio"
        subtitle="Hook → curiosity → progressive reveal → pattern interrupt → payoff → engagement. Edit every line; every factual claim is listed for verification." />
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
        <Card title="Scripts" pad>
          {!list ? <Skeleton className="h-40" /> : !list.length ? <Empty title="No scripts yet">Open an idea and click “Write script”.</Empty> : (
            <div className="-mx-2 max-h-[70vh] space-y-1 overflow-y-auto">
              {list.map((s) => (
                <button key={s.id} onClick={() => { setSel(s.id); history.replaceState(null, "", `/scripts?id=${s.id}`); }}
                  className={`w-full rounded-xl px-3 py-2 text-left text-sm transition ${sel === s.id ? "bg-white/[0.08]" : "hover:bg-white/[0.04]"}`}>
                  <div className="truncate">{s.title}</div>
                  <div className="text-[11px] text-muted">v{s.version} · {s.duration_s}s · {fmt.ago(s.created_at)}</div>
                </button>
              ))}
            </div>
          )}
        </Card>
        {sel ? <Editor key={sel} id={sel} onSaved={reload} /> : <Empty title="Select a script" icon={<PenLine className="h-6 w-6" />} />}
      </div>
    </>
  );
}

function Editor({ id, onSaved }: { id: number; onSaved: () => void }) {
  const router = useRouter();
  const { data, reload } = useData<any>(`/api/scripts/${id}`);
  const [s, setS] = useState<any>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { if (data) setS(structuredClone(data)); }, [data]);
  if (!s) return <Skeleton className="h-[60vh]" />;

  const setScene = (i: number, k: string, v: any) => setS({ ...s, scenes: s.scenes.map((x: any, j: number) => (j === i ? { ...x, [k]: v } : x)) });
  const move = (i: number, d: number) => {
    const sc = [...s.scenes];
    const [x] = sc.splice(i, 1);
    sc.splice(i + d, 0, x);
    setS({ ...s, scenes: sc });
  };
  const save = async () => {
    setBusy("save");
    try {
      const body = { title: s.title, hook: s.hook, alt_hooks: s.alt_hooks, scenes: s.scenes, music_direction: s.music_direction,
        editing_notes: s.editing_notes, tiktok_caption: s.tiktok_caption, hashtags: s.hashtags, claims: s.claims, voice_style: s.voice_style };
      await api(`/api/scripts/${id}`, { method: "PATCH", body });
      toast.ok("Saved");
      reload();
      onSaved();
    } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  const unverified = (s.claims || []).filter((c: any) => c.needs_verification).length;
  const words = s.scenes.reduce((n: number, x: any) => n + (x.narration?.split(/\s+/).filter(Boolean).length || 0), 0);

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
          <div className="flex-1 space-y-2">
            <Input value={s.title} onChange={(e) => setS({ ...s, title: e.target.value })} className="text-lg font-semibold" />
            <div className="flex flex-wrap gap-2 text-[11px]"><StatusBadge status={s.status} /><Badge>v{s.version}</Badge><Badge tone="violet">{s.visual_style}</Badge>
              <Badge>{s.scenes.length} scenes · ~{Math.round(words / 2.6)}s spoken</Badge><Badge>{s.generated_by}</Badge></div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button loading={busy === "regen"} onClick={async () => {
              setBusy("regen");
              try { const n = await paid(`/api/ideas/${s.idea_id}/scripts`, {}); toast.ok(`New version v${n.version}`); router.push(`/scripts?id=${n.id}`); onSaved(); } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
            }}><RefreshCw className="h-4 w-4" />New version</Button>
            <Button onClick={save} loading={busy === "save"}><Save className="h-4 w-4" />Save</Button>
            <Button variant="primary" onClick={async () => { await save(); router.push(`/editor?script=${id}`); }}><Clapperboard className="h-4 w-4" />Produce video</Button>
          </div>
        </div>
        {s.generated_by?.includes("offline") && <div className="mt-3"><Notice tone="warn">Offline template draft: tighten the wording and verify every claim before producing. Add an Anthropic key for full AI scriptwriting.</Notice></div>}
      </Card>

      <div className="grid gap-4 xl:grid-cols-[1fr_340px]">
        <Card title="Scene-by-scene breakdown" action={<Button size="sm" variant="ghost" onClick={() => setS({ ...s, scenes: [...s.scenes, { purpose: "development", narration: "", on_screen_text: "", visual_prompt: "", camera: "push_in", transition: "fade", sfx: "" }] })}><Plus className="h-3.5 w-3.5" />Add scene</Button>}>
          <div className="space-y-3">
            {s.scenes.map((sc: any, i: number) => (
              <div key={i} className="rounded-xl border border-line bg-black/20 p-3">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-violet/20 text-[11px] font-semibold text-[#b9a8ff]">{i + 1}</span>
                  <Select value={sc.purpose} onChange={(e) => setScene(i, "purpose", e.target.value)} className="h-7 w-32 py-0 text-xs">{PURPOSES.map((p) => <option key={p}>{p}</option>)}</Select>
                  <Select value={sc.camera} onChange={(e) => setScene(i, "camera", e.target.value)} className="h-7 w-32 py-0 text-xs">{CAMERAS.map((p) => <option key={p}>{p}</option>)}</Select>
                  <Select value={sc.transition} onChange={(e) => setScene(i, "transition", e.target.value)} className="h-7 w-24 py-0 text-xs">{TRANSITIONS.map((p) => <option key={p}>{p}</option>)}</Select>
                  <span className="text-[11px] text-muted">{sc.start}s · {sc.duration}s</span>
                  <div className="ml-auto flex gap-1">
                    <button disabled={i === 0} onClick={() => move(i, -1)} className="rounded p-1 text-muted hover:text-cream disabled:opacity-30"><ArrowUp className="h-3.5 w-3.5" /></button>
                    <button disabled={i === s.scenes.length - 1} onClick={() => move(i, 1)} className="rounded p-1 text-muted hover:text-cream disabled:opacity-30"><ArrowDown className="h-3.5 w-3.5" /></button>
                    <button onClick={() => setS({ ...s, scenes: s.scenes.filter((_: any, j: number) => j !== i) })} className="rounded p-1 text-muted hover:text-rose"><Trash2 className="h-3.5 w-3.5" /></button>
                  </div>
                </div>
                <div className="grid gap-2 md:grid-cols-2">
                  <Field label="Voiceover"><Textarea value={sc.narration} onChange={(e) => setScene(i, "narration", e.target.value)} className="min-h-[64px]" /></Field>
                  <Field label="Visual generation prompt"><Textarea value={sc.visual_prompt} onChange={(e) => setScene(i, "visual_prompt", e.target.value)} className="min-h-[64px] text-xs" /></Field>
                  <Field label="On-screen text"><Input value={sc.on_screen_text} onChange={(e) => setScene(i, "on_screen_text", e.target.value)} /></Field>
                  <Field label="Sound effect"><Input value={sc.sfx} onChange={(e) => setScene(i, "sfx", e.target.value)} placeholder="e.g. sub-bass hit, riser, whoosh, glitch" /></Field>
                </div>
              </div>
            ))}
          </div>
        </Card>

        <div className="space-y-4">
          <Card title="Hooks">
            <Field label="Main hook"><Textarea value={s.hook} onChange={(e) => setS({ ...s, hook: e.target.value })} /></Field>
            <div className="mt-3 space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Alternative hooks (used for A/B variants)</div>
              {(s.alt_hooks || []).map((h: string, k: number) => (
                <div key={k} className="flex gap-2">
                  <Input value={h} onChange={(e) => setS({ ...s, alt_hooks: s.alt_hooks.map((x: string, j: number) => (j === k ? e.target.value : x)) })} />
                  <Button size="sm" variant="ghost" title="Use as main hook" onClick={() => {
                    const scenes = s.scenes.map((x: any, j: number) => (j === 0 ? { ...x, narration: h } : x));
                    setS({ ...s, hook: h, scenes, alt_hooks: s.alt_hooks.map((x: string, j: number) => (j === k ? s.hook : x)) });
                  }}>Use</Button>
                </div>
              ))}
            </div>
          </Card>
          <Card title={<span className="flex items-center gap-2">Fact check {unverified > 0 && <Badge tone="amber"><AlertTriangle className="h-3 w-3" />{unverified} to verify</Badge>}</span>}>
            {(s.claims || []).length === 0 ? <div className="text-xs text-muted">No factual claims listed.</div> : (
              <div className="space-y-2">
                {s.claims.map((c: any, k: number) => (
                  <label key={k} className="flex gap-2 rounded-lg border border-line bg-black/20 p-2 text-xs">
                    <input type="checkbox" checked={!c.needs_verification} onChange={(e) => setS({ ...s, claims: s.claims.map((x: any, j: number) => (j === k ? { ...x, needs_verification: !e.target.checked } : x)) })} className="mt-0.5 accent-[#00e0c6]" />
                    <span><span className="text-soft">{c.claim}</span><span className="mt-0.5 block text-muted">{c.confidence} · {c.source_hint}</span></span>
                  </label>
                ))}
              </div>
            )}
            <p className="mt-2 text-[11px] text-muted">Tick a claim once you’ve checked it against a primary source.</p>
          </Card>
          <Card title="Sound & edit">
            <div className="space-y-3">
              <Field label="Music direction"><Textarea value={s.music_direction} onChange={(e) => setS({ ...s, music_direction: e.target.value })} /></Field>
              <Field label="Editing instructions"><Textarea value={s.editing_notes} onChange={(e) => setS({ ...s, editing_notes: e.target.value })} /></Field>
            </div>
          </Card>
          <Card title="TikTok caption">
            <Textarea value={s.tiktok_caption} onChange={(e) => setS({ ...s, tiktok_caption: e.target.value })} />
            <div className="mt-2"><Input value={(s.hashtags || []).join(" ")} onChange={(e) => setS({ ...s, hashtags: e.target.value.split(/\s+/).filter(Boolean) })} placeholder="#hashtags" /></div>
            <div className="mt-1 text-right text-[11px] text-muted">{(s.tiktok_caption || "").length} chars</div>
          </Card>
        </div>
      </div>
    </div>
  );
}
