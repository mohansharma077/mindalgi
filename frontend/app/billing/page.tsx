"use client";

import { CalendarClock, Coins, CreditCard, ExternalLink, Receipt, RefreshCw, Sparkles, Wallet } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Badge, Bar, Button, Card, Empty, Modal, Notice, PageHeader, Skeleton, Stat, toast } from "@/components/ui";
import { api, fmt, gbp, useData } from "@/lib/api";
import { useMe } from "@/lib/session";
import { useQueryParam } from "@/lib/useQuery";

const KIND_LABEL: Record<string, string> = {
  ai_video: "AI video", image: "AI images", voice: "Voiceovers", llm: "Writing & ideas (AI)", analysis: "Clip analysis",
  clip_render: "Clip rendering", video_render: "Video rendering", usage: "Other AI processing",
};
const SOURCE_LABEL: Record<string, string> = {
  plan: "Monthly plan credits", upgrade: "Upgrade credits", pack: "Credit pack", grant: "Bonus / support", refund: "Refund",
  legacy: "Earlier credits", overdraft: "Overdraft (repaid from next grant)",
};
const day = (iso?: string | null) => (iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");

export default function BillingPage() {
  const { reload: reloadMe } = useMe();
  const { data: st, reload } = useData<any>("/api/billing/status");
  const { data: w, reload: reloadW } = useData<any>("/api/billing/wallet");
  const { data: plansData } = useData<any>("/api/billing/plans");
  const { data: perm } = useData<any>("/api/permissions");
  const { data: pays, reload: reloadP } = useData<any[]>(st?.can_manage ? "/api/billing/payments" : null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const checkout = useQueryParam("checkout");
  const sessionId = useQueryParam("session_id");
  const [verifying, setVerifying] = useState<"idle" | "waiting" | "done" | "slow">("idle");
  const tries = useRef(0);

  const refresh = () => { reload(); reloadW(); reloadP(); reloadMe(); };

  // After Stripe Checkout: ask the backend, which asks Stripe. Credits come only from verified data, never from the URL.
  useEffect(() => {
    if (checkout !== "success" || !sessionId) return;
    setVerifying("waiting");
    let stop = false;
    const tick = async () => {
      if (stop) return;
      try {
        const r = await api<any>("/api/billing/checkout/verify", { body: { session_id: sessionId } });
        if (r.status === "complete") {
          setVerifying("done");
          toast.ok("Payment confirmed — your credits are ready");
          refresh();
          window.history.replaceState(null, "", "/billing");
          return;
        }
      } catch { /* keep polling */ }
      tries.current += 1;
      if (tries.current > 15) { setVerifying("slow"); return; }
      setTimeout(tick, 2000);
    };
    tick();
    return () => { stop = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [checkout, sessionId]);

  if (!st || !w || !plansData) return <><PageHeader eyebrow="Account" title="Plan & credits" /><Skeleton className="h-96" /></>;

  const manage = st.can_manage;
  const plan = st.plan;
  const paid = !!st.interval;
  const pending = st.pending_plan && plansData.plans.find((p: any) => p.code === st.pending_plan);
  const cycleUsed = w.cycle_usage.used;
  const allowance = plan.monthly_credits;
  const statusTone = st.status === "active" ? "green" : st.status === "past_due" ? "rose" : st.status === "canceled" ? "gray" : "amber";

  const act = async (key: string, path: string, okMsg?: string) => {
    setBusy(key);
    try {
      const r = await api<any>(path, { method: "POST" });
      if (r?.url) { window.location.href = r.url; return; }
      if (okMsg) toast.ok(okMsg);
      refresh();
    } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  const buyPack = async (code: string) => {
    setBusy(code);
    try {
      const r = await api<any>(`/api/billing/packs/${code}/checkout`, { method: "POST" });
      window.location.href = r.url;
    } catch (e: any) { toast.error(e.message); setBusy(null); }
  };

  return (
    <>
      <PageHeader eyebrow="Account" title="Plan & credits" subtitle="Your subscription, credit wallet and what your AI processing costs."
        actions={<Button size="sm" onClick={refresh}><RefreshCw className="h-3.5 w-3.5" />Refresh</Button>} />

      {verifying === "waiting" && <div className="mb-4"><Notice tone="info">Confirming your payment with Stripe… This usually takes a few seconds. Your plan and credits are applied only once Stripe confirms the payment.</Notice></div>}
      {verifying === "slow" && <div className="mb-4"><Notice tone="warn">Stripe hasn’t confirmed the payment yet. If you completed checkout, your plan will update as soon as Stripe notifies us (refresh in a minute). You won’t be charged twice.</Notice></div>}
      {checkout === "cancelled" && <div className="mb-4"><Notice tone="info">Checkout cancelled — nothing was charged.</Notice></div>}
      {st.stripe_mode === "test" && <div className="mb-4"><Notice tone="info">Stripe is in <b>test mode</b>: payments are simulated. Use card 4242 4242 4242 4242 with any future date and CVC.</Notice></div>}
      {st.status === "past_due" && (
        <div className="mb-4"><Notice tone="error">
          Your last renewal payment failed. Stripe will retry automatically. Your plan stays active until <b>{day(st.grace_until)}</b>, but no new monthly credits are added until the payment goes through.
          {manage && st.has_customer && <> <button className="underline" onClick={() => act("portal", "/api/billing/portal")}>Update your card</button>.</>}
        </Notice></div>
      )}

      <div className="grid gap-4 md:grid-cols-4">
        <Stat label="Credits available" value={Math.floor(st.balance).toLocaleString()} icon={<Coins className="h-4 w-4" />} accent="amber"
          hint={Object.entries(st.buckets || {}).map(([k, v]: any) => `${Math.floor(v).toLocaleString()} ${k}`).join(" · ") || "empty"} />
        <Stat label="Plan" value={plan.name} icon={<Sparkles className="h-4 w-4" />} accent="violet"
          hint={paid ? `${st.interval === "year" ? "Annual" : "Monthly"} · ${gbp(st.interval === "year" ? plan.price_year_pence : plan.price_month_pence)} / ${st.interval}` : "No subscription"} />
        <Stat label={st.cancel_at_period_end ? "Plan ends" : paid ? "Renews" : "Credits refresh"} value={day(paid ? st.current_period_end : st.credit_cycle_end)} icon={<CalendarClock className="h-4 w-4" />} accent="teal"
          hint={paid && st.interval === "year" ? `Monthly credits next on ${day(st.credit_cycle_end)}` : `${allowance.toLocaleString()} credits each cycle`} />
        <Stat label="Used this cycle" value={Math.round(cycleUsed).toLocaleString()} icon={<Wallet className="h-4 w-4" />}
          hint={`of ${allowance.toLocaleString()} plan credits${w.cycle_usage.refunded ? ` · ${Math.round(w.cycle_usage.refunded)} refunded` : ""}`} />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={<span className="flex items-center gap-2">Subscription <Badge tone={statusTone as any}>{st.status.replace("_", " ")}</Badge></span>}
          action={<Link href="/pricing" className="text-xs text-teal hover:underline">Compare plans</Link>}>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2 text-sm">
              <Row k="Plan" v={<>{plan.name}{st.subscribed_plan !== plan.code && ["past_due", "unpaid", "incomplete"].includes(st.status) && <span className="ml-1 text-xs text-rose">(payment overdue — limited to {plan.name})</span>}</>} />
              <Row k="Billing" v={paid ? (st.interval === "year" ? "Annual" : "Monthly") : "—"} />
              <Row k={st.cancel_at_period_end ? "Ends on" : "Next renewal"} v={paid ? day(st.current_period_end) : "—"} />
              <Row k="Credit cycle" v={`${day(st.credit_cycle_start)} → ${day(st.credit_cycle_end)}`} />
              <Row k="Seats" v={`${st.seats_used} of ${plan.seats}`} />
            </div>
            <div className="space-y-2 text-sm">
              <Row k="Monthly credits" v={allowance.toLocaleString()} />
              <Row k="AI video this cycle" v={`${w.ai_video_seconds.used}s of ${w.ai_video_seconds.limit}s`} />
              <Row k="Premium models" v={plan.premium_models ? "Included" : "Not included"} />
              <Row k="Jobs at once" v={plan.max_active_jobs} />
              <Row k="TikTok accounts" v={plan.tiktok_accounts} />
            </div>
          </div>
          <div className="mt-4 space-y-2">
            <Bar value={w.ai_video_seconds.used} max={Math.max(1, w.ai_video_seconds.limit)} tone="amber" />
            {pending && <Notice tone="info">Changing to <b>{pending.name}</b> ({st.pending_interval === "year" ? "annual" : "monthly"}) on {day(st.current_period_end)}. {manage && <button className="underline" onClick={() => act("pending", "/api/billing/pending/cancel", "Scheduled change cancelled")}>Keep {plan.name} instead</button>}</Notice>}
            {st.cancel_at_period_end && <Notice tone="warn">Your plan is cancelled and ends on <b>{day(st.current_period_end)}</b>. You keep its credits until then; after that you move to Free. Purchased credit packs are kept.</Notice>}
          </div>
          {manage ? (
            <div className="mt-5 flex flex-wrap gap-2">
              <Link href="/pricing"><Button variant="primary"><Sparkles className="h-3.5 w-3.5" />{paid ? "Change plan" : "Upgrade"}</Button></Link>
              {st.cancel_at_period_end && <Button loading={busy === "resume"} onClick={() => act("resume", "/api/billing/resume", "Your plan will keep renewing")}>Resume subscription</Button>}
              {paid && !st.cancel_at_period_end && st.status !== "canceled" && <Button variant="ghost" onClick={() => setConfirmCancel(true)}>Cancel plan</Button>}
              {st.has_customer && <Button loading={busy === "portal"} onClick={() => act("portal", "/api/billing/portal")}><CreditCard className="h-3.5 w-3.5" />Payment methods & invoices<ExternalLink className="h-3 w-3" /></Button>}
            </div>
          ) : <p className="mt-5 text-xs text-muted">Only the workspace owner or an admin can change the plan or buy credits.</p>}
        </Card>

        <Card title="Your credits" action={<span className="text-[11px] text-muted">spent soonest-expiring first</span>}>
          {w.lots.length === 0 ? <p className="text-xs text-muted">No credits right now.</p> : (
            <ul className="space-y-3">
              {w.lots.map((l: any) => (
                <li key={l.id}>
                  <div className="flex items-baseline justify-between text-xs">
                    <span className="text-soft">{SOURCE_LABEL[l.source] || l.source}</span>
                    <span className={l.remaining < 0 ? "font-semibold text-rose" : "font-semibold text-cream"}>{Math.floor(l.remaining).toLocaleString()}{l.amount > 0 && <span className="font-normal text-muted"> / {l.amount.toLocaleString()}</span>}</span>
                  </div>
                  {l.amount > 0 && <div className="mt-1"><Bar value={Math.max(0, l.remaining)} max={l.amount} tone={l.source === "pack" ? "teal" : "violet"} /></div>}
                  <div className="mt-0.5 text-[10px] text-muted">{l.expires_at ? `expires ${day(l.expires_at)}` : "no expiry"}</div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div id="packs" className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title="Top up with a credit pack" action={<span className="text-[11px] text-muted">doesn’t change your plan · valid 12 months</span>}>
          <div className="grid gap-3 sm:grid-cols-3">
            {plansData.packs.map((k: any) => (
              <div key={k.code} className="rounded-2xl border border-line bg-black/20 p-4">
                <div className="text-2xl font-semibold text-cream">{k.credits.toLocaleString()}</div>
                <div className="text-[11px] text-muted">credits · {(k.price_pence / k.credits).toFixed(2)}p each</div>
                <Button className="mt-3 w-full justify-center" variant="teal" disabled={!manage || !k.stripe_ready} loading={busy === k.code} onClick={() => buyPack(k.code)}>
                  {k.stripe_ready ? `Buy for ${gbp(k.price_pence)}` : "Not available yet"}
                </Button>
              </div>
            ))}
          </div>
        </Card>
        <Card title="Used this cycle">
          {Object.keys(w.cycle_usage.by_kind).length === 0 ? <p className="text-xs text-muted">Nothing used yet this cycle.</p> : (
            <ul className="space-y-2.5">
              {Object.entries(w.cycle_usage.by_kind).sort((a: any, b: any) => b[1].credits - a[1].credits).map(([k, v]: any) => (
                <li key={k}>
                  <div className="flex justify-between text-xs"><span className="text-soft">{KIND_LABEL[k] || k} <span className="text-muted">×{v.count}</span></span><span className="font-semibold text-cream">{Math.round(v.credits).toLocaleString()}</span></div>
                  <div className="mt-1"><Bar value={v.credits} max={Math.max(1, cycleUsed)} /></div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {perm && (
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <Card title={`${perm.plan.name} plan limits`} action={<span className="text-[11px] text-muted">enforced by the server</span>}>
            <ul className="space-y-2.5">
              {Object.entries(perm.limits).map(([k, l]: any) => {
                const per = l.period === "day" ? " / day" : l.period === "cycle" ? " / cycle" : "";
                return (
                  <li key={k}>
                    <div className="flex justify-between text-xs"><span className="text-soft">{l.label}</span>
                      <span className="text-cream">{l.used != null && <>{(l.unit === "MB" ? Math.round(l.used) : Math.round(l.used * 10) / 10).toLocaleString()} of </>}<b>{l.limit.toLocaleString()}</b> {l.unit}{per}</span></div>
                    {l.used != null && <div className="mt-1"><Bar value={l.used} max={Math.max(1, l.limit)} /></div>}
                  </li>
                );
              })}
            </ul>
            <p className="mt-3 text-[11px] text-muted">Daily limits reset at midnight UTC; cycle limits when your credits renew.</p>
          </Card>
          <Card title="Included features">
            <ul className="space-y-2 text-xs">
              {Object.entries(perm.features).map(([k, f]: any) => (
                <li key={k} className="flex items-center justify-between border-b border-line/60 pb-1.5">
                  <span className={f.enabled ? "text-soft" : "text-muted"}>{f.label}</span>
                  {f.enabled ? <Badge tone="green">included</Badge> : <Link href="/pricing" className="text-[11px] text-teal hover:underline">upgrade</Link>}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Usage history" pad={false}>
          {w.ledger.length === 0 ? <div className="p-5"><Empty title="No activity yet" /></div> : (
            <div className="max-h-[460px] overflow-auto px-5 pb-4">
              <table className="w-full text-xs">
                <tbody>
                  {w.ledger.map((e: any) => (
                    <tr key={e.id} className="border-t border-line first:border-0">
                      <td className="whitespace-nowrap py-2 pr-3 text-muted">{fmt.date(e.at)}</td>
                      <td className="py-2 pr-3 text-soft">{e.description || KIND_LABEL[e.kind] || e.kind}</td>
                      <td className={`whitespace-nowrap py-2 text-right font-semibold ${e.delta >= 0 ? "text-teal" : "text-cream"}`}>{e.delta > 0 ? "+" : ""}{e.delta.toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <Card title="Estimated costs" pad={false} action={<span className="pr-5 text-[11px] text-muted">from current provider prices</span>}>
          <div className="max-h-[460px] overflow-auto px-5 pb-4">
            <table className="w-full text-xs">
              <tbody>
                {w.estimates.map((e: any) => (
                  <tr key={e.action} className="border-t border-line first:border-0">
                    <td className="py-2 pr-2 text-muted">{e.group}</td>
                    <td className="py-2 text-soft">{e.action}{e.premium && <Badge tone="violet" className="ml-2">{w.premium_models ? "premium" : "premium plans"}</Badge>}</td>
                    <td className="py-2 text-right font-semibold text-cream">{e.credits === 0 ? "free" : e.credits.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {manage && (
        <Card className="mt-6" title={<span className="flex items-center gap-2"><Receipt className="h-4 w-4" />Payments</span>} pad={false}>
          {!pays?.length ? <div className="p-5 text-xs text-muted">No payments yet.</div> : (
            <div className="overflow-auto px-5 pb-4">
              <table className="w-full text-xs">
                <thead><tr className="text-left text-muted"><th className="py-2 font-medium">Date</th><th className="font-medium">What</th><th className="font-medium">Status</th><th className="text-right font-medium">Amount</th><th /></tr></thead>
                <tbody>
                  {pays.map((p) => (
                    <tr key={p.id} className="border-t border-line">
                      <td className="whitespace-nowrap py-2 pr-3 text-muted">{fmt.date(p.at)}</td>
                      <td className="pr-3 text-soft">{p.description}</td>
                      <td className="pr-3"><Badge tone={p.status === "paid" ? "green" : p.status.includes("refund") ? "amber" : "rose"}>{p.status.replace("_", " ")}</Badge></td>
                      <td className="text-right font-semibold text-cream">{gbp(p.amount_pence, 2)}{p.refunded_pence > 0 && <div className="text-[10px] font-normal text-amber">−{gbp(p.refunded_pence, 2)}</div>}</td>
                      <td className="pl-3 text-right">{p.invoice_url && <a href={p.invoice_url} target="_blank" rel="noreferrer" className="text-teal hover:underline">Invoice</a>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      <Card className="mt-6" title="Credit rules">
        <ul className="grid gap-2 text-xs leading-relaxed text-soft md:grid-cols-2">
          {w.rules.map((r: string) => <li key={r} className="flex gap-2"><span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-teal" />{r}</li>)}
        </ul>
      </Card>

      <Modal open={confirmCancel} onClose={() => setConfirmCancel(false)} title="Cancel your plan?">
        <p className="text-sm leading-relaxed text-soft">
          Your {plan.name} plan stays active until <b>{day(st.current_period_end)}</b> and you keep its credits until then. After that the workspace moves to Free (100 credits a month). Credit packs you bought are kept. You can resume any time before that date.
        </p>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmCancel(false)}>Keep my plan</Button>
          <Button variant="danger" loading={busy === "cancel"} onClick={async () => { await act("cancel", "/api/billing/cancel", "Your plan will end at the end of this period"); setConfirmCancel(false); }}>Cancel at period end</Button>
        </div>
      </Modal>
    </>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="flex justify-between gap-3 border-b border-line/60 pb-1.5"><span className="text-muted">{k}</span><span className="text-right text-cream">{v}</span></div>;
}
