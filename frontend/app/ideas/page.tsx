"use client";

import { Check, Lightbulb, MessageCircle, PenLine, Plus, Search, Share2, Shuffle, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, Bar, Button, Card, Empty, Field, Input, Modal, Notice, PageHeader, ScoreRing, Select, Skeleton, StatusBadge, Tabs, Textarea, toast } from "@/components/ui";
import { api, paid, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

const STATUSES = ["discovered", "researching", "approved", "in_production", "ready_to_publish", "published", "performing", "rejected"];
const DIM_LABEL: Record<string, string> = {
  audience_demand: "Audience demand", novelty: "Novelty", hook_potential: "Hook potential", emotional_impact: "Emotional impact",
  visual_potential: "Visual potential", competition: "Competition (lower is better)", shareability: "Shareability", production_feasibility: "Production feasibility",
};

export default function Ideas() {
  const router = useRouter();
  const [status, setStatus] = useState("discovered,researching,approved");
  const [q, setQ] = useState("");
  const { data, loading, reload } = useData<any>(`/api/ideas?status=${status}&q=${encodeURIComponent(q)}`);
  const [openId, setOpenId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const qid = useQueryParam("id");
  useEffect(() => { if (qid) setOpenId(Number(qid)); }, [qid]);

  const counts = data?.counts || {};
  const tabs = [
    { id: "discovered,researching,approved", label: `Active (${(counts.discovered || 0) + (counts.researching || 0) + (counts.approved || 0)})` },
    ...STATUSES.map((s) => ({ id: s, label: `${s.replaceAll("_", " ")} (${counts[s] || 0})` })),
  ];

  return (
    <>
      <PageHeader eyebrow="Viral idea generator" title="Viral Ideas"
        subtitle="Every idea is scored on eight dimensions. Scores are estimates and say so — they are a prioritisation aid, not a virality promise."
        actions={<>
          <Button onClick={() => setCreating(true)}><Plus className="h-4 w-4" />Add my own idea</Button>
          <Button variant="primary" onClick={() => router.push("/discover")}><Lightbulb className="h-4 w-4" />Generate more</Button>
        </>} />
      <div className="mb-4 flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="overflow-x-auto"><Tabs value={status} onChange={setStatus} tabs={tabs} /></div>
        <div className="relative w-full md:w-64"><Search className="absolute left-3 top-2.5 h-4 w-4 text-muted" /><Input placeholder="Search titles…" value={q} onChange={(e) => setQ(e.target.value)} className="pl-9" /></div>
      </div>

      {loading ? <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-48" />)}</div> :
        !data?.items?.length ? <Empty title="No ideas in this view" icon={<Lightbulb className="h-6 w-6" />} action={<Button onClick={() => router.push("/discover")}>Run research</Button>}>Run a research cycle to generate a fresh batch of ideas.</Empty> : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {data.items.map((i: any) => (
              <button key={i.id} onClick={() => setOpenId(i.id)} className="glass group rounded-2xl p-4 text-left transition hover:-translate-y-0.5 hover:border-violet/30 animate-fade-in">
                <div className="flex items-start gap-3">
                  <ScoreRing score={i.opportunity_score} />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium leading-snug group-hover:text-cream">{i.title}</div>
                    <div className="mt-1 flex flex-wrap gap-1.5"><StatusBadge status={i.status} /><Badge>{i.territory || "—"}</Badge><Badge tone={i.trend_type === "trending" ? "amber" : "gray"}>{i.trend_type}</Badge></div>
                  </div>
                </div>
                <p className="mt-3 line-clamp-2 text-[13px] italic text-soft">“{i.hook}”</p>
                <div className="mt-3 flex items-center justify-between text-[11px] text-muted">
                  <span>{i.est_duration_s}s · {i.visual_style}</span>
                  <span>{i.generated_by}</span>
                </div>
              </button>
            ))}
          </div>
        )}
      {openId && <IdeaDetail id={openId} onClose={() => { setOpenId(null); reload(); }} />}
      <NewIdea open={creating} onClose={() => { setCreating(false); reload(); }} />
    </>
  );
}

function IdeaDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const router = useRouter();
  const { data: i, reload } = useData<any>(`/api/ideas/${id}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [approach, setApproach] = useState<string>("");

  const act = async (name: string, fn: () => Promise<any>) => {
    setBusy(name);
    try { await fn(); await reload(); } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  if (!i) return <Modal open onClose={onClose} title="Loading…" wide><Skeleton className="h-64" /></Modal>;
  return (
    <Modal open onClose={onClose} title={i.title} wide>
      <div className="grid gap-6 md:grid-cols-[1fr_280px]">
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap gap-2"><StatusBadge status={i.status} /><Badge>{i.territory}</Badge><Badge tone="violet">{i.visual_style}</Badge><Badge>{i.est_duration_s}s</Badge></div>
          <Block label="Opening hook (first 1–2s)"><span className="font-serif text-xl italic text-cream">“{i.hook}”</span></Block>
          <Block label="Concept">{i.concept}</Block>
          <Block label="Storyline">{i.storyline}</Block>
          <div className="grid gap-4 md:grid-cols-2">
            <Block label="Target audience">{i.target_audience}</Block>
            <Block label="Emotional trigger">{i.emotional_trigger}</Block>
            <Block label="Ending / payoff">{i.payoff}</Block>
            <Block label="Visual direction">{i.visual_direction}</Block>
            <Block label={<><MessageCircle className="mr-1 inline h-3 w-3" />Comment opportunity</>}>{i.comment_opportunity}</Block>
            <Block label={<><Share2 className="mr-1 inline h-3 w-3" />Why people share it</>}>{i.share_reason}</Block>
          </div>
          <Block label="Originality assessment">{i.originality}</Block>
          {i.source_signals?.length > 0 && <Block label="Inspired by signal">{i.source_signals.join(", ")}</Block>}

          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-semibold text-soft">Creative approaches</span>
              <Button size="sm" variant="ghost" loading={busy === "ap"} onClick={() => act("ap", () => paid(`/api/ideas/${id}/approaches`, {}))}><Shuffle className="h-3.5 w-3.5" />{i.approaches?.length ? "Regenerate" : "Generate 3"}</Button>
            </div>
            <div className="grid gap-2 md:grid-cols-3">
              {(i.approaches || []).map((a: any, k: number) => (
                <button key={k} onClick={() => setApproach(String(k))} className={`rounded-xl border p-3 text-left text-xs transition ${approach === String(k) ? "border-violet/60 bg-violet/10" : "border-line bg-black/20 hover:border-white/20"}`}>
                  <div className="font-medium text-cream">{a.name}</div>
                  <div className="mt-1 text-teal">{a.visual_style}</div>
                  <div className="mt-1.5 text-muted">{a.structure}</div>
                </button>
              ))}
            </div>
          </div>
          {i.scripts?.length > 0 && (
            <Block label="Scripts">
              <div className="flex flex-wrap gap-2">{i.scripts.map((s: any) => <Button key={s.id} size="sm" onClick={() => router.push(`/scripts?id=${s.id}`)}>v{s.version} · {s.duration_s}s</Button>)}</div>
            </Block>
          )}
        </div>

        <aside className="space-y-4">
          <div className="rounded-2xl border border-line bg-black/20 p-4">
            <div className="flex items-center gap-3"><ScoreRing score={i.opportunity_score} size={56} /><div><div className="text-xs text-muted">Opportunity score</div><div className="text-[11px] text-muted">{i.score_notes?.all}</div></div></div>
            <div className="mt-4 space-y-2.5">
              {Object.entries(DIM_LABEL).map(([k, label]) => (
                <div key={k}>
                  <div className="mb-1 flex justify-between text-[11px]"><span className="text-muted">{label}</span><span>{i.scores?.[k] ?? "—"}</span></div>
                  <Bar value={i.scores?.[k] ?? 0} tone={k === "competition" ? "amber" : "violet"} />
                </div>
              ))}
            </div>
          </div>
          <div className="space-y-2">
            <Field label="Approach for the script">
              <Select value={approach} onChange={(e) => setApproach(e.target.value)}>
                <option value="">Best judgement</option>
                {(i.approaches || []).map((a: any, k: number) => <option key={k} value={k}>{a.name}</option>)}
              </Select>
            </Field>
            <Button variant="primary" className="w-full" loading={busy === "script"} onClick={() => act("script", async () => {
              const s = await paid(`/api/ideas/${id}/scripts`, { approach_index: approach === "" ? null : Number(approach) });
              toast.ok("Script written");
              router.push(`/scripts?id=${s.id}`);
            })}><PenLine className="h-4 w-4" />Write script</Button>
            {i.status !== "approved" && <Button className="w-full" onClick={() => act("ok", () => api(`/api/ideas/${id}`, { method: "PATCH", body: { status: "approved" } }))}><Check className="h-4 w-4" />Approve idea</Button>}
            {i.status !== "rejected" && <Button variant="danger" className="w-full" onClick={() => setRejecting(true)}><X className="h-4 w-4" />Reject</Button>}
            {rejecting && (
              <div className="space-y-2">
                <Textarea placeholder="Why? (helps the generator avoid this next time)" value={reason} onChange={(e) => setReason(e.target.value)} />
                <Button size="sm" variant="danger" onClick={() => act("rej", () => api(`/api/ideas/${id}`, { method: "PATCH", body: { status: "rejected", rejection_reason: reason } })).then(() => setRejecting(false))}>Confirm reject</Button>
              </div>
            )}
          </div>
          <Notice>Check TikTok search for near-identical videos before producing. Originality is a creative choice, not something an API can guarantee.</Notice>
        </aside>
      </div>
    </Modal>
  );
}

function Block({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return <div><div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">{label}</div><div className="leading-relaxed text-soft">{children}</div></div>;
}

function NewIdea({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [f, setF] = useState({ title: "", hook: "", concept: "", payoff: "", territory: "", est_duration_s: 45, comment_opportunity: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: k === "est_duration_s" ? Number(e.target.value) : e.target.value });
  return (
    <Modal open={open} onClose={onClose} title="Add your own idea">
      <div className="space-y-3">
        <Field label="Title"><Input value={f.title} onChange={set("title")} /></Field>
        <Field label="Opening hook"><Input value={f.hook} onChange={set("hook")} /></Field>
        <Field label="Concept"><Textarea value={f.concept} onChange={set("concept")} /></Field>
        <Field label="Payoff"><Input value={f.payoff} onChange={set("payoff")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Territory"><Input value={f.territory} onChange={set("territory")} /></Field>
          <Field label="Duration (s)"><Input type="number" min={15} max={90} value={f.est_duration_s} onChange={set("est_duration_s")} /></Field>
        </div>
        <Field label="Comment question"><Input value={f.comment_opportunity} onChange={set("comment_opportunity")} /></Field>
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={f.title.length < 3} onClick={async () => {
            setBusy(true);
            try { await api("/api/ideas", { body: f }); toast.ok("Idea added"); onClose(); } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
          }}>Add idea</Button>
        </div>
      </div>
    </Modal>
  );
}
