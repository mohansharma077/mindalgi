"use client";

import { Brain, MessageSquare, Plus, Sparkles, Wand2 } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, Empty, Field, Input, Notice, PageHeader, Select, Skeleton, Tabs, Textarea, Toggle, toast } from "@/components/ui";
import { api, fmt, paid, useData } from "@/lib/api";

export default function Strategy() {
  const [tab, setTab] = useState("strategy");
  return (
    <>
      <PageHeader eyebrow="Self-improving strategy" title="AI Strategy"
        subtitle="Learns from your real performance — not generic viral advice. Lessons feed straight back into idea generation and scriptwriting." />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[{ id: "strategy", label: "Strategy & lessons" }, { id: "brand", label: "Brand identity" }, { id: "community", label: "Community" }]} /></div>
      {tab === "strategy" && <Lessons />}
      {tab === "brand" && <Brand />}
      {tab === "community" && <Community />}
    </>
  );
}

function Lessons() {
  const { data, reload } = useData<any>("/api/strategy");
  const [busy, setBusy] = useState(false);
  const [insight, setInsight] = useState("");
  if (!data) return <Skeleton className="h-80" />;
  const run = async (use_ai: boolean) => {
    setBusy(true);
    try {
      const r = await paid("/api/strategy/refresh", { use_ai });
      if (r.status === "insufficient_data") toast.info(r.note); else toast.ok(`${r.created} new lesson(s)`);
      reload();
    } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
      <Card title="Strategy database" action={<div className="flex gap-2"><Button size="sm" loading={busy} onClick={() => run(false)}><Wand2 className="h-3.5 w-3.5" />Analyse data</Button><Button size="sm" variant="primary" loading={busy} onClick={() => run(true)}><Sparkles className="h-3.5 w-3.5" />Analyse + Claude synthesis</Button></div>}>
        {data.brand.current_strategy && <div className="mb-4 rounded-xl border border-violet/20 bg-violet/[0.06] p-4"><div className="text-[11px] font-semibold uppercase tracking-wider text-[#b9a8ff]">Current strategy</div><p className="mt-1 font-serif text-lg italic">{data.brand.current_strategy}</p>
          {data.brand.follow_up_ideas?.length > 0 && <div className="mt-2 text-xs text-soft">Follow-ups: {data.brand.follow_up_ideas.join(" · ")}</div>}</div>}
        {!data.lessons.length ? <Empty title="No lessons yet" icon={<Brain className="h-6 w-6" />}>Lessons are created from your own metrics after at least 3 published videos have data. You can also add your own observations.</Empty> : (
          <div className="space-y-2">
            {data.lessons.map((l: any) => (
              <div key={l.id} className={`flex items-start gap-3 rounded-xl border border-line p-3 ${l.active ? "bg-black/20" : "opacity-50"}`}>
                <div className="flex-1 text-sm">
                  <div className="mb-1 flex flex-wrap gap-1.5"><Badge tone="violet">{l.category}</Badge><Badge tone={l.confidence === "high" ? "teal" : l.confidence === "medium" ? "amber" : "gray"}>{l.confidence} confidence</Badge><Badge>n={l.sample_size}</Badge><Badge>{l.source}</Badge><span className="text-[10px] text-muted">{fmt.ago(l.created_at)}</span></div>
                  <div className="text-soft">{l.insight}</div>
                </div>
                <Toggle checked={l.active} onChange={async (v) => { await api(`/api/strategy/lessons/${l.id}`, { method: "PATCH", body: { active: v } }); reload(); }} />
              </div>
            ))}
          </div>
        )}
      </Card>
      <div className="space-y-4">
        <Card title="Add your own lesson">
          <Textarea value={insight} onChange={(e) => setInsight(e.target.value)} placeholder="e.g. My audience loves interactive tests at the start" />
          <Button className="mt-2 w-full" disabled={insight.length < 5} onClick={async () => { await api("/api/strategy/lessons", { body: { insight, category: "audience" } }); setInsight(""); reload(); }}><Plus className="h-4 w-4" />Add</Button>
        </Card>
        <Card title="How the loop works">
          <ol className="list-decimal space-y-1.5 pl-4 text-xs leading-relaxed text-muted">
            <li>Metrics sync from TikTok (or you enter them from Studio).</li>
            <li>Each video is compared with your median.</li>
            <li>Topics, visual styles, durations and edit styles that beat or miss the baseline become lessons, with sample sizes.</li>
            <li>Outliers trigger follow-up suggestions; low completion triggers structure fixes.</li>
            <li>Active lessons are injected into every new idea and script prompt.</li>
          </ol>
        </Card>
      </div>
    </div>
  );
}

function Brand() {
  const { data, reload } = useData<any>("/api/settings");
  const [b, setB] = useState<any>(null);
  if (!data) return <Skeleton className="h-80" />;
  const brand = b || data.settings.brand;
  const set = (k: string, v: any) => setB({ ...brand, [k]: v });
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Identity">
        <div className="space-y-3">
          <Field label="Brand name"><Input value={brand.name} onChange={(e) => set("name", e.target.value)} /></Field>
          <Field label="Handle idea"><Input value={brand.handle_idea} onChange={(e) => set("handle_idea", e.target.value)} /></Field>
          <Field label="Positioning"><Textarea value={brand.positioning} onChange={(e) => set("positioning", e.target.value)} /></Field>
          <Field label="Narrator voice"><Textarea value={brand.voice} onChange={(e) => set("voice", e.target.value)} /></Field>
          <Field label="Content pillars (comma separated)"><Input value={brand.pillars.join(", ")} onChange={(e) => set("pillars", e.target.value.split(",").map((x: string) => x.trim()).filter(Boolean))} /></Field>
          <Button variant="primary" onClick={async () => { await api("/api/settings/brand", { method: "PUT", body: { value: brand } }); toast.ok("Brand saved"); reload(); }}>Save brand</Button>
        </div>
      </Card>
      <Card title="Visual language">
        <div className="flex gap-2">{brand.visual_language.palette.map((c: string) => <div key={c} className="flex-1"><div className="h-16 rounded-xl ring-1 ring-white/10" style={{ background: c }} /><div className="mt-1 text-center text-[10px] text-muted">{c}</div></div>)}</div>
        <div className="mt-4 space-y-3 text-sm">
          <div><div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Look</div><div className="text-soft">{brand.visual_language.look}</div></div>
          <div><div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Typography</div><div className="text-soft">{brand.visual_language.typography}</div></div>
          <div><div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Signature</div><div className="text-soft">{brand.visual_language.signature}</div></div>
        </div>
        <div className="mt-5 rounded-2xl border border-line bg-ink p-6 text-center">
          <div className="text-2xl font-black uppercase tracking-tight">Your brain deletes</div>
          <div className="text-2xl font-black uppercase tracking-tight text-teal">part of every second</div>
          <div className="mt-6 font-serif text-xl italic text-cream/90">Did you notice the gap?</div>
        </div>
      </Card>
    </div>
  );
}

function Community() {
  const [cat, setCat] = useState("");
  const { data, reload } = useData<any>(`/api/comments${cat ? `?category=${cat}` : ""}`);
  const { data: pubs } = useData<any[]>("/api/publications?status=published,sent_to_drafts");
  const [text, setText] = useState("");
  const [pub, setPub] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
      <div className="space-y-4">
        <Card title="Import comments">
          <Notice>TikTok’s public APIs don’t let apps read comments, so paste them here (one per line, optionally “name: comment”).</Notice>
          <div className="mt-3 space-y-2">
            <Select value={pub} onChange={(e) => setPub(e.target.value)}><option value="">Not linked to a video</option>{pubs?.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}</Select>
            <Textarea value={text} onChange={(e) => setText(e.target.value)} className="min-h-[140px]" placeholder={"alex: wait how does this work??\nsam: do one about dreams next"} />
            <Button className="w-full" disabled={!text.trim()} onClick={async () => { const r = await api("/api/comments/import", { body: { text, publication_id: pub ? Number(pub) : null } }); toast.ok(`Imported ${r.imported}`); setText(""); reload(); }}>Import</Button>
            <Button variant="primary" className="w-full" loading={busy} onClick={async () => { setBusy(true); try { const r = await paid("/api/comments/analyse", {}); toast.ok(`Analysed (${r.by || r.status})`); reload(); } catch (e: any) { toast.error(e.message); } finally { setBusy(false); } }}><Sparkles className="h-4 w-4" />Categorise & draft replies</Button>
          </div>
        </Card>
        <Card title="Categories">
          <div className="flex flex-wrap gap-1.5">
            <button onClick={() => setCat("")}><Badge tone={!cat ? "violet" : "gray"}>all</Badge></button>
            {Object.entries(data?.counts || {}).map(([k, n]: any) => <button key={k} onClick={() => setCat(k)}><Badge tone={cat === k ? "violet" : "gray"}>{k} ({n})</Badge></button>)}
          </div>
        </Card>
      </div>
      <Card title="Comments">
        {!data?.items?.length ? <Empty title="No comments imported" icon={<MessageSquare className="h-6 w-6" />} /> : (
          <div className="space-y-2">
            {data.items.map((c: any) => (
              <div key={c.id} className={`rounded-xl border border-line p-3 text-sm ${c.is_spam ? "opacity-50" : "bg-black/20"}`}>
                <div className="flex items-center gap-2"><span className="text-xs font-medium text-soft">{c.author || "anonymous"}</span><Badge tone={c.category === "question" ? "amber" : c.category === "spam" ? "rose" : c.category === "suggestion" ? "teal" : "gray"}>{c.category}</Badge></div>
                <div className="mt-1 text-cream/90">{c.text}</div>
                {c.content_idea && <div className="mt-1.5 text-xs text-teal">💡 {c.content_idea}</div>}
                {c.suggested_reply && (
                  <div className="mt-2 flex items-start gap-2 rounded-lg bg-violet/[0.06] p-2 text-xs">
                    <span className="flex-1 text-[#cfc5ff]">↳ {c.suggested_reply}</span>
                    <Button size="sm" variant="ghost" onClick={() => { navigator.clipboard.writeText(c.suggested_reply); toast.ok("Reply copied — post it in TikTok"); api(`/api/comments/${c.id}`, { method: "PATCH", body: { reply_status: "posted_manually" } }).then(reload); }}>Copy</Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
        <p className="mt-3 text-[11px] text-muted">Replies are suggestions only — you post them yourself. ViralMind never generates fake engagement.</p>
      </Card>
    </div>
  );
}
