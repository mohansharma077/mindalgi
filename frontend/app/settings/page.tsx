"use client";

import { ShieldAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { AreaSeries } from "@/components/Charts";
import { Badge, Button, Card, Field, Input, Modal, Notice, PageHeader, Select, Skeleton, Tabs, Toggle, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";
import { useMe } from "@/lib/session";
import { useQueryParam } from "@/lib/useQuery";
import Link from "next/link";
import YourData from "@/components/YourData";

export default function SettingsPage() {
  const [tab, setTab] = useState("budget");
  const qTab = useQueryParam("tab");
  useEffect(() => { if (qTab) setTab(qTab); }, [qTab]);
  return (
    <>
      <PageHeader eyebrow="Configuration" title="Settings" subtitle="Your studio's budget, publishing rules, models and audit log." />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[
        { id: "budget", label: "Budget & costs" }, { id: "publishing", label: "Publishing & automation" },
        { id: "ai", label: "AI models & render" }, { id: "credits", label: "Plan & credits" }, { id: "credentials", label: "API keys" },
        { id: "audit", label: "Audit log" }, { id: "data", label: "Your data" },
      ]} /></div>
      {tab === "credentials" && <Credentials />}
      {tab === "budget" && <Budget />}
      {tab === "publishing" && <Publishing />}
      {tab === "ai" && <Models />}
      {tab === "credits" && <Card title="Plan & credits"><p className="text-sm text-soft">Your plan, credit wallet, usage history and cost estimates now live on the <Link href="/billing" className="text-teal underline">Plan & credits</Link> page.{" "}Platform admins set credit rates and plan allowances under <Link href="/admin" className="text-teal underline">Admin → Plans & pricing</Link>.</p></Card>}
      {tab === "audit" && <Audit />}
      {tab === "data" && <YourData />}
    </>
  );
}

function Credentials() {
  const { me } = useMe();
  return (
    <Card title="API keys & integrations">
      {me?.user.role === "ADMIN" ? (
        <p className="text-sm text-soft">Provider keys, payment and email settings are managed in <Link href="/admin?tab=integrations" className="text-teal underline">Admin → Integrations</Link>, where you can add, rotate, test and switch off each one. Saved values are encrypted and only ever shown masked.</p>
      ) : (
        <p className="text-sm text-soft">You don&apos;t need any API keys: the platform connects to AI, video and publishing providers for you, within your plan. Keys are managed by the platform admin and are never shown in the app.</p>
      )}
      <div className="mt-4"><Notice>Never paste your TikTok password anywhere. TikTok access uses TikTok&apos;s own sign-in from the TikTok Account page.</Notice></div>
    </Card>
  );
}

function useSetting(key: string) {
  const { data, reload } = useData<any>("/api/settings");
  const save = async (value: any) => {
    try { await api(`/api/settings/${key}`, { method: "PUT", body: { value } }); toast.ok("Saved"); reload(); } catch (e: any) { toast.error(e.message); }
  };
  return { all: data, value: data?.settings?.[key], save };
}

function Budget() {
  const { value: b, save } = useSetting("budget");
  const { data: c } = useData<any>("/api/costs");
  const [f, setF] = useState<any>(null);
  if (!b || !c) return <Skeleton className="h-80" />;
  const v = f || b;
  const num = (k: string, label: string, hint?: string) => <Field label={label} hint={hint}><Input type="number" step="0.01" min={0} value={v[k]} onChange={(e) => setF({ ...v, [k]: Number(e.target.value) })} /></Field>;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Limits">
        <div className="grid grid-cols-2 gap-3">
          {num("monthly_limit_usd", "Monthly limit ($)")}{num("daily_limit_usd", "Daily limit ($)")}
          {num("per_video_limit_usd", "Per-video limit ($)")}{num("require_confirmation_above_usd", "Ask me before any call above ($)")}
        </div>
        <div className="mt-4"><Toggle checked={v.allow_paid_calls} onChange={(x) => setF({ ...v, allow_paid_calls: x })} label="Allow paid API calls at all" /></div>
        <Button variant="primary" className="mt-4" onClick={() => save(v)}>Save limits</Button>
      </Card>
      <Card title="Spend">
        <div className="flex gap-8"><div><div className="text-2xl font-semibold">{fmt.usd(c.summary.month_usd)}</div><div className="text-xs text-muted">this month · {c.summary.calls_month} calls</div></div><div><div className="text-2xl font-semibold">{fmt.usd(c.summary.today_usd)}</div><div className="text-xs text-muted">today</div></div></div>
        <div className="mt-3"><AreaSeries data={c.summary.daily} x="date" y="usd" height={150} fmt={(x) => `$${x.toFixed(2)}`} /></div>
        <div className="mt-2 flex flex-wrap gap-1.5">{Object.entries(c.summary.by_provider).map(([k, x]: any) => <Badge key={k}>{k}: {fmt.usd(x, 3)}</Badge>)}</div>
      </Card>
      <Card title="Recent API usage" className="lg:col-span-2" pad={false}>
        <div className="max-h-96 overflow-y-auto px-5 pb-4">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-[10px] uppercase tracking-wider text-muted">{["When", "Provider", "Model", "Operation", "Units", "Cost", ""].map((h) => <th key={h} className="pb-2 pr-3">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-line">
              {c.recent.map((r: any) => (
                <tr key={r.id}><td className="py-1.5 pr-3 text-muted">{fmt.ago(r.at)}</td><td className="pr-3">{r.provider}</td><td className="pr-3 text-muted">{r.model}</td><td className="pr-3">{r.operation}</td>
                  <td className="pr-3 text-muted">{Math.round(r.input_units)}/{Math.round(r.output_units)} {r.unit_type}</td><td className="pr-3">{fmt.usd(r.cost_usd, 4)}</td>
                  <td>{!r.success ? <Badge tone="rose">failed</Badge> : r.cached ? <Badge tone="teal">cache hit</Badge> : null}</td></tr>
              ))}
            </tbody>
          </table>
          {!c.recent.length && <div className="py-6 text-center text-muted">No API calls yet.</div>}
        </div>
      </Card>
    </div>
  );
}

function Publishing() {
  const { value: p, save } = useSetting("publishing");
  const [f, setF] = useState<any>(null);
  const [ack, setAck] = useState(false);
  const [askAuto, setAskAuto] = useState(false);
  if (!p) return <Skeleton className="h-80" />;
  const v = f || p;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Cadence">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Target videos per day"><Input type="number" min={1} max={6} value={v.videos_per_day_target} onChange={(e) => setF({ ...v, videos_per_day_target: Number(e.target.value) })} /></Field>
          <Field label="Hard cap per day" hint="The scheduler never exceeds this."><Input type="number" min={1} max={6} value={v.max_videos_per_day} onChange={(e) => setF({ ...v, max_videos_per_day: Number(e.target.value) })} /></Field>
          <Field label="Fallback posting hours (UTC)" hint="Used until you have enough data."><Input value={v.fallback_posting_hours.join(",")} onChange={(e) => setF({ ...v, fallback_posting_hours: e.target.value.split(",").map((x) => Number(x.trim())).filter((x) => !isNaN(x)) })} /></Field>
          <Field label="Default method"><Select value={v.default_mode} onChange={(e) => setF({ ...v, default_mode: e.target.value })}><option value="draft">Inbox draft</option><option value="direct">Direct post</option><option value="manual">Manual</option></Select></Field>
          <Field label="Default visibility (direct post)"><Select value={v.default_privacy} onChange={(e) => setF({ ...v, default_privacy: e.target.value })}>{["SELF_ONLY", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "PUBLIC_TO_EVERYONE"].map((x) => <option key={x}>{x}</option>)}</Select></Field>
        </div>
        <div className="mt-3"><Toggle checked={v.ai_disclosure_default} onChange={(x) => setF({ ...v, ai_disclosure_default: x })} label="Label AI-generated content by default" /></div>
        <Button variant="primary" className="mt-4" onClick={() => { const { auto_publish_enabled, ...rest } = v; save(rest); }}>Save</Button>
      </Card>
      <Card title={<span className="flex items-center gap-2"><ShieldAlert className="h-4 w-4 text-amber" />Approval & automatic publishing</span>}>
        <div className="space-y-3 text-sm">
          <div className="flex items-center justify-between"><span>Require my approval for every post</span><Badge tone={p.require_approval ? "teal" : "amber"}>{p.require_approval ? "on" : "off"}</Badge></div>
          <div className="flex items-center justify-between"><span>Automatic publishing</span><Badge tone={p.auto_publish_enabled ? "amber" : "gray"}>{p.auto_publish_enabled ? `on since ${fmt.date(p.auto_publish_acknowledged_at)}` : "off"}</Badge></div>
          {p.auto_publish_enabled || !p.require_approval ? (
            <Button onClick={() => save({ auto_publish_enabled: false, require_approval: true })}>Turn approvals back on</Button>
          ) : <Button variant="danger" onClick={() => setAskAuto(true)}>Enable automatic publishing…</Button>}
          <p className="text-xs text-muted">Off by default. When enabled, newly queued videos are approved automatically and published at their scheduled time — still within your daily cap and budget.</p>
        </div>
      </Card>
      <Modal open={askAuto} onClose={() => setAskAuto(false)} title="Enable automatic publishing?">
        <p className="text-sm text-soft">Videos you queue will be posted to TikTok without asking you first. You remain responsible for every post’s accuracy, licensing and compliance with TikTok’s Community Guidelines.</p>
        <label className="mt-4 flex gap-2 text-sm"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="accent-[#ff5c7a]" />I understand and authorise automatic publishing.</label>
        <div className="mt-4 flex justify-end gap-2"><Button variant="ghost" onClick={() => setAskAuto(false)}>Cancel</Button>
          <Button variant="danger" disabled={!ack} onClick={async () => { await save({ auto_publish_enabled: true, require_approval: false, acknowledge_auto_publish: true }); setAskAuto(false); }}>Enable</Button></div>
      </Modal>
    </div>
  );
}

function Models() {
  const { all, value: m, save } = useSetting("models");
  const [f, setF] = useState<any>(null);
  const [r, setR] = useState<any>(null);
  if (!m || !all) return <Skeleton className="h-60" />;
  const v = f || m;
  const rv = r || all.settings.render;
  const models = Object.keys(all.llm_prices);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Claude models">
        <div className="space-y-3">
          <div className="flex items-start justify-between gap-4 rounded-xl border border-line p-3">
            <div>
              <div className="text-sm text-cream">AI generation</div>
              <div className="text-xs text-muted">Off = offline mode: ideas from the curated bank, scripts from templates, no Claude API calls or cost. Your key stays saved.</div>
            </div>
            <Toggle checked={v.ai_enabled !== false} onChange={(on: boolean) => { const nv = { ...v, ai_enabled: on }; setF(nv); save(nv); }} />
          </div>
          <Field label="Premium (ideas, scripts, strategy)"><Select value={v.premium} onChange={(e) => setF({ ...v, premium: e.target.value })}>{models.map((x) => <option key={x} value={x}>{x} — ${all.llm_prices[x][0]}/${all.llm_prices[x][1]} per M tokens</option>)}</Select></Field>
          <Field label="Premium effort"><Select value={v.premium_effort} onChange={(e) => setF({ ...v, premium_effort: e.target.value })}>{["low", "medium", "high", "xhigh"].map((x) => <option key={x}>{x}</option>)}</Select></Field>
          <Field label="Cheap (comment triage, small tasks)"><Select value={v.cheap} onChange={(e) => setF({ ...v, cheap: e.target.value })}>{models.map((x) => <option key={x} value={x}>{x}</option>)}</Select></Field>
          <Button variant="primary" onClick={() => save(v)}>Save models</Button>
        </div>
      </Card>
      <Card title="Render defaults">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Quality (CRF, lower = better)"><Input type="number" min={16} max={30} value={rv.crf} onChange={(e) => setR({ ...rv, crf: Number(e.target.value) })} /></Field>
          <Field label="Encoder preset"><Select value={rv.preset} onChange={(e) => setR({ ...rv, preset: e.target.value })}>{["veryfast", "fast", "medium", "slow"].map((x) => <option key={x}>{x}</option>)}</Select></Field>
          <Field label="Music volume (0–1)"><Input type="number" step="0.01" min={0} max={1} value={rv.music_volume} onChange={(e) => setR({ ...rv, music_volume: Number(e.target.value) })} /></Field>
          <Field label="Default fps"><Select value={rv.fps} onChange={(e) => setR({ ...rv, fps: Number(e.target.value) })}>{[24, 30, 60].map((x) => <option key={x} value={x}>{x}</option>)}</Select></Field>
        </div>
        <Button variant="primary" className="mt-4" onClick={async () => { await api("/api/settings/render", { method: "PUT", body: { value: rv } }); toast.ok("Saved"); }}>Save render defaults</Button>
      </Card>
    </div>
  );
}

function Audit() {
  const { data } = useData<any[]>("/api/audit?limit=200");
  if (!data) return <Skeleton className="h-80" />;
  return (
    <Card pad={false}>
      <div className="divide-y divide-line">
        {data.map((a) => (
          <div key={a.id} className="flex flex-wrap items-center gap-3 px-5 py-2 text-xs">
            <span className="w-28 text-muted">{fmt.ago(a.at)}</span><Badge tone={a.actor === "user" ? "violet" : "gray"}>{a.actor}</Badge>
            <span className="font-medium text-soft">{a.action}</span><span className="text-muted">{a.entity}{a.entity_id ? ` #${a.entity_id}` : ""}</span>
            {a.details && <code className="truncate text-[10px] text-muted">{JSON.stringify(a.details)}</code>}
          </div>
        ))}
        {!data.length && <div className="p-6 text-center text-sm text-muted">No activity yet.</div>}
      </div>
    </Card>
  );
}
