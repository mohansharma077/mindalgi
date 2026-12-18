"use client";

import { ImageIcon, Images, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import Storyboard from "@/components/Storyboard";
import { useQueryParam } from "@/lib/useQuery";
import { Badge, Button, Card, Empty, Field, Notice, PageHeader, Select, Skeleton, Textarea, toast } from "@/components/ui";
import { api, paid, useData } from "@/lib/api";

const STYLES = [
  ["ultra-realistic cinematic storytelling", "Anamorphic, motivated light, shallow depth of field."],
  ["surreal dreamlike environments", "Impossible architecture, soft volumetrics, floating objects."],
  ["dark atmospheric mysteries", "Fog, single light source, deep blacks, cold teal."],
  ["premium 3D animation", "Stylised characters, subsurface skin, studio lighting."],
  ["hyper-detailed macro cinematography", "Extreme close-ups, crystalline detail, bokeh."],
  ["futuristic environments", "Neon haze, brutalist megastructures, holographics."],
  ["psychological visual metaphors", "Mirrors, doors, fractured faces (non-identifiable)."],
  ["smooth motion graphics", "Clean shapes, kinetic typography, grid systems."],
  ["immersive science visualisations", "Particles, cells, orbits, data made physical."],
  ["stylised documentary sequences", "Archival texture, film grain, reconstructions."],
];

export default function VideoStudio() {
  const { data: settings, reload } = useData<any>("/api/settings");
  const { data: scripts } = useData<any[]>("/api/scripts");
  const [prompt, setPrompt] = useState("A lone figure standing in an endless hall of mirrors, each reflection a second late, single cold light from above");
  const [style, setStyle] = useState(STYLES[2][0]);
  const [provider, setProvider] = useState("");
  const [img, setImg] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [scriptId, setScriptId] = useState<string>("");
  const qScript = useQueryParam("script");
  useEffect(() => { if (qScript) setScriptId(qScript); else if (!scriptId && scripts?.length) setScriptId(String(scripts[0].id)); }, [qScript, scripts, scriptId]);
  const prov = settings?.providers;

  const setPref = async (kind: string, value: string) => {
    await api("/api/settings/media_providers", { method: "PUT", body: { value: { [kind]: value } } });
    toast.ok(`${kind} provider set to ${value}`);
    reload();
  };

  return (
    <>
      <PageHeader eyebrow="Cinematic AI generation" title="AI Video Studio"
        subtitle="Choose providers per capability, plan every shot in a storyboard that matches the narration, preview it as a free animatic, then generate the final AI footage." />

      <div className="grid gap-4 lg:grid-cols-3">
        {prov && (["image", "video", "voice"] as const).map((kind) => (
          <Card key={kind} title={<span className="capitalize">{kind === "video" ? "AI video (text/image → video)" : kind === "voice" ? "Voiceover" : "Text → image (keyframes)"}</span>}
            action={<Badge tone={prov[kind].selected === "local" ? "gray" : "teal"}>using: {prov[kind].selected}</Badge>}>
            <div className="space-y-2">
              {[{ name: "auto", configured: true, note: "Cheapest configured provider, else local", price: null }, ...prov[kind].options].map((o: any) => {
                const value = o.name;
                const active = prov[kind].preference === value || (prov[kind].preference === "kenburns" && o.name === "local");
                return (
                  <button key={o.name} disabled={!o.configured} onClick={() => setPref(kind, value)}
                    className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left text-xs transition disabled:opacity-40 ${active ? "border-violet/60 bg-violet/10" : "border-line bg-black/20 hover:border-white/20"}`}>
                    <span><span className="font-medium text-cream">{o.name}</span><span className="block text-muted">{o.note}{!o.configured && " — add key in Settings"}</span></span>
                    <span className="text-right text-muted">{o.price != null && o.price > 0 ? `~${o.price}${o.unit === "second" ? "/s" : o.unit === "1k_chars" ? "/1k chars" : "/img"}` : o.price === 0 ? "free" : ""}{o.modes && <span className="block text-[10px]">{o.modes.join(" · ")}</span>}</span>
                  </button>
                );
              })}
            </div>
          </Card>
        ))}
      </div>
      {prov && (prov.image.selected === "local" || prov.video.selected === "local") && <div className="mt-4"><Notice tone="warn">
        {prov.video.selected === "local" ? "No AI video provider is configured, so live-action shots use camera moves over keyframes. Add a Runway (cheapest, $0.05/s image→video) or fal.ai key in Settings → Credentials for real generated footage. " : ""}
        {prov.image.selected === "local" ? "Keyframes use the free local generator (atmospheric placeholder art). Add Cloudflare Workers AI (free daily allowance), fal.ai, Replicate or OpenAI in Admin → Integrations for real images." : ""}</Notice></div>}

      <div className="mt-6 grid gap-4 lg:grid-cols-[1fr_340px]">
        <Card title="Prompt playground">
          <div className="space-y-3">
            <Field label="Prompt"><Textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} className="min-h-[100px]" /></Field>
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Visual style"><Select value={style} onChange={(e) => setStyle(e.target.value)}>{STYLES.map(([s]) => <option key={s}>{s}</option>)}</Select></Field>
              <Field label="Provider"><Select value={provider} onChange={(e) => setProvider(e.target.value)}>
                <option value="">Use selected ({prov?.image.selected})</option>
                {prov?.image.options.filter((o: any) => o.configured).map((o: any) => <option key={o.name} value={o.name}>{o.name}</option>)}
              </Select></Field>
            </div>
            <Button variant="primary" loading={busy} onClick={async () => {
              setBusy(true);
              try {
                setImg(await paid("/api/assets/generate-image", { prompt: `${prompt}. ${style}, vertical 9:16 composition, no text, no real people's likeness.`, style, provider: provider || null }));
              } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
            }}><Sparkles className="h-4 w-4" />Generate still</Button>
            <div className="grid grid-cols-2 gap-2 pt-2 md:grid-cols-5">
              {STYLES.map(([s, d]) => (
                <button key={s} onClick={() => setStyle(s)} className={`rounded-xl border p-2.5 text-left transition ${style === s ? "border-teal/50 bg-teal/[0.06]" : "border-line hover:border-white/20"}`}>
                  <div className="text-[11px] font-medium capitalize text-cream">{s}</div>
                  <div className="mt-1 text-[10px] leading-snug text-muted">{d}</div>
                </button>
              ))}
            </div>
          </div>
        </Card>
        <Card title="Result">
          {busy ? <Skeleton className="aspect-[9/16] w-full" /> : img ? (
            <div>
              <img src={img.url} alt="" className="aspect-[9/16] w-full rounded-xl object-cover" />
              <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]"><Badge>{img.provider}</Badge><Badge tone={img.is_placeholder ? "amber" : "teal"}>{img.is_placeholder ? "placeholder" : "generated"}</Badge><Badge>${img.cost_usd?.toFixed(3)}</Badge></div>
              <div className="mt-1 text-[11px] text-muted">Licence: {img.license}</div>
            </div>
          ) : <Empty title="No image yet" icon={<ImageIcon className="h-6 w-6" />}>Generated images are cached — the same prompt never costs twice.</Empty>}
        </Card>
      </div>

      <Card title="Storyboard" className="mt-4" action={
        <Select value={scriptId} onChange={(e) => setScriptId(e.target.value)} className="h-8 w-72 py-0 text-xs">
          <option value="">Choose a script…</option>
          {scripts?.map((s) => <option key={s.id} value={s.id}>{s.title} (v{s.version})</option>)}
        </Select>}>
        {scriptId ? <Storyboard scriptId={Number(scriptId)} /> : <Empty title="Pick a script" icon={<Images className="h-6 w-6" />}>Every narration line becomes 1–3 planned shots — AI video, camera moves over keyframes, or motion graphics — before anything is spent.</Empty>}
      </Card>
    </>
  );
}
