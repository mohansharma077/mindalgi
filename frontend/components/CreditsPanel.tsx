"use client";

import { Coins } from "lucide-react";
import Link from "next/link";

/** Compact balance pill used in page headers. */
export function CreditPill({ balance, allowance, plan }: { balance?: number; allowance?: number; plan?: string }) {
  return (
    <Link href="/billing" className="flex items-center gap-2 rounded-xl border border-line bg-black/30 px-3 py-1.5 text-xs hover:border-white/20">
      <Coins className="h-3.5 w-3.5 text-amber" />
      <span className="font-semibold text-cream">{balance == null ? "—" : balance.toLocaleString()}</span>
      <span className="text-muted">/ {allowance ?? "—"} credits · {plan || "plan"}</span>
    </Link>
  );
}
