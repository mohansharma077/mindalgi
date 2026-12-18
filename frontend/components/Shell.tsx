"use client";

import clsx from "clsx";
import {
  AlertTriangle, BarChart3, Bell, Brain, CalendarClock, ChevronDown, Clapperboard, Coins, Compass, CreditCard, Film,
  FolderOpen, LayoutDashboard, Lightbulb, LogOut, Menu, PenLine, Repeat, Scissors, Settings, Shield, Sparkles, Users, Wand2, X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { api, fmt, isPublicPath, registerConfirmHandler, registerLimitHandler, useData } from "@/lib/api";
import { canManage, Me, MeContext } from "@/lib/session";
import Landing from "./Landing";
import { Button, Modal, Skeleton, Toaster } from "./ui";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/discover", label: "Discover", icon: Compass },
  { href: "/ideas", label: "Viral Ideas", icon: Lightbulb },
  { href: "/scripts", label: "Script Studio", icon: PenLine },
  { href: "/video-studio", label: "AI Video Studio", icon: Sparkles },
  { href: "/series", label: "Series", icon: Repeat },
  { href: "/animation", label: "Animation Studio", icon: Wand2 },
  { href: "/editor", label: "Video Editor", icon: Clapperboard },
  { href: "/clipping", label: "AI Video Clipper", icon: Scissors },
  { href: "/library", label: "Content Library", icon: FolderOpen },
  { href: "/calendar", label: "Publishing Calendar", icon: CalendarClock },
  { href: "/tiktok", label: "TikTok Account", icon: Film },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/strategy", label: "AI Strategy", icon: Brain },
  { href: "/settings", label: "Settings", icon: Settings },
];
const ACCOUNT_NAV = [
  { href: "/billing", label: "Plan & credits", icon: CreditCard },
  { href: "/team", label: "Team", icon: Users },
  { href: "/admin", label: "Admin", icon: Shield, admin: true },
];

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="flex items-center gap-2.5 px-2">
      <div className="relative h-8 w-8 overflow-hidden rounded-xl bg-gradient-to-br from-violet to-teal">
        <div className="absolute inset-[3px] rounded-[9px] bg-ink" />
        <div className="absolute left-1/2 top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-gradient-to-br from-violet to-teal shadow-[0_0_14px_rgba(0,224,198,0.9)]" />
      </div>
      <div>
        <div className="text-[15px] font-semibold tracking-tight">Mindalgi</div>
        <div className={clsx("-mt-0.5 text-[10px] uppercase tracking-[0.18em] text-muted", compact && "hidden sm:block")}>Creator Studio</div>
      </div>
    </Link>
  );
}

function ConfirmHost() {
  const [req, setReq] = useState<{ estimate: number; credits?: number; description: string; resolve: (ok: boolean) => void } | null>(null);
  useEffect(() => {
    registerConfirmHandler((r) => setReq(r));
    return () => registerConfirmHandler(null);
  }, []);
  const done = (ok: boolean) => {
    req?.resolve(ok);
    setReq(null);
  };
  return (
    <Modal open={!!req} onClose={() => done(false)} title="Confirm paid API call">
      <p className="text-sm text-soft">
        <span className="font-medium text-cream">{req?.description}</span> is estimated to use up to
      </p>
      {req?.credits ? (
        <div className="my-4 flex items-baseline gap-3"><span className="text-4xl font-semibold text-amber">{req.credits.toLocaleString()}</span><span className="text-sm text-muted">credits (≈ ${req.estimate.toFixed(3)} provider cost)</span></div>
      ) : <div className="my-4 text-4xl font-semibold text-amber">${req?.estimate?.toFixed(3)}</div>}
      <p className="text-xs text-muted">An upper-bound estimate from provider list prices. You’re charged for what the call actually costs, and nothing has been charged yet.</p>
      <div className="mt-6 flex justify-end gap-2">
        <Button variant="ghost" onClick={() => done(false)}>Cancel</Button>
        <Button variant="primary" onClick={() => done(true)}>Approve & run</Button>
      </div>
    </Modal>
  );
}

function LimitHost() {
  const [d, setD] = useState<any>(null);
  useEffect(() => {
    registerLimitHandler((x) => setD(x));
    return () => registerLimitHandler(null);
  }, []);
  return (
    <Modal open={!!d} onClose={() => setD(null)} title={d?.plan_limit ? "Not included in your plan" : "Not enough credits"}>
      <p className="text-sm leading-relaxed text-soft">{d?.message}</p>
      {d?.insufficient_credits && (
        <div className="mt-4 grid grid-cols-2 gap-3 text-center">
          <div className="rounded-xl border border-line bg-black/20 p-3"><div className="text-2xl font-semibold text-amber">{d.needed?.toLocaleString()}</div><div className="text-[11px] text-muted">credits needed</div></div>
          <div className="rounded-xl border border-line bg-black/20 p-3"><div className="text-2xl font-semibold">{d.balance?.toLocaleString()}</div><div className="text-[11px] text-muted">in your wallet</div></div>
        </div>
      )}
      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <Button variant="ghost" onClick={() => setD(null)}>Close</Button>
        {d?.insufficient_credits && <Link href="/billing#packs" onClick={() => setD(null)}><Button>Buy credits</Button></Link>}
        <Link href="/pricing" onClick={() => setD(null)}><Button variant="primary">See plans</Button></Link>
      </div>
    </Modal>
  );
}

function AccountMenu({ me, reload }: { me: Me; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const switchTo = async (id: number) => {
    await api("/api/auth/workspace", { body: { workspace_id: id } });
    window.location.href = "/";
  };
  const logout = async () => {
    await api("/api/auth/logout", { method: "POST" });
    try { localStorage.removeItem("vm_signed_in"); } catch {}
    window.location.href = "/login";
  };
  return (
    <div className="relative">
      <button onClick={() => setOpen(!open)} className="flex items-center gap-2 rounded-xl border border-line bg-white/[0.03] py-1 pl-1 pr-2 text-xs text-soft hover:text-cream">
        <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-gradient-to-br from-violet to-teal text-[11px] font-semibold text-ink">{(me.user.name || me.user.email)[0].toUpperCase()}</span>
        <span className="hidden max-w-[140px] truncate md:inline">{me.workspace.name}</span>
        <ChevronDown className="h-3.5 w-3.5 text-muted" />
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-72 rounded-2xl border border-line bg-panel p-2 shadow-2xl animate-fade-in" onMouseLeave={() => setOpen(false)}>
          <div className="px-3 py-2">
            <div className="truncate text-sm font-medium text-cream">{me.user.name || me.user.email}</div>
            <div className="truncate text-[11px] text-muted">{me.user.email}</div>
          </div>
          <div className="my-1 border-t border-line" />
          <div className="px-3 pb-1 pt-1 text-[10px] uppercase tracking-wider text-muted">Workspaces</div>
          {me.workspaces.map((w) => (
            <button key={w.id} onClick={() => w.id !== me.workspace.id && switchTo(w.id)}
              className={clsx("flex w-full items-center justify-between rounded-lg px-3 py-1.5 text-left text-xs hover:bg-white/5", w.id === me.workspace.id ? "text-cream" : "text-soft")}>
              <span className="truncate">{w.name}</span><span className="text-[10px] text-muted">{w.id === me.workspace.id ? "current" : w.role}</span>
            </button>
          ))}
          <button onClick={async () => { const name = window.prompt("Name for the new workspace"); if (name) { const r = await api<any>("/api/workspaces", { body: { name } }); await switchTo(r.id); } }}
            className="w-full rounded-lg px-3 py-1.5 text-left text-xs text-teal hover:bg-white/5">+ New workspace</button>
          <div className="my-1 border-t border-line" />
          <Link href="/billing" onClick={() => setOpen(false)} className="block rounded-lg px-3 py-1.5 text-xs text-soft hover:bg-white/5">Plan & credits</Link>
          <Link href="/team" onClick={() => setOpen(false)} className="block rounded-lg px-3 py-1.5 text-xs text-soft hover:bg-white/5">Team</Link>
          {me.user.role === "ADMIN" && <Link href="/admin" onClick={() => setOpen(false)} className="block rounded-lg px-3 py-1.5 text-xs text-soft hover:bg-white/5">Platform admin</Link>}
          <button onClick={logout} className="flex w-full items-center gap-2 rounded-lg px-3 py-1.5 text-left text-xs text-rose hover:bg-white/5"><LogOut className="h-3.5 w-3.5" />Sign out</button>
        </div>
      )}
    </div>
  );
}

function BillingBanner({ me }: { me: Me }) {
  const b = me.billing;
  if (b.payment_failed || b.status === "past_due")
    return (
      <div className="flex items-center justify-center gap-2 border-b border-rose/30 bg-rose/10 px-4 py-2 text-xs text-rose">
        <AlertTriangle className="h-3.5 w-3.5" />
        Your last payment failed.{b.grace_until && ` Your plan stays active until ${fmt.date(b.grace_until).split(",")[0]}.`}
        {canManage(me) && <Link href="/billing" className="font-semibold underline">Update payment method</Link>}
      </div>
    );
  return null;
}

function Notifications() {
  const { data, reload } = useData<any>("/api/notifications", 20000);
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button onClick={() => setOpen(!open)} className="relative rounded-xl border border-line bg-white/[0.03] p-2 text-muted hover:text-cream">
        <Bell className="h-4 w-4" />
        {!!data?.unread && <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-violet px-1 text-[10px] font-semibold text-white">{data.unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 rounded-2xl border border-line bg-panel p-2 shadow-2xl animate-fade-in">
          <div className="flex items-center justify-between px-2 py-1.5">
            <span className="text-xs font-semibold text-soft">Notifications</span>
            <button className="text-[11px] text-muted hover:text-cream" onClick={async () => { await api("/api/notifications/read-all", { method: "POST" }); reload(); }}>Mark all read</button>
          </div>
          <div className="max-h-96 overflow-y-auto">
            {(data?.items || []).length === 0 && <div className="px-3 py-6 text-center text-xs text-muted">All caught up.</div>}
            {(data?.items || []).map((n: any) => (
              <Link key={n.id} href={n.link || "#"} onClick={() => setOpen(false)} className={clsx("block rounded-xl px-3 py-2.5 hover:bg-white/5", !n.read && "bg-violet/[0.06]")}>
                <div className="flex items-center gap-2 text-xs font-medium text-cream">
                  <span className={clsx("h-1.5 w-1.5 rounded-full", n.level === "error" ? "bg-rose" : n.level === "action" ? "bg-amber" : "bg-teal")} />
                  {n.title}
                </div>
                {n.body && <div className="mt-0.5 line-clamp-2 text-[11px] text-muted">{n.body}</div>}
                <div className="mt-1 text-[10px] text-muted/70">{fmt.ago(n.at)}</div>
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function PublicShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-[1200px] items-center justify-between px-4 md:px-8">
        <Logo compact />
        <nav className="flex items-center gap-1 whitespace-nowrap text-xs sm:gap-2">
          <a href="/#features" className="hidden rounded-lg px-3 py-1.5 text-soft hover:text-cream md:inline">Features</a>
          <a href="/#gallery" className="hidden rounded-lg px-3 py-1.5 text-soft hover:text-cream md:inline">Showcase</a>
          <a href="/#faq" className="hidden rounded-lg px-3 py-1.5 text-soft hover:text-cream md:inline">FAQ</a>
          <Link href="/pricing" className="rounded-lg px-2 py-1.5 text-soft hover:text-cream sm:px-3">Pricing</Link>
          <Link href="/login" className="rounded-lg px-2 py-1.5 text-soft hover:text-cream sm:px-3">Sign in</Link>
          <Link href="/signup"><Button size="sm" variant="primary" className="whitespace-nowrap">Start free</Button></Link>
        </nav>
      </header>
      <main className="mx-auto max-w-[1200px] px-4 pb-16 pt-6 md:px-8">{children}</main>
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1200px] flex-col gap-3 px-4 py-6 text-xs text-muted md:flex-row md:items-center md:justify-between md:px-8">
          <span>© {new Date().getFullYear()} Mindalgi</span>
          <nav className="flex flex-wrap gap-x-5 gap-y-2">
            <Link href="/" className="hover:text-cream">Home</Link>
            <Link href="/pricing" className="hover:text-cream">Pricing</Link>
            <Link href="/terms" className="hover:text-cream">Terms of Service</Link>
            <Link href="/privacy" className="hover:text-cream">Privacy Policy</Link>
            <a href="mailto:mindalgi.studio@gmail.com" className="hover:text-cream">Contact</a>
          </nav>
        </div>
      </footer>
      <Toaster />
    </div>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const pub = isPublicPath(path);
  const { data: me, error: meError, reload: reloadMe } = useData<Me>(pub ? null : "/api/auth/me", 60000);
  const { data: pubMe } = useData<Me>(pub && path.startsWith("/pricing") ? "/api/auth/me" : null);
  const [anonymous, setAnonymous] = useState(false);
  useEffect(() => {
    // Not signed in (or the session expired): the home page shows the public site; anywhere else goes to
    // sign-in and comes back afterwards.
    if (pub || !meError) return;
    if (String(meError).includes("verify your email")) { window.location.href = "/verify-email"; return; }
    api<any>("/api/auth/status").then((st) => {
      if (st.signed_in) return;
      if (window.location.pathname === "/") setAnonymous(true);
      else window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
    }).catch(() => {});
  }, [pub, meError]);
  useEffect(() => {
    // A hint (not a credential) so the next visit to "/" can skip painting the public homepage.
    try {
      if (me) localStorage.setItem("vm_signed_in", "1");
      if (anonymous) { localStorage.removeItem("vm_signed_in"); document.documentElement.classList.remove("vm-auth"); }
    } catch {}
  }, [me, anonymous]);
  if (path === "/" && !me) {
    // The homepage is server-rendered for visitors and search engines. Signed-in visitors carry a hint that
    // hides it before first paint (see layout.tsx) and see a short loading state until the studio opens.
    const landing = <MeContext.Provider value={{ me: null, reload: () => {} }}><PublicShell><Landing /></PublicShell></MeContext.Provider>;
    if (anonymous) return landing;
    return (
      <>
        <div className="vm-landing">{landing}</div>
        <div className="vm-signin-wait min-h-screen items-center justify-center">
          {meError ? <div className="text-sm text-muted">Can’t reach your studio right now. <Link className="text-teal underline" href="/login">Sign in</Link></div> : <Skeleton className="h-10 w-48" />}
        </div>
      </>
    );
  }
  if (pub) {
    // Pricing is public, but signed-in users see it inside their studio.
    if (path.startsWith("/pricing") && pubMe) return <StudioShell me={pubMe} reload={() => {}}>{children}</StudioShell>;
    return <MeContext.Provider value={{ me: pubMe ?? null, reload: () => {} }}><PublicShell>{children}</PublicShell></MeContext.Provider>;
  }
  if (!me)
    return (
      <div className="flex min-h-screen items-center justify-center">
        {meError ? <div className="text-sm text-muted">Can’t reach your studio right now. <Link className="text-teal underline" href="/login">Sign in</Link></div> : <Skeleton className="h-10 w-48" />}
      </div>
    );
  return <StudioShell me={me} reload={reloadMe}>{children}</StudioShell>;
}

function StudioShell({ me, reload, children }: { me: Me; reload: () => void; children: ReactNode }) {
  const path = usePathname();
  const [mobile, setMobile] = useState(false);
  const { data: health } = useData<any>("/api/health", 30000);
  useEffect(() => setMobile(false), [path]);
  const link = ({ href, label, icon: Icon }: { href: string; label: string; icon: any }) => {
    const active = href === "/" ? path === "/" : path.startsWith(href);
    return (
      <Link key={href} href={href}
        className={clsx("group relative flex items-center gap-3 rounded-xl px-3 py-2 text-[13px] transition",
          active ? "bg-white/[0.07] text-cream" : "text-muted hover:bg-white/[0.04] hover:text-soft")}>
        {active && <span className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-full bg-gradient-to-b from-violet to-teal" />}
        <Icon className={clsx("h-4 w-4", active ? "text-teal" : "text-muted group-hover:text-soft")} />
        {label}
      </Link>
    );
  };
  const nav = (
    <nav className="flex flex-col gap-0.5">
      {NAV.map(link)}
      <div className="mb-1 mt-4 px-3 text-[10px] uppercase tracking-[0.16em] text-muted/70">Account</div>
      {ACCOUNT_NAV.filter((n) => !n.admin || me.user.role === "ADMIN").map(link)}
    </nav>
  );
  const status = (
    <div className="glass rounded-xl p-3 text-[11px]">
      <div className="mb-2 font-semibold text-soft">System</div>
      {[
        ["Backend", !!health?.ok],
        ["Claude AI", !!health?.ai],
        ["TikTok connected", !!health?.tiktok_connected],
      ].map(([l, ok]) => (
        <div key={l as string} className="flex items-center justify-between py-0.5 text-muted">
          <span>{l}</span>
          <span className={clsx("h-1.5 w-1.5 rounded-full", ok ? "bg-teal shadow-[0_0_8px_#00e0c6]" : "bg-white/20")} />
        </div>
      ))}
    </div>
  );
  return (
    <MeContext.Provider value={{ me, reload }}>
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col gap-6 border-r border-line bg-ink/80 px-3 py-5 backdrop-blur-xl lg:flex">
        <Logo />
        <div className="flex-1 overflow-y-auto">{nav}</div>
        {status}
      </aside>
      {mobile && (
        <div className="fixed inset-0 z-40 bg-black/70 lg:hidden" onClick={() => setMobile(false)}>
          <aside className="h-full w-64 border-r border-line bg-ink px-3 py-5" onClick={(e) => e.stopPropagation()}>
            <div className="mb-6 flex items-center justify-between"><Logo /><button onClick={() => setMobile(false)}><X className="h-5 w-5 text-muted" /></button></div>
            {nav}
          </aside>
        </div>
      )}
      <div className="lg:pl-60">
        <BillingBanner me={me} />
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-line bg-ink/70 px-4 backdrop-blur-xl md:px-8">
          <button className="rounded-lg p-1.5 text-muted lg:hidden" onClick={() => setMobile(true)}><Menu className="h-5 w-5" /></button>
          <div className="hidden text-xs text-muted md:block">
            {health && !health.ai && me.user.role === "ADMIN" && (health.ai_key_saved
              ? <span>Offline mode — Claude is switched off. <Link href="/settings?tab=ai" className="text-teal hover:underline">Turn AI generation on</Link> once your Anthropic account has credits.</span>
              : <span>Running without Claude — <Link href="/settings" className="text-teal hover:underline">add your Anthropic key</Link> for live AI generation.</span>)}
          </div>
          <div className="flex items-center gap-2">
            <Link href="/billing" title="Credits in your wallet" className="flex items-center gap-2 rounded-xl border border-line bg-black/30 px-3 py-1.5 text-xs hover:border-white/20">
              <Coins className="h-3.5 w-3.5 text-amber" />
              <span className="font-semibold text-cream">{Math.floor(me.billing.balance).toLocaleString()}</span>
              <span className="hidden text-muted sm:inline">credits · {me.billing.plan_name}</span>
            </Link>
            <Link href="/ideas" className="hidden sm:block"><Button size="sm" variant="primary"><Sparkles className="h-3.5 w-3.5" />New content</Button></Link>
            <Notifications />
            <AccountMenu me={me} reload={reload} />
          </div>
        </header>
        <main className="mx-auto max-w-[1400px] px-4 py-8 md:px-8">{children}</main>
      </div>
      <ConfirmHost />
      <LimitHost />
      <Toaster />
    </div>
    </MeContext.Provider>
  );
}
