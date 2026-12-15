"use client";

import { Activity, AlertTriangle, CheckCircle2, Coins, CreditCard, KeyRound, PlugZap, PoundSterling, RefreshCw, Shield, Trash2, TrendingUp, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Field, Input, Modal, Notice, PageHeader, Skeleton, Stat, Tabs, Toggle, toast } from "@/components/ui";
import { api, fmt, gbp, useData } from "@/lib/api";
import { useMe } from "@/lib/session";
import { useQueryParam } from "@/lib/useQuery";
import AdminClipping from "@/modules/clipping/AdminClipping";

export default function AdminPage() {
  const { me } = useMe();
  const [tab, setTab] = useState("overview");
  const qTab = useQueryParam("tab");
  useEffect(() => { if (qTab) setTab(qTab); }, [qTab]);
  if (me && me.user.role !== "ADMIN") return <><PageHeader title="Admin" /><Notice tone="error">Platform admins only.</Notice></>;
  return (
    <>
      <PageHeader eyebrow="Platform" title="Admin" subtitle="Plans, pricing, credit allowances, customers, payments and provider costs." />
      <div className="mb-4"><Tabs value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" }, { id: "plans", label: "Plans & pricing" }, { id: "users", label: "Customers" }, { id: "integrations", label: "Integrations" },
        { id: "clipping", label: "AI Clipper" }, { id: "payments", label: "Payments" }, { id: "usage", label: "Usage costs" }, { id: "events", label: "Stripe events" },
        { id: "activity", label: "Activity log" },
      ]} /></div>
      {tab === "overview" && <Overview />}
      {tab === "plans" && <PlansAdmin />}
      {tab === "users" && <UsersAdmin />}
      {tab === "payments" && <PaymentsAdmin />}
      {tab === "usage" && <UsageAdmin />}
      {tab === "events" && <EventsAdmin />}
      {tab === "activity" && <ActivityAdmin />}
      {tab === "integrations" && <IntegrationsAdmin />}
      {tab === "clipping" && <AdminClipping />}
    </>
  );
}

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);

function Overview() {
  const { data: o, reload } = useData<any>("/api/admin/overview");
  const [syncing, setSyncing] = useState(false);
  if (!o) return <Skeleton className="h-80" />;
  const sync = async () => {
    setSyncing(true);
    try {
      const r = await api<any>("/api/admin/stripe/sync", { method: "POST" });
      const n = (r.prices_created || []).length;
      toast.ok(`Stripe catalogue synced (${n} new price${n === 1 ? "" : "s"})`);
      reload();
    } catch (e: any) { toast.error(e.message); } finally { setSyncing(false); }
  };
  const s = o.stripe;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 md:grid-cols-4">
        <Stat label="MRR (incl. VAT)" value={gbp(o.mrr_pence)} hint={`${gbp(o.mrr_net_pence)} net of VAT`} icon={<TrendingUp className="h-4 w-4" />} accent="teal" />
        <Stat label="Revenue, 30 days" value={gbp(o.revenue_30d_pence)} hint={`${gbp(o.revenue_30d_net_pence)} net of VAT`} icon={<PoundSterling className="h-4 w-4" />} accent="violet" />
        <Stat label="AI provider cost, 30 days" value={`$${o.provider_cost_30d_usd.toFixed(2)}`} hint={`≈ ${gbp(o.provider_cost_30d_pence)} · margin ${pct(o.gross_margin_30d)}`} icon={<Coins className="h-4 w-4" />} accent="amber" />
        <Stat label="Paying workspaces" value={o.paying_workspaces} hint={`${o.workspaces} workspaces${o.workspaces_suspended ? ` (+${o.workspaces_suspended} suspended)` : ""} · ${o.past_due} past due · ${o.cancelling} cancelling`} icon={<CreditCard className="h-4 w-4" />} />
      </div>
      <div className="grid gap-4 md:grid-cols-4">
        <Stat label="Registered users" value={o.users} hint={`${o.users_active} active · ${o.users_disabled} disabled · ${o.admins} admin${o.admins === 1 ? "" : "s"} · ${o.new_users_30d} new in 30 days${o.users_deleted ? ` · ${o.users_deleted} deleted` : ""}`} icon={<Users className="h-4 w-4" />} />
        <Stat label="Subscriptions" value={`${o.subscriptions.active} active`} hint={`${o.subscriptions.past_due} past due · ${o.subscriptions.canceled} cancelled · ${o.subscriptions.free} on Free`} icon={<CreditCard className="h-4 w-4" />} accent="teal" />
        <Stat label="Credits consumed" value={Math.round(o.credits_used_all_time).toLocaleString()} hint="all time, net of refunds" icon={<Coins className="h-4 w-4" />} accent="violet" />
        <Stat label="Jobs" value={`${o.system.jobs.running} running`} hint={`${o.system.jobs.queued} queued · ${o.system.jobs_failed_24h} failed in 24h · worker ${o.system.worker_running ? "on" : "OFF"}`} icon={<Activity className="h-4 w-4" />} accent={o.system.worker_running && !o.system.jobs_failed_24h ? undefined : "amber"} />
      </div>
      <Card title="AI generation, last 30 days">
        <div className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
          {([["Videos rendered", o.generation_30d.videos_rendered], ["Video renders failed", o.generation_30d.videos_failed],
             ["Clips rendered", o.generation_30d.clips_rendered], ["AI video seconds (real calls)", o.generation_30d.ai_video_seconds],
             ["AI video calls", o.generation_30d.ai_video_calls], ["Image generations", o.generation_30d.image_calls],
             ["Voiceovers", o.generation_30d.voice_calls], ["LLM calls", o.generation_30d.llm_calls],
             ["Clip analyses", o.generation_30d.clip_analyses], ["Posts scheduled", o.generation_30d.publications],
             ["Posts published", o.generation_30d.published],
             ["Database size", o.system.database_mb == null ? "—" : `${o.system.database_mb} MB`]] as [string, any][]).map(([k, v]) => (
            <div key={k} className="flex justify-between border-b border-line/60 pb-1.5"><span className="text-soft">{k}</span><span className="font-semibold text-cream">{typeof v === "number" ? v.toLocaleString() : v}</span></div>
          ))}
        </div>
        {o.system.webhook_errors_24h > 0 && <div className="mt-3"><Notice tone="error">{o.system.webhook_errors_24h} Stripe webhook error(s) in the last 24 hours. Check Stripe events.</Notice></div>}
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Stripe" action={<Button size="sm" loading={syncing} disabled={!s.configured} onClick={sync}><RefreshCw className="h-3.5 w-3.5" />Sync plans to Stripe</Button>}>
          <ul className="space-y-2 text-sm">
            <Check ok={s.configured} label={s.configured ? `Secret key set (${s.mode} mode)` : "No STRIPE_SECRET_KEY"} />
            <Check ok={s.webhook_secret} label={s.webhook_secret ? "Webhook signing secret set" : "No STRIPE_WEBHOOK_SECRET — payments can't be confirmed"} />
            <Check ok={s.plans_synced} label={s.plans_synced ? "Plans and packs have Stripe prices" : "Plans or packs not synced to Stripe yet"} />
            <Check ok={!!s.last_event} label={s.last_event ? `Last webhook: ${s.last_event.type} (${s.last_event.status}) ${fmt.ago(s.last_event.at)}` : "No webhook received yet"} />
          </ul>
          {!s.configured && <p className="mt-4 text-xs text-muted">Add your Stripe keys in <Link href="/admin?tab=integrations" className="text-teal underline">Admin → Integrations</Link> (start with test-mode keys), then sync.</p>}
        </Card>
        <Card title="Workspaces by plan">
          <ul className="space-y-2 text-sm">
            {Object.entries(o.by_plan).map(([k, v]: any) => (
              <li key={k} className="flex justify-between border-b border-line/60 pb-1.5"><span className="text-soft">{k}</span><span className="font-semibold text-cream">{v}</span></li>
            ))}
          </ul>
          <div className="mt-4 text-xs text-muted">
            Platform AI spend today: <b className="text-cream">${o.platform_spend.today_usd.toFixed(2)}</b> of ${o.platform_spend.daily_limit_usd} ·
            this month: <b className="text-cream">${o.platform_spend.month_usd.toFixed(2)}</b> of ${o.platform_spend.monthly_limit_usd}
          </div>
        </Card>
      </div>
    </div>
  );
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  return <li className="flex items-center gap-2">{ok ? <CheckCircle2 className="h-4 w-4 text-teal" /> : <AlertTriangle className="h-4 w-4 text-amber" />}<span className={ok ? "text-soft" : "text-amber"}>{label}</span></li>;
}

const PLAN_NUM: [string, string, string?][] = [
  ["price_month_pence", "Monthly price (pence, VAT incl.)"], ["price_year_pence", "Annual price (pence)"],
  ["monthly_credits", "Credits / month"], ["ai_video_seconds_month", "AI video seconds / month"],
  ["max_clip_source_minutes", "Max clip source (minutes)"], ["max_active_jobs", "Jobs at once"],
  ["seats", "Seats"], ["tiktok_accounts", "TikTok accounts"], ["priority", "Queue priority (0–10)"],
];

function PlansAdmin() {
  const { data: d, reload } = useData<any>("/api/admin/plans");
  const [edit, setEdit] = useState<any>(null);
  const [packEdit, setPackEdit] = useState<any>(null);
  const [cfg, setCfg] = useState<any>(null);
  const [budget, setBudget] = useState<any>(null);
  if (!d) return <Skeleton className="h-96" />;
  const econ = (code: string, interval: string) => d.economics.find((e: any) => e.plan === code && e.interval === interval);
  const savePlan = async () => {
    try {
      const { code, ...values } = edit;
      const r = await api<any>(`/api/admin/plans/${code}`, { method: "PUT", body: { values } });
      toast.ok(r.needs_stripe_sync ? "Saved — sync to Stripe to publish the new price" : "Saved");
      setEdit(null); reload();
    } catch (e: any) { toast.error(e.message); }
  };
  const savePack = async () => {
    try {
      const { code, ...values } = packEdit;
      await api(`/api/admin/packs/${code}`, { method: "PUT", body: { values } });
      toast.ok("Saved — sync to Stripe to publish the new price"); setPackEdit(null); reload();
    } catch (e: any) { toast.error(e.message); }
  };
  const saveCfg = async () => {
    try {
      await api("/api/admin/config", { method: "PUT", body: { billing: cfg || undefined, platform_budget: budget || undefined } });
      toast.ok("Saved"); setCfg(null); setBudget(null); reload();
    } catch (e: any) { toast.error(e.message); }
  };
  const c = { ...d.config, ...(cfg || {}) };
  const pb = { ...d.platform_budget, ...(budget || {}) };
  const numCfg = (k: string, label: string, step = "1") => (
    <Field label={label}><Input type="number" step={step} value={c[k]} onChange={(e) => setCfg({ ...(cfg || {}), [k]: parseFloat(e.target.value) })} /></Field>
  );
  return (
    <div className="space-y-6">
      <Notice tone="info">Margins below are <b>worst case</b>: every credit in the allowance spent on the most expensive provider per credit, after VAT and card fees. A plan is flagged when that falls under the minimum margin ({pct(d.config.min_gross_margin)}). There are no unlimited allowances: every limit must be a number.</Notice>
      <Card title="Plans" pad={false}>
        <div className="overflow-auto px-5 pb-4">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-muted">{["Plan", "Monthly", "Annual", "Credits", "AI video", "Seats", "Extras", "Worst-case margin (m / y)", "Stripe", ""].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
            <tbody>
              {d.plans.map((p: any) => {
                const m = econ(p.code, "month"), y = econ(p.code, "year");
                return (
                  <tr key={p.code} className="border-t border-line">
                    <td className="py-2.5 pr-3"><div className="font-medium text-cream">{p.name}</div><div className="text-[10px] text-muted">{p.code}{!p.active && " · inactive"}</div></td>
                    <td className="pr-3 text-soft">{gbp(p.price_month_pence, 2)}</td>
                    <td className="pr-3 text-soft">{gbp(p.price_year_pence, 2)}</td>
                    <td className="pr-3 text-soft">{p.monthly_credits.toLocaleString()}</td>
                    <td className="pr-3 text-soft">{p.ai_video_seconds_month}s</td>
                    <td className="pr-3 text-soft">{p.seats}</td>
                    <td className="pr-3 space-x-1">{p.entitlements.includes("premium_models") && <Badge tone="violet">premium</Badge>}{p.entitlements.includes("auto_publish") && <Badge tone="teal">auto-post</Badge>}{p.entitlements.length < Object.keys(d.permissions.features).length - 2 + (p.entitlements.includes("premium_models") ? 1 : 0) + (p.entitlements.includes("auto_publish") ? 1 : 0) && <Badge tone="amber">features off</Badge>}</td>
                    <td className="pr-3">
                      {m?.margin == null ? <span className="text-muted">cost {gbp(m?.worst_cost_pence, 2)}/user</span> : (
                        <span className="flex gap-1"><Badge tone={m.ok ? "green" : "rose"}>{pct(m.margin)}</Badge><Badge tone={y?.ok ? "green" : "rose"}>{pct(y?.margin)}</Badge></span>
                      )}
                    </td>
                    <td className="pr-3">{p.code === "free" ? <span className="text-muted">—</span> : p.stripe_ready ? <Badge tone="green">synced</Badge> : <Badge tone="amber">needs sync</Badge>}</td>
                    <td className="text-right"><Button size="sm" onClick={() => setEdit({ code: p.code, name: p.name, tagline: p.tagline, active: p.active, highlight: p.highlight, entitlements: p.entitlements, limits: p.limits, ...Object.fromEntries(PLAN_NUM.map(([k]) => [k, p[k]])) })}>Edit</Button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <Card title="Credit packs" pad={false}>
        <div className="overflow-auto px-5 pb-4">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-muted">{["Pack", "Credits", "Price", "Valid", "Worst-case margin", "Stripe", ""].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
            <tbody>
              {d.packs.map((k: any) => {
                const e = econ(k.code, "once");
                return (
                  <tr key={k.code} className="border-t border-line">
                    <td className="py-2.5 pr-3 text-cream">{k.name}</td><td className="pr-3 text-soft">{k.credits.toLocaleString()}</td>
                    <td className="pr-3 text-soft">{gbp(k.price_pence, 2)}</td><td className="pr-3 text-soft">{k.validity_days} days</td>
                    <td className="pr-3"><Badge tone={e?.ok ? "green" : "rose"}>{pct(e?.margin)}</Badge></td>
                    <td className="pr-3">{k.stripe_ready ? <Badge tone="green">synced</Badge> : <Badge tone="amber">needs sync</Badge>}</td>
                    <td className="text-right"><Button size="sm" onClick={() => setPackEdit({ code: k.code, name: k.name, credits: k.credits, price_pence: k.price_pence, validity_days: k.validity_days, active: k.active })}>Edit</Button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Credit pricing & fees" action={(cfg || budget) && <Button size="sm" variant="primary" onClick={saveCfg}>Save</Button>}>
          <div className="grid grid-cols-2 gap-3">
            {numCfg("credits_per_usd", "Credits per $1 of provider cost")}
            {numCfg("gbp_per_usd", "£ per $ (exchange rate)", "0.01")}
            {numCfg("vat_rate", "VAT rate", "0.01")}
            {numCfg("min_gross_margin", "Minimum margin", "0.01")}
            {numCfg("card_fee_pct", "Card fee %", "0.001")}
            {numCfg("card_fee_fixed_pence", "Card fee fixed (pence)")}
            {numCfg("analysis_per_source_minute", "Clip analysis: credits / source min", "0.1")}
            {numCfg("render_per_output_minute", "Rendering: credits / output min", "0.1")}
            {numCfg("grace_days", "Grace days after failed payment")}
            {numCfg("local_compute_usd_per_minute", "Local compute $ / min (for margins)", "0.001")}
          </div>
          <div className="mt-4"><Toggle checked={!!c.public_signup} onChange={(v) => setCfg({ ...(cfg || {}), public_signup: v })} label="Anyone can sign up (off = invite only)" /></div>
        </Card>
        <Card title="Platform AI budget (safety cap across all customers)">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Daily limit ($)"><Input type="number" value={pb.daily_limit_usd} onChange={(e) => setBudget({ ...(budget || {}), daily_limit_usd: parseFloat(e.target.value) })} /></Field>
            <Field label="Monthly limit ($)"><Input type="number" value={pb.monthly_limit_usd} onChange={(e) => setBudget({ ...(budget || {}), monthly_limit_usd: parseFloat(e.target.value) })} /></Field>
          </div>
          <div className="mt-4"><Toggle checked={!!pb.allow_paid_calls} onChange={(v) => setBudget({ ...(budget || {}), allow_paid_calls: v })} label="Allow paid AI calls for customers" /></div>
          <p className="mt-3 text-[11px] leading-relaxed text-muted">If either limit is reached, paid AI calls stop for everyone until the next day or month, whatever credits customers hold. This protects you from runaway provider bills.</p>
        </Card>
      </div>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={`Edit ${edit?.name}`} wide>
        {edit && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name"><Input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></Field>
              <Field label="Tagline"><Input value={edit.tagline || ""} onChange={(e) => setEdit({ ...edit, tagline: e.target.value })} /></Field>
              {PLAN_NUM.filter(([k]) => edit.code !== "free" || !k.startsWith("price")).map(([k, label]) => (
                <Field key={k} label={label}><Input type="number" value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: parseInt(e.target.value || "0", 10) })} /></Field>
              ))}
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold text-soft">Features (switched off = the API refuses new work for it)</div>
              <div className="grid gap-2 sm:grid-cols-2">
                {Object.entries(d.permissions.features).map(([k, f]: any) => (
                  <Toggle key={k} checked={edit.entitlements.includes(k)} label={f.label}
                    onChange={(v) => setEdit({ ...edit, entitlements: v ? [...edit.entitlements, k] : edit.entitlements.filter((x: string) => x !== k) })} />
                ))}
              </div>
            </div>
            <div>
              <div className="mb-2 text-xs font-semibold text-soft">Usage limits</div>
              <div className="grid gap-3 sm:grid-cols-3">
                {d.permissions.editable_limits.map((k: string) => (
                  <Field key={k} label={`${d.permissions.limits[k].label} (${d.permissions.limits[k].unit})`}>
                    <Input type="number" value={edit.limits[k]} onChange={(e) => setEdit({ ...edit, limits: { ...edit.limits, [k]: parseInt(e.target.value || "0", 10) } })} />
                  </Field>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap gap-6">
              <Toggle checked={edit.highlight} onChange={(v) => setEdit({ ...edit, highlight: v })} label="Highlight on pricing page" />
              {edit.code !== "free" && <Toggle checked={edit.active} onChange={(v) => setEdit({ ...edit, active: v })} label="Available to buy" />}
            </div>
            <Notice tone="info">Changing a price creates a new Stripe price when you sync. Existing subscribers keep their current price until they change plan. Credit allowance changes apply from each customer’s next cycle.</Notice>
            <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button><Button variant="primary" onClick={savePlan}>Save plan</Button></div>
          </div>
        )}
      </Modal>
      <Modal open={!!packEdit} onClose={() => setPackEdit(null)} title={`Edit ${packEdit?.name}`}>
        {packEdit && (
          <div className="space-y-3">
            <Field label="Name"><Input value={packEdit.name} onChange={(e) => setPackEdit({ ...packEdit, name: e.target.value })} /></Field>
            <Field label="Credits"><Input type="number" value={packEdit.credits} onChange={(e) => setPackEdit({ ...packEdit, credits: parseInt(e.target.value || "0", 10) })} /></Field>
            <Field label="Price (pence, VAT incl.)"><Input type="number" value={packEdit.price_pence} onChange={(e) => setPackEdit({ ...packEdit, price_pence: parseInt(e.target.value || "0", 10) })} /></Field>
            <Field label="Valid for (days)"><Input type="number" value={packEdit.validity_days} onChange={(e) => setPackEdit({ ...packEdit, validity_days: parseInt(e.target.value || "0", 10) })} /></Field>
            <Toggle checked={packEdit.active} onChange={(v) => setPackEdit({ ...packEdit, active: v })} label="Available to buy" />
            <div className="flex justify-end gap-2 pt-2"><Button variant="ghost" onClick={() => setPackEdit(null)}>Cancel</Button><Button variant="primary" onClick={savePack}>Save pack</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

function UsersAdmin() {
  const [q, setQ] = useState("");
  const { data: users, reload } = useData<any[]>(`/api/admin/users?q=${encodeURIComponent(q)}`);
  const [grant, setGrant] = useState<any>(null);
  const [ledger, setLedger] = useState<any>(null);
  const [temp, setTemp] = useState<string | null>(null);
  const [adding, setAdding] = useState<any>(null);
  const [detail, setDetail] = useState<any>(null);
  const call = async (path: string, body: any, method = "POST", msg = "Done") => {
    try { const r = await api<any>(path, { method, body }); toast.ok(r?.note || msg); reload(); return r; } catch (e: any) { toast.error(e.message); }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Input placeholder="Search by email…" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-sm" />
        <Button size="sm" onClick={() => setAdding({ email: "", name: "", role: "USER" })}><UserPlus className="h-3.5 w-3.5" />Add user</Button>
      </div>
      {!users ? <Skeleton className="h-80" /> : users.length === 0 ? <Empty title="No users" /> : (
        <Card pad={false}>
          <div className="overflow-auto px-5 py-3">
            <table className="w-full text-xs">
              <thead><tr className="text-left text-muted">{["User", "Workspace", "Plan", "Credits", "30-day cost / net revenue", "", ""].map((h, i) => <th key={i} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
              <tbody>
                {users.flatMap((u) => (u.workspaces.length ? u.workspaces : [null]).map((w: any, i: number) => (
                  <tr key={`${u.id}-${w?.id ?? 0}`} className={i === 0 ? "border-t border-line" : ""}>
                    <td className="py-2 pr-3 align-top">{i === 0 && <>
                      <div className="text-cream">{u.email} {u.role === "ADMIN" && <Badge tone="violet"><Shield className="h-3 w-3" />admin</Badge>} {!u.is_active && <Badge tone="rose">suspended</Badge>} {!u.email_verified && <Badge tone="amber">email not confirmed</Badge>}</div>
                      <div className="text-[10px] text-muted">joined {fmt.date(u.created_at).split(",")[0]} · last sign-in {u.last_login_at ? fmt.ago(u.last_login_at) : "never"}</div>
                    </>}</td>
                    <td className="pr-3 text-soft">{w ? <>{w.name} <span className="text-muted">({w.role})</span>{!w.active && <Badge tone="rose" className="ml-1">suspended</Badge>}</> : "—"}</td>
                    <td className="pr-3">{w && <><Badge tone={w.plan === "free" ? "gray" : "violet"}>{w.plan}{w.interval ? ` · ${w.interval}` : ""}</Badge> {!["active", "none", "free"].includes(w.status) && <Badge tone={w.status === "past_due" ? "rose" : "gray"}>{w.status}</Badge>}</>}</td>
                    <td className="pr-3 text-soft">{w?.balance != null ? Math.floor(w.balance).toLocaleString() : ""}</td>
                    <td className="pr-3">{w && <span className={w.unprofitable ? "font-semibold text-rose" : "text-soft"}>{gbp(w.cost_30d_pence, 2)} / {gbp(w.net_revenue_30d_pence, 2)}{w.unprofitable && " ⚠"}</span>}</td>
                    <td className="pr-3 text-right whitespace-nowrap">{w?.role === "owner" && <>
                      <Button size="sm" onClick={() => setGrant({ ws: w.id, name: w.name, credits: 100, reason: "" })}>Credits ±</Button>{" "}
                      <Button size="sm" variant="ghost" onClick={async () => setLedger(await api(`/api/admin/workspaces/${w.id}/ledger`))}>Ledger</Button>{" "}
                      <Button size="sm" variant="ghost" onClick={() => confirm(`${w.active ? "Suspend" : "Reactivate"} ${w.name}?`) && call(`/api/admin/workspaces/${w.id}/active`, { active: !w.active })}>{w.active ? "Suspend" : "Reactivate"}</Button>
                    </>}</td>
                    <td className="text-right whitespace-nowrap">{i === 0 && <>
                      <Button size="sm" variant="ghost" onClick={async () => { if (confirm(`Reset ${u.email}'s password? They'll be signed out.`)) { const r = await call(`/api/admin/users/${u.id}/reset-password`, undefined, "POST", "Password reset"); if (r) setTemp(r.temporary_password); } }}>Reset password</Button>
                      <Button size="sm" variant="ghost" onClick={async () => setDetail(await api(`/api/admin/users/${u.id}`))}>Activity</Button>
                      {!u.email_verified && <>
                        <Button size="sm" variant="ghost" onClick={() => call(`/api/admin/users/${u.id}/resend-verification`, undefined, "POST", "Confirmation email sent")}>Resend link</Button>
                        <Button size="sm" variant="ghost" onClick={() => confirm(`Mark ${u.email} as confirmed without the emailed link? Only do this if you've confirmed they own the address.`) && call(`/api/admin/users/${u.id}/verify-email`, undefined, "POST", "Marked as confirmed")}>Mark verified</Button>
                      </>}
                      <Button size="sm" variant="ghost" onClick={() => confirm(u.role === "ADMIN" ? `Remove admin access from ${u.email}?` : `Make ${u.email} a platform admin? They will be able to manage every user, plan and setting.`) && call(`/api/admin/users/${u.id}`, { role: u.role === "ADMIN" ? "USER" : "ADMIN" }, "PATCH", "Role changed")}>{u.role === "ADMIN" ? "Remove admin" : "Make admin"}</Button>
                      <Button size="sm" variant="ghost" onClick={() => call(`/api/admin/users/${u.id}`, { is_active: !u.is_active }, "PATCH", u.is_active ? "User suspended and signed out" : "User activated")}>{u.is_active ? "Suspend" : "Activate"}</Button>
                      <Button size="sm" variant="ghost" className="text-rose" onClick={() => confirm(`Delete ${u.email}? Their personal details are removed, they can't sign in again and the workspaces they own are suspended. This can't be undone.`) && call(`/api/admin/users/${u.id}`, undefined, "DELETE", "Account deleted")}>Delete</Button>
                    </>}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      <Modal open={!!grant} onClose={() => setGrant(null)} title={`Adjust credits for ${grant?.name}`}>
        {grant && (
          <div className="space-y-3">
            <Field label="Credits (negative to remove)"><Input type="number" value={grant.credits} onChange={(e) => setGrant({ ...grant, credits: parseFloat(e.target.value) })} /></Field>
            <Field label="Reason (kept in the audit log)"><Input value={grant.reason} onChange={(e) => setGrant({ ...grant, reason: e.target.value })} placeholder="e.g. compensation for failed render" /></Field>
            <p className="text-[11px] text-muted">Added credits expire after 90 days. Removals take from the credits expiring soonest. Both are recorded in their ledger and the audit log.</p>
            <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setGrant(null)}>Cancel</Button>
              <Button variant="primary" disabled={grant.reason.trim().length < 3 || !grant.credits} onClick={async () => { const r = await call(`/api/admin/workspaces/${grant.ws}/credits`, { delta: grant.credits, reason: grant.reason }, "POST", grant.credits > 0 ? "Credits added" : "Credits removed"); if (r) setGrant(null); }}>{grant.credits < 0 ? "Remove credits" : "Add credits"}</Button></div>
          </div>
        )}
      </Modal>
      <Modal open={!!ledger} onClose={() => setLedger(null)} title="Credit ledger" wide>
        {ledger && (
          <div className="max-h-[60vh] overflow-auto">
            <div className="mb-3 text-sm">Balance <b>{Math.floor(ledger.balance).toLocaleString()}</b> · {ledger.status.plan.name} · {ledger.status.status}</div>
            <table className="w-full text-xs"><tbody>
              {ledger.ledger.map((e: any) => (
                <tr key={e.id} className="border-t border-line"><td className="py-1.5 pr-3 text-muted">{fmt.date(e.at)}</td><td className="pr-3 text-muted">{e.kind}</td><td className="pr-3 text-soft">{e.description}</td><td className={`text-right ${e.delta >= 0 ? "text-teal" : "text-cream"}`}>{e.delta}</td></tr>
              ))}
            </tbody></table>
          </div>
        )}
      </Modal>
      <Modal open={!!temp} onClose={() => setTemp(null)} title="Temporary password">
        <p className="text-sm text-soft">Shown once. Give it to the user privately and ask them to change it after signing in.</p>
        <div className="my-4 rounded-xl border border-line bg-black/30 p-3 font-mono text-sm text-cream select-all">{temp}</div>
        <div className="flex justify-end"><Button onClick={() => setTemp(null)}>Done</Button></div>
      </Modal>
      <Modal open={!!adding} onClose={() => setAdding(null)} title="Add a user">
        {adding && (
          <div className="space-y-3">
            <Field label="Email"><Input type="email" value={adding.email} onChange={(e) => setAdding({ ...adding, email: e.target.value })} /></Field>
            <Field label="Name"><Input value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} /></Field>
            <Toggle checked={adding.role === "ADMIN"} onChange={(v) => setAdding({ ...adding, role: v ? "ADMIN" : "USER" })} label="Platform admin (full access to every user, plan and setting)" />
            <Toggle checked={!!adding.mark_verified} onChange={(v) => setAdding({ ...adding, mark_verified: v })} label="I've confirmed they own this email (skip the confirmation email)" />
            <p className="text-[11px] text-muted">They get their own studio on the Free plan and a one-time temporary password. Unless you tick the box above, they must open a confirmation email before signing in.</p>
            <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setAdding(null)}>Cancel</Button>
              <Button variant="primary" disabled={!adding.email.includes("@")} onClick={async () => { const r = await call("/api/admin/users", adding, "POST", "User created"); if (r) { setAdding(null); setTemp(r.temporary_password); } }}>Create user</Button></div>
          </div>
        )}
      </Modal>
      <Modal open={!!detail} onClose={() => setDetail(null)} title={detail ? `${detail.email} · ${detail.role}` : ""} wide>
        {detail && (
          <div className="max-h-[65vh] space-y-4 overflow-auto">
            <div className="text-xs text-muted">{detail.is_active ? "Active" : "Suspended"} · {detail.sessions} signed-in session{detail.sessions === 1 ? "" : "s"} · last sign-in {detail.last_login_at ? fmt.ago(detail.last_login_at) : "never"}</div>
            {detail.workspaces.map((w: any) => (
              <div key={w.id} className="rounded-xl border border-line p-3 text-xs">
                <div className="mb-2 font-semibold text-cream">Workspace {w.id} · {w.permissions.plan.name} · {w.permissions.workspace_role}</div>
                <div className="grid gap-x-4 gap-y-1 sm:grid-cols-2">
                  {Object.entries(w.permissions.limits).filter(([, l]: any) => l.used != null).map(([k, l]: any) => (
                    <div key={k} className="flex justify-between"><span className="text-soft">{l.label}</span><span className="text-cream">{Math.round(l.used).toLocaleString()} / {l.limit.toLocaleString()} {l.unit}</span></div>
                  ))}
                </div>
              </div>
            ))}
            <LogTable rows={detail.activity} />
          </div>
        )}
      </Modal>
    </div>
  );
}

function PaymentsAdmin() {
  const { data } = useData<any[]>("/api/admin/payments");
  if (!data) return <Skeleton className="h-80" />;
  if (!data.length) return <Empty title="No payments yet" icon={<CreditCard className="h-5 w-5" />}>Payments appear here when Stripe confirms them through the webhook.</Empty>;
  return (
    <Card pad={false}>
      <div className="overflow-auto px-5 py-3">
        <table className="w-full text-xs">
          <thead><tr className="text-left text-muted">{["Date", "Workspace", "What", "Status", "Amount", "Refunded", "Stripe"].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {data.map((p) => (
              <tr key={p.id} className="border-t border-line">
                <td className="py-2 pr-3 text-muted">{fmt.date(p.at)}</td><td className="pr-3 text-soft">{p.workspace}</td>
                <td className="pr-3 text-soft">{p.description}{p.test && <> <Badge tone="gray">Test</Badge></>}</td>
                <td className="pr-3"><Badge tone={p.status === "paid" ? "green" : p.status.includes("refund") ? "amber" : "rose"}>{p.status}</Badge></td>
                <td className="pr-3 text-cream">{gbp(p.amount_pence, 2)}</td><td className="pr-3 text-amber">{p.refunded_pence ? gbp(p.refunded_pence, 2) : ""}</td>
                <td className="font-mono text-[10px] text-muted">{p.invoice_url ? <a className="text-teal hover:underline" href={p.invoice_url} target="_blank" rel="noreferrer">{p.stripe_id}</a> : p.stripe_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function UsageAdmin() {
  const [days, setDays] = useState(30);
  const { data: u } = useData<any>(`/api/admin/usage?days=${days}`);
  if (!u) return <Skeleton className="h-80" />;
  return (
    <div className="space-y-6">
      <div className="flex gap-2">{[7, 30, 90].map((d) => <Button key={d} size="sm" variant={d === days ? "primary" : "subtle"} onClick={() => setDays(d)}>{d} days</Button>)}</div>
      <Card title="By provider & model" action={<span className="text-[11px] text-muted">{u.failed_calls} failed calls (not charged)</span>} pad={false}>
        {!u.providers.length ? <div className="p-5 text-xs text-muted">No paid AI calls in this period.</div> : (
          <div className="overflow-auto px-5 pb-4">
            <table className="w-full text-xs">
              <thead><tr className="text-left text-muted">{["Provider", "Model", "Calls", "Provider cost", "Credits charged", "Credit value", "Cover"].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
              <tbody>
                {u.providers.map((r: any) => {
                  const cover = r.cost_usd > 0 ? r.credit_value_usd / r.cost_usd : null;
                  return (
                    <tr key={r.provider + r.model} className="border-t border-line">
                      <td className="py-2 pr-3 text-soft">{r.provider}</td><td className="pr-3 text-muted">{r.model}</td><td className="pr-3 text-soft">{r.calls}</td>
                      <td className="pr-3 text-cream">${r.cost_usd.toFixed(3)}</td><td className="pr-3 text-soft">{r.credits.toLocaleString()}</td>
                      <td className="pr-3 text-soft">${r.credit_value_usd.toFixed(3)}</td>
                      <td>{cover == null ? "—" : <Badge tone={cover >= 0.99 ? "green" : "rose"}>{cover.toFixed(2)}×</Badge>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="mt-3 text-[11px] text-muted">“Credit value” is credits charged ÷ credits per $1. Cover below 1× means calls were charged less than they cost: usually admin or legacy calls outside a customer workspace.</p>
          </div>
        )}
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Top workspaces by provider cost">
          <ul className="space-y-2 text-xs">{u.workspaces.slice(0, 15).map((w: any) => (
            <li key={String(w.workspace_id)} className="flex justify-between border-b border-line/60 pb-1.5"><span className="text-soft">{w.name}</span><span className="text-cream">${w.cost_usd.toFixed(3)} <span className="text-muted">· {w.credits.toLocaleString()} cr</span></span></li>
          ))}</ul>
        </Card>
        <Card title="Local processing (your own compute)">
          <ul className="space-y-2 text-xs">{u.local_processing.length ? u.local_processing.map((l: any) => (
            <li key={l.kind} className="flex justify-between border-b border-line/60 pb-1.5"><span className="text-soft">{l.kind}</span><span className="text-cream">{l.credits.toLocaleString()} credits</span></li>
          )) : <li className="text-muted">None in this period.</li>}</ul>
        </Card>
      </div>
    </div>
  );
}

function EventsAdmin() {
  const { data } = useData<any[]>("/api/admin/events", 15000);
  if (!data) return <Skeleton className="h-80" />;
  if (!data.length) return <Empty title="No Stripe webhooks received yet">Point Stripe at <code className="text-cream">/api/billing/webhook</code> (or run <code className="text-cream">stripe listen</code> locally).</Empty>;
  return (
    <Card pad={false}>
      <div className="overflow-auto px-5 py-3">
        <table className="w-full text-xs">
          <thead><tr className="text-left text-muted">{["Received", "Type", "Status", "Workspace", "Event", "Error"].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
          <tbody>{data.map((e) => (
            <tr key={e.id} className="border-t border-line">
              <td className="py-2 pr-3 text-muted">{fmt.date(e.received_at)}</td><td className="pr-3 text-soft">{e.type}</td>
              <td className="pr-3"><Badge tone={e.status === "processed" ? "green" : e.status === "ignored" ? "gray" : "rose"}>{e.status}</Badge></td>
              <td className="pr-3 text-soft">{e.workspace_id ?? "—"}</td><td className="pr-3 font-mono text-[10px] text-muted">{e.id}</td><td className="text-rose">{e.error}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </Card>
  );
}

function LogTable({ rows }: { rows: any[] }) {
  if (!rows.length) return <div className="p-4 text-xs text-muted">Nothing recorded.</div>;
  return (
    <table className="w-full text-xs">
      <thead><tr className="text-left text-muted">{["When", "Who", "Action", "On", "Workspace", "Details"].map((h) => <th key={h} className="py-2 pr-3 font-medium">{h}</th>)}</tr></thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.id} className="border-t border-line align-top">
            <td className="py-1.5 pr-3 whitespace-nowrap text-muted">{fmt.date(a.at)}</td>
            <td className="pr-3 whitespace-nowrap">{a.actor.startsWith("admin:") || a.actor === "cli" ? <Badge tone="violet">{a.actor}</Badge> : <span className="text-soft">{a.actor}</span>}</td>
            <td className="pr-3 text-cream">{a.action}</td>
            <td className="pr-3 text-soft">{a.entity ? `${a.entity} ${a.entity_id ?? ""}` : ""}</td>
            <td className="pr-3 text-muted">{a.workspace_id ?? ""}</td>
            <td className="max-w-md truncate font-mono text-[10px] text-muted" title={a.details ? JSON.stringify(a.details) : ""}>{a.details ? JSON.stringify(a.details) : ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ActivityAdmin() {
  const [adminOnly, setAdminOnly] = useState(false);
  const [action, setAction] = useState("");
  const [extra, setExtra] = useState<any[]>([]);
  const { data } = useData<any[]>(`/api/admin/activity?admin_only=${adminOnly}&action=${encodeURIComponent(action)}`);
  const rows = data ? [...data, ...extra.filter((e) => !data.some((d) => d.id === e.id))] : null;
  const more = async () => {
    const last = rows?.[rows.length - 1];
    if (!last) return;
    try { setExtra([...extra, ...(await api<any[]>(`/api/admin/activity?admin_only=${adminOnly}&action=${encodeURIComponent(action)}&before_id=${last.id}`))]); }
    catch (e: any) { toast.error(e.message); }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4">
        <Input placeholder="Filter by action, e.g. admin. or auth." value={action} onChange={(e) => { setAction(e.target.value); setExtra([]); }} className="max-w-xs" />
        <Toggle checked={adminOnly} onChange={(v) => { setAdminOnly(v); setExtra([]); }} label="Admin actions only" />
      </div>
      <Card pad={false}>
        <div className="overflow-auto px-5 py-3">{!rows ? <Skeleton className="h-80" /> : <LogTable rows={rows} />}</div>
        {rows && rows.length >= 100 && <div className="px-5 pb-4"><Button size="sm" variant="ghost" onClick={more}>Load older</Button></div>}
      </Card>
    </div>
  );
}

function IntegrationsAdmin() {
  const { data, reload } = useData<any>("/api/admin/integrations");
  const [edit, setEdit] = useState<any>(null);
  const [value, setValue] = useState("");
  const [testing, setTesting] = useState<string | null>(null);
  if (!data) return <Skeleton className="h-96" />;
  const groups = Array.from(new Set<string>(data.integrations.map((i: any) => i.group)));
  const test = async (id: string) => {
    setTesting(id);
    try {
      const r = await api<any>(`/api/admin/integrations/${id}/test`, { method: "POST" });
      r.ok === true ? toast.ok(r.message) : r.ok === null ? toast.ok(r.message) : toast.error(r.message);
      reload();
    } catch (e: any) { toast.error(e.message); } finally { setTesting(null); }
  };
  const save = async () => {
    try {
      const r = await api<any>(`/api/admin/integrations/credentials/${edit.name}`, { method: "PUT", body: { value } });
      toast.ok(`Saved, encrypted (${r.hint})`); setEdit(null); setValue(""); reload();
    } catch (e: any) { toast.error(e.message); }
  };
  return (
    <div className="space-y-4">
      <Notice tone="info">Keys are encrypted on the server and never sent back to any browser, including yours: after saving you only see a masked form such as <code>sk-••••••••1234</code>. Users reach these services only through the studio&apos;s backend, within their plan. A switched-off integration behaves as if it had no key.</Notice>
      {!data.email_configured && <Notice tone="warn">Email isn&apos;t set up, so new accounts can&apos;t receive their confirmation link and password resets can&apos;t be sent. Fill in the <b>Email (SMTP)</b> section below, then press Test.</Notice>}
      {groups.map((g) => (
        <div key={g} className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">{g}</div>
          {data.integrations.filter((i: any) => i.group === g).map((i: any) => (
            <Card key={i.id} title={i.label} action={
              <div className="flex items-center gap-3">
                {i.configured ? (i.enabled ? <Badge tone="green">configured</Badge> : <Badge tone="amber">switched off</Badge>) : <Badge>not configured</Badge>}
                <Toggle checked={i.enabled} onChange={async (v) => { try { await api(`/api/admin/integrations/${i.id}`, { method: "PATCH", body: { enabled: v } }); toast.ok(v ? "Switched on" : "Switched off"); reload(); } catch (e: any) { toast.error(e.message); } }} label="On" />
                <Button size="sm" loading={testing === i.id} disabled={!i.configured} onClick={() => test(i.id)}><PlugZap className="h-3.5 w-3.5" />Test</Button>
              </div>
            }>
              {i.last_test && (
                <div className={`mb-3 text-xs ${i.last_test.ok ? "text-teal" : i.last_test.ok === null ? "text-muted" : "text-rose"}`}>
                  Last test {fmt.ago(i.last_test.at)}: {i.last_test.message}
                </div>
              )}
              {!i.testable && <div className="mb-3 text-[11px] text-muted">No free connection check exists for this provider; errors show when it&apos;s first used.</div>}
              <div className="divide-y divide-line">
                {i.fields.map((c: any) => (
                  <div key={c.name} className="flex flex-wrap items-center gap-3 py-2.5">
                    <KeyRound className={`h-4 w-4 ${c.configured ? "text-teal" : "text-muted"}`} />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm">{c.label} <code className="ml-1 text-[10px] text-muted">{c.name}</code></div>
                      <div className="text-[11px] text-muted">{c.help}</div>
                    </div>
                    {c.configured ? <code className="rounded bg-black/30 px-2 py-1 text-[11px] text-soft">{c.hint}</code> : <Badge>not set</Badge>}
                    {c.source === "env" && <Badge tone="gray">server environment</Badge>}
                    <Button size="sm" onClick={() => { setEdit(c); setValue(""); }}>{c.configured ? (c.secret ? "Rotate" : "Change") : "Add"}</Button>
                    {c.source === "vault" && <Button size="sm" variant="ghost" onClick={async () => {
                      if (!confirm(`Remove ${c.label}? The studio stops using it immediately. To fully revoke a key, also delete it in the provider's dashboard.`)) return;
                      try { const r = await api<any>(`/api/admin/integrations/credentials/${c.name}`, { method: "DELETE" }); toast.ok(r.still_in_environment ? "Removed from the vault; a value is still set in the server environment" : "Removed"); reload(); } catch (e: any) { toast.error(e.message); }
                    }}><Trash2 className="h-3.5 w-3.5" /></Button>}
                  </div>
                ))}
              </div>
            </Card>
          ))}
        </div>
      ))}
      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit ? `${edit.configured ? "Replace" : "Add"} ${edit.label}` : ""}>
        {edit && (
          <div className="space-y-3">
            <Field label={edit.name} hint={edit.help}>
              <Input type={edit.secret ? "password" : "text"} autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} placeholder={edit.secret ? "Paste the new value" : ""} />
            </Field>
            {edit.secret && edit.configured && <p className="text-[11px] text-muted">Rotating: the old value is replaced as soon as you save. Revoke the old key at the provider afterwards.</p>}
            <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
              <Button variant="primary" disabled={!value.trim()} onClick={save}>Save securely</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}
