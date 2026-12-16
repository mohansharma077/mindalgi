"use client";

import { CheckCircle2, Link2, LogOut, RefreshCw, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Notice, PageHeader, Skeleton, Stat, Toggle, toast } from "@/components/ui";
import { api, fmt, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";
import { useMe } from "@/lib/session";

const SCOPE_INFO: Record<string, string> = {
  "user.info.basic": "Display name & avatar",
  "user.info.profile": "Username / profile link",
  "user.info.stats": "Follower, like and video counts",
  "video.list": "Your public videos and their view/like/comment/share counts",
  "video.upload": "Send videos to your TikTok inbox as drafts",
  "video.publish": "Post directly to your TikTok, only after you approve each post",
};

export default function TikTokPage() {
  const { data, reload } = useData<any>("/api/tiktok/status");
  const { me } = useMe();
  const isAdmin = me?.user.role === "ADMIN";
  const err = useQueryParam("error");
  const ok = useQueryParam("connected");
  const [busy, setBusy] = useState(false);
  const [videos, setVideos] = useState<any[] | null>(null);
  useEffect(() => { if (err) toast.error(`TikTok connection failed: ${err}`); if (ok) toast.ok("TikTok account connected"); }, [err, ok]);
  if (!data) return <Skeleton className="h-96" />;
  const acc = data.account;

  return (
    <>
      <PageHeader eyebrow="Official TikTok integration" title="TikTok Account"
        subtitle="Connected through TikTok’s official Login Kit (OAuth). You sign in on tiktok.com — Mindalgi never sees your password. Tokens are encrypted at rest and can be revoked any time." />

      {!data.configured ? (
        <Card>
          {isAdmin ? <>
            <Notice tone="warn">TikTok developer credentials are missing. Follow the steps below, then add <b>TIKTOK_CLIENT_KEY</b> and <b>TIKTOK_CLIENT_SECRET</b> in <Link href="/admin?tab=integrations" className="underline">Admin → Integrations</Link>.</Notice>
            <Setup redirect={data.redirect_uri} />
          </> : <Notice>Connecting TikTok isn&apos;t available right now. You can still make videos and post them by hand from the Publishing Calendar.</Notice>}
        </Card>
      ) : !acc ? (
        <Card>
          <div className="flex flex-col items-center py-8 text-center">
            <div className="mb-4 rounded-2xl bg-violet/10 p-4"><Link2 className="h-8 w-8 text-[#b9a8ff]" /></div>
            <div className="text-lg font-semibold">Connect your TikTok account</div>
            <p className="mt-1 max-w-md text-sm text-muted">You’ll be redirected to TikTok to approve these permissions:</p>
            <div className="mt-4 grid max-w-xl gap-1.5 text-left text-xs">
              {data.scopes_requested.map((s: string) => <div key={s} className="flex gap-2"><ShieldCheck className="h-4 w-4 shrink-0 text-teal" /><span><b className="text-soft">{s}</b> — <span className="text-muted">{SCOPE_INFO[s]}</span></span></div>)}
            </div>
            <Button variant="primary" className="mt-6" loading={busy} onClick={async () => {
              setBusy(true);
              try { const r = await api("/api/tiktok/connect", { method: "POST" }); window.location.href = r.authorize_url; } catch (e: any) { toast.error(e.message); setBusy(false); }
            }}>Continue to TikTok</Button>
            {isAdmin && <p className="mt-3 text-[11px] text-muted">Admin only: the redirect URI registered in the TikTok developer app must be exactly <code className="text-soft">{data.redirect_uri}</code></p>}
          </div>
        </Card>
      ) : (
        <>
          <Card>
            <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
              <div className="flex items-center gap-4">
                {acc.avatar_url ? <img src={acc.avatar_url} alt="" className="h-14 w-14 rounded-full" /> : <div className="h-14 w-14 rounded-full bg-white/10" />}
                <div>
                  <div className="flex items-center gap-2 text-lg font-semibold">{acc.display_name || "TikTok account"} <CheckCircle2 className="h-4 w-4 text-teal" /></div>
                  <div className="text-sm text-muted">{acc.username ? `@${acc.username}` : acc.open_id}</div>
                  <div className="mt-1 flex flex-wrap gap-1">{acc.scopes.split(",").map((s: string) => <Badge key={s}>{s}</Badge>)}</div>
                </div>
              </div>
              <div className="flex gap-2">
                <Button onClick={async () => { try { await api("/api/tiktok/refresh", { method: "POST" }); reload(); toast.ok("Profile refreshed"); } catch (e: any) { toast.error(e.message); } }}><RefreshCw className="h-4 w-4" />Refresh</Button>
                <Button variant="danger" onClick={async () => { if (!confirm("Disconnect and revoke Mindalgi’s access to this TikTok account?")) return; await api("/api/tiktok/disconnect", { method: "POST" }); reload(); toast.ok("Disconnected"); }}><LogOut className="h-4 w-4" />Disconnect</Button>
              </div>
            </div>
            <div className="mt-2 text-[11px] text-muted">Token expires {fmt.date(acc.access_expires_at)} (auto-refreshes) · connected {fmt.date(acc.created_at)}</div>
          </Card>
          <Capabilities />
          <div className="mt-4 grid grid-cols-2 gap-4 md:grid-cols-4">
            <Stat label="Followers" value={fmt.n(acc.follower_count)} />
            <Stat label="Following" value={fmt.n(acc.following_count)} />
            <Stat label="Likes" value={fmt.n(acc.likes_count)} accent="teal" />
            <Stat label="Videos" value={fmt.n(acc.video_count)} />
          </div>
          <Card title="Your TikTok videos (Display API)" className="mt-4" action={<Button size="sm" onClick={async () => { try { setVideos(await api("/api/tiktok/videos")); } catch (e: any) { toast.error(e.message); } }}>Load</Button>}>
            {!videos ? <Empty title="Load your public videos to link them to Mindalgi content" /> : !videos.length ? <Empty title="No public videos returned" /> : (
              <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
                {videos.map((v) => (
                  <a key={v.id} href={v.share_url} target="_blank" rel="noreferrer" className="rounded-xl border border-line p-2 text-xs hover:border-teal/40">
                    {v.cover_image_url && <img src={v.cover_image_url} alt="" className="aspect-[9/16] w-full rounded-lg object-cover" />}
                    <div className="mt-1 line-clamp-2">{v.title}</div>
                    <div className="mt-1 text-muted">{fmt.n(v.view_count)} views · id {v.id}</div>
                  </a>
                ))}
              </div>
            )}
          </Card>
        </>
      )}

      <Card title="What TikTok allows (and what it doesn’t)" className="mt-4">
        <div className="grid gap-4 text-xs leading-relaxed text-muted md:grid-cols-2">
          <ul className="space-y-1.5">
            <li>✓ Sign in on TikTok&apos;s own page; your profile and follower stats</li>
            <li>✓ Send to inbox as draft (<b className="text-soft">video.upload</b>) — you finish posting in the app</li>
            <li>✓ Direct Post (<b className="text-soft">video.publish</b>) — {data?.review_pending ? <b className="text-amber">until TikTok finishes reviewing Mindalgi, only to a private TikTok account, as &quot;Only me&quot;</b> : "public or private, as you choose"}</li>
            <li>✓ Views, likes, comments, shares per video</li>
          </ul>
          <ul className="space-y-1.5">
            <li>✗ Scheduling on TikTok&apos;s side — Mindalgi sends your approved post at the time you choose</li>
            <li>✗ Reading comments, saves, watch time, retention — enter from TikTok Studio manually</li>
            <li>✗ Trend lists — TikTok has no public API for them; Discover uses public sources and says so</li>
            <li>✗ Password login or browser automation — never used</li>
          </ul>
        </div>
      </Card>
    </>
  );
}

function Setup({ redirect }: { redirect: string }) {
  return (
    <ol className="mt-4 list-decimal space-y-2 pl-5 text-sm text-soft">
      <li>Create a developer account at <a className="text-teal underline" href="https://developers.tiktok.com/" target="_blank" rel="noreferrer">developers.tiktok.com</a> and create an app.</li>
      <li>Add products: <b>Login Kit</b>, <b>Display API</b> (optional analytics) and <b>Content Posting API</b> (enable Direct Post if you want API publishing).</li>
      <li>Request scopes: user.info.basic, user.info.profile, user.info.stats, video.list, video.upload, video.publish.</li>
      <li>Register the redirect URI: <code className="rounded bg-black/30 px-1.5 py-0.5 text-xs">{redirect}</code>. TikTok may require HTTPS — see docs/TIKTOK_SETUP.md for using a tunnel.</li>
      <li>Copy the Client key and Client secret into Settings → Credentials.</li>
      <li>Submit for review when ready. Until approved, use Sandbox mode with your own account as a target user; Direct Posts stay private.</li>
    </ol>
  );
}


function Capabilities() {
  const { me } = useMe();
  const isAdmin = me?.user.role === "ADMIN";
  const { data: cap, reload } = useData<any>("/api/tiktok/capabilities");
  if (!cap) return null;
  const modeLabel: Record<string, string> = { direct: "Direct Post", draft: "Send to TikTok drafts", manual: "Manual upload" };
  return (
    <Card title="Your actual permissions" className="mt-4" action={<Button size="sm" onClick={reload}><RefreshCw className="h-3.5 w-3.5" />Re-check</Button>}>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-1.5 text-xs">
          {cap.features.map((f: any) => (
            <div key={f.scope} className="flex gap-2">
              <span className={f.granted ? "text-teal" : "text-rose"}>{f.granted ? "✓" : "✗"}</span>
              <span><b className="text-soft">{f.scope}</b> <span className="text-muted">— {f.description}</span></span>
            </div>
          ))}
        </div>
        <div className="space-y-2 text-xs">
          <div className="rounded-xl border border-line bg-black/20 p-3">
            <div className="text-muted">Publishing method Mindalgi will use</div>
            <div className="mt-0.5 text-base font-semibold text-cream">{modeLabel[cap.recommended_mode]}</div>
          </div>
          {cap.review_pending && (
            <Notice>Until TikTok finishes reviewing Mindalgi, posting directly only works if your <b>TikTok account is private</b> (TikTok app → Profile → menu → Settings and privacy → Privacy → Private account), and posts go up as Only me. Drafts sent to your TikTok inbox work normally: you finish and post them in the TikTok app.</Notice>
          )}
          {isAdmin && (
            <div className="rounded-xl border border-line bg-black/20 p-3">
              <Toggle checked={!!cap.app_reviewed} label="TikTok has approved Mindalgi's app review"
                onChange={async (v) => {
                  try { await api("/api/settings/tiktok_platform", { method: "PUT", body: { value: { app_reviewed: v } } }); toast.ok(v ? "Marked as approved" : "Marked as in review"); reload(); }
                  catch (e: any) { toast.error(e.message); }
                }} />
              <div className="mt-1 text-[11px] text-muted">TikTok doesn&apos;t report this through its API. Turn it on only after TikTok emails that the audit passed; until then customers are told to use a private account and Only me.</div>
            </div>
          )}
          {isAdmin && cap.creator_info && (
            <div className="rounded-xl border border-line bg-black/20 p-3">
              <div className="text-muted">Live creator_info from TikTok</div>
              <div className="mt-1">Privacy options: {cap.creator_info.privacy_level_options?.join(", ") || "—"}</div>
              <div>Max video length: {cap.creator_info.max_video_post_duration_sec ?? "—"}s</div>
            </div>
          )}
          {isAdmin && cap.creator_info_error && <Notice tone="warn">creator_info check failed: {cap.creator_info_error}</Notice>}
          {isAdmin && <ul className="list-disc space-y-1 pl-4 text-[11px] text-muted">{cap.notes.map((n: string) => <li key={n}>{n}</li>)}</ul>}
        </div>
      </div>
    </Card>
  );
}
