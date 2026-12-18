"use client";

import clsx from "clsx";
import { Loader2, X } from "lucide-react";
import { ReactNode, useEffect, useState } from "react";
import { shownAsLimit } from "@/lib/api";

export function PageHeader({ title, subtitle, actions, eyebrow }: { title: string; subtitle?: string; actions?: ReactNode; eyebrow?: string }) {
  return (
    <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-end md:justify-between animate-fade-in">
      <div>
        {eyebrow && <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-teal/80">{eyebrow}</div>}
        <h1 className="text-[28px] font-semibold tracking-tight text-cream md:text-[32px]">{title}</h1>
        {subtitle && <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ children, className, title, action, pad = true }: { children: ReactNode; className?: string; title?: ReactNode; action?: ReactNode; pad?: boolean }) {
  return (
    <section className={clsx("glass rounded-2xl animate-fade-in", pad && "p-5", className)}>
      {(title || action) && (
        <div className={clsx("mb-4 flex items-center justify-between gap-3", !pad && "px-5 pt-5")}>
          <h2 className="text-sm font-semibold text-soft">{title}</h2>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" | "subtle" | "teal"; loading?: boolean; size?: "sm" | "md" };
export function Button({ variant = "subtle", loading, size = "md", className, children, disabled, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-xl font-medium transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-3 text-xs" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-violet text-white shadow-[0_8px_30px_-10px_rgba(124,92,255,0.8)] hover:bg-[#8d72ff]",
        variant === "teal" && "bg-teal text-ink hover:brightness-110",
        variant === "subtle" && "border border-line bg-white/[0.04] text-soft hover:bg-white/[0.08] hover:text-cream",
        variant === "ghost" && "text-muted hover:bg-white/[0.05] hover:text-cream",
        variant === "danger" && "border border-rose/30 bg-rose/10 text-rose hover:bg-rose/20",
        className,
      )}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

const BADGE: Record<string, string> = {
  violet: "bg-violet/15 text-[#b9a8ff] ring-violet/30",
  teal: "bg-teal/10 text-teal ring-teal/30",
  amber: "bg-amber/10 text-amber ring-amber/30",
  rose: "bg-rose/10 text-rose ring-rose/30",
  gray: "bg-white/5 text-muted ring-white/10",
  green: "bg-emerald-400/10 text-emerald-300 ring-emerald-400/30",
};
export function Badge({ children, tone = "gray", className }: { children: ReactNode; tone?: keyof typeof BADGE; className?: string }) {
  return <span className={clsx("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset", BADGE[tone], className)}>{children}</span>;
}

const STATUS_TONE: Record<string, keyof typeof BADGE> = {
  discovered: "gray", researching: "amber", approved: "violet", in_production: "amber", ready_to_publish: "teal",
  published: "green", performing: "green", rejected: "rose", queued: "gray", rendering: "amber", rendered: "violet",
  failed: "rose", recording: "rose", awaiting_approval: "amber", scheduled: "violet", publishing: "amber", processing: "amber",
  sent_to_drafts: "teal", manual_pending: "teal", cancelled: "gray", done: "green", running: "amber", draft: "gray",
  ok: "green", error: "rose", not_configured: "gray", requires_approval: "amber",
};
export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONE[status] || "gray"}>{status.replaceAll("_", " ")}</Badge>;
}

export function Stat({ label, value, hint, icon, accent }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; accent?: "violet" | "teal" | "amber" }) {
  return (
    <div className="glass group relative overflow-hidden rounded-2xl p-5 animate-fade-in">
      <div className={clsx("pointer-events-none absolute -right-8 -top-8 h-24 w-24 rounded-full blur-2xl transition-opacity group-hover:opacity-100",
        accent === "teal" ? "bg-teal/15" : accent === "amber" ? "bg-amber/15" : "bg-violet/20", "opacity-60")} />
      <div className="flex items-center justify-between text-xs font-medium text-muted">
        <span>{label}</span>
        <span className="text-muted/70">{icon}</span>
      </div>
      <div className="mt-3 text-[28px] font-semibold tracking-tight text-cream">{value}</div>
      {hint && <div className="mt-1 text-xs text-muted">{hint}</div>}
    </div>
  );
}

export function Empty({ title, children, icon, action }: { title: string; children?: ReactNode; icon?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-line px-6 py-12 text-center">
      {icon && <div className="mb-3 text-muted">{icon}</div>}
      <div className="text-sm font-medium text-soft">{title}</div>
      {children && <div className="mt-1.5 max-w-md text-xs leading-relaxed text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("skeleton rounded-xl", className)} />;
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm" onClick={onClose}>
      <div className={clsx("max-h-[90vh] w-full overflow-y-auto rounded-2xl border border-line bg-panel p-6 shadow-2xl animate-fade-in", wide ? "max-w-4xl" : "max-w-lg")} onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-base font-semibold">{title}</h3>
          <button onClick={onClose} className="rounded-lg p-1 text-muted hover:bg-white/5 hover:text-cream"><X className="h-4 w-4" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={clsx("block", className)}>
      <span className="mb-1.5 block text-xs font-medium text-soft">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] leading-relaxed text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls = "w-full rounded-xl border border-line bg-black/30 px-3 py-2 text-sm text-cream placeholder:text-muted/60 outline-none transition focus:border-violet/60 focus:ring-2 focus:ring-violet/20";

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx(inputCls, props.className)} />;
}
export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={clsx(inputCls, "min-h-[80px] leading-relaxed", props.className)} />;
}
export function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={clsx(inputCls, "pr-8", props.className)} />;
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: ReactNode }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="flex items-center gap-3 text-sm text-soft">
      <span className={clsx("relative h-5 w-9 rounded-full transition", checked ? "bg-violet" : "bg-white/10")}>
        <span className={clsx("absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all", checked ? "left-[18px]" : "left-0.5")} />
      </span>
      {label}
    </button>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { id: string; label: ReactNode }[]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="inline-flex flex-wrap gap-1 rounded-xl border border-line bg-black/20 p-1">
      {tabs.map((t) => (
        <button key={t.id} onClick={() => onChange(t.id)}
          className={clsx("rounded-lg px-3 py-1.5 text-xs font-medium transition", value === t.id ? "bg-white/10 text-cream" : "text-muted hover:text-soft")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function ScoreRing({ score, size = 44 }: { score: number; size?: number }) {
  const r = size / 2 - 4;
  const c = 2 * Math.PI * r;
  const color = score >= 75 ? "#00e0c6" : score >= 60 ? "#7c5cff" : score >= 45 ? "#ffb547" : "#ff5c7a";
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(255,255,255,0.08)" strokeWidth="3.5" fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth="3.5" fill="none" strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - score / 100)} style={{ transition: "stroke-dashoffset .6s" }} />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[12px] font-semibold">{Math.round(score)}</span>
    </div>
  );
}

export function Bar({ value, max = 10, tone = "violet" }: { value: number; max?: number; tone?: "violet" | "teal" | "amber" }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
      <div className={clsx("h-full rounded-full", tone === "teal" ? "bg-teal" : tone === "amber" ? "bg-amber" : "bg-violet")} style={{ width: `${Math.min(100, (value / max) * 100)}%` }} />
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "warn" | "error" | "ok"; children: ReactNode }) {
  return (
    <div className={clsx("rounded-xl border px-4 py-3 text-xs leading-relaxed",
      tone === "info" && "border-violet/25 bg-violet/[0.07] text-[#cfc5ff]",
      tone === "warn" && "border-amber/25 bg-amber/[0.07] text-amber",
      tone === "error" && "border-rose/30 bg-rose/[0.08] text-rose",
      tone === "ok" && "border-teal/25 bg-teal/[0.06] text-teal")}>
      {children}
    </div>
  );
}

// ---------------------------------------------------------------- toasts
type Toast = { id: number; msg: string; tone: "ok" | "error" | "info" };
let pushToast: ((t: Omit<Toast, "id">) => void) | null = null;
export const toast = {
  ok: (msg: string) => pushToast?.({ msg, tone: "ok" }),
  error: (msg: string) => { if (!shownAsLimit(String(msg))) pushToast?.({ msg, tone: "error" }); },
  info: (msg: string) => pushToast?.({ msg, tone: "info" }),
};
export function Toaster() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(() => {
    pushToast = (t) => {
      const id = Date.now() + Math.random();
      setItems((x) => [...x, { ...t, id }]);
      setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 5000);
    };
    return () => { pushToast = null; };
  }, []);
  return (
    <div className="fixed bottom-5 right-5 z-[60] flex w-80 flex-col gap-2">
      {items.map((t) => (
        <div key={t.id} className={clsx("rounded-xl border px-4 py-3 text-sm shadow-xl backdrop-blur animate-fade-in",
          t.tone === "ok" && "border-teal/30 bg-[#06201d]/90 text-teal",
          t.tone === "error" && "border-rose/30 bg-[#2a0d14]/90 text-rose",
          t.tone === "info" && "border-violet/30 bg-[#16112d]/90 text-[#cfc5ff]")}>{t.msg}</div>
      ))}
    </div>
  );
}
