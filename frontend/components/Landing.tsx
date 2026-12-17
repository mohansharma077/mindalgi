"use client";

import {
  BadgeCheck, BarChart3, Brain, CalendarClock, Coins, Compass, Eye, Lightbulb, Lock, PenLine, Scissors, ShieldCheck,
  Sparkles, Tag, Wand2,
} from "lucide-react";
import Link from "next/link";
import { useData } from "@/lib/api";
import { Button } from "./ui";

const STEPS = [
  { icon: Compass, title: "Discover", body: "Research what's being talked about in your niche, from public sources. Anything estimated is labelled as an estimate." },
  { icon: Lightbulb, title: "Ideate", body: "Turn research into scored video ideas, each with a hook, an angle and a visual style." },
  { icon: PenLine, title: "Script", body: "Write tight short-form scripts with a strong opening, clear beats and an ending that invites comments." },
  { icon: Sparkles, title: "Produce", body: "Generate visuals, voice-over, motion graphics and captions, then render a vertical video ready to post." },
  { icon: CalendarClock, title: "Publish & learn", body: "Approve each post, publish through TikTok's official API or by hand, and learn from how it performs." },
];

const FEATURES: { icon: any; title: string; body: string; needs?: string }[] = [
  { icon: Scissors, title: "AI Video Clipper", body: "Find the strongest moments in your long videos and cut them into vertical clips with captions, jump cuts and reframing." },
  { icon: Compass, title: "Trend research", body: "Pulls public signals together into one view, and shows clearly when data is estimated or unavailable." },
  { icon: PenLine, title: "Script Studio", body: "Hooks, beats and on-screen text written for short-form attention spans, with every edit in your hands." },
  { icon: Sparkles, title: "AI Video Studio", body: "Storyboards shot by shot, with images and video clips from the AI providers you choose, and the cost shown first.", needs: "ai_video" },
  { icon: Wand2, title: "Animation Studio", body: "Motion-graphic scenes, kinetic captions and transitions rendered on your own server." },
  { icon: CalendarClock, title: "Publishing calendar", body: "Plan your week, send drafts to your TikTok inbox, or post directly once TikTok has approved the app." },
  { icon: BarChart3, title: "Analytics", body: "Views, likes, comments and shares from TikTok, plus the Studio numbers you add yourself. Nothing invented." },
  { icon: Brain, title: "AI Strategy", body: "Lessons drawn from your own results, and reply suggestions for comments that you choose whether to post." },
];

const PRINCIPLES = [
  { icon: BadgeCheck, title: "You approve every post", body: "Nothing goes out until you say so. Automatic publishing only exists if you switch it on yourself." },
  { icon: Lock, title: "Official TikTok access only", body: "You sign in on TikTok's own page. Mindalgi never asks for your TikTok password and never automates the app." },
  { icon: Tag, title: "Honest labels", body: "AI-generated content can be labelled as such on TikTok, and estimates are always marked as estimates." },
  { icon: ShieldCheck, title: "No fake engagement", body: "No bought views, bot comments or fake followers. Growth comes from better videos." },
  { icon: Coins, title: "Costs before calls", body: "Any paid AI step shows its estimated cost first and stays within the budget you set." },
  { icon: Eye, title: "Your keys stay private", body: "Provider keys are encrypted on the server and never sent to anyone's browser." },
];

const FAQ = [
  { q: "Do I need a TikTok account to start?", a: "No. You can research, script and render videos straight away and post them by hand. Connecting TikTok adds drafts, scheduling and real analytics." },
  { q: "Will Mindalgi post without asking me?", a: "No. Every post waits for your approval. Automatic publishing is off unless you deliberately turn it on and confirm it." },
  { q: "Who owns the videos I make?", a: "You do. Use voices and music you have the rights to; the built-in voices are licensed for this use." },
  { q: "What does it cost?", a: "There's a free plan to try it. Paid plans add more monthly credits, AI-video minutes and team seats. Every tool is on every plan." },
];

export default function Landing() {
  const { data } = useData<any>("/api/billing/plans"); // public: which AI features are switched on right now
  const av: Record<string, boolean> = data?.available || {};
  return (
    <div className="animate-fade-in">
      {/* hero */}
      <section className="mx-auto max-w-3xl pt-10 text-center md:pt-16">
        <div className="mb-4 text-[11px] uppercase tracking-[0.2em] text-teal">AI creator studio for short-form video</div>
        <h1 className="font-serif text-5xl italic leading-[1.05] text-cream md:text-6xl">
          From idea to posted video,<br /><span className="gradient-text not-italic font-sans font-semibold">in one studio.</span>
        </h1>
        <p className="mx-auto mt-5 max-w-xl text-[15px] leading-relaxed text-muted">
          Mindalgi researches what your audience cares about, writes the script, produces the video and helps you publish it to TikTok.
          It learns from every post, and you stay in charge of what goes out.
        </p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Link href="/signup"><Button variant="primary">Start free</Button></Link>
          <Link href="/pricing"><Button>See pricing</Button></Link>
        </div>
        <p className="mt-3 text-[11px] text-muted">Free plan available. No card needed to start.</p>
      </section>

      {/* real output from the AI Video Clipper */}
      <Showcase />

      {/* how it works */}
      <section className="mt-20">
        <h2 className="text-center text-xs uppercase tracking-[0.2em] text-muted">How it works</h2>
        <ol className="mt-6 grid gap-3 md:grid-cols-5">
          {STEPS.map((s, i) => (
            <li key={s.title} className="glass rounded-2xl p-4">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-white/[0.06] text-[11px] font-semibold text-soft">{i + 1}</span>
                <s.icon className="h-4 w-4 text-teal" />
              </div>
              <div className="mt-3 text-sm font-semibold text-cream">{s.title}</div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* features */}
      <section className="mt-20">
        <div className="mx-auto max-w-2xl text-center">
          <h2 className="font-serif text-3xl italic text-cream md:text-4xl">Everything a creator needs, in one place</h2>
          <p className="mt-3 text-sm text-muted">Every plan includes every tool. Plans differ in how much you can make each month.</p>
        </div>
        <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((f) => (
            <div key={f.title} className="rounded-2xl border border-line bg-white/[0.02] p-4">
              <f.icon className="h-5 w-5 text-violet" />
              <div className="mt-3 flex items-center gap-2 text-sm font-semibold text-cream">{f.title}
                {f.needs && data && !av[f.needs] && <span className="rounded-full bg-white/[0.06] px-1.5 py-px text-[10px] font-normal text-muted">coming soon</span>}
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{f.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* principles */}
      <section className="mt-20 rounded-3xl border border-line bg-gradient-to-b from-violet/[0.08] to-transparent p-6 md:p-10">
        <div className="max-w-2xl">
          <div className="text-[11px] uppercase tracking-[0.2em] text-teal">How we build it</div>
          <h2 className="mt-2 font-serif text-3xl italic text-cream md:text-4xl">Grow with real content, not shortcuts.</h2>
        </div>
        <div className="mt-8 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {PRINCIPLES.map((p) => (
            <div key={p.title} className="flex gap-3">
              <p.icon className="mt-0.5 h-4 w-4 shrink-0 text-teal" />
              <div>
                <div className="text-sm font-semibold text-cream">{p.title}</div>
                <p className="mt-1 text-xs leading-relaxed text-muted">{p.body}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* faq */}
      <section className="mx-auto mt-20 max-w-3xl">
        <h2 className="text-center font-serif text-3xl italic text-cream">Questions</h2>
        <div className="mt-6 divide-y divide-line rounded-2xl border border-line">
          {FAQ.map((f) => (
            <details key={f.q} className="group px-5 py-4">
              <summary className="cursor-pointer list-none text-sm font-medium text-cream marker:hidden">
                <span className="mr-2 inline-block text-muted transition group-open:rotate-90">›</span>{f.q}
              </summary>
              <p className="mt-2 pl-4 text-xs leading-relaxed text-muted">{f.a}</p>
            </details>
          ))}
        </div>
      </section>

      {/* closing */}
      <section className="mt-20 text-center">
        <h2 className="font-serif text-3xl italic text-cream md:text-4xl">Make your next video with Mindalgi.</h2>
        <div className="mt-6 flex justify-center gap-3">
          <Link href="/signup"><Button variant="primary">Create a free account</Button></Link>
          <Link href="/login"><Button variant="ghost">Sign in</Button></Link>
        </div>
      </section>
    </div>
  );
}


// Real output: two frames from clips the AI Video Clipper rendered, and Claude's own notes on real moments it ranked.
// Source footage is public domain (NASA); shown as an example of the tool's output, not an endorsement.
const RANKED = [
  { score: 71, kind: "Highlight", title: "\u201cBecause it is there\u201d: why we go to the moon",
    why: "The Mallory \u2018because it is there\u2019 line leads to a powerful, complete, emotional close." },
  { score: 71, kind: "Insight", title: "50,000 years of history squeezed into 50 years",
    why: "The compressed-timeline analogy is a strong, novel hook that works standalone." },
  { score: 70, kind: "Highlight", title: "Saturn rocket power equals 10,000 cars flat out",
    why: "Vivid scale comparisons (10,000 cars, a 48-story building) give it spectacle and a clear build." },
];

function Showcase() {
  return (
    <section className="mt-16 rounded-3xl border border-line bg-black/20 p-5 md:p-8">
      <div className="grid items-center gap-8 md:grid-cols-[auto_1fr]">
        <div className="flex justify-center gap-3">
          {[["clip-history", "A vertical clip with word-by-word captions, cut from a 1962 speech"],
            ["clip-orbit", "A vertical clip with captions, cut from an astronaut Q&A recorded on the space station"]].map(([f, alt], i) => (
            <img key={f} src={`/showcase/${f}.jpg`} alt={alt} width={540} height={960} loading="lazy"
              className={`w-[42vw] max-w-[180px] rounded-2xl border border-white/10 shadow-2xl md:w-[180px] ${i ? "mt-8" : ""}`} />
          ))}
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-[0.2em] text-teal">AI Video Clipper · real output</div>
          <h2 className="mt-2 font-serif text-2xl italic leading-snug text-cream md:text-3xl">One long video in. The moments worth posting out.</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            We gave it an 18-minute public-domain speech. It found the strongest moments, cut them to vertical, added captions,
            and Claude explained each pick.
          </p>
          <ul className="mt-4 space-y-2">
            {RANKED.map((r) => (
              <li key={r.title} className="flex gap-3 rounded-2xl border border-line bg-black/30 p-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border-2 border-violet/70 text-xs font-semibold text-cream">{r.score}</span>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-cream">{r.title}
                    <span className="rounded-full bg-white/[0.06] px-1.5 py-px text-[10px] font-normal text-muted">{r.kind}</span>
                  </div>
                  <p className="mt-0.5 text-xs leading-relaxed text-muted"><Sparkles className="mr-1 inline h-3 w-3 text-violet" />Claude: {r.why}</p>
                </div>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[10px] text-muted">Footage: public domain (NASA). Shown as an example of what the clipper produces; no endorsement implied.</p>
        </div>
      </div>
    </section>
  );
}
