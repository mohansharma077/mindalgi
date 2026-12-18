"use client";

import Link from "next/link";
import { FormEvent, ReactNode, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";
import { Button, Field, Input, Notice } from "./ui";

export function AuthCard({ title, subtitle, children, footer }: { title: string; subtitle?: ReactNode; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="mx-auto mt-6 w-full max-w-md animate-fade-in md:mt-12">
      <div className="glass rounded-3xl p-7 md:p-8">
        <h1 className="font-serif text-3xl italic text-cream">{title}</h1>
        {subtitle && <p className="mt-1.5 text-sm text-muted">{subtitle}</p>}
        <div className="mt-6">{children}</div>
      </div>
      {footer && <div className="mt-4 text-center text-xs text-muted">{footer}</div>}
    </div>
  );
}

/** "Resend confirmation email": the reply is the same whether or not the address has an account. */
export function ResendVerification({ email }: { email: string }) {
  const [state, setState] = useState<{ busy?: boolean; msg?: string; err?: string }>({});
  const go = async () => {
    setState({ busy: true });
    try { const r = await api<any>("/api/auth/resend-verification", { body: { email } }); setState({ msg: r.message }); }
    catch (e: any) { setState({ err: e instanceof ApiError ? e.message : "Couldn't send it right now" }); }
  };
  return (
    <div className="space-y-2">
      <Button size="sm" loading={state.busy} disabled={!email} onClick={go} type="button">Resend confirmation email</Button>
      {state.msg && <p className="text-xs text-teal">{state.msg}</p>}
      {state.err && <p className="text-xs text-rose">{state.err}</p>}
    </div>
  );
}

/** Sign-up ends at "check your email": accounts can't sign in until the address is confirmed. */
function CheckEmail({ email, sent, message }: { email: string; sent: boolean; message: string }) {
  return (
    <div className="space-y-4">
      <Notice tone={sent ? "ok" : "warn"}>{message}</Notice>
      {sent && <p className="text-sm text-soft">Didn&apos;t get it? Check your spam folder, or send it again. The link expires in 24 hours and works once.</p>}
      <ResendVerification email={email} />
      <p className="text-xs text-muted">Already confirmed? <Link href="/login" className="text-teal hover:underline">Sign in</Link></p>
    </div>
  );
}

/** Sign-in or sign-up. A successful sign-in leaves an httpOnly session cookie (never readable by scripts). */
export function AuthForm({ mode, invite, lockedEmail, onDone }: { mode: "login" | "signup"; invite?: string; lockedEmail?: string; onDone?: () => void }) {
  const next = useQueryParam("next");
  const plan = useQueryParam("plan");
  const [f, setF] = useState({ email: lockedEmail || "", password: "", name: "", workspace_name: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<{ message: string; code?: string } | null>(null);
  const [done, setDone] = useState<{ sent: boolean; message: string } | null>(null);
  const [status, setStatus] = useState<any>(null);
  useEffect(() => { api("/api/auth/status").then(setStatus).catch(() => {}); }, []);
  useEffect(() => { if (lockedEmail) setF((x) => ({ ...x, email: lockedEmail })); }, [lockedEmail]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      if (mode === "signup") {
        const r = await api<any>("/api/auth/signup", { body: { ...f, workspace_name: f.workspace_name || undefined, invite_token: invite } });
        setDone({ sent: r.verification_sent, message: r.message });
        return;
      }
      const r = await api<any>("/api/auth/login", { body: { email: f.email, password: f.password } });
      if (onDone) return onDone();
      const dest = next && next.startsWith("/") && !next.startsWith("//") ? next : plan ? `/pricing?plan=${encodeURIComponent(plan)}` : r.redirect || "/";
      window.location.href = dest;
    } catch (e: any) {
      setErr(e instanceof ApiError ? { message: e.message, code: e.detail?.code } : { message: "Something went wrong" });
    } finally {
      setBusy(false);
    }
  };
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  if (done) return <CheckEmail email={f.email} {...done} />;
  return (
    <form onSubmit={submit} className="space-y-4">
      {mode === "signup" && status?.needs_admin && (
        <Notice tone="info">No platform admin has been set up yet. Accounts made here are standard creator accounts; the person running the server creates the admin with <code>python -m app.manage create-admin</code>.</Notice>
      )}
      {mode === "signup" && status && !status.public_signup && !invite && (
        <Notice tone="warn">Sign-ups are invite-only right now. Ask a workspace owner for an invite link.</Notice>
      )}
      {mode === "signup" && <Field label="Your name"><Input value={f.name} onChange={set("name")} autoComplete="name" /></Field>}
      <Field label="Email"><Input type="email" required value={f.email} onChange={set("email")} disabled={!!lockedEmail} autoComplete="email" /></Field>
      <Field label="Password" hint={mode === "signup" ? "At least 10 characters." : <Link href="/forgot-password" className="text-teal hover:underline">Forgot password?</Link>}>
        <Input type="password" required minLength={mode === "signup" ? 10 : 1} value={f.password} onChange={set("password")}
          autoComplete={mode === "signup" ? "new-password" : "current-password"} />
      </Field>
      {mode === "signup" && !invite && (
        <Field label="Studio name" hint="Your workspace: it holds your content, plan and credits. You can invite your team later.">
          <Input value={f.workspace_name} onChange={set("workspace_name")} placeholder={f.name ? `${f.name}'s studio` : "My studio"} />
        </Field>
      )}
      {err && (
        <Notice tone={err.code === "email_unverified" ? "warn" : "error"}>
          {err.message}
          {err.code === "no_account" && <> <Link href="/signup" className="font-semibold underline">Create an account</Link></>}
          {err.code === "wrong_password" && <> <Link href="/forgot-password" className="font-semibold underline">Reset it</Link></>}
        </Notice>
      )}
      {err?.code === "email_unverified" && <ResendVerification email={f.email} />}
      <Button variant="primary" className="w-full justify-center" loading={busy} type="submit">
        {mode === "login" ? "Sign in" : invite ? "Create account & join" : "Create free account"}
      </Button>
      {mode === "signup" && <p className="text-center text-[11px] text-muted">Free plan: every tool, 100 credits a month, no card needed.</p>}
      {mode === "signup" && <p className="text-center text-[11px] text-muted">By creating an account you agree to the <Link href="/terms" className="text-soft underline hover:text-cream">Terms of Service</Link> and confirm you&apos;ve read the <Link href="/privacy" className="text-soft underline hover:text-cream">Privacy Policy</Link>.</p>}
    </form>
  );
}

export function AuthSwitch({ to }: { to: "login" | "signup" }) {
  return to === "login"
    ? <>Already have an account? <Link href="/login" className="text-teal hover:underline">Sign in</Link></>
    : <>New to Mindalgi? <Link href="/signup" className="text-teal hover:underline">Create a free account</Link></>;
}
