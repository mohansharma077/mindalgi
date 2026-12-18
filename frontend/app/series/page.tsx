"use client";

import clsx from "clsx";
import {
  ArrowLeft, ArrowRight, CalendarClock, Check, Loader2, Music, Pause, Play, Plus, Sparkles, Trash2,
} from "lucide-react";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import ScheduleModal from "@/components/ScheduleModal";
import { CreditPill } from "@/components/CreditsPanel";
import { Badge, Button, Card, Empty, Field, Input, Modal, Notice, PageHeader, Skeleton, Textarea, Toggle, toast } from "@/components/ui";
import { api, apiBlobUrl, fmt, useData } from "@/lib/api";
import { useQueryParam } from "@/lib/useQuery";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// a colour mood per art style for the cards (real sample images appear on each episode once an image provider is set up)
const ART_SWATCH: Record<string, string> = {
  epic_myth: "from-[#2a1d0b] via-[#7a5422] to-[#e9c27a]",
  bold_cartoon: "from-[#1f6fff] via-[#ff4fa3] to-[#ffd84a]",
  oil_painting: "from-[#2b1608] via-[#8a4b1d] to-[#e7b77a]",
  dark_comic: "from-[#0c0f0a] via-[#3d4a2c] to-[#a3a07a]",
  dark_fantasy: "from-[#050a18] via-[#123b5a] to-[#5fd0d6]",
  cinematic_real: "from-[#0b0e13] via-[#3c4d5f] to-[#ffae5c]",
  dreamlike: "from-[#1b0f3d] via-[#7c5cff] to-[#ffb4dc]",
  ink_comic: "from-[#1a1a1a] via-[#c23b22] to-[#f3e3b5]",
  storybook_anime: "from-[#173a2c] via-[#69b38c] to-[#ffe9b0]",
};
const ART_ACCENT: Record<string, string> = {
  epic_myth: "#e9c27a", bold_cartoon: "#ff4fa3", oil_painting: "#e7b77a", dark_comic: "#a3c27a", dark_fantasy: "#5fd0d6",
  cinematic_real: "#ffae5c", dreamlike: "#9fc8ff", ink_comic: "#f3e3b5", storybook_anime: "#ffe9b0",
};
const assColour = (c: string) => { const h = c.slice(-6); return `#${h.slice(4, 6)}${h.slice(2, 4)}${h.slice(0, 2)}`; };
const CAP_CSS: Record<string, { font: string; size: number; colour: string; accent: string; outline: number }> = {
  bold_outline: { font: "'Arial Black', Arial, sans-serif", size: 14, colour: "#fff", accent: "#ffe500", outline: 2 },
  red_pop: { font: "Impact, 'Arial Black', sans-serif", size: 17, colour: "#fff", accent: "#ff3030", outline: 2 },
  clean: { font: "Bahnschrift, 'Segoe UI', sans-serif", size: 13, colour: "#fff", accent: "#fff", outline: 1 },
  karaoke: { font: "'Arial Black', Arial, sans-serif", size: 14, colour: "#b4b4b4", accent: "#7c5cff", outline: 2 },
  headline: { font: "Impact, 'Arial Black', sans-serif", size: 20, colour: "#fff", accent: "#fff", outline: 2 },
  storyteller: { font: "Georgia, serif", size: 14, colour: "#f5f1e8", accent: "#ffb547", outline: 1 },
  retro_pixel: { font: "Consolas, 'Courier New', monospace", size: 14, colour: "#fff", accent: "#00e0c6", outline: 2 },
  soft: { font: "'Segoe UI Semibold', 'Segoe UI', sans-serif", size: 14, colour: "#fff", accent: "#8ad0ff", outline: 0 },
};

function go(id: number | "new" | null) {
  const url = id === "new" ? "/series?new=1" : id ? `/series?id=${id}` : "/series";
  window.history.pushState(null, "", url);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export default function SeriesPage() {
  const id = useQueryParam("id");
  const isNew = useQueryParam("new");
  const { data: credits } = useData<any>("/api/credits", 30000);
  return (
    <>
      <PageHeader eyebrow="Faceless story channels, on a schedule" title="Series"
        subtitle="Pick a topic, a look, a narrator and a schedule. Before each planned time, Mindalgi writes a new episode, illustrates, voices, captions and scores it, then asks you to review it. Nothing posts until you approve it."
        actions={<CreditPill balance={credits?.balance} allowance={credits?.monthly_allowance} plan={credits?.plan} />} />
      {isNew ? <Wizard /> : id ? <SeriesView id={Number(id)} /> : <SeriesList />}
    </>
  );
}

// ---------------------------------------------------------------- list
function SeriesList() {
  const { data, loading } = useData<any[]>("/api/series", 20000);
  if (loading && !data) return <Skeleton className="h-40" />;
  if (!data?.length) {
    return (
      <Empty icon={<Sparkles className="h-6 w-6" />} title="Start your first series"
        action={<Button variant="primary" onClick={() => go("new")}><Plus className="h-4 w-4" /> New series</Button>}>
        A series is a channel idea that runs itself: history, myths, true stories, stoic lessons or your own topic. Each episode lands in your review queue, ready for you to check and schedule on TikTok.
      </Empty>
    );
  }
  return (
    <div className="space-y-4">
      <div className="flex justify-end"><Button variant="primary" onClick={() => go("new")}><Plus className="h-4 w-4" /> New series</Button></div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {data.map((s) => (
          <button key={s.id} onClick={() => go(s.id)} className="group text-left">
            <Card className="h-full transition hover:border-violet/40">
              <div className="relative mb-4 h-28 overflow-hidden rounded-xl">
                <img src={topicImg(catalogKey(s.niche))} alt="" loading="lazy" className="h-full w-full object-cover transition duration-[1400ms] motion-safe:group-hover:scale-[1.06]" />
                <div className="absolute inset-0 bg-gradient-to-t from-panel/80 to-transparent" />
              </div>
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="truncate font-semibold">{s.name}</div>
                  <div className="truncate text-xs text-muted">{s.niche_name}</div>
                </div>
                {s.making ? <Badge tone="violet">Making an episode</Badge> : s.active ? <Badge tone="green">On</Badge> : <Badge>Paused</Badge>}
              </div>
              <div className="mt-3 text-xs text-muted">{scheduleText(s)}</div>
              <div className="mt-1 text-xs text-muted">{s.episode_count} episode{s.episode_count === 1 ? "" : "s"} made{s.next_post_at ? ` · next for ${fmt.date(s.next_post_at)}` : ""}</div>
              {s.last_error && <div className="mt-2 line-clamp-2 text-xs text-amber">{s.last_error}</div>}
            </Card>
          </button>
        ))}
      </div>
    </div>
  );
}

const catalogKey = (niche: string) => (niche in TOPIC_ACCENT ? niche : "custom");

function scheduleText(s: any) {
  const d: number[] = s.days || [];
  const days = d.length === 7 ? "Every day" : d.length === 5 && d.every((x) => x < 5) ? "Weekdays" : d.map((x) => DAYS[x]).join(", ");
  return `${days} at ${s.post_time} (${(s.timezone || "").replace(/_/g, " ")})`;
}

// ---------------------------------------------------------------- audio previews
let playing: HTMLAudioElement | null = null;
function usePreview() {
  const [busy, setBusy] = useState<string | null>(null);
  const [on, setOn] = useState<string | null>(null);
  const cache = useRef<Record<string, string>>({});
  useEffect(() => () => { playing?.pause(); }, []);
  const play = async (key: string, load: () => Promise<string>) => {
    if (on === key) { playing?.pause(); setOn(null); return; }
    playing?.pause();
    setBusy(key);
    try {
      const url = cache.current[key] || (cache.current[key] = await load());
      const a = new Audio(url);
      playing = a;
      a.onended = () => setOn(null);
      await a.play();
      setOn(key);
    } catch (e: any) {
      toast.error(e.message || "Couldn't play the preview");
    } finally {
      setBusy(null);
    }
  };
  return { busy, on, play };
}

function PlayButton({ k, preview, load }: { k: string; preview: ReturnType<typeof usePreview>; load: () => Promise<string> }) {
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); preview.play(k, load); }} aria-label="Play preview"
      className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-line bg-white/5 text-soft hover:bg-white/10">
      {preview.busy === k ? <Loader2 className="h-4 w-4 animate-spin" /> : preview.on === k ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
    </button>
  );
}

// ---------------------------------------------------------------- wizard
const STEPS = ["Topic", "Art style", "Captions", "Narrator", "Music & effects", "Schedule", "Review"];

// Each topic's own illustration (made with FLUX on Cloudflare Workers AI: backend/scripts/make_series_covers.py)
// and accent colour, used for its glow and highlight.
const TOPIC_ACCENT: Record<string, string> = {
  history_people: "#f5b041", myths: "#ffd166", true_stories: "#2ee6d6", mysteries: "#7ee081", scary: "#ff9f1c",
  stoic: "#ffb37a", science: "#b388ff", events: "#e9c46a", morals: "#ff8fab", custom: "#7c5cff",
};
const topicImg = (k: string) => `/series/topic-${k}.webp`;
const artImg = (k: string) => `/series/art-${k}.webp`;

function ImageChoice({ selected, onClick, img, accent, title, description, index = 0, compact = false }: {
  selected: boolean; onClick: () => void; img: string; accent: string; title: string; description?: string; index?: number; compact?: boolean;
}) {
  return (
    <div role="button" tabIndex={0} aria-pressed={selected} onClick={onClick} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onClick())}
      style={{ ["--accent" as any]: accent, animationDelay: `${index * 45}ms` }}
      className={clsx(
        "group relative cursor-pointer overflow-hidden rounded-2xl border bg-panel2 outline-none transition duration-300 motion-safe:animate-[fade-in_.5s_ease-out_both]",
        "focus-visible:ring-2 focus-visible:ring-[var(--accent)] motion-safe:hover:-translate-y-0.5",
        selected ? "border-[var(--accent)] shadow-[0_0_0_1px_var(--accent),0_18px_50px_-18px_var(--accent)]" : "border-line hover:border-white/25 hover:shadow-[0_18px_45px_-22px_var(--accent)]",
      )}>
      <div className={clsx("relative overflow-hidden", compact ? "aspect-[16/10]" : "aspect-[16/9]")}>
        <img src={img} alt="" loading="lazy" decoding="async" draggable={false}
          className={clsx("h-full w-full object-cover transition duration-[1400ms] ease-out motion-safe:group-hover:scale-[1.07]", selected && "motion-safe:scale-[1.04]")} />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-panel2 via-panel2/10 to-transparent" />
        <div className="pointer-events-none absolute inset-y-0 -left-1/2 w-1/2 -skew-x-12 bg-gradient-to-r from-transparent via-white/15 to-transparent opacity-0 group-hover:opacity-100 motion-safe:group-hover:animate-[sheen_1.1s_ease-out]" />
        <span className={clsx("absolute right-2.5 top-2.5 grid h-6 w-6 place-items-center rounded-full text-ink shadow-lg transition duration-300",
          selected ? "scale-100 opacity-100" : "scale-50 opacity-0")} style={{ background: "var(--accent)" }}>
          <Check className="h-3.5 w-3.5" strokeWidth={3} />
        </span>
      </div>
      <div className={clsx("relative", compact ? "px-3 pb-3 pt-1" : "-mt-3 px-4 pb-4")}>
        <div className="flex items-center gap-2">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: "var(--accent)", boxShadow: "0 0 10px var(--accent)" }} />
          <div className={clsx("font-semibold tracking-tight", compact ? "text-sm" : "text-[15px]")}>{title}</div>
        </div>
        {description && <div className="mt-1 text-xs leading-relaxed text-muted">{description}</div>}
      </div>
    </div>
  );
}

function Choice({ selected, onClick, children, className }: { selected: boolean; onClick: () => void; children: ReactNode; className?: string }) {
  return (
    <div role="button" tabIndex={0} onClick={onClick} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onClick()}
      className={clsx("relative cursor-pointer rounded-2xl border p-3 transition", selected ? "border-violet bg-violet/10 ring-2 ring-violet/30" : "border-line bg-white/[0.02] hover:border-white/20", className)}>
      {selected && <span className="absolute right-2 top-2 grid h-5 w-5 place-items-center rounded-full bg-violet text-white"><Check className="h-3 w-3" /></span>}
      {children}
    </div>
  );
}

function CaptionSample({ k, upper }: { k: string; upper: boolean }) {
  const c = CAP_CSS[k];
  if (!c) return null;
  const words = upper ? ["THE", "GODS", "WATCHED"] : ["The", "gods", "watched"];
  const stroke = c.outline ? { WebkitTextStroke: `${c.outline}px #111`, paintOrder: "stroke fill" as any } : { textShadow: "0 2px 8px rgba(0,0,0,.8)" };
  return (
    <div className="flex h-20 flex-wrap content-center items-center justify-center gap-x-1.5 overflow-hidden rounded-xl bg-gradient-to-br from-[#1b2330] to-[#3b2f4a] px-2">
      {(k === "headline" ? [words[1]] : words).map((w, i) => {
        const hot = k === "headline" || i === 1;
        const box = k === "karaoke" && hot;
        return (
          <span key={i} style={{ fontFamily: c.font, fontSize: c.size, color: hot && !box ? c.accent : box ? "#fff" : c.colour, ...(box ? { background: c.accent, borderRadius: 6, padding: "0 4px" } : stroke), fontWeight: 800, lineHeight: 1.1 }}>{w}</span>
        );
      })}
    </div>
  );
}

function Wizard() {
  const { data: cat } = useData<any>("/api/series/catalog");
  const { data: music } = useData<any[]>("/api/assets?kind=music");
  const preview = usePreview();
  const [step, setStep] = useState(0);
  const [saving, setSaving] = useState(false);
  const [est, setEst] = useState<any>(null);
  const [f, setF] = useState<any>({
    name: "", niche: "", niche_custom: "", art_style: "", caption_style: "bold_outline", voice_style: "",
    music_moods: [] as string[], music_asset_ids: [] as number[], glitch: false, motion_hook: false, length: "short",
    post_time: "18:00", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/London", days: [0, 1, 2, 3, 4, 5, 6],
  });
  const set = (p: any) => setF((o: any) => ({ ...o, ...p }));
  const niche = cat?.niches.find((n: any) => n.key === f.niche);

  const pickNiche = (key: string) => {
    const n = cat.niches.find((x: any) => x.key === key);
    set({ niche: key, ...(n ? { art_style: f.art_style || n.suggest.art, voice_style: f.voice_style || n.suggest.voice, music_moods: f.music_moods.length ? f.music_moods : n.suggest.moods, name: f.name || n.name } : {}) });
  };
  useEffect(() => {
    if (step === 6) api("/api/series/estimate", { body: { length: f.length, motion_hook: f.motion_hook } }).then(setEst).catch(() => setEst(null));
  }, [step, f.length, f.motion_hook]);

  const ok = [
    f.niche && (f.niche !== "custom" || f.niche_custom.trim().length >= 12),
    !!f.art_style, !!f.caption_style, !!f.voice_style,
    f.music_moods.length > 0 || f.music_asset_ids.length > 0,
    f.days.length > 0 && /^\d\d:\d\d$/.test(f.post_time) && f.name.trim().length > 0,
    true,
  ];

  const create = async () => {
    setSaving(true);
    try {
      const s = await api("/api/series", { body: f });
      toast.ok("Series created");
      go(s.id);
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setSaving(false);
    }
  };

  if (!cat) return <Skeleton className="h-96" />;
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <button onClick={() => go(null)} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-cream"><ArrowLeft className="h-4 w-4" /> All series</button>
      <div className="flex flex-wrap gap-1.5">
        {STEPS.map((s, i) => (
          <button key={s} disabled={i > step && !ok.slice(0, i).every(Boolean)} onClick={() => setStep(i)}
            className={clsx("rounded-full px-3 py-1 text-xs transition disabled:opacity-40", i === step ? "bg-violet text-white" : i < step ? "bg-violet/15 text-[#b9a8ff]" : "bg-white/5 text-muted")}>
            {i + 1}. {s}
          </button>
        ))}
      </div>
      {!cat.writing_available && <Notice tone="warn">AI writing is switched off right now, so episodes can&apos;t be written yet. You can still set up the series.</Notice>}

      <Card>
        {step === 0 && (
          <Section title="What is the series about?" hint="Claude picks a new episode topic each time and never repeats one the series has covered.">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {cat.niches.map((n: any, i: number) => (
                <ImageChoice key={n.key} index={i} selected={f.niche === n.key} onClick={() => pickNiche(n.key)}
                  img={topicImg(n.key)} accent={TOPIC_ACCENT[n.key] || "#7c5cff"} title={n.name} description={n.description} />
              ))}
              <ImageChoice index={cat.niches.length} selected={f.niche === "custom"} onClick={() => set({ niche: "custom" })}
                img={topicImg("custom")} accent={TOPIC_ACCENT.custom} title="Your own topic" description="Describe it in a sentence or two, and Claude plans the episodes." />
            </div>
            {f.niche === "custom" && (
              <Field label="Describe your series" className="mt-4" hint="For example: forgotten inventors of the 1800s and the one idea that made each famous.">
                <Textarea rows={3} value={f.niche_custom} maxLength={600} onChange={(e) => set({ niche_custom: e.target.value })} />
              </Field>
            )}
          </Section>
        )}

        {step === 1 && (
          <Section title="Choose the look" hint={cat.images_available ? "Every scene is painted in this style, with the same look across the whole episode." : "Without an image provider set up, scenes use Mindalgi's free abstract backgrounds in this style's colours. Add an image provider for real illustrations."}>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {cat.art_styles.map((a: any, i: number) => (
                <ImageChoice key={a.key} index={i} compact selected={f.art_style === a.key} onClick={() => set({ art_style: a.key })}
                  img={artImg(a.key)} accent={ART_ACCENT[a.key] || "#7c5cff"} title={a.name} />
              ))}
            </div>
            <p className="mt-3 text-xs text-muted">Samples show the same scene in each style. Every episode is painted fresh in the style you pick.</p>
          </Section>
        )}

        {step === 2 && (
          <Section title="Pick a caption style" hint="Captions follow the narrator word by word.">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              {cat.caption_styles.map((c: any) => (
                <Choice key={c.key} selected={f.caption_style === c.key} onClick={() => set({ caption_style: c.key })} className="p-2">
                  <CaptionSample k={c.key} upper={c.upper} />
                  <div className="mt-2 px-1 text-sm font-medium">{c.name}</div>
                </Choice>
              ))}
            </div>
          </Section>
        )}

        {step === 3 && (
          <Section title="Choose a narrator" hint={cat.voice_provider === "local" ? "These are Mindalgi's free voices. Better, more natural voices are available when an OpenAI or ElevenLabs key is set up." : "Previews use the voice service set up for your studio."}>
            <div className="grid gap-2 sm:grid-cols-2">
              {cat.voices.map((v: any) => (
                <Choice key={v.key} selected={f.voice_style === v.key} onClick={() => set({ voice_style: v.key })}>
                  <div className="flex items-center gap-3 pr-6">
                    <PlayButton k={`v:${v.key}`} preview={preview} load={async () => (await api(`/api/series/voice-preview/${v.key}`, { method: "POST" })).url} />
                    <div><div className="text-sm font-medium">{v.name}</div><div className="text-xs capitalize text-muted">{v.gender}</div></div>
                  </div>
                </Choice>
              ))}
            </div>
          </Section>
        )}

        {step === 4 && (
          <div className="space-y-6">
            <Section title="Background music" hint="Mindalgi composes an original bed in the moods you pick (free, no licence worries). Each episode uses one of them. You can also use tracks you uploaded with a licence.">
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {cat.music_moods.map((m: any) => {
                  const sel = f.music_moods.includes(m.key);
                  return (
                    <Choice key={m.key} selected={sel} onClick={() => set({ music_moods: sel ? f.music_moods.filter((x: string) => x !== m.key) : [...f.music_moods, m.key] })}>
                      <div className="flex items-center gap-3 pr-6">
                        <PlayButton k={`m:${m.key}`} preview={preview} load={() => apiBlobUrl(`/api/series/music-preview/${m.key}`)} />
                        <div><div className="text-sm font-medium">{m.name}</div><div className="text-xs text-muted">{m.description}</div></div>
                      </div>
                    </Choice>
                  );
                })}
              </div>
              {!!music?.length && (
                <div className="mt-4">
                  <div className="mb-2 text-xs uppercase tracking-wider text-muted">Your music library</div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {music.map((m) => {
                      const sel = f.music_asset_ids.includes(m.id);
                      return (
                        <Choice key={m.id} selected={sel} onClick={() => set({ music_asset_ids: sel ? f.music_asset_ids.filter((x: number) => x !== m.id) : [...f.music_asset_ids, m.id] })}>
                          <div className="flex items-center gap-2 pr-6"><Music className="h-4 w-4 text-teal" /><span className="truncate text-sm">{m.meta?.filename || m.prompt}</span></div>
                          <div className="mt-0.5 truncate text-xs text-muted">{m.license}</div>
                        </Choice>
                      );
                    })}
                  </div>
                </div>
              )}
            </Section>
            <Section title="Effects">
              <div className="space-y-3">
                <Toggle checked={f.glitch} onChange={(v) => set({ glitch: v })} label={<span>Glitch accents <span className="text-muted">(short colour-split flickers, free)</span></span>} />
                <Toggle checked={f.motion_hook} onChange={(v) => set({ motion_hook: v })} label={<span>Moving first scene <span className="text-muted">(AI video for the opening shot; Creator Pro and above, needs a video provider, costs more)</span></span>} />
              </div>
            </Section>
          </div>
        )}

        {step === 5 && (
          <Section title="When should episodes be ready?" hint="Mindalgi starts each episode a few hours before your time, so it's waiting for you to review. You then schedule it on TikTok's posting screen.">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Series name"><Input value={f.name} maxLength={120} onChange={(e) => set({ name: e.target.value })} /></Field>
              <Field label="Episode length">
                <div className="flex gap-2">
                  {cat.lengths.map((l: any) => (
                    <button key={l.key} onClick={() => set({ length: l.key })} className={clsx("flex-1 rounded-xl border px-3 py-2 text-sm", f.length === l.key ? "border-violet bg-violet/10" : "border-line text-muted")}>{l.label}</button>
                  ))}
                </div>
              </Field>
              <Field label="Ready to post at"><Input type="time" value={f.post_time} onChange={(e) => set({ post_time: e.target.value })} /></Field>
              <Field label="Time zone"><Input value={f.timezone} onChange={(e) => set({ timezone: e.target.value })} /></Field>
            </div>
            <Field label="Days" className="mt-4">
              <div className="flex flex-wrap gap-2">
                {DAYS.map((d, i) => {
                  const sel = f.days.includes(i);
                  return <button key={d} onClick={() => set({ days: sel ? f.days.filter((x: number) => x !== i) : [...f.days, i].sort() })} className={clsx("h-10 w-14 rounded-xl border text-sm", sel ? "border-violet bg-violet/15 text-cream" : "border-line text-muted")}>{d}</button>;
                })}
              </div>
            </Field>
          </Section>
        )}

        {step === 6 && (
          <Section title="Ready to start">
            <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
              <Row k="Name" v={f.name} />
              <Row k="Topic" v={f.niche === "custom" ? f.niche_custom : niche?.name} />
              <Row k="Art style" v={cat.art_styles.find((a: any) => a.key === f.art_style)?.name} />
              <Row k="Captions" v={cat.caption_styles.find((a: any) => a.key === f.caption_style)?.name} />
              <Row k="Narrator" v={cat.voices.find((a: any) => a.key === f.voice_style)?.name} />
              <Row k="Music" v={[...f.music_moods.map((m: string) => cat.music_moods.find((x: any) => x.key === m)?.name), ...(f.music_asset_ids.length ? [`${f.music_asset_ids.length} of your tracks`] : [])].join(", ")} />
              <Row k="Effects" v={[f.glitch && "Glitch accents", f.motion_hook && "Moving first scene"].filter(Boolean).join(", ") || "None"} />
              <Row k="Schedule" v={`${scheduleText(f)} · ${cat.lengths.find((l: any) => l.key === f.length)?.label}`} />
            </dl>
            <div className="mt-5 space-y-3">
              {est && (
                <Notice tone="info">
                  About <b>{Math.ceil(est.credits)} credits</b> per episode (AI writing{est.placeholder_images ? "" : ", images"}{est.voice_provider !== "local" ? ", voice" : ""} and rendering),
                  so about <b>{Math.ceil(est.credits * f.days.length * 4.35)} credits a month</b> at {f.days.length} episode{f.days.length === 1 ? "" : "s"} a week. Credits are only used when an episode is made; if one fails, its render credits come back.
                  {est.placeholder_images && " Scenes will use free abstract backgrounds until an image provider is set up."}
                </Notice>
              )}
              <Notice tone="ok">Every episode waits for your review. Mindalgi never posts to TikTok by itself, and each post is labelled as AI-generated.</Notice>
            </div>
          </Section>
        )}

        <div className="mt-6 flex items-center justify-between border-t border-line pt-4">
          <Button variant="ghost" disabled={step === 0} onClick={() => setStep(step - 1)}><ArrowLeft className="h-4 w-4" /> Back</Button>
          {step < 6
            ? <Button variant="primary" disabled={!ok[step]} onClick={() => setStep(step + 1)}>Continue <ArrowRight className="h-4 w-4" /></Button>
            : <Button variant="primary" loading={saving} onClick={create}><Sparkles className="h-4 w-4" /> Start series</Button>}
        </div>
      </Card>
    </div>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <h2 className="text-lg font-semibold">{title}</h2>
      {hint && <p className="mb-4 mt-1 text-sm text-muted">{hint}</p>}
      {!hint && <div className="mb-4" />}
      {children}
    </div>
  );
}

function Row({ k, v }: { k: string; v?: ReactNode }) {
  return <div className="flex gap-3 border-b border-line/60 py-1.5"><dt className="w-24 shrink-0 text-muted">{k}</dt><dd className="min-w-0 break-words">{v || "—"}</dd></div>;
}

// ---------------------------------------------------------------- one series
function SeriesView({ id }: { id: number }) {
  const { data: s, reload } = useData<any>(`/api/series/${id}`, 8000);
  const { data: cat } = useData<any>("/api/series/catalog");
  const [busy, setBusy] = useState(false);
  const [sched, setSched] = useState<any>(null);
  const [del, setDel] = useState(false);
  const name = (list: string, key: string) => cat?.[list]?.find((x: any) => x.key === key)?.name || key;

  const patch = async (body: any) => {
    setBusy(true);
    try { await api(`/api/series/${id}`, { method: "PATCH", body }); reload(); } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
  };
  const runNow = async () => {
    setBusy(true);
    try { await api(`/api/series/${id}/run`, { method: "POST" }); toast.ok("Making an episode now"); reload(); } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
  };
  const remove = async () => {
    try { await api(`/api/series/${id}`, { method: "DELETE" }); go(null); } catch (e: any) { toast.error(e.message); }
  };

  if (!s) return <Skeleton className="h-96" />;
  return (
    <div className="space-y-5">
      <button onClick={() => go(null)} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-cream"><ArrowLeft className="h-4 w-4" /> All series</button>
      <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          <Card>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <h2 className="truncate text-xl font-semibold">{s.name}</h2>
                <div className="text-sm text-muted">{s.niche === "custom" ? s.niche_custom : s.niche_name}</div>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" loading={busy && !s.making} disabled={s.making} onClick={runNow}>
                  {s.making ? <><Loader2 className="h-4 w-4 animate-spin" /> Making an episode…</> : <><Sparkles className="h-4 w-4" /> Make one now</>}
                </Button>
                <Button onClick={() => patch({ active: !s.active })} disabled={busy}>{s.active ? <><Pause className="h-4 w-4" /> Pause</> : <><Play className="h-4 w-4" /> Resume</>}</Button>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
              <CalendarClock className="h-4 w-4" /> {scheduleText(s)}
              {s.active && s.next_post_at ? <span>· next episode ready for {fmt.date(s.next_post_at)}</span> : !s.active && <Badge>Paused</Badge>}
            </div>
            {s.last_error && <div className="mt-3"><Notice tone="warn">{s.last_error}</Notice></div>}
          </Card>

          <h3 className="pt-1 text-sm font-semibold uppercase tracking-wider text-muted">Episodes</h3>
          {!s.episodes.length && <Card><p className="text-sm text-muted">No episodes yet. The first one will be made {s.next_run_at ? `around ${fmt.date(s.next_run_at)}` : "when you resume the series"}, or press <b>Make one now</b>.</p></Card>}
          {s.episodes.map((e: any, i: number) => (
            <Card key={i}>
              <div className="flex flex-col gap-4 sm:flex-row">
                <div className="w-full shrink-0 sm:w-40">
                  {e.video?.url && e.video.status === "rendered"
                    ? <video src={e.video.url} poster={e.video.thumbnail_url || undefined} controls preload="none" className="aspect-[9/16] w-full rounded-xl bg-black object-cover" />
                    : <div className={clsx("grid aspect-[9/16] w-full place-items-center rounded-xl bg-gradient-to-br opacity-60", ART_SWATCH[s.art_style])}>{e.status === "making" && <Loader2 className="h-6 w-6 animate-spin" />}</div>}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {e.status === "ready" && <Badge tone="green">Ready to review</Badge>}
                    {e.status === "making" && <Badge tone="violet">Being made</Badge>}
                    {e.status === "failed" && <Badge tone="rose">Couldn&apos;t be made</Badge>}
                    {e.planned_for && <span className="text-xs text-muted">for {fmt.date(e.planned_for)}</span>}
                    {e.manual && <span className="text-xs text-muted">· made on request</span>}
                  </div>
                  <div className="mt-2 font-medium">{e.title || "Choosing a topic…"}</div>
                  {e.video?.caption && <p className="mt-1 line-clamp-3 text-sm text-muted">{e.video.caption}</p>}
                  {e.video?.placeholder && <p className="mt-2 text-xs text-amber">Uses free abstract backgrounds. Add an image provider for illustrated scenes.</p>}
                  {e.error && <p className="mt-2 text-sm text-rose">{e.error}</p>}
                  {e.status === "ready" && e.video && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      <Button variant="primary" size="sm" onClick={() => setSched(e.video)}>Review &amp; schedule on TikTok</Button>
                      <Button size="sm" onClick={() => window.location.assign(`/editor?video=${e.video.id}`)}>Open in editor</Button>
                    </div>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>

        <div className="space-y-4">
          <Card title="Settings">
            <dl className="text-sm">
              <Row k="Look" v={name("art_styles", s.art_style)} />
              <Row k="Captions" v={name("caption_styles", s.caption_style)} />
              <Row k="Narrator" v={name("voices", s.voice_style)} />
              <Row k="Music" v={[...s.music_moods.map((m: string) => name("music_moods", m)), ...(s.music_asset_ids.length ? [`${s.music_asset_ids.length} of your tracks`] : [])].join(", ")} />
              <Row k="Length" v={cat?.lengths.find((l: any) => l.key === s.length)?.label} />
              <Row k="Effects" v={[s.glitch && "Glitch", s.motion_hook && "Moving first scene"].filter(Boolean).join(", ") || "None"} />
            </dl>
            <div className="mt-4"><Toggle checked={s.glitch} onChange={(v) => patch({ glitch: v })} label="Glitch accents" /></div>
          </Card>
          <Card title="Schedule">
            <div className="space-y-3">
              <Field label="Ready to post at"><Input type="time" defaultValue={s.post_time} onBlur={(e) => e.target.value !== s.post_time && patch({ post_time: e.target.value })} /></Field>
              <div className="flex flex-wrap gap-1.5">
                {DAYS.map((d, i) => {
                  const sel = s.days.includes(i);
                  return <button key={d} disabled={busy || (sel && s.days.length === 1)} onClick={() => patch({ days: sel ? s.days.filter((x: number) => x !== i) : [...s.days, i] })} className={clsx("h-8 w-11 rounded-lg border text-xs", sel ? "border-violet bg-violet/15" : "border-line text-muted")}>{d}</button>;
                })}
              </div>
            </div>
          </Card>
          <Button variant="danger" className="w-full" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" /> Delete series</Button>
        </div>
      </div>

      {sched && <ScheduleModal video={sched} open={!!sched} onClose={() => { setSched(null); reload(); }} />}
      <Modal open={del} onClose={() => setDel(false)} title="Delete this series?">
        <p className="text-sm text-muted">No more episodes will be made. Episodes already made stay in your Content Library.</p>
        <div className="mt-5 flex justify-end gap-2"><Button onClick={() => setDel(false)}>Keep it</Button><Button variant="danger" onClick={remove}>Delete series</Button></div>
      </Modal>
    </div>
  );
}
