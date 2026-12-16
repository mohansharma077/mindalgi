"use client";

import { ArrowUpRight, CheckCircle2, Clock, Eye, Film, Flame, Lightbulb, Link2, Scissors, ShieldCheck, Sparkles, TrendingUp, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import Link from "next/link";
import { AreaSeries } from "@/components/Charts";
import { Badge, Button, Card, Empty, Notice, PageHeader, ScoreRing, Skeleton, Stat, StatusBadge } from "@/components/ui";
import { fmt, useData } from "@/lib/api";
import { useMe } from "@/lib/session";

const STAGES = [
  ["discovered", "Discovered"], ["approved", "Approved"], ["in_production", "In production"],
  ["ready_to_publish", "Ready"], ["published", "Published"], ["performing", "Performing"],
] as const;

export default function Overview() {
  const { data: d, loading } = useData<any>("/api/overview", 30000);
  const { me } = useMe();
  const isAdmin = me?.user.role === "ADMIN";
  const [hideStart, setHideStart] = useState(true);
  useEffect(() => setHideStart(localStorage.getItem("mindalgi.hideStartHere") === "1"), []);
  if (loading || !d) {
    return (
      <div className="grid gap-4 md:grid-cols-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-32" />)}</div>
    );
  }
  const noMetrics = d.total_views === null;
  return (
    <>
      <PageHeader
        eyebrow="Studio overview"
        title="Good to see you, director."
        subtitle="Everything your content machine discovered, produced and learned — in one place."
        actions={<>
          <Link href="/discover"><Button><TrendingUp className="h-4 w-4" />Run research</Button></Link>
          <Link href="/ideas"><Button variant="primary"><Sparkles className="h-4 w-4" />Make a video</Button></Link>
        </>}
      />

      {d.videos_made === 0 && !hideStart && <StartHere tiktok={d.tiktok_connected} onHide={() => { localStorage.setItem("mindalgi.hideStartHere", "1"); setHideStart(true); }} />}

      {(!d.ai_configured || !d.tiktok_connected) && (
        <div className="mb-6 grid gap-3 md:grid-cols-2">
          {!d.ai_configured && !isAdmin && (
            <Notice>AI writing is switched off for now, so video ideas come from Mindalgi&apos;s curated library and scripts start from proven templates you can edit.</Notice>
          )}
          {!d.ai_configured && isAdmin && (d.ai_key_saved
            ? <Notice>Offline mode: your Anthropic key is saved but AI generation is switched off, so ideas come from the curated offline bank and scripts from templates. <Link className="underline" href="/settings?tab=ai">Turn it on</Link> when your account has credits.</Notice>
            : <Notice>Claude isn’t configured yet, so ideas come from the curated offline bank and scripts from templates. <Link className="underline" href="/settings">Add your Anthropic key</Link> to unlock live, trend-driven generation.</Notice>)}
          {!d.tiktok_connected && <Notice tone="warn">TikTok isn’t connected. You can still produce videos and publish manually. <Link className="underline" href="/tiktok">Connect your account</Link> for publishing and real analytics.</Notice>}
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Published videos" value={fmt.n(d.published_videos)} icon={<Film className="h-4 w-4" />} hint={`${d.videos_to_review} rendered, awaiting review`} />
        <Stat label="Total views" value={noMetrics ? "—" : fmt.n(d.total_views)} icon={<Eye className="h-4 w-4" />} accent="teal"
          hint={noMetrics ? "No metrics yet (never estimated)" : `Baseline median ${fmt.n(d.baseline_median_views)} / video`} />
        <Stat label="Followers gained" value={d.followers_gained === null ? "—" : `+${fmt.n(d.followers_gained)}`} icon={<Users className="h-4 w-4" />}
          hint={d.follower_count !== null ? `${fmt.n(d.follower_count)} followers now` : "Connect TikTok to track"} />
        <Stat label="Awaiting approval" value={d.awaiting_approval} icon={<ShieldCheck className="h-4 w-4" />} accent="amber"
          hint={<Link href="/calendar" className="text-teal hover:underline">Review queue →</Link>} />
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <Card title="Content pipeline" className="lg:col-span-2">
          <div className="grid grid-cols-3 gap-2 md:grid-cols-6">
            {STAGES.map(([k, label], i) => (
              <div key={k} className="relative rounded-xl border border-line bg-black/20 p-3">
                <div className="text-[11px] text-muted">{label}</div>
                <div className="mt-1 text-2xl font-semibold">{d.pipeline[k] ?? 0}</div>
                {i < STAGES.length - 1 && <div className="absolute -right-1.5 top-1/2 hidden h-px w-3 bg-line md:block" />}
              </div>
            ))}
          </div>
          <div className="mt-5">
            <div className="mb-2 text-xs font-medium text-muted">Total views by publish date</div>
            {d.views_timeline.length ? <AreaSeries data={d.views_timeline} x="date" y="views" height={180} fmt={(v) => fmt.n(v)} />
              : <Empty title="No performance data yet">Views appear here once published videos have metrics from TikTok (or entered from TikTok Studio). Nothing is estimated.</Empty>}
          </div>
        </Card>

        <Card title="Best-performing video">
          {d.best_video ? (
            <div>
              {d.best_video.thumbnail && <img src={`/api/media/${d.best_video.thumbnail}`} alt="" className="mb-3 aspect-[9/16] w-28 rounded-xl object-cover" />}
              <div className="font-medium">{d.best_video.title}</div>
              <div className="mt-1 text-xs text-muted">“{d.best_video.hook}”</div>
              <div className="mt-3 flex gap-2"><Badge tone="teal">{fmt.n(d.best_video.views)} views</Badge>{d.best_video.vs_baseline && <Badge tone="violet">{d.best_video.vs_baseline}× baseline</Badge>}</div>
            </div>
          ) : <Empty title="Nothing published yet" icon={<Flame className="h-6 w-6" />}>Your top video will appear here with how it compares to your own baseline.</Empty>}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Top opportunities" action={<Link href="/ideas" className="text-xs text-teal hover:underline">All ideas</Link>}>
          {d.top_ideas.length === 0 ? <Empty title="No ideas yet" icon={<Lightbulb className="h-6 w-6" />} action={<Link href="/discover"><Button size="sm">Run a research cycle</Button></Link>} /> : (
            <div className="space-y-2">
              {d.top_ideas.map((i: any) => (
                <Link key={i.id} href={`/ideas?id=${i.id}`} className="flex items-center gap-3 rounded-xl p-2 hover:bg-white/[0.04]">
                  <ScoreRing score={i.opportunity_score} size={38} />
                  <div className="min-w-0">
                    <div className="truncate text-sm">{i.title}</div>
                    <div className="truncate text-[11px] text-muted">{i.territory}</div>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </Card>

        <Card title="Upcoming & awaiting" action={<Link href="/calendar" className="text-xs text-teal hover:underline">Calendar</Link>}>
          {d.upcoming.length === 0 ? <Empty title="Queue is empty" icon={<Clock className="h-6 w-6" />}>Render a video in the Editor, then schedule it.</Empty> : (
            <div className="space-y-2">
              {d.upcoming.map((p: any) => (
                <div key={p.id} className="flex items-center gap-3 rounded-xl p-2">
                  {p.thumbnail ? <img src={p.thumbnail} className="h-14 w-8 rounded-md object-cover" alt="" /> : <div className="h-14 w-8 rounded-md bg-white/5" />}
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm">{p.caption || "Untitled"}</div>
                    <div className="text-[11px] text-muted">{p.scheduled_at ? fmt.date(p.scheduled_at) : "Not scheduled"} · {p.mode}</div>
                  </div>
                  <StatusBadge status={p.status} />
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card title="Current strategy" action={<Link href="/strategy" className="text-xs text-teal hover:underline">Open</Link>}>
          <p className="font-serif text-lg italic leading-snug text-cream/90">{d.strategy.current || d.strategy.positioning}</p>
          <div className="mt-3 flex flex-wrap gap-1.5">{d.strategy.pillars.map((p: string) => <Badge key={p} tone="violet">{p}</Badge>)}</div>
          <div className="mt-4 space-y-2">
            {d.lessons.length === 0 ? <div className="text-xs text-muted">No data-backed lessons yet — they appear after 3+ videos have metrics.</div> :
              d.lessons.map((l: any) => <div key={l.id} className="text-xs text-soft"><Badge>{l.category}</Badge> {l.insight}</div>)}
          </div>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Trending signals (latest cycle)" action={<Link href="/discover" className="text-xs text-teal hover:underline">Discover</Link>}>
          {d.signals.length === 0 ? <Empty title="No signals yet">Run research to pull live signals from Wikipedia, Hacker News and any sources you’ve configured.</Empty> : (
            <div className="divide-y divide-line">
              {d.signals.map((s: any) => (
                <a key={s.id} href={s.url} target="_blank" rel="noreferrer" className="flex items-center justify-between gap-3 py-2 text-sm hover:text-teal">
                  <span className="truncate">{s.title}</span>
                  <span className="flex shrink-0 items-center gap-2 text-[11px] text-muted">{fmt.n(s.metric_value)} <Badge>{s.source}</Badge><ArrowUpRight className="h-3 w-3" /></span>
                </a>
              ))}
            </div>
          )}
        </Card>
        <Card title="Spend this month">
          <div className="flex items-end gap-6">
            <div><div className="text-3xl font-semibold">{fmt.usd(d.costs.month_usd)}</div><div className="text-xs text-muted">of {fmt.usd(d.costs.monthly_limit_usd)} monthly budget</div></div>
            <div><div className="text-xl font-semibold">{fmt.usd(d.costs.today_usd)}</div><div className="text-xs text-muted">today (limit {fmt.usd(d.costs.daily_limit_usd)})</div></div>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-white/5"><div className="h-full rounded-full bg-gradient-to-r from-violet to-teal" style={{ width: `${Math.min(100, (d.costs.month_usd / Math.max(0.01, d.costs.monthly_limit_usd)) * 100)}%` }} /></div>
          <div className="mt-4"><AreaSeries data={d.costs.daily.slice(-14)} x="date" y="usd" height={120} fmt={(v) => `$${v.toFixed(2)}`} /></div>
        </Card>
      </div>
    </>
  );
}


function StartHere({ tiktok, onHide }: { tiktok: boolean; onHide: () => void }) {
  const steps = [
    { icon: Scissors, title: "Turn a long video into clips", body: "Upload a video you own, or paste a link to one. Mindalgi finds the best moments and cuts vertical clips with captions.", href: "/clipping", cta: "Open AI Video Clipper" },
    { icon: Lightbulb, title: "Pick an idea and write a script", body: "Browse scored ideas for your niche, then turn one into a short-form script you can edit line by line.", href: "/ideas", cta: "See ideas" },
    { icon: Link2, title: "Connect TikTok", body: "Sign in on TikTok's own page to send drafts, post after you approve, and see real analytics.", href: "/tiktok", cta: tiktok ? "Connected" : "Connect TikTok", done: tiktok },
  ];
  return (
    <Card className="mb-6" title="Start here" action={<button onClick={onHide} className="flex items-center gap-1 text-[11px] text-muted hover:text-soft"><X className="h-3 w-3" />Hide</button>}>
      <p className="-mt-1 mb-4 text-xs text-muted">Three ways to get your first video out. Nothing posts until you approve it.</p>
      <div className="grid gap-3 md:grid-cols-3">
        {steps.map((s, i) => (
          <div key={s.title} className="flex flex-col rounded-2xl border border-line bg-black/20 p-4">
            <div className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-white/[0.06] text-[11px] font-semibold text-soft">{i + 1}</span>
              <s.icon className="h-4 w-4 text-teal" />
            </div>
            <div className="mt-3 text-sm font-semibold text-cream">{s.title}</div>
            <p className="mt-1 flex-1 text-xs leading-relaxed text-muted">{s.body}</p>
            <div className="mt-3">
              {s.done ? <span className="flex items-center gap-1.5 text-xs text-teal"><CheckCircle2 className="h-3.5 w-3.5" />Connected</span>
                : <Link href={s.href}><Button size="sm" variant={i === 0 ? "primary" : "subtle"}>{s.cta}</Button></Link>}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
