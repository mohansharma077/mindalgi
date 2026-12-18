"use client";

/* Public homepage. Everything shown is real: the videos, frames, scene art and script text are actual Mindalgi
 * output (see public/home, public/series); feature claims match what the studio does today. No testimonials,
 * no invented numbers, and only TikTok is named as a publishing platform because it's the only one supported. */

import clsx from "clsx";
import {
  ArrowRight, BadgeCheck, CalendarClock, Check, Clapperboard, Coins, Eye, Film, Link2, Lock, Mic, PenLine, Play,
  Scissors, ShieldCheck, Sparkles, Tag, Upload, Volume2, VolumeX, Wand2,
} from "lucide-react";
import Link from "next/link";
import { ReactNode, useEffect, useRef, useState } from "react";
import { useData } from "@/lib/api";

// ---------------------------------------------------------------- helpers
function useInView<T extends Element>(margin = "0px 0px -12% 0px") {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") { setInView(true); return; }
    const io = new IntersectionObserver(([e]) => e.isIntersecting && (setInView(true), io.disconnect()), { rootMargin: margin });
    io.observe(el);
    return () => io.disconnect();
  }, [margin]);
  return [ref, inView] as const;
}

function Reveal({ children, className, delay = 0, as: Tag = "div" }: { children: ReactNode; className?: string; delay?: number; as?: any }) {
  const [ref, inView] = useInView<HTMLDivElement>();
  return <Tag ref={ref} className={clsx("reveal", inView && "is-in", className)} style={{ transitionDelay: `${delay}ms` }}>{children}</Tag>;
}

function useReducedMotion() {
  const [reduce, setReduce] = useState(false);
  useEffect(() => {
    const m = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduce(m.matches);
    const on = () => setReduce(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return reduce;
}

/** A muted looping preview that only plays while on screen (and never for reduced-motion visitors). */
function LoopVideo({ name, className, priority = false, label }: { name: string; className?: string; priority?: boolean; label: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const reduce = useReducedMotion();
  useEffect(() => {
    const v = ref.current;
    if (!v || reduce || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) v.play().catch(() => {}); else v.pause(); }, { threshold: 0.2 });
    io.observe(v);
    return () => io.disconnect();
  }, [reduce]);
  return (
    <video ref={ref} muted loop playsInline preload={priority ? "auto" : "none"} poster={`/home/poster-${name}.webp`}
      aria-label={label} className={clsx("h-full w-full object-cover", className)}>
      <source src={`/home/loop-${name}.mp4`} type="video/mp4" />
    </video>
  );
}

function Phone({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={clsx("relative overflow-hidden rounded-[28px] border border-white/15 bg-black p-1.5 shadow-[0_40px_80px_-30px_rgba(0,0,0,0.9),0_0_0_1px_rgba(255,255,255,0.04)]", className)}>
      <div className="relative aspect-[9/16] overflow-hidden rounded-[22px] bg-panel">{children}</div>
    </div>
  );
}

function Eyebrow({ children, tone = "teal" }: { children: ReactNode; tone?: "teal" | "violet" | "amber" }) {
  const c = { teal: "text-teal", violet: "text-[#b9a8ff]", amber: "text-amber" }[tone];
  return <div className={clsx("text-[11px] font-semibold uppercase tracking-[0.22em]", c)}>{children}</div>;
}

const CTA_PRIMARY = "group inline-flex h-12 items-center gap-2 rounded-2xl bg-violet px-6 text-sm font-semibold text-white shadow-[0_12px_40px_-12px_rgba(124,92,255,0.9)] transition hover:bg-[#8d72ff] hover:shadow-[0_16px_50px_-10px_rgba(124,92,255,1)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet";
const CTA_SECONDARY = "inline-flex h-12 items-center gap-2 rounded-2xl border border-white/15 bg-white/[0.04] px-6 text-sm font-semibold text-cream backdrop-blur transition hover:border-white/30 hover:bg-white/[0.08] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal";

// ---------------------------------------------------------------- page
export default function Landing() {
  return (
    <div className="relative overflow-x-clip">
      <Hero />
      <Journey />
      <Features />
      <HowItWorks />
      <Gallery />
      <Explore />
      <WhyMindalgi />
      <Integrations />
      <PricingPreview />
      <Faq />
      <FinalCta />
    </div>
  );
}

// ---------------------------------------------------------------- hero
function Hero() {
  return (
    <section aria-labelledby="hero-title" className="relative isolate pt-6 md:pt-12">
      <div aria-hidden className="pointer-events-none absolute -top-40 left-1/2 -z-10 h-[680px] w-[1100px] -translate-x-1/2 overflow-hidden">
        <div className="aurora absolute left-[8%] top-[18%] h-[420px] w-[520px] rounded-full bg-violet/25 blur-[120px]" />
        <div className="aurora absolute right-[6%] top-[30%] h-[360px] w-[420px] rounded-full bg-teal/15 blur-[120px] [animation-delay:-6s]" />
        <div className="aurora absolute left-[40%] top-[55%] h-[280px] w-[360px] rounded-full bg-[#ff8fab]/10 blur-[110px] [animation-delay:-11s]" />
      </div>
      <div className="grid items-center gap-12 lg:grid-cols-[1.05fr_1fr]">
        <div className="text-center lg:text-left">
          <div className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-[11px] text-soft backdrop-blur">
            <span className="h-1.5 w-1.5 rounded-full bg-teal shadow-[0_0_10px_#00e0c6]" /> AI studio for short-form video
          </div>
          <h1 id="hero-title" className="text-balance mt-5 text-[44px] font-semibold leading-[1.02] tracking-[-0.03em] text-cream sm:text-6xl xl:text-7xl">
            From one idea to <span className="font-serif font-normal italic tracking-[-0.01em] gradient-text">endless content.</span>
          </h1>
          <p className="mx-auto mt-6 max-w-xl text-[16px] leading-relaxed text-soft lg:mx-0">
            Turn an idea into a finished, captioned video. Cut long recordings into short clips that stand on their own.
            Run a story series that drafts a new episode on schedule. Then publish to TikTok, after you approve each post.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3 lg:justify-start">
            <Link href="/signup" className={CTA_PRIMARY}>Start creating free <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" /></Link>
            <a href="#features" className={CTA_SECONDARY}>Explore features</a>
          </div>
          <ul className="mt-6 flex flex-wrap justify-center gap-x-5 gap-y-2 text-xs text-muted lg:justify-start">
            {["Free plan, no card needed", "Every tool on every plan", "You approve every post"].map((t) => (
              <li key={t} className="flex items-center gap-1.5"><Check className="h-3.5 w-3.5 text-teal" />{t}</li>
            ))}
          </ul>
        </div>
        <HeroStage />
      </div>
    </section>
  );
}

function HeroStage() {
  return (
    <div className="relative mx-auto h-[520px] w-full max-w-[520px] sm:h-[580px]" aria-label="Videos made with Mindalgi">
      <div className="float-b absolute left-0 top-16 w-[38%] rotate-[-7deg] opacity-90 sm:left-2">
        <Phone><LoopVideo name="milkyway" label="Clip made by the AI Video Clipper from a public-domain NASA Q&A" /></Phone>
      </div>
      <div className="float-c absolute right-0 top-20 w-[38%] rotate-[7deg] opacity-90 sm:right-2">
        <Phone><LoopVideo name="rice" label="Clip made by the AI Video Clipper from a public-domain 1962 speech" /></Phone>
      </div>
      <div className="float-a absolute left-1/2 top-0 z-10 w-[48%] -translate-x-1/2">
        <Phone className="shadow-[0_50px_120px_-30px_rgba(124,92,255,0.65)]">
          <LoopVideo name="thor" priority label="A Series episode written, illustrated, voiced and captioned by Mindalgi" />
        </Phone>
      </div>
      <Chip className="left-0 top-[64%] z-20 sm:-left-4" icon={<PenLine className="h-3.5 w-3.5 text-[#b9a8ff]" />} title="Script by Claude" sub="Hook, story beats, caption" />
      <Chip className="right-0 top-[8%] z-20 sm:-right-2" icon={<Scissors className="h-3.5 w-3.5 text-teal" />} title="Clipped from a long talk" sub="Reframed to 9:16, captioned" />
      <Chip className="right-0 top-[78%] z-20 sm:right-[4%]" icon={<CalendarClock className="h-3.5 w-3.5 text-amber" />} title="Ready for review" sub="Schedule it on TikTok" />
    </div>
  );
}

function Chip({ className, icon, title, sub }: { className?: string; icon: ReactNode; title: string; sub: string }) {
  return (
    <div className={clsx("glass absolute flex items-center gap-2.5 rounded-2xl px-3 py-2 shadow-xl", className)}>
      <span className="grid h-7 w-7 place-items-center rounded-xl bg-white/[0.06]">{icon}</span>
      <div><div className="text-[12px] font-semibold text-cream">{title}</div><div className="text-[10.5px] text-muted">{sub}</div></div>
    </div>
  );
}

// ---------------------------------------------------------------- input -> AI -> video -> scheduled
function Journey() {
  const [ref, inView] = useInView<HTMLDivElement>();
  const steps = [
    { k: "Your idea", icon: Sparkles, body: <span className="font-mono text-[12px] text-soft">&ldquo;Thor has to dress as a bride to get his hammer back&rdquo;</span> },
    { k: "AI at work", icon: Wand2, body: <ul className="space-y-1 text-[12px] text-soft">{["Script and hook written", "Scenes painted", "Voice, captions, music"].map((t, i) => <li key={t} className={clsx("flex items-center gap-1.5 transition-opacity duration-500", inView ? "opacity-100" : "opacity-0")} style={{ transitionDelay: `${600 + i * 450}ms` }}><Check className="h-3 w-3 text-teal" />{t}</li>)}</ul> },
    { k: "Finished video", icon: Film, body: <div className="flex items-center gap-2.5"><img src="/home/poster-thor.webp" alt="" width={44} height={78} loading="lazy" className="h-[66px] w-[37px] rounded-md object-cover" /><span className="text-[12px] text-soft">33 s · 1080×1920<br />voiced and captioned</span></div> },
    { k: "Scheduled", icon: CalendarClock, body: <div className="text-[12px] text-soft">Sat · 18:00 · TikTok<br /><span className="mt-1 inline-block rounded-full bg-amber/10 px-2 py-0.5 text-[10.5px] text-amber">Waiting for your approval</span></div> },
  ];
  return (
    <section aria-label="From idea to scheduled post" className="mt-10 md:mt-6">
      <div ref={ref} className="relative grid gap-3 md:grid-cols-4">
        <div aria-hidden className="flow-line absolute left-[6%] right-[6%] top-1/2 hidden h-px md:block" />
        {steps.map((s, i) => (
          <div key={s.k} className={clsx("glass relative rounded-2xl p-4 transition duration-700", inView ? "translate-y-0 opacity-100" : "translate-y-4 opacity-0")} style={{ transitionDelay: `${i * 180}ms` }}>
            <div className="mb-2.5 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">
              <s.icon className="h-3.5 w-3.5 text-teal" />{s.k}
            </div>
            {s.body}
          </div>
        ))}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- features
function FeatureRow({ id, eyebrow, title, body, points, visual, flip, cta }: {
  id?: string; eyebrow: string; title: ReactNode; body: ReactNode; points: string[]; visual: ReactNode; flip?: boolean; cta?: { href: string; label: string };
}) {
  return (
    <div id={id} className="grid scroll-mt-24 items-center gap-10 py-14 md:py-20 lg:grid-cols-2 lg:gap-16">
      <Reveal className={clsx(flip && "lg:order-2")}>
        <Eyebrow>{eyebrow}</Eyebrow>
        <h3 className="text-balance mt-3 text-3xl font-semibold leading-tight tracking-[-0.02em] text-cream md:text-[40px]">{title}</h3>
        <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-soft">{body}</p>
        <ul className="mt-5 grid gap-2 text-sm text-soft sm:grid-cols-2">
          {points.map((p) => <li key={p} className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-teal" />{p}</li>)}
        </ul>
        {cta && <Link href={cta.href} className="mt-6 inline-flex items-center gap-1.5 text-sm font-semibold text-teal hover:underline">{cta.label} <ArrowRight className="h-4 w-4" /></Link>}
      </Reveal>
      <Reveal delay={120} className={clsx(flip && "lg:order-1")}>{visual}</Reveal>
    </div>
  );
}

function Features() {
  return (
    <section id="features" aria-labelledby="features-title" className="mt-24 scroll-mt-20">
      <Reveal className="mx-auto max-w-2xl text-center">
        <Eyebrow tone="violet">One studio, every step</Eyebrow>
        <h2 id="features-title" className="text-balance mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">
          Create, clip, write, edit <span className="font-serif font-normal italic">and publish</span>
        </h2>
        <p className="mt-4 text-[15px] text-soft">Every example on this page is real Mindalgi output, not a mock-up.</p>
      </Reveal>

      <FeatureRow eyebrow="AI video generation" title="Type an idea. Get a finished video."
        body="Mindalgi writes the script, paints every scene in the art style you choose, adds a voice-over, word-by-word captions, music and camera motion, and renders a vertical video ready to post. You see the cost before anything paid runs."
        points={["Nine art styles, from oil painting to anime", "Free and premium voices", "Camera motion and transitions", "Optional AI video clips"]}
        visual={<StoryboardDemo />} cta={{ href: "/signup", label: "Make your first video" }} />

      <FeatureRow flip eyebrow="AI video clipping" title="Long video in. Clips worth posting out."
        body="Upload a podcast, interview, talk or stream recording, paste a direct video link, or record a live stream. The clipper transcribes it, listens for reactions, follows the speaker's face and ranks the moments that stand on their own. Then it cuts, reframes and captions them, and trims the pauses."
        points={["Uploads up to 4 GB, resumable", "Reframes to 9:16, 1:1 or 16:9", "Word-by-word captions", "Says why each moment was picked"]}
        visual={<ClipDemo />} cta={{ href: "/signup", label: "Clip your first video" }} />

      <FeatureRow eyebrow="Series on autopilot, with you in charge" title="A story channel that drafts itself."
        body="Pick a topic, a look, a narrator and a schedule. Before each planned time, Mindalgi chooses a new topic it hasn't covered, writes and renders the episode, then asks you to review it."
        points={["Nine topic presets or your own", "Never repeats an episode topic", "Caption styles, music moods, effects", "Nothing posts without your approval"]}
        visual={<SeriesDemo />} cta={{ href: "/signup", label: "Start a series" }} />

      <FeatureRow flip eyebrow="Publishing" title="Plan the week. Approve. Publish."
        body="Put finished videos on the publishing calendar and publish through TikTok's official API, or send them to your TikTok inbox as drafts. Every post waits for your OK, and AI-made videos can carry TikTok's AI label."
        points={["Publishing calendar", "Drafts to your TikTok inbox", "Caption, hashtags and privacy per post", "Performance comes back into Analytics"]}
        visual={<PublishDemo />} cta={{ href: "/signup", label: "Connect TikTok" }} />

      <FeatureRow eyebrow="AI content creation" title="Hooks, scripts, captions and titles that sound like you."
        body="Claude researches the angle, writes the hook, the beats and the on-screen text, and gives you alternative hooks to test. This is the actual output for the episode on this page."
        points={["Scored video ideas", "Alternative hooks for A/B tests", "Captions and hashtags", "Fact claims flagged for checking"]}
        visual={<ScriptDemo />} cta={{ href: "/signup", label: "Write with Claude" }} />

      <FeatureRow flip eyebrow="Smart editing" title="Make it yours, scene by scene."
        body="Swap the caption style, change the edit style, recut scenes, replace visuals or the voice, and add brand touches. Try the caption styles on this video."
        points={["Eight caption styles", "Cinematic, Punchy and Minimal edits", "Glitch accents and motion graphics", "Logo overlay on clips"]}
        visual={<CaptionDemo />} cta={{ href: "/signup", label: "Open the editor" }} />
    </section>
  );
}

// -- AI video: the real scenes of the Thor episode, fanned like a storyboard
// Narration lines from the real script, one per scene image.
const SCENES = ["The god of thunder is wearing a bridal veil.", "A giant has buried his hammer, and demands Freyja as his bride.", "So Thor squeezes into her gown. Loki comes as his maid.", "At the feast, the bride devours an ox, eight salmon, three casks of mead.", "Thrym lifts the veil, and recoils from burning eyes.", "The hammer is laid in her lap to bless the marriage. Thor seizes it."];
function StoryboardDemo() {
  const [active, setActive] = useState(0);
  const reduce = useReducedMotion();
  const [ref, inView] = useInView<HTMLDivElement>();
  useEffect(() => {
    if (reduce || !inView) return;
    const t = setInterval(() => setActive((a) => (a + 1) % SCENES.length), 2600);
    return () => clearInterval(t);
  }, [reduce, inView]);
  return (
    <div ref={ref} className="relative rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 md:p-6">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="min-w-0 rounded-xl border border-line bg-black/40 px-3 py-2 font-mono text-[12px] text-soft">
          <span className="text-muted">idea › </span>Thor dresses as a bride
        </div>
        <span className="shrink-0 rounded-full bg-teal/10 px-2.5 py-1 text-[10.5px] font-semibold text-teal">Epic myth style</span>
      </div>
      <div className="grid grid-cols-[1.25fr_1fr] gap-4">
        <div className="relative overflow-hidden rounded-2xl border border-white/10">
          {SCENES.map((s, i) => (
            <img key={s} src={`/home/scene-${i}.webp`} alt={i === active ? `Scene ${i + 1}: ${s}` : ""} width={360} height={640} loading="lazy"
              className={clsx("aspect-[9/16] w-full object-cover transition-opacity duration-700", i === 0 ? "relative" : "absolute inset-0", i === active ? "opacity-100" : "opacity-0")} />
          ))}
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 to-transparent p-3 pt-10">
            <div className="text-[10.5px] uppercase tracking-[0.18em] text-teal">Scene {active + 1}</div>
            <div className="text-[13px] font-semibold text-cream">{SCENES[active]}</div>
          </div>
        </div>
        <div className="grid grid-cols-2 content-start gap-2">
          {SCENES.map((s, i) => (
            <button key={s} type="button" onClick={() => setActive(i)} aria-label={`Show scene ${i + 1}`} aria-pressed={i === active}
              className={clsx("overflow-hidden rounded-lg border transition", i === active ? "border-teal ring-2 ring-teal/40" : "border-white/10 opacity-70 hover:opacity-100")}>
              <img src={`/home/scene-${i}.webp`} alt="" width={120} height={213} loading="lazy" className="aspect-[9/16] w-full object-cover" />
            </button>
          ))}
        </div>
      </div>
      <p className="mt-3 text-[11px] text-muted">Scene art made by FLUX on Cloudflare Workers AI for a real Mindalgi episode.</p>
    </div>
  );
}

// -- Clipping: the real source frame, the crop it took, and the vertical clip, plus the clipper's real reasons
const RANKED = [
  { score: 71, title: "“Only five years ago”", why: ["Tells a story", "5 audience reactions", "Ends on a payoff", "3 concrete numbers"] },
  { score: 64, title: "How much of the Milky Way can you see from space?", why: ["Opens with a question", "Answers it inside the clip", "Stays on one topic", "Tight pacing"] },
];
function ClipDemo() {
  const [after, setAfter] = useState(true);
  return (
    <div className="rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 md:p-6">
      <div className="mb-4 inline-flex rounded-xl border border-line bg-black/40 p-1 text-xs" role="group" aria-label="Before and after">
        {[["Original 16:9", false], ["Clip 9:16", true]].map(([l, v]) => (
          <button key={String(l)} type="button" onClick={() => setAfter(v as boolean)} aria-pressed={after === v}
            className={clsx("rounded-lg px-3 py-1.5 font-semibold transition", after === v ? "bg-white/10 text-cream" : "text-muted hover:text-soft")}>{l as string}</button>
        ))}
      </div>
      <div className="relative grid min-h-[300px] place-items-center overflow-hidden rounded-2xl border border-white/10 bg-black md:min-h-[360px]">
        <img src="/home/clip-source.webp" alt="Original 16:9 recording: an astronaut answering questions on the space station" width={960} height={540} loading="lazy"
          className={clsx("absolute inset-0 h-full w-full object-cover transition duration-700", after ? "scale-105 opacity-25 blur-[2px]" : "opacity-100")} />
        <div aria-hidden className={clsx("absolute left-1/2 top-0 h-full w-[32%] -translate-x-[62%] rounded-md border-2 border-dashed border-teal/80 transition-opacity duration-500", after ? "opacity-0" : "opacity-100")}>
          <span className="absolute -top-0 left-1/2 -translate-x-1/2 translate-y-2 rounded-full bg-teal px-2 py-0.5 text-[10px] font-bold text-ink">9:16 crop follows the speaker</span>
        </div>
        <img src="/home/clip-vertical.webp" alt="The vertical clip with word-by-word captions" width={432} height={768} loading="lazy"
          className={clsx("relative h-[280px] w-auto max-w-none rounded-xl border border-white/15 shadow-2xl transition duration-700 md:h-[340px]", after ? "scale-100 opacity-100" : "scale-90 opacity-0")} />
      </div>
      <ul className="mt-4 space-y-2">
        {RANKED.map((r) => (
          <li key={r.title} className="flex gap-3 rounded-2xl border border-line bg-black/30 p-3">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full border-2 border-violet/70 text-xs font-bold text-cream" aria-label={`Score ${r.score} out of 100`}>{r.score}</span>
            <div className="min-w-0">
              <div className="text-[13px] font-semibold text-cream">{r.title}</div>
              <div className="mt-1.5 flex flex-wrap gap-1">{r.why.map((w) => <span key={w} className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[11px] text-soft">{w}</span>)}</div>
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[11px] text-muted">Scores and reasons as the clipper gave them. Footage: public domain (NASA); no endorsement implied.</p>
    </div>
  );
}

// -- Series: a miniature of the real topic picker
const MINI_TOPICS = [
  ["myths", "Myths & legends", "#ffd166"], ["history_people", "History in 60 seconds", "#f5b041"], ["mysteries", "Unsolved mysteries", "#7ee081"],
  ["science", "Mind-bending science", "#b388ff"], ["stoic", "Stoic lessons", "#ffb37a"], ["morals", "Fables with a lesson", "#ff8fab"],
] as const;
function SeriesDemo() {
  const [sel, setSel] = useState(0);
  return (
    <div className="rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 md:p-6">
      <div className="mb-4 flex flex-wrap items-center gap-1.5 text-[11px]">
        {["Topic", "Look", "Captions", "Narrator", "Music", "Schedule"].map((s, i) => (
          <span key={s} className={clsx("rounded-full px-2.5 py-1", i === 0 ? "bg-violet text-white" : "bg-white/[0.05] text-muted")}>{i + 1}. {s}</span>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {MINI_TOPICS.map(([k, name, accent], i) => (
          <button key={k} type="button" onClick={() => setSel(i)} aria-pressed={sel === i} style={{ ["--accent" as any]: accent }}
            className={clsx("group overflow-hidden rounded-2xl border bg-panel2 text-left transition duration-300 hover:-translate-y-0.5",
              sel === i ? "border-[var(--accent)] shadow-[0_0_0_1px_var(--accent),0_18px_40px_-18px_var(--accent)]" : "border-line hover:border-white/25")}>
            <div className="aspect-[16/10] overflow-hidden">
              <img src={`/series/topic-${k}.webp`} alt="" width={640} height={400} loading="lazy" className="h-full w-full object-cover transition duration-[1200ms] group-hover:scale-[1.07]" />
            </div>
            <div className="flex items-center gap-1.5 px-2.5 py-2 text-[12px] font-semibold text-cream">
              <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: accent, boxShadow: `0 0 8px ${accent}` }} />{name}
            </div>
          </button>
        ))}
      </div>
      <div className="mt-4 flex items-center justify-between gap-3 rounded-2xl border border-line bg-black/30 p-3 text-[12px]">
        <span className="text-soft">Every day at 18:00 · 30–40 s episodes</span>
        <span className="rounded-full bg-amber/10 px-2 py-0.5 text-[10.5px] font-semibold text-amber">You review each episode</span>
      </div>
    </div>
  );
}

// -- Publishing: a week view built from the real calendar's states
function PublishDemo() {
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const posts: Record<number, { title: string; state: "published" | "scheduled" | "review"; img: string }> = {
    1: { title: "Only five years ago", state: "published", img: "/home/poster-rice.webp" },
    3: { title: "The Milky Way from orbit", state: "scheduled", img: "/home/poster-milkyway.webp" },
    5: { title: "Thor's wedding veil", state: "review", img: "/home/poster-thor.webp" },
  };
  const tone = { published: "bg-teal/10 text-teal", scheduled: "bg-violet/15 text-[#b9a8ff]", review: "bg-amber/10 text-amber" };
  const label = { published: "Published", scheduled: "Scheduled 18:00", review: "Needs your approval" };
  return (
    <div className="rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 md:p-6">
      <div className="mb-4 flex items-center justify-between">
        <div className="text-sm font-semibold text-cream">This week</div>
        <div className="flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-[11px] text-soft"><span className="h-1.5 w-1.5 rounded-full bg-teal" />TikTok connected</div>
      </div>
      <div className="grid grid-cols-7 gap-1.5">
        {days.map((d, i) => {
          const p = posts[i];
          return (
            <div key={d} className="flex min-h-[120px] flex-col rounded-xl border border-line bg-black/25 p-1 sm:min-h-[150px] sm:p-1.5">
              <div className="mb-1.5 text-center text-[10.5px] font-semibold text-muted">{d}</div>
              {p && (
                <div className="group relative flex-1 overflow-hidden rounded-lg">
                  <img src={p.img} alt="" width={432} height={768} loading="lazy" className="h-full w-full object-cover transition duration-700 group-hover:scale-105" />
                </div>
              )}
            </div>
          );
        })}
      </div>
      <ul className="mt-4 space-y-2">
        {Object.entries(posts).map(([k, p]) => (
          <li key={k} className="flex items-center justify-between gap-3 rounded-xl border border-line bg-black/30 px-3 py-2 text-[12px]">
            <span className="min-w-0 truncate text-soft"><span className="mr-2 font-semibold text-cream">{days[Number(k)]}</span>{p.title}</span>
            <span className={clsx("whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold", tone[p.state])}>{label[p.state]}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[11px] text-muted">An illustration of the calendar&apos;s post states, using videos made with Mindalgi.</p>
    </div>
  );
}

// -- Script: Claude's real output for the Thor episode, typed in when it scrolls into view
const SCRIPT = {
  title: "The Thunder God's Wedding Veil",
  hook: "The god of thunder is wearing a bridal veil.",
  alts: ["A giant stole a god's hammer. The ransom was a bride, and the bride was the god.", "He could crush mountains, but his hardest battle was putting on a veil."],
  caption: "Norse myth's strongest god got his hammer back by wearing a wedding dress. What does that say about strength?",
  tags: ["#NorseMythology", "#Thor", "#Mythology", "#Loki", "#Storytime"],
};
function ScriptDemo() {
  const [ref, inView] = useInView<HTMLDivElement>();
  const reduce = useReducedMotion();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!inView) return;
    if (reduce) { setN(SCRIPT.hook.length); return; }
    const t = setInterval(() => setN((x) => (x >= SCRIPT.hook.length ? (clearInterval(t), x) : x + 1)), 38);
    return () => clearInterval(t);
  }, [inView, reduce]);
  return (
    <div ref={ref} className="rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 md:p-6">
      <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-[#b9a8ff]"><PenLine className="h-3.5 w-3.5" />Script Studio · written by Claude</div>
      <div className="mt-3 text-lg font-semibold text-cream">{SCRIPT.title}</div>
      <div className="mt-4 rounded-2xl border border-violet/30 bg-violet/[0.07] p-4">
        <div className="text-[10.5px] font-semibold uppercase tracking-[0.18em] text-muted">Hook · first 2 seconds</div>
        <div className={clsx("mt-1.5 min-h-[1.6em] text-[17px] font-semibold leading-snug text-cream", n < SCRIPT.hook.length && "caret")}>
          {SCRIPT.hook.slice(0, n)}<span className="sr-only">{SCRIPT.hook.slice(n)}</span>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        <div className="text-[10.5px] font-semibold uppercase tracking-[0.18em] text-muted">Alternative hooks to test</div>
        {SCRIPT.alts.map((a, i) => (
          <div key={a} className={clsx("rounded-xl border border-line bg-black/30 px-3 py-2 text-[13px] text-soft transition duration-700", inView ? "opacity-100" : "opacity-0")} style={{ transitionDelay: `${1800 + i * 300}ms` }}>
            <span className="mr-2 font-mono text-[11px] text-muted">{"BC"[i]}</span>{a}
          </div>
        ))}
      </div>
      <div className={clsx("mt-3 rounded-xl border border-line bg-black/30 p-3 transition duration-700", inView ? "opacity-100" : "opacity-0")} style={{ transitionDelay: "2500ms" }}>
        <div className="text-[10.5px] font-semibold uppercase tracking-[0.18em] text-muted">TikTok caption</div>
        <p className="mt-1 text-[13px] text-soft">{SCRIPT.caption}</p>
        <div className="mt-2 flex flex-wrap gap-1.5">{SCRIPT.tags.map((t) => <span key={t} className="rounded-full bg-white/[0.06] px-2 py-0.5 text-[11px] text-[#b9a8ff]">{t}</span>)}</div>
      </div>
    </div>
  );
}

// -- Editing: try the real caption styles on a real frame
const CAPS: { key: string; name: string; font: string; size: number; colour: string; accent: string; outline: number; upper: boolean; mode: "colour" | "box" | "pop" | "none" }[] = [
  { key: "bold_outline", name: "Bold outline", font: "'Arial Black', Arial, sans-serif", size: 22, colour: "#fff", accent: "#ffe500", outline: 4, upper: true, mode: "colour" },
  { key: "red_pop", name: "Red pop", font: "Impact, 'Arial Black', sans-serif", size: 27, colour: "#fff", accent: "#ff3030", outline: 4, upper: true, mode: "colour" },
  { key: "clean", name: "Clean", font: "Bahnschrift, 'Segoe UI', sans-serif", size: 20, colour: "#fff", accent: "#fff", outline: 0, upper: false, mode: "none" },
  { key: "karaoke", name: "Karaoke", font: "'Arial Black', Arial, sans-serif", size: 21, colour: "#d6d6d6", accent: "#7c5cff", outline: 3, upper: true, mode: "box" },
  { key: "headline", name: "Headline", font: "Impact, 'Arial Black', sans-serif", size: 34, colour: "#fff", accent: "#fff", outline: 4, upper: true, mode: "pop" },
  { key: "storyteller", name: "Storyteller", font: "Georgia, serif", size: 21, colour: "#f5f1e8", accent: "#ffb547", outline: 0, upper: false, mode: "colour" },
  { key: "retro_pixel", name: "Retro pixel", font: "Consolas, 'Courier New', monospace", size: 21, colour: "#fff", accent: "#00e0c6", outline: 3, upper: true, mode: "colour" },
  { key: "soft", name: "Soft", font: "'Segoe UI Semibold', 'Segoe UI', sans-serif", size: 21, colour: "#fff", accent: "#8ad0ff", outline: 0, upper: false, mode: "colour" },
];
function CaptionDemo() {
  const [cap, setCap] = useState(0);
  const [edit, setEdit] = useState<"cinematic" | "punchy" | "minimal">("cinematic");
  const [glitch, setGlitch] = useState(false);
  const c = CAPS[cap];
  const words = ["The", "god", "of", "thunder"].map((w) => (c.upper ? w.toUpperCase() : w));
  const shown = c.mode === "pop" ? [words[3]] : words.slice(1, 4);
  const grade = { cinematic: "saturate(1.05) contrast(1.05)", punchy: "saturate(1.35) contrast(1.2)", minimal: "saturate(0.85) brightness(1.05)" }[edit];
  return (
    <div className="grid gap-5 rounded-[28px] border border-line bg-gradient-to-br from-white/[0.05] to-transparent p-4 sm:grid-cols-[minmax(0,220px)_1fr] md:p-6">
      <Phone className="mx-auto w-full max-w-[220px]">
        <img src="/home/scene-0.webp" alt="A scene from the Thor episode with the selected caption style" width={360} height={640} loading="lazy"
          className={clsx("h-full w-full object-cover transition duration-500", glitch && "glitch-on")} style={{ filter: grade }} />
        <div className="absolute inset-x-2 top-[62%] flex flex-wrap justify-center gap-x-1.5 text-center" aria-hidden>
          {shown.map((w, i) => {
            const hot = c.mode === "pop" || i === shown.length - 1;
            const stroke = c.outline ? { WebkitTextStroke: `${c.outline / 2}px #111`, paintOrder: "stroke fill" as any } : { textShadow: "0 2px 10px rgba(0,0,0,.85)" };
            return (
              <span key={c.key + w} style={{ fontFamily: c.font, fontSize: c.size, fontWeight: 800, lineHeight: 1.1, color: hot && c.mode === "colour" ? c.accent : c.colour,
                ...(hot && c.mode === "box" ? { background: c.accent, color: "#fff", borderRadius: 6, padding: "0 5px" } : stroke) }}>{w}</span>
            );
          })}
        </div>
      </Phone>
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">Caption style</div>
        <div className="mt-2 grid grid-cols-2 gap-1.5">
          {CAPS.map((x, i) => (
            <button key={x.key} type="button" onClick={() => setCap(i)} aria-pressed={cap === i}
              className={clsx("rounded-xl border px-2.5 py-2 text-left text-[12.5px] transition", cap === i ? "border-violet bg-violet/15 text-cream" : "border-line text-soft hover:border-white/25")}>
              <span style={{ fontFamily: x.font, fontWeight: 700 }}>{x.name}</span>
            </button>
          ))}
        </div>
        <div className="mt-4 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">Edit style</div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {(["cinematic", "punchy", "minimal"] as const).map((e) => (
            <button key={e} type="button" onClick={() => setEdit(e)} aria-pressed={edit === e}
              className={clsx("rounded-full border px-3 py-1 text-[12px] capitalize transition", edit === e ? "border-teal bg-teal/10 text-teal" : "border-line text-soft hover:border-white/25")}>{e}</button>
          ))}
          <button type="button" onClick={() => setGlitch(!glitch)} aria-pressed={glitch}
            className={clsx("rounded-full border px-3 py-1 text-[12px] transition", glitch ? "border-[#ff2d6f] bg-[#ff2d6f]/10 text-[#ff8fab]" : "border-line text-soft hover:border-white/25")}>Glitch</button>
        </div>
        <p className="mt-4 text-[11px] leading-relaxed text-muted">A preview in your browser. The studio renders captions word by word, in time with the voice.</p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- how it works
function HowItWorks() {
  const steps = [
    { n: "01", icon: Upload, title: "Bring an idea, a prompt or a video", body: "Type an idea, pick a series topic, upload a recording or paste a direct video link." },
    { n: "02", icon: Wand2, title: "Let AI create, edit or transform it", body: "Scripts, scenes, voice, captions and music, or the best moments of a long video, cut and captioned." },
    { n: "03", icon: CalendarClock, title: "Review, then download or publish", body: "Tweak anything, download the MP4, or schedule it to TikTok. Nothing goes out without your OK." },
  ];
  return (
    <section id="how-it-works" aria-labelledby="how-title" className="mt-10 scroll-mt-20 rounded-[32px] border border-line bg-gradient-to-b from-violet/[0.08] via-transparent to-transparent p-6 md:p-12">
      <Reveal className="max-w-xl">
        <Eyebrow>How it works</Eyebrow>
        <h2 id="how-title" className="mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Three steps. <span className="font-serif font-normal italic">That&apos;s it.</span></h2>
      </Reveal>
      <ol className="mt-10 grid gap-4 md:grid-cols-3">
        {steps.map((s, i) => (
          <Reveal as="li" key={s.n} delay={i * 120} className="group relative rounded-3xl border border-line bg-black/25 p-6 transition hover:border-white/20">
            <div className="flex items-center justify-between">
              <span className="font-serif text-5xl italic text-white/15 transition group-hover:text-white/30">{s.n}</span>
              <span className="grid h-11 w-11 place-items-center rounded-2xl bg-gradient-to-br from-violet/30 to-teal/20"><s.icon className="h-5 w-5 text-cream" /></span>
            </div>
            <h3 className="mt-6 text-lg font-semibold text-cream">{s.title}</h3>
            <p className="mt-2 text-sm leading-relaxed text-soft">{s.body}</p>
          </Reveal>
        ))}
      </ol>
    </section>
  );
}

// ---------------------------------------------------------------- gallery
function Gallery() {
  const [sound, setSound] = useState(false);
  const full = useRef<HTMLVideoElement>(null);
  return (
    <section id="gallery" aria-labelledby="gallery-title" className="mt-28 scroll-mt-20">
      <Reveal className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Eyebrow tone="amber">Made with Mindalgi</Eyebrow>
          <h2 id="gallery-title" className="mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Featured creations</h2>
        </div>
        <p className="max-w-sm text-sm text-soft">Real renders from the studio: one Series episode and two clips cut by the AI Video Clipper.</p>
      </Reveal>
      <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-[1.25fr_1fr_1fr]">
        <Reveal className="group relative overflow-hidden rounded-[28px] border border-line bg-black sm:col-span-2 lg:col-span-1 lg:row-span-1">
          <video ref={full} src="/home/thor-full.mp4" poster="/home/poster-thor.webp" playsInline loop muted={!sound} preload="none" controls={sound}
            className="aspect-[9/16] max-h-[640px] w-full object-cover" aria-label="Series episode: The Thunder God's Wedding Veil, 33 seconds" />
          {!sound && (
            <button type="button" onClick={() => { setSound(true); setTimeout(() => full.current?.play(), 0); }}
              className="absolute inset-0 grid place-items-center bg-gradient-to-t from-black/70 via-transparent to-transparent transition hover:bg-black/20">
              <span className="grid h-16 w-16 place-items-center rounded-full bg-white/90 text-ink shadow-2xl transition group-hover:scale-110"><Play className="ml-1 h-7 w-7" /></span>
              <span className="absolute inset-x-0 bottom-0 p-5 text-left">
                <span className="block text-[11px] font-semibold uppercase tracking-[0.18em] text-teal">Series · Myths & legends</span>
                <span className="mt-1 block text-lg font-semibold text-cream">The Thunder God&apos;s Wedding Veil</span>
                <span className="mt-0.5 flex items-center gap-1.5 text-xs text-soft"><Volume2 className="h-3.5 w-3.5" />Play with sound · 33 s</span>
              </span>
            </button>
          )}
        </Reveal>
        {[["milkyway", "AI Video Clipper", "The Milky Way from orbit", "From an 11-minute NASA Q&A"], ["rice", "AI Video Clipper", "“Only five years ago”", "From an 18-minute 1962 speech"]].map(([k, kind, t, from], i) => (
          <Reveal key={k} delay={(i + 1) * 120} className="relative overflow-hidden rounded-[28px] border border-line bg-black">
            <div className="aspect-[9/16]"><LoopVideo name={k} label={`${kind}: ${t}`} /></div>
            <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent p-5 pt-16">
              <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-teal">{kind}</div>
              <div className="mt-1 text-[15px] font-semibold text-cream">{t}</div>
              <div className="mt-0.5 flex items-center gap-1.5 text-xs text-soft"><VolumeX className="h-3.5 w-3.5" />{from}</div>
            </div>
          </Reveal>
        ))}
      </div>
      <p className="mt-3 text-[11px] text-muted">Clip footage: public domain (NASA). No endorsement implied.</p>
    </section>
  );
}

// ---------------------------------------------------------------- explore
const EXPLORE: [string, string, string][] = [
  ["/series/topic-myths.webp", "Myths & legends", "Story series"], ["/series/topic-history_people.webp", "History in 60 seconds", "Story series"],
  ["/home/clip-vertical.webp", "Podcast & talk clips", "AI Video Clipper"], ["/series/topic-science.webp", "Mind-bending science", "Explainers"],
  ["/home/scene-2.webp", "Myth retellings", "Series episode"], ["/series/topic-mysteries.webp", "Unsolved mysteries", "Story series"],
  ["/home/poster-rice.webp", "Speech highlights", "AI Video Clipper"], ["/series/topic-stoic.webp", "Stoic lessons", "Story series"],
  ["/series/art-oil_painting.webp", "Oil painting", "Art style"], ["/series/topic-scary.webp", "Spooky stories", "Story series"],
  ["/series/topic-morals.webp", "Fables with a lesson", "Story series"], ["/home/scene-4.webp", "Cinematic close-ups", "Series episode"],
  ["/series/topic-true_stories.webp", "Unbelievable true stories", "Story series"], ["/series/art-storybook_anime.webp", "Storybook anime", "Art style"],
  ["/series/topic-events.webp", "Moments that changed history", "Story series"], ["/home/scene-1.webp", "Ancient legends", "Series episode"],
];
function Explore() {
  const row = (items: typeof EXPLORE, reverse = false) => (
    <div className="marquee overflow-hidden [mask-image:linear-gradient(90deg,transparent,black_8%,black_92%,transparent)]">
      <div className={clsx("marquee-track flex w-max gap-3", reverse && "[animation-direction:reverse]")}>
        {[...items, ...items].map(([src, t, kind], i) => (
          <Link key={i} href="/signup" tabIndex={i >= items.length ? -1 : 0} aria-hidden={i >= items.length}
            className="group relative h-[180px] w-[260px] shrink-0 overflow-hidden rounded-2xl border border-line">
            <img src={src} alt="" width={260} height={180} loading="lazy" className="h-full w-full object-cover transition duration-[1200ms] group-hover:scale-[1.08]" />
            <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/10 to-transparent" />
            <div className="absolute bottom-0 p-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-teal">{kind}</div>
              <div className="text-[14px] font-semibold text-cream">{t}</div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
  return (
    <section aria-labelledby="explore-title" className="mt-28">
      <Reveal className="mx-auto max-w-2xl text-center">
        <Eyebrow tone="violet">Explore</Eyebrow>
        <h2 id="explore-title" className="text-balance mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Everything you can create</h2>
        <p className="mt-4 text-[15px] text-soft">Story channels, explainers, clips from long recordings, in the look that fits your audience.</p>
      </Reveal>
      <div className="mt-10 space-y-3">
        {row(EXPLORE.slice(0, 8))}
        {row(EXPLORE.slice(8), true)}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- why
const PRINCIPLES = [
  { icon: BadgeCheck, title: "You approve every post", body: "Nothing goes out until you say so. Automatic publishing only exists if you switch it on yourself." },
  { icon: Lock, title: "Official TikTok access only", body: "You sign in on TikTok's own page. Mindalgi never asks for your TikTok password and never automates the app." },
  { icon: Tag, title: "Honest labels", body: "AI-made videos can carry TikTok's AI label, and anything estimated is marked as an estimate." },
  { icon: ShieldCheck, title: "No fake engagement", body: "No bought views, bot comments or fake followers. Growth comes from better videos." },
  { icon: Coins, title: "Costs before calls", body: "Paid AI steps show their cost first, and stay within your plan's credits." },
  { icon: Eye, title: "Your keys stay private", body: "Provider keys are encrypted on the server and never sent to anyone's browser." },
];
function WhyMindalgi() {
  return (
    <section aria-labelledby="why-title" className="mt-28">
      <div className="grid gap-10 lg:grid-cols-[0.9fr_1.1fr] lg:gap-16">
        <Reveal>
          <Eyebrow>Why Mindalgi</Eyebrow>
          <h2 id="why-title" className="text-balance mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Grow with real content, <span className="font-serif font-normal italic">not shortcuts.</span></h2>
          <p className="mt-4 max-w-md text-[15px] leading-relaxed text-soft">One studio from idea to published post, built to keep you in control of your account, your costs and your name.</p>
          <div className="mt-8 grid max-w-md grid-cols-3 gap-3">
            {[[Clapperboard, "Create"], [Scissors, "Clip"], [CalendarClock, "Publish"]].map(([I, l]: any) => (
              <div key={l} className="glass flex flex-col items-center gap-2 rounded-2xl py-4 text-xs text-soft"><I className="h-5 w-5 text-teal" />{l}</div>
            ))}
          </div>
        </Reveal>
        <div className="grid gap-3 sm:grid-cols-2">
          {PRINCIPLES.map((p, i) => (
            <Reveal key={p.title} delay={i * 70} className="rounded-2xl border border-line bg-white/[0.02] p-5 transition hover:border-white/20 hover:bg-white/[0.035]">
              <p.icon className="h-5 w-5 text-[#b9a8ff]" />
              <h3 className="mt-3 text-[15px] font-semibold text-cream">{p.title}</h3>
              <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{p.body}</p>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- integrations (only what is connected today)
function Integrations() {
  const items = [
    { name: "TikTok", role: "Publishing", note: "Official Content Posting API and Login Kit", icon: Film },
    { name: "Claude by Anthropic", role: "Writing & ranking", note: "Ideas, scripts, hooks, clip picks", icon: PenLine },
    { name: "Cloudflare Workers AI", role: "Scene art", note: "FLUX image generation", icon: Sparkles },
    { name: "Stripe", role: "Payments", note: "Plans and credit packs", icon: Coins },
    { name: "Built-in voices", role: "Voice-over", note: "Free narrators, no extra account", icon: Mic },
    { name: "Direct video links", role: "Clip sources", note: "Links to video files you're allowed to use", icon: Link2 },
  ];
  return (
    <section aria-labelledby="int-title" className="mt-28">
      <Reveal className="mx-auto max-w-2xl text-center">
        <Eyebrow tone="amber">Works with</Eyebrow>
        <h2 id="int-title" className="text-balance mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Built on services you can trust</h2>
        <p className="mt-4 text-[15px] text-soft">TikTok is the publishing platform Mindalgi supports today. For YouTube and other platforms, paste your link and Mindalgi shows you how to export your own video in a few clicks.</p>
      </Reveal>
      <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {items.map((it, i) => (
          <Reveal key={it.name} delay={i * 60} className="flex items-center gap-4 rounded-2xl border border-line bg-white/[0.02] p-4 transition hover:border-white/20">
            <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-white/10 to-white/[0.02]"><it.icon className="h-5 w-5 text-cream" /></span>
            <div className="min-w-0">
              <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{it.role}</div>
              <div className="text-[15px] font-semibold text-cream">{it.name}</div>
              <div className="text-[12px] text-muted">{it.note}</div>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- pricing preview (live plans)
function PricingPreview() {
  const { data } = useData<any>("/api/billing/plans");
  const plans: any[] = (data?.plans || []).filter((p: any) => p.active).slice(0, 4);
  const money = (pence: number) => (pence ? `£${(pence / 100).toFixed(pence % 100 ? 2 : 0)}` : "£0");
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="mt-28 scroll-mt-20">
      <Reveal className="mx-auto max-w-2xl text-center">
        <Eyebrow>Pricing</Eyebrow>
        <h2 id="pricing-title" className="text-balance mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Start free. Grow when you&apos;re ready.</h2>
        <p className="mt-4 text-[15px] text-soft">Every tool is on every plan. Plans differ in monthly credits, AI-video minutes and seats.</p>
      </Reveal>
      <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {!plans.length && [0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-64 rounded-3xl" />)}
        {plans.map((p, i) => (
          <Reveal key={p.code} delay={i * 80} className={clsx("relative flex flex-col rounded-3xl border p-5",
            p.highlight ? "border-violet/60 bg-gradient-to-b from-violet/15 to-transparent shadow-[0_24px_60px_-30px_rgba(124,92,255,0.9)]" : "border-line bg-white/[0.02]")}>
            {p.highlight && <span className="absolute -top-2.5 left-5 rounded-full bg-violet px-2.5 py-0.5 text-[10.5px] font-semibold text-white">Most popular</span>}
            <div className="text-[15px] font-semibold text-cream">{p.name}</div>
            <div className="mt-1 text-xs text-muted">{p.tagline}</div>
            <div className="mt-4 flex items-baseline gap-1"><span className="text-4xl font-semibold tracking-tight text-cream">{money(p.price_month_pence)}</span><span className="text-xs text-muted">/ month</span></div>
            <ul className="mt-4 flex-1 space-y-1.5 text-[12.5px] text-soft">
              {(p.features || []).slice(0, 4).map((f: string) => <li key={f} className="flex gap-1.5"><Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal" />{f}</li>)}
            </ul>
            <Link href={p.price_month_pence ? `/signup?plan=${p.code}` : "/signup"}
              className={clsx("mt-5 inline-flex h-10 items-center justify-center rounded-xl text-sm font-semibold transition",
                p.highlight ? "bg-violet text-white hover:bg-[#8d72ff]" : "border border-white/15 text-cream hover:bg-white/[0.06]")}>
              {p.price_month_pence ? `Choose ${p.name}` : "Start free"}
            </Link>
          </Reveal>
        ))}
      </div>
      <div className="mt-5 text-center"><Link href="/pricing" className="inline-flex items-center gap-1.5 text-sm font-semibold text-teal hover:underline">Compare every plan <ArrowRight className="h-4 w-4" /></Link></div>
    </section>
  );
}

// ---------------------------------------------------------------- FAQ
export const FAQ = [
  { q: "Is there really a free plan?", a: "Yes. The Free plan includes every tool and 100 credits a month, with no card needed. Paid plans add more credits, AI-video minutes and seats." },
  { q: "Will Mindalgi post without asking me?", a: "No. Every post waits for your approval, including Series episodes. Automatic publishing stays off unless you switch it on yourself." },
  { q: "Which platforms can I publish to?", a: "TikTok, through TikTok's official API. You can also download any video as an MP4 and post it anywhere yourself." },
  { q: "Can I paste a YouTube link into the clipper?", a: "Paste it and Mindalgi recognises your video and shows how to download it from YouTube Studio in a few clicks, then you drop the file in. Mindalgi doesn't download from YouTube itself, because that breaks YouTube's terms. Direct links to video files work." },
  { q: "Do I need a TikTok account to start?", a: "No. You can create, clip and download videos straight away. Connecting TikTok adds scheduling, publishing and your real analytics." },
  { q: "Who owns the videos I make?", a: "You do. The built-in voices and generated music are cleared for this use; if you add your own footage or music, use material you have the rights to." },
  { q: "Are AI videos labelled?", a: "You choose when you post. Mindalgi turns TikTok's AI-generated content label on by default for videos it made." },
  { q: "How do credits work?", a: "Credits pay for AI writing, images, premium voices and rendering. Each paid step shows its cost in credits before it runs, and your plan's allowance renews every month." },
];
function Faq() {
  return (
    <section id="faq" aria-labelledby="faq-title" className="mx-auto mt-28 max-w-3xl scroll-mt-20">
      <Reveal className="text-center">
        <Eyebrow tone="violet">FAQ</Eyebrow>
        <h2 id="faq-title" className="mt-3 text-4xl font-semibold tracking-[-0.025em] text-cream md:text-5xl">Questions, answered</h2>
      </Reveal>
      <div className="mt-8 divide-y divide-line overflow-hidden rounded-3xl border border-line bg-white/[0.015]">
        {FAQ.map((f) => (
          <details key={f.q} className="group px-5 py-4 open:bg-white/[0.02] md:px-6">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-[15px] font-medium text-cream marker:hidden [&::-webkit-details-marker]:hidden">
              {f.q}
              <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full border border-line text-muted transition group-open:rotate-45 group-open:text-teal">+</span>
            </summary>
            <p className="mt-3 pr-8 text-sm leading-relaxed text-soft">{f.a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- final CTA
function FinalCta() {
  return (
    <section aria-labelledby="final-title" className="relative isolate mt-28 overflow-hidden rounded-[36px] border border-white/10 px-6 py-16 text-center md:py-24">
      <div aria-hidden className="absolute inset-0 -z-10 bg-[radial-gradient(60%_80%_at_50%_0%,rgba(124,92,255,0.35),transparent_70%),radial-gradient(50%_60%_at_80%_100%,rgba(0,224,198,0.18),transparent_70%)]" />
      <div aria-hidden className="absolute inset-0 -z-20 flex justify-center gap-4 opacity-[0.18] blur-[1px]">
        {["thor", "milkyway", "rice", "thor"].map((k, i) => <img key={i} src={`/home/poster-${k}.webp`} alt="" width={432} height={768} loading="lazy" className={clsx("h-[520px] w-auto rounded-3xl object-cover", i % 2 ? "mt-24" : "-mt-8")} />)}
      </div>
      <Reveal>
        <h2 id="final-title" className="text-balance mx-auto max-w-3xl text-4xl font-semibold leading-[1.05] tracking-[-0.03em] text-cream md:text-6xl">
          Your next video starts with <span className="font-serif font-normal italic gradient-text">one idea.</span>
        </h2>
        <p className="mx-auto mt-5 max-w-lg text-[15px] text-soft">Make your first video today on the free plan. No card needed.</p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link href="/signup" className={CTA_PRIMARY}>Start creating free <ArrowRight className="h-4 w-4 transition group-hover:translate-x-0.5" /></Link>
          <Link href="/login" className={CTA_SECONDARY}>Sign in</Link>
        </div>
      </Reveal>
    </section>
  );
}
