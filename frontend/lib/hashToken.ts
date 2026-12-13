"use client";

import { useEffect, useState } from "react";

// Kept in memory only (never in storage): survives React's development double-mount after the
// address bar has been cleaned.
const seen: Record<string, string | null> = {};

/** Reads `#token=…` from an emailed link, then removes it from the address bar and history.
 *  (A fragment is never sent to any server, so the token stays out of logs and Referer headers.) */
export function useHashToken(): string | null | undefined {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    const read = () => {
      const path = window.location.pathname;
      const t = new URLSearchParams(window.location.hash.slice(1)).get("token");
      if (t) {
        seen[path] = t;
        window.history.replaceState(null, "", path);
      }
      setToken(t ?? seen[path] ?? null);
    };
    read();
    window.addEventListener("hashchange", read); // a link opened on the page that's already showing
    return () => window.removeEventListener("hashchange", read);
  }, []);
  return token;
}
