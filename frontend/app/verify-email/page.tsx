"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AuthCard, ResendVerification } from "@/components/AuthForm";
import { Button, Field, Input, Notice, Skeleton } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useHashToken } from "@/lib/hashToken";

export default function VerifyEmailPage() {
  const token = useHashToken();
  const [state, setState] = useState<{ ok?: boolean; message?: string; code?: string }>({});
  const [email, setEmail] = useState("");
  const sent = useRef(false);
  useEffect(() => {
    if (!token || sent.current) return;
    sent.current = true; // the link is single-use: post it exactly once
    api<any>("/api/auth/verify-email", { body: { token } })
      .then((r) => setState({ ok: true, message: r.message }))
      .catch((e) => setState({ ok: false, message: e instanceof ApiError ? e.message : "Couldn't check the link", code: e?.detail?.code }));
  }, [token]);
  return (
    <AuthCard title="Confirm your email" subtitle="One step before you can sign in.">
      {token === undefined || (token && state.ok === undefined) ? <Skeleton className="h-20" /> : state.ok ? (
        <div className="space-y-4">
          <Notice tone="ok">{state.message}</Notice>
          <Link href="/login"><Button variant="primary" className="w-full justify-center">Sign in</Button></Link>
        </div>
      ) : (
        <div className="space-y-4">
          <Notice tone={token ? "error" : "info"}>{token ? state.message : "Open the link from the confirmation email we sent you. You can send a new one below."}</Notice>
          {state.code === "used_token" && <p className="text-sm text-soft">If you already confirmed, just <Link href="/login" className="text-teal underline">sign in</Link>.</p>}
          <Field label="Your email"><Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" /></Field>
          <ResendVerification email={email} />
        </div>
      )}
    </AuthCard>
  );
}
