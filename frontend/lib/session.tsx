"use client";

import { createContext, useContext } from "react";

export type Me = {
  user: { id: number; email: string; name: string; is_admin: boolean; role: "ADMIN" | "USER"; email_verified: boolean };
  workspace: { id: number; name: string; role: "owner" | "admin" | "editor" | "viewer" };
  workspaces: { id: number; name: string; role: string; active: boolean }[];
  billing: {
    plan: string; plan_name: string; status: string; balance: number; cancel_at_period_end: boolean;
    current_period_end: string | null; grace_until: string | null; payment_failed: boolean;
  };
};

export const MeContext = createContext<{ me: Me | null; reload: () => void }>({ me: null, reload: () => {} });

/** The signed-in user, their active workspace and its billing summary (null on public pages). */
export function useMe() {
  return useContext(MeContext);
}

export const canManage = (me: Me | null) => !!me && (me.workspace.role === "owner" || me.workspace.role === "admin");
