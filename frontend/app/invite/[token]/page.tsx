"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthCard, AuthForm } from "@/components/AuthForm";
import { Button, Notice, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";

export default function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const [info, setInfo] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [me, setMe] = useState<any>(undefined);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api(`/api/invites/${token}`).then(setInfo).catch((e) => setErr(e.message));
    api("/api/auth/me").then(setMe).catch(() => setMe(null));
  }, [token]);
  const accept = async () => {
    setBusy(true);
    try {
      await api(`/api/invites/${token}/accept`, { method: "POST" });
      window.location.href = "/";
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  if (err) return <AuthCard title="Invite"><Notice tone="error">{err}</Notice></AuthCard>;
  if (!info || me === undefined) return <AuthCard title="Invite"><Skeleton className="h-40" /></AuthCard>;
  const sub = <>You’ve been invited to <b className="text-cream">{info.workspace}</b> as <b className="text-cream">{info.role}</b>.</>;
  if (me) {
    return (
      <AuthCard title="Join the workspace" subtitle={sub}>
        {me.user.email !== info.email
          ? <Notice tone="warn">This invite is for {info.email}, but you’re signed in as {me.user.email}. Sign out and sign in with that email to accept it.</Notice>
          : <Button variant="primary" className="w-full justify-center" loading={busy} onClick={accept}>Accept invite</Button>}
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Join the workspace" subtitle={sub}
      footer={info.has_account ? <>You already have an account: <a className="text-teal hover:underline" href={`/login?next=/invite/${token}`}>sign in</a> to accept.</> : null}>
      {info.has_account ? <AuthForm mode="login" lockedEmail={info.email} onDone={accept} /> : <AuthForm mode="signup" invite={token} lockedEmail={info.email} />}
    </AuthCard>
  );
}
