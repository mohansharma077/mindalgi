"use client";

import clsx from "clsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { useData } from "@/lib/api";
import { Button } from "@/components/ui";

const tcs = (t: number) => {
  const s = Math.max(0, t);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
};

/** Interactive trim timeline: the audio energy around the clip, scene cuts, the spoken words and draggable
 *  in/out handles. Handles snap to word boundaries (hold Alt to place freely). Calls onChange(start, end). */
export default function Timeline({ clipId, start, end, maxDur, onChange }: {
  clipId: number; start: number; end: number; maxDur: number; onChange: (start: number, end: number) => void;
}) {
  const { data } = useData<any>(`/api/clipping/clips/${clipId}/words?pad=20`);
  const box = useRef<HTMLDivElement>(null);
  const [a, setA] = useState(start);
  const [b, setB] = useState(end);
  const [drag, setDrag] = useState<null | "a" | "b">(null);
  useEffect(() => { setA(start); setB(end); }, [start, end]);

  const w0 = data?.window?.[0] ?? Math.max(0, start - 20);
  const w1 = data?.window?.[1] ?? Math.min(maxDur, end + 20);
  const span = Math.max(1, w1 - w0);
  const words: any[] = data?.words || [];
  const x = (t: number) => ((t - w0) / span) * 100;

  const snap = useCallback((t: number, side: "a" | "b", free: boolean) => {
    if (free || !words.length) return t;
    const edges = words.map((w) => (side === "a" ? w.s : w.e));
    const best = edges.reduce((m, e) => (Math.abs(e - t) < Math.abs(m - t) ? e : m), edges[0]);
    return Math.abs(best - t) < 1.5 ? best : t;
  }, [words]);

  const timeAt = (clientX: number) => {
    const r = box.current!.getBoundingClientRect();
    return w0 + Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * span;
  };

  useEffect(() => {
    if (!drag) return;
    const move = (e: PointerEvent) => {
      const t = snap(timeAt(e.clientX), drag, e.altKey);
      if (drag === "a") setA(Math.max(0, Math.min(t, b - 3)));
      else setB(Math.min(maxDur, Math.max(t, a + 3)));
    };
    const up = () => { setDrag(null); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up, { once: true });
    return () => window.removeEventListener("pointermove", move);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drag, a, b, snap]);

  const changed = Math.abs(a - start) > 0.01 || Math.abs(b - end) > 0.01;
  const curve: number[] = data?.energy || [];
  const step = data?.energy_step_s || 0.1;
  const pts = curve.map((z, i) => `${(((i * step) / span) * 1000).toFixed(1)},${(60 - Math.max(2, Math.min(56, ((z + 2.5) / 5) * 60))).toFixed(1)}`);
  const pickWord = (w: any) => {
    // a click moves whichever handle is nearer to the word
    if (Math.abs(w.s - a) <= Math.abs(w.e - b)) setA(Math.min(w.s, b - 3));
    else setB(Math.max(w.e, a + 3));
  };

  return (
    <div className="select-none">
      <div ref={box} className="relative h-[84px] overflow-hidden rounded-xl border border-line bg-black/30">
        <svg viewBox="0 0 1000 60" preserveAspectRatio="none" className="absolute inset-x-0 top-2 h-[60px] w-full">
          {pts.length > 1 && <polyline points={pts.join(" ")} fill="none" stroke="rgba(124,92,255,0.75)" strokeWidth="1.2" vectorEffect="non-scaling-stroke" />}
          {(data?.scene_cuts || []).map((t: number, i: number) => <line key={i} x1={x(t) * 10} x2={x(t) * 10} y1={0} y2={60} stroke="rgba(255,255,255,0.12)" vectorEffect="non-scaling-stroke" />)}
        </svg>
        <div className="absolute inset-y-0 left-0 bg-black/55" style={{ width: `${x(a)}%` }} />
        <div className="absolute inset-y-0 right-0 bg-black/55" style={{ width: `${100 - x(b)}%` }} />
        <div className="absolute inset-y-0 border-y-2 border-teal/70" style={{ left: `${x(a)}%`, width: `${x(b) - x(a)}%` }} />
        {(["a", "b"] as const).map((h) => (
          <div key={h} role="slider" aria-label={h === "a" ? "Clip start" : "Clip end"} aria-valuenow={h === "a" ? a : b}
            tabIndex={0} onPointerDown={(e) => { e.preventDefault(); setDrag(h); }}
            onKeyDown={(e) => {
              const d = e.key === "ArrowLeft" ? -0.1 : e.key === "ArrowRight" ? 0.1 : 0;
              if (!d) return;
              e.preventDefault();
              if (h === "a") setA((v) => Math.max(0, Math.min(v + d, b - 3)));
              else setB((v) => Math.min(maxDur, Math.max(v + d, a + 3)));
            }}
            className={clsx("absolute inset-y-0 z-10 flex w-3 -translate-x-1/2 cursor-ew-resize items-center justify-center rounded bg-teal outline-none",
              "focus-visible:ring-2 focus-visible:ring-white", drag === h && "bg-cream")}
            style={{ left: `${x(h === "a" ? a : b)}%` }}>
            <span className="h-6 w-0.5 rounded bg-black/50" />
          </div>
        ))}
        {!data && <div className="absolute inset-0 flex items-center justify-center text-[11px] text-muted">Loading timeline…</div>}
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-muted"><span>{tcs(w0)}</span><span>{tcs((w0 + w1) / 2)}</span><span>{tcs(w1)}</span></div>
      <div className="mt-2 max-h-28 overflow-y-auto rounded-lg bg-black/20 p-2 text-xs leading-6">
        {words.length === 0 ? <span className="text-muted">{data ? "No speech in this part of the video." : ""}</span> : words.map((w, i) => {
          const inside = w.s >= a - 0.05 && w.e <= b + 0.05;
          return (
            <button key={i} type="button" onClick={() => pickWord(w)} title={`${tcs(w.s)} — click to move the nearest handle here`}
              className={clsx("mr-1 rounded px-0.5 transition hover:bg-white/10", inside ? "text-cream" : "text-muted/60")}>{w.w}</button>
          );
        })}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        <span className="text-muted">In <span className="text-cream">{tcs(a)}</span> · Out <span className="text-cream">{tcs(b)}</span> · <span className="text-cream">{(b - a).toFixed(1)}s</span></span>
        <span className="text-[11px] text-muted">Drag the handles or click a word. Arrow keys nudge 0.1 s; hold Alt to place off a word.</span>
        {changed && <>
          <Button size="sm" variant="primary" onClick={() => onChange(Math.round(a * 1000) / 1000, Math.round(b * 1000) / 1000)}>Apply trim</Button>
          <Button size="sm" variant="ghost" onClick={() => { setA(start); setB(end); }}>Reset</Button>
        </>}
      </div>
    </div>
  );
}
