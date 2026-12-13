"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { AuthCard } from "@/components/AuthForm";
import { Button, Field, Input, Notice } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { setMsg((await api<any>("/api/auth/forgot-password", { body: { email } })).message); }
    catch (e: any) { setErr(e instanceof ApiError ? e.message : "Something went wrong"); }
    finally { setBusy(false); }
  };
  return (
    <AuthCard title="Forgot your password?" subtitle="We'll email you a link to choose a new one."
      footer={<>Remembered it? <Link href="/login" className="text-teal hover:underline">Sign in</Link></>}>
      {msg ? <Notice tone="ok">{msg}</Notice> : (
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email"><Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></Field>
          {err && <Notice tone="error">{err}</Notice>}
          <Button variant="primary" className="w-full justify-center" loading={busy} type="submit">Send reset link</Button>
        </form>
      )}
    </AuthCard>
  );
}
