"use client";

import { Copy, KeyRound, Trash2, UserPlus, Users } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Field, Input, Notice, PageHeader, Select, Skeleton, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";
import { canManage, useMe } from "@/lib/session";

const ROLE_HELP: Record<string, string> = {
  admin: "Everything, including plan, billing and team",
  editor: "Create, edit, render and publish content",
  viewer: "Read-only access",
};

export default function TeamPage() {
  const { me, reload: reloadMe } = useMe();
  const { data: t, reload } = useData<any>("/api/team");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("editor");
  const [link, setLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [wsName, setWsName] = useState<string | null>(null);
  const [pw, setPw] = useState({ current: "", new: "" });
  if (!t || !me) return <><PageHeader eyebrow="Account" title="Team" /><Skeleton className="h-80" /></>;
  const manage = canManage(me);
  const full = t.seats_used >= t.seats;

  const invite = async () => {
    setBusy(true);
    try {
      const r = await api<any>("/api/team/invites", { body: { email, role } });
      setLink(r.link);
      setEmail("");
      reload();
    } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
  };
  const call = async (path: string, method: string, body?: any, msg?: string) => {
    try {
      await api(path, { method, body });
      if (msg) toast.ok(msg);
      reload();
    } catch (e: any) { toast.error(e.message); }
  };

  return (
    <>
      <PageHeader eyebrow="Account" title="Team" subtitle="Everyone in a workspace shares its content, plan and credit wallet." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2" title={<span className="flex items-center gap-2"><Users className="h-4 w-4" />Members</span>}
          action={<span className="text-xs text-muted">{t.seats_used} of {t.seats} seats used · {t.plan.name}</span>}>
          <ul className="divide-y divide-line">
            {t.members.map((m: any) => (
              <li key={m.user_id} className="flex flex-wrap items-center gap-3 py-3">
                <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-white/5 text-xs font-semibold text-soft">{(m.name || m.email)[0].toUpperCase()}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm text-cream">{m.name || m.email} {m.you && <span className="text-xs text-muted">(you)</span>}</div>
                  <div className="truncate text-[11px] text-muted">{m.email} · joined {fmt.date(m.since).split(",")[0]}</div>
                </div>
                {m.role === "owner" || !manage || m.you ? <Badge tone={m.role === "owner" ? "violet" : "gray"}>{m.role}</Badge> : (
                  <Select value={m.role} onChange={(e) => call(`/api/team/members/${m.user_id}`, "PATCH", { role: e.target.value }, "Role updated")} className="!w-28">
                    <option value="admin">admin</option><option value="editor">editor</option><option value="viewer">viewer</option>
                  </Select>
                )}
                {m.role !== "owner" && (manage || m.you) && (
                  <Button size="sm" variant="ghost" title={m.you ? "Leave workspace" : "Remove"} onClick={() => {
                    if (!confirm(m.you ? "Leave this workspace?" : `Remove ${m.email} from this workspace?`)) return;
                    call(`/api/team/members/${m.user_id}`, "DELETE", undefined, m.you ? "You left the workspace" : "Removed").then(() => { if (m.you) window.location.href = "/"; });
                  }}><Trash2 className="h-3.5 w-3.5" /></Button>
                )}
              </li>
            ))}
          </ul>
          {t.invites.length > 0 && (
            <>
              <div className="mb-2 mt-5 text-[11px] uppercase tracking-wider text-muted">Pending invites (count as seats)</div>
              <ul className="divide-y divide-line">
                {t.invites.map((i: any) => (
                  <li key={i.id} className="flex items-center gap-3 py-2 text-xs">
                    <span className="flex-1 text-soft">{i.email}</span><Badge>{i.role}</Badge>
                    <span className="text-muted">expires {fmt.date(i.expires_at).split(",")[0]}</span>
                    {manage && <Button size="sm" variant="ghost" onClick={() => call(`/api/team/invites/${i.id}`, "DELETE", undefined, "Invite revoked")}>Revoke</Button>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>

        <div className="space-y-6">
          {manage && (
            <Card title={<span className="flex items-center gap-2"><UserPlus className="h-4 w-4" />Invite someone</span>}>
              {full ? (
                <Notice tone="warn">All {t.seats} seat{t.seats > 1 ? "s" : ""} on {t.plan.name} are in use. <Link href="/pricing" className="underline">Upgrade</Link> for more seats.</Notice>
              ) : (
                <div className="space-y-3">
                  <Field label="Email"><Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="teammate@company.com" /></Field>
                  <Field label="Role" hint={ROLE_HELP[role]}>
                    <Select value={role} onChange={(e) => setRole(e.target.value)}>
                      <option value="editor">Editor</option><option value="viewer">Viewer</option><option value="admin">Admin</option>
                    </Select>
                  </Field>
                  <Button variant="primary" className="w-full justify-center" loading={busy} disabled={!email.includes("@")} onClick={invite}>Create invite link</Button>
                </div>
              )}
              {link && (
                <div className="mt-4 space-y-2">
                  <Notice tone="ok">Invite created. No email service is connected, so send this link to them yourself. It works once and expires in 7 days.</Notice>
                  <div className="flex gap-2">
                    <Input readOnly value={link} onFocus={(e) => e.target.select()} />
                    <Button onClick={() => { navigator.clipboard.writeText(link); toast.ok("Link copied"); }}><Copy className="h-3.5 w-3.5" /></Button>
                  </div>
                </div>
              )}
            </Card>
          )}
          {manage && (
            <Card title="Workspace">
              <Field label="Name"><Input value={wsName ?? me.workspace.name} onChange={(e) => setWsName(e.target.value)} /></Field>
              <Button className="mt-3" disabled={wsName == null || !wsName.trim()} onClick={async () => { await call("/api/workspace", "PATCH", { name: wsName }, "Renamed"); setWsName(null); reloadMe(); }}>Save</Button>
            </Card>
          )}
          <Card title={<span className="flex items-center gap-2"><KeyRound className="h-4 w-4" />Your password</span>}>
            <div className="space-y-3">
              <Field label="Current password"><Input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
              <Field label="New password" hint="At least 10 characters. You’ll be signed out everywhere."><Input type="password" autoComplete="new-password" value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} /></Field>
              <Button disabled={!pw.current || pw.new.length < 10} onClick={async () => {
                try { await api("/api/auth/password", { body: pw }); window.location.href = "/login"; } catch (e: any) { toast.error(e.message); }
              }}>Change password</Button>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
