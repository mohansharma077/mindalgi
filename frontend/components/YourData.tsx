"use client";

import { Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { Button, Card, Field, Input, Modal, Notice, toast } from "@/components/ui";
import { api, useData } from "@/lib/api";

type Deletion = { blockers: string[]; owned_workspaces: { id: number; name: string }[] };

/** Settings → Your data: download a copy of your data, or delete your account. */
export default function YourData() {
  const [exporting, setExporting] = useState(false);
  const [open, setOpen] = useState(false);

  async function download() {
    setExporting(true);
    try {
      const res = await fetch("/api/account/export", { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) throw new Error(res.status === 401 ? "Please sign in again." : "The export failed. Please try again.");
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") || "")?.[1] || "mindalgi-export.json";
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.ok("Your data was downloaded.");
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Download your data">
        <p className="mb-4 text-sm leading-relaxed text-soft">
          A copy of everything Mindalgi holds about you and the workspaces you own: your account, sign-in history,
          activity, ideas, scripts, videos, publications, analytics, plan and payments, as one JSON file. Your
          password and TikTok access tokens are never included. Media files stay in your Library.
        </p>
        <Button variant="subtle" onClick={download} loading={exporting}><Download className="h-4 w-4" />Download my data</Button>
      </Card>
      <Card title="Delete your account">
        <p className="mb-4 text-sm leading-relaxed text-soft">
          Closes your account for good and deletes the content of the workspaces you own, including their media
          files and TikTok connection. Payment records are kept because the law requires it. This can't be undone,
          so download your data first if you want a copy.
        </p>
        <Button variant="danger" onClick={() => setOpen(true)}><Trash2 className="h-4 w-4" />Delete my account…</Button>
      </Card>
      {open && <DeleteDialog onClose={() => setOpen(false)} />}
    </div>
  );
}

function DeleteDialog({ onClose }: { onClose: () => void }) {
  const { data } = useData<Deletion>("/api/account/deletion");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const blocked = !!data?.blockers.length;
  const ready = !!data && !blocked && password.length > 0 && confirm.trim().toUpperCase() === "DELETE";

  async function remove() {
    setBusy(true);
    setError("");
    try {
      await api("/api/account/delete", { body: { password, confirm } });
      window.location.href = "/";
    } catch (e: any) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="Delete your account?">
      <div className="space-y-4">
        {!data && <p className="text-sm text-muted">Checking…</p>}
        {blocked && (
          <Notice tone="warn">
            <p className="mb-1 font-medium">Before you can delete your account:</p>
            <ul className="list-disc space-y-1 pl-4">{data!.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
          </Notice>
        )}
        {data && !blocked && (
          <>
            <Notice tone="error">
              This permanently deletes your account
              {data.owned_workspaces.length > 0 && <> and everything in {data.owned_workspaces.map((w) => `“${w.name}”`).join(", ")}</>}.
              You'll be signed out everywhere. It can't be undone.
            </Notice>
            <Field label="Your password">
              <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Field label="Type DELETE to confirm">
              <Input value={confirm} onChange={(e) => setConfirm(e.target.value)} placeholder="DELETE" autoComplete="off" />
            </Field>
            {error && <Notice tone="error">{error}</Notice>}
          </>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          {!blocked && <Button variant="danger" disabled={!ready} loading={busy} onClick={remove}>Delete my account</Button>}
        </div>
      </div>
    </Modal>
  );
}
