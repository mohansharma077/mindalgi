"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Poll a background job until done/failed. */
export function useJob(jobId: number | null, onDone?: (job: any) => void) {
  const [job, setJob] = useState<any>(null);
  useEffect(() => {
    if (!jobId) return;
    let stop = false;
    const tick = async () => {
      try {
        const j = await api(`/api/jobs/${jobId}`);
        if (stop) return;
        setJob(j);
        if (j.status === "done" || j.status === "failed") {
          onDone?.(j);
          return;
        }
      } catch {}
      if (!stop) setTimeout(tick, 1500);
    };
    tick();
    return () => { stop = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);
  return job;
}
