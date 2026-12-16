"use client";

import clsx from "clsx";
import { Check, Coins, Crown, Minus, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Modal, Notice, Skeleton, toast } from "@/components/ui";
import { api, gbp, useData } from "@/lib/api";
import { canManage, useMe } from "@/lib/session";
import { useQueryParam } from "@/lib/useQuery";

// `needs`: the availability flag from /api/billing/plans that has to be true for the tool to work today.
const TOOLS: { name: string; needs?: string }[] = [{ name: "AI video generation", needs: "ai_video" }, { name: "AI clipping" },
  { name: "Video editor" }, { name: "Animation studio" }, { name: "Voiceovers" }, { name: "Scriptwriting" },
  { name: "Content ideas & trends" }, { name: "TikTok publishing" }, { name: "Analytics & strategy" }];
const Soon = () => <span className="ml-1 rounded-full bg-white/[0.06] px-1.5 py-px text-[10px] text-muted">coming soon</span>;
const PRIORITY = ["Standard queue", "Faster queue", "Priority queue", "High priority", "Top priority"];

export default function PricingPage() {
  const { me } = useMe();
  const { data } = useData<any>("/api/billing/plans");
  const { data: st, reload } = useData<any>(me ? "/api/billing/status" : null);
  const [interval, setBillingInterval] = useState<"month" | "year">("month");
  const [confirm, setConfirm] = useState<any>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const qPlan = useQueryParam("plan");
  const cancelled = useQueryParam("checkout") === "cancelled";
  useEffect(() => { if (cancelled) toast.info("Checkout cancelled — you haven't been charged."); }, [cancelled]);

  if (!data) return <Skeleton className="h-[600px]" />;
  const av: Record<string, boolean> = data.available || {};
  const plans: any[] = data.plans;
  const live = st && ["active", "trialing", "past_due"].includes(st.status) && st.interval;
  const current = st?.plan?.code;
  const manage = canManage(me);

  const choose = async (p: any) => {
    if (!me) { window.location.href = `/signup?plan=${p.code}`; return; }
    if (!live) {
      if (p.code === "free") return;
      setBusy(p.code);
      try {
        const r = await api<any>("/api/billing/checkout", { body: { plan: p.code, interval } });
        window.location.href = r.url; // Stripe-hosted Checkout
      } catch (e: any) { toast.error(e.message); setBusy(null); }
      return;
    }
    setConfirm(p);
  };
  const doChange = async () => {
    const p = confirm;
    setBusy(p.code);
    try {
      const r = await api<any>(p.code === "free" ? "/api/billing/cancel" : "/api/billing/change",
        p.code === "free" ? { method: "POST" } : { body: { plan: p.code, interval } });
      if (r.status === "payment_required") {
        toast.info(r.message);
        if (r.invoice_url) window.open(r.invoice_url, "_blank");
      } else toast.ok(r.status === "upgraded" ? `You're on ${p.name} now` : r.status === "scheduled" ? `${p.name} starts at your next renewal` : "Your plan will end at the end of this period");
      setConfirm(null);
      reload();
    } catch (e: any) { toast.error(e.message); } finally { setBusy(null); }
  };
  const isUpgrade = (p: any) => {
    const cur = plans.find((x) => x.code === current);
    if (!cur) return true;
    return p.monthly_credits > cur.monthly_credits || (p.code === cur.code && interval === "year" && st.interval === "month");
  };

  return (
    <div className="animate-fade-in">
      <div className="mx-auto max-w-3xl text-center">
        <div className="mb-3 text-[11px] uppercase tracking-[0.2em] text-teal">Pricing</div>
        <h1 className="font-serif text-4xl italic leading-tight text-cream md:text-5xl">One studio. Every tool.<br /><span className="gradient-text not-italic font-sans font-semibold">Pay for how much you make.</span></h1>
        <p className="mx-auto mt-4 max-w-xl text-sm leading-relaxed text-muted">
          Every plan unlocks the complete Creator Studio. Plans differ in monthly credits, AI-video minutes, processing priority, premium models and team seats — never in which tools you can use.
        </p>
        <div className="mt-6 inline-flex rounded-2xl border border-line bg-black/30 p-1 text-sm">
          {(["month", "year"] as const).map((i) => (
            <button key={i} onClick={() => setBillingInterval(i)}
              className={clsx("rounded-xl px-4 py-1.5 transition", interval === i ? "bg-white/10 text-cream" : "text-muted hover:text-soft")}>
              {i === "month" ? "Monthly" : <>Annual <span className="ml-1 text-teal">2 months free</span></>}
            </button>
          ))}
        </div>
      </div>

      {data.stripe_mode === null && <div className="mx-auto mt-6 max-w-2xl"><Notice tone="warn">Payments aren’t switched on yet on this installation (no Stripe key). You can use the Free plan; paid plans become available once an admin connects Stripe.</Notice></div>}
      {data.stripe_mode === "test" && <div className="mx-auto mt-6 max-w-2xl"><Notice tone="info">Stripe <b>test mode</b>: no real money moves. Use Stripe’s test card 4242 4242 4242 4242.</Notice></div>}
      {st?.cancel_at_period_end && <div className="mx-auto mt-6 max-w-2xl"><Notice tone="warn">Your {st.plan.name} plan ends on {new Date(st.current_period_end + "Z").toLocaleDateString()}. <Link href="/billing" className="underline">Resume it</Link> to keep your credits renewing.</Notice></div>}

      <div className="mt-10 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
        {plans.map((p) => {
          const price = interval === "month" ? p.price_month_pence : p.price_year_pence / 12;
          const isCurrent = !!me && current === p.code && (p.code === "free" ? !live : st?.interval === interval);
          const pending = st?.pending_plan === p.code;
          return (
            <div key={p.code} className={clsx("relative flex flex-col rounded-3xl border p-5 transition",
              p.highlight ? "border-violet/50 bg-gradient-to-b from-violet/[0.12] to-transparent shadow-[0_0_40px_-12px_rgba(124,92,255,0.6)]" : "border-line bg-white/[0.02]",
              qPlan === p.code && "ring-2 ring-teal/50")}>
              {p.highlight && <div className="absolute -top-3 left-5"><Badge tone="violet"><Crown className="h-3 w-3" />Most popular</Badge></div>}
              <div className="text-sm font-semibold text-cream">{p.name}</div>
              <div className="mt-1 min-h-[34px] text-[11px] leading-snug text-muted">{p.tagline}</div>
              <div className="mt-4 flex items-baseline gap-1">
                <span className="text-3xl font-semibold text-cream">{gbp(price, price % 100 ? 2 : 0)}</span>
                <span className="text-xs text-muted">/ month</span>
              </div>
              <div className="h-4 text-[11px] text-muted">{p.price_month_pence > 0 && interval === "year" ? `${gbp(p.price_year_pence)} billed yearly` : p.price_month_pence > 0 ? "billed monthly · VAT incl." : "free forever"}</div>
              <div className="mt-4 flex items-center gap-2 rounded-2xl border border-line bg-black/25 px-3 py-2.5">
                <Coins className="h-4 w-4 text-amber" />
                <span className="text-lg font-semibold text-cream">{p.monthly_credits.toLocaleString()}</span>
                <span className="whitespace-nowrap text-[11px] text-muted">credits / month</span>
              </div>
              <ul className="mt-4 flex-1 space-y-2 text-xs text-soft">
                <li className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />Every studio tool</li>
                <li className="flex gap-2">{av.ai_video ? <><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />Up to {fmtSecs(p.ai_video_seconds_month)} of AI video / month</> : <><Minus className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" /><span>AI video generation<Soon /></span></>}</li>
                <li className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />Clip sources up to {p.max_clip_source_minutes >= 60 ? `${p.max_clip_source_minutes / 60} h` : `${p.max_clip_source_minutes} min`}</li>
                <li className="flex gap-2">{p.premium_models ? <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-violet" /> : <Minus className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />}{p.premium_models ? <span>Premium models (Kling, Gen-4.5, ElevenLabs, Opus){!(av.premium_video || av.premium_voice || av.ai_writing) && <Soon />}</span> : "Standard models"}</li>
                <li className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />{p.seats} seat{p.seats > 1 ? "s" : ""} · {p.tiktok_accounts} TikTok account{p.tiktok_accounts > 1 ? "s" : ""}</li>
                <li className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />{PRIORITY[p.priority] || "Priority"} · {p.max_active_jobs} job{p.max_active_jobs > 1 ? "s" : ""} at once</li>
              </ul>
              <div className="mt-5">
                {isCurrent ? <Button className="w-full justify-center" disabled>Current plan</Button>
                  : pending ? <Button className="w-full justify-center" disabled>Starts at renewal</Button>
                  : p.code === "free" && !live ? <Button className="w-full justify-center" disabled={!!me} onClick={() => choose(p)}>{me ? "Included" : "Start free"}</Button>
                  : !p.stripe_ready && p.code !== "free" ? <Button className="w-full justify-center" disabled>Not available yet</Button>
                  : me && !manage ? <Button className="w-full justify-center" disabled>Ask the owner</Button>
                  : <Button className="w-full justify-center" variant={p.highlight ? "primary" : "subtle"} loading={busy === p.code} onClick={() => choose(p)}>
                      {!me ? "Get started" : !live ? `Choose ${p.name}` : p.code === "free" ? "Switch to Free" : isUpgrade(p) ? "Upgrade" : "Downgrade"}
                    </Button>}
              </div>
            </div>
          );
        })}
      </div>

      <Card className="mt-8" title="Included in every plan">
        <div className="flex flex-wrap gap-2">
          {TOOLS.map((t) => {
            const on = !t.needs || av[t.needs];
            return <span key={t.name} className={clsx("flex items-center gap-1.5 rounded-full border border-line bg-black/20 px-3 py-1 text-xs", on ? "text-soft" : "text-muted")}>
              {on ? <Check className="h-3 w-3 text-teal" /> : <Minus className="h-3 w-3" />}{t.name}{!on && <Soon />}</span>;
          })}
        </div>
      </Card>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="What things cost in credits" action={<span className="text-[11px] text-muted">from current provider prices</span>}>
          <table className="w-full text-xs">
            <tbody>
              {data.estimates.map((e: any) => (
                <tr key={e.action} className="border-t border-line first:border-0">
                  <td className="py-2 pr-2 text-muted">{e.group}</td>
                  <td className="py-2 text-soft">{e.action}{e.premium && <Badge tone="violet" className="ml-2">premium</Badge>}</td>
                  <td className="py-2 text-right font-semibold text-cream">{e.available === false ? <Soon /> : e.credits === 0 ? "free" : e.credits.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.estimates.some((e: any) => e.available === false) && <p className="mt-3 text-[11px] leading-relaxed text-muted">Items marked coming soon aren&apos;t switched on yet, so they can&apos;t be used or charged for. Prices shown are what they&apos;ll cost when they are.</p>}
          <p className="mt-3 text-[11px] leading-relaxed text-muted">AI calls are charged from what the provider actually bills; you see an estimate and approve larger jobs before anything runs. Failed generations are refunded automatically.</p>
        </Card>
        <div className="space-y-6">
          <Card title="Need more? Credit packs" action={<Link href="/billing#packs" className="text-[11px] text-teal hover:underline">Buy in Billing</Link>}>
            <div className="grid grid-cols-3 gap-3">
              {data.packs.map((k: any) => (
                <div key={k.code} className="rounded-2xl border border-line bg-black/20 p-3 text-center">
                  <div className="text-lg font-semibold text-cream">{k.credits.toLocaleString()}</div>
                  <div className="text-[11px] text-muted">credits</div>
                  <div className="mt-2 text-sm text-amber">{gbp(k.price_pence)}</div>
                </div>
              ))}
            </div>
            <p className="mt-3 text-[11px] text-muted">One-off purchases that never change your plan. Valid for 12 months.</p>
          </Card>
          <Card title="How billing works">
            <ul className="space-y-2 text-xs leading-relaxed text-soft">
              {data.rules.map((r: string) => <li key={r} className="flex gap-2"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />{r}</li>)}
            </ul>
          </Card>
        </div>
      </div>

      <Modal open={!!confirm} onClose={() => setConfirm(null)} title={confirm?.code === "free" ? "Cancel your plan?" : isUpgrade(confirm || {}) ? `Upgrade to ${confirm?.name}` : `Switch to ${confirm?.name}`}>
        {confirm && (confirm.code === "free" ? (
          <p className="text-sm leading-relaxed text-soft">Your {st?.plan?.name} plan and its credits stay active until <b>{st?.current_period_end ? new Date(st.current_period_end + "Z").toLocaleDateString() : "the end of the period"}</b>. After that you’ll be on Free. Credit packs you bought are kept.</p>
        ) : isUpgrade(confirm) ? (
          <p className="text-sm leading-relaxed text-soft">The upgrade applies <b>now</b>. Stripe charges the prorated difference for the rest of this billing period to your saved card, and you get the extra credits for the rest of this cycle straight away. From your next renewal you pay {gbp(interval === "month" ? confirm.price_month_pence : confirm.price_year_pence)} per {interval}.</p>
        ) : (
          <p className="text-sm leading-relaxed text-soft">You keep {st?.plan?.name} and its credits until <b>{st?.current_period_end ? new Date(st.current_period_end + "Z").toLocaleDateString() : "your renewal"}</b>. {confirm.name} starts at that renewal at {gbp(interval === "month" ? confirm.price_month_pence : confirm.price_year_pence)} per {interval}, with {confirm.monthly_credits.toLocaleString()} credits a month. Nothing is charged today.</p>
        ))}
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirm(null)}>Keep current plan</Button>
          <Button variant={confirm?.code === "free" ? "danger" : "primary"} loading={!!busy} onClick={doChange}>{confirm?.code === "free" ? "Cancel at period end" : "Confirm"}</Button>
        </div>
      </Modal>
    </div>
  );
}

function fmtSecs(s: number) {
  return s >= 60 ? `${Math.round(s / 6) / 10} min` : `${s} s`;
}
