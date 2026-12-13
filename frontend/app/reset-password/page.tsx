"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { AuthCard } from "@/components/AuthForm";
import { Button, Field, Input, Notice, Skeleton } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useHashToken } from "@/lib/hashToken";

export default function ResetPasswordPage() {
  const token = useHashToken();
  const [valid, setValid] = useState<boolean | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [pw, setPw] = useState({ a: "", b: "" });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (token === undefined) return;
    if (!token) { setValid(false); setProblem("This page needs the link from your reset email."); return; }
    api("/api/auth/reset-password/check", { body: { token } })
      .then(() => setValid(true))
      .catch((e) => { setValid(false); setProblem(e instanceof ApiError ? e.message : "Couldn't check the link"); });
  }, [token]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pw.a !== pw.b) return setErr("The two passwords don't match");
    setBusy(true); setErr(null);
    try { setDone((await api<any>("/api/auth/reset-password", { body: { token, password: pw.a } })).message); }
    catch (e: any) { setErr(e instanceof ApiError ? e.message : "Something went wrong"); }
    finally { setBusy(false); }
  };
  return (
    <AuthCard title="Choose a new password" subtitle="Every device will be signed out.">
      {valid === null ? <Skeleton className="h-24" /> : done ? (
        <div className="space-y-4">
          <Notice tone="ok">{done}</Notice>
          <Link href="/login"><Button variant="primary" className="w-full justify-center">Sign in</Button></Link>
        </div>
      ) : !valid ? (
        <div className="space-y-4">
          <Notice tone="error">{problem}</Notice>
          <Link href="/forgot-password"><Button className="w-full justify-center">Request a new link</Button></Link>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <Field label="New password" hint="At least 10 characters."><Input type="password" required minLength={10} value={pw.a} onChange={(e) => setPw({ ...pw, a: e.target.value })} autoComplete="new-password" /></Field>
          <Field label="Repeat it"><Input type="password" required minLength={10} value={pw.b} onChange={(e) => setPw({ ...pw, b: e.target.value })} autoComplete="new-password" /></Field>
          {err && <Notice tone="error">{err}</Notice>}
          <Button variant="primary" className="w-full justify-center" loading={busy} type="submit">Save new password</Button>
        </form>
      )}
    </AuthCard>
  );
}
