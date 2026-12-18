"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  status: number;
  detail: any;
  constructor(status: number, detail: any) {
    super(typeof detail === "string" ? detail : detail?.message || JSON.stringify(detail));
    this.status = status;
    this.detail = detail;
  }
}

const token = () => (typeof window !== "undefined" ? localStorage.getItem("vm_token") : null);

/** Fetch a binary response (e.g. an audio preview) with the session token; returns an object URL. */
export async function apiBlobUrl(path: string): Promise<string> {
  const t = token();
  const res = await fetch(path, { headers: t ? { Authorization: `Bearer ${t}` } : {}, credentials: "same-origin" });
  if (!res.ok) throw new ApiError(res.status, "Couldn't load the preview");
  return URL.createObjectURL(await res.blob());
}

export async function api<T = any>(path: string, opts: { method?: string; body?: any; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, { method: opts.method || (body ? "POST" : "GET"), headers, body, cache: "no-store", credentials: "same-origin" });
  const text = await res.text();
  const data = text ? safeJson(text) : null;
  if (!res.ok) {
    // The API always answers errors with JSON. A 5xx without it comes from the dev proxy: the backend isn't reachable.
    if (res.status >= 500 && (data == null || typeof data !== "object")) {
      throw new ApiError(503, "Can't reach the studio server. Make sure the backend is running on port 8000, then try again.");
    }
    const detail = data?.detail ?? data ?? res.statusText;
    if (res.status === 401 && !path.startsWith("/api/auth/") && typeof window !== "undefined" && !isPublicPath(window.location.pathname)) {
      window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
    }
    if ((res.status === 402 && detail?.insufficient_credits) || (res.status === 403 && detail?.plan_limit)) {
      limitHandler?.(detail);
      lastLimit = { text: String(detail?.message || ""), at: Date.now() };
    }
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

export const PUBLIC_PATHS = ["/login", "/signup", "/pricing", "/invite", "/verify-email", "/forgot-password", "/reset-password", "/terms", "/privacy"];
export const isPublicPath = (p: string) => PUBLIC_PATHS.some((x) => p === x || p.startsWith(x + "/"));

// ---------------------------------------------------------------- out of credits / plan limit
type LimitDetail = { insufficient_credits?: boolean; plan_limit?: boolean; needed?: number; balance?: number; message?: string };
let limitHandler: ((d: LimitDetail) => void) | null = null;
let lastLimit = { text: "", at: 0 };
/** True when this message is the one the plan-limit / credits window just showed, so callers' toasts don't repeat it. */
export const shownAsLimit = (msg: string) => !!msg && msg.includes(lastLimit.text) && !!lastLimit.text && Date.now() - lastLimit.at < 5000;
export function registerLimitHandler(h: typeof limitHandler) {
  limitHandler = h;
}

export const gbp = (pence: number | null | undefined, digits = 0) =>
  pence == null ? "—" : `£${(pence / 100).toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;

function safeJson(t: string) {
  try {
    return JSON.parse(t);
  } catch {
    return t;
  }
}

// ---------------------------------------------------------------- paid-call confirmation
type ConfirmReq = { estimate: number; credits?: number; description: string; resolve: (ok: boolean) => void };
let confirmHandler: ((r: ConfirmReq) => void) | null = null;
export function registerConfirmHandler(h: typeof confirmHandler) {
  confirmHandler = h;
}

/** POST that transparently handles the backend's 409 "needs_confirmation" cost gate. */
export async function paid<T = any>(path: string, body: any = {}): Promise<T> {
  try {
    return await api<T>(path, { body });
  } catch (e) {
    if (e instanceof ApiError && e.status === 409 && e.detail?.needs_confirmation) {
      const ok = await new Promise<boolean>((resolve) =>
        confirmHandler
          ? confirmHandler({ estimate: e.detail.estimate_usd, credits: e.detail.credits, description: e.detail.description, resolve })
          : resolve(window.confirm(`This will cost about $${e.detail.estimate_usd}. Continue?`)),
      );
      if (!ok) throw new ApiError(499, "Cancelled — no paid call was made.");
      return api<T>(path, { body: { ...body, confirmed: true } });
    }
    throw e;
  }
}

// ---------------------------------------------------------------- data hook with polling
export function useData<T = any>(path: string | null, intervalMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (alive.current) {
        setData(d);
        setError(null);
      }
    } catch (e: any) {
      if (alive.current) setError(e.message || "Request failed");
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    alive.current = true;
    load();
    if (!intervalMs) return () => { alive.current = false; };
    const id = setInterval(load, intervalMs);
    return () => {
      alive.current = false;
      clearInterval(id);
    };
  }, [load, intervalMs]);
  return { data, error, loading, reload: load, setData };
}

export const fmt = {
  n: (v: number | null | undefined) =>
    v === null || v === undefined ? "—" : Intl.NumberFormat("en", { notation: v >= 10000 ? "compact" : "standard" }).format(v),
  usd: (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : `$${v.toFixed(d)}`),
  date: (s?: string | null) => (s ? new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z").toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—"),
  ago: (s?: string | null) => {
    if (!s) return "—";
    const t = new Date(s.endsWith("Z") ? s : s + "Z").getTime();
    const m = Math.round((Date.now() - t) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m}m ago`;
    if (m < 1440) return `${Math.round(m / 60)}h ago`;
    return `${Math.round(m / 1440)}d ago`;
  },
  dur: (s?: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : "—"),
};
