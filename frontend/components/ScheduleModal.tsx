"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button, Field, Input, Modal, Notice, Select, Textarea, Toggle, toast } from "./ui";

function localInput(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export default function ScheduleModal({ video, open, onClose }: { video: any; open: boolean; onClose: (created?: boolean) => void }) {
  const [caption, setCaption] = useState("");
  const [tags, setTags] = useState("");
  const [when, setWhen] = useState("");
  const [mode, setMode] = useState("draft");
  const [privacy, setPrivacy] = useState("SELF_ONLY");
  const [ai, setAi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState<boolean | null>(null);
  useEffect(() => {
    if (!open || !video) return;
    setCaption(video.caption || video.title || "");
    setTags((video.hashtags || []).join(" "));
    Promise.all([api("/api/calendar"), api("/api/tiktok/capabilities")]).then(([c, s]) => {
      const isConnected = !!s.connected;
      setConnected(isConnected);
      setMode(isConnected ? s.recommended_mode : "manual");
      setPrivacy(c.publishing.default_privacy);
      setAi(video.ai_generated === false ? false : c.publishing.ai_disclosure_default);
      const next = c.plan.find((x: any) => !x.taken);
      setWhen(localInput(next ? new Date(next.slot + "Z") : new Date(Date.now() + 3600e3)));
    });
  }, [open, video]);
  if (!video) return null;
  return (
    <Modal open={open} onClose={() => onClose()} title="Queue for publishing">
      <div className="space-y-3">
        <Field label="Caption" hint={`${caption.length}/2200`}><Textarea value={caption} onChange={(e) => setCaption(e.target.value)} /></Field>
        <Field label="Hashtags"><Input value={tags} onChange={(e) => setTags(e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Publish at (your local time)"><Input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></Field>
          <Field label="Method">
            <Select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="draft" disabled={!connected}>Send to TikTok inbox (draft)</option>
              <option value="direct" disabled={!connected}>Direct post via API</option>
              <option value="manual">Manual upload (download + copy)</option>
            </Select>
          </Field>
        </div>
        {mode === "direct" && (
          <Field label="Visibility" hint="Unaudited TikTok apps can only post as private (SELF_ONLY) until TikTok approves your app.">
            <Select value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
              {["SELF_ONLY", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "PUBLIC_TO_EVERYONE"].map((p) => <option key={p}>{p}</option>)}
            </Select>
          </Field>
        )}
        <Toggle checked={ai} onChange={setAi} label="Label as AI-generated content (recommended for AI visuals/voice)" />
        {video.uses_placeholder_media && <Notice tone="warn">This video uses placeholder visuals from the local generator. Consider re-rendering with a real image provider before posting publicly.</Notice>}
        <Notice>Nothing is published until you approve it in the Publishing Calendar.</Notice>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={() => onClose()}>Cancel</Button>
          <Button variant="primary" loading={busy} onClick={async () => {
            setBusy(true);
            try {
              await api("/api/publications", { body: { video_id: video.id, caption, hashtags: tags.split(/\s+/).filter(Boolean), scheduled_at: new Date(when).toISOString(), mode, privacy_level: privacy, ai_disclosure: ai } });
              toast.ok("Queued — awaiting your approval");
              onClose(true);
            } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
          }}>Queue for approval</Button>
        </div>
      </div>
    </Modal>
  );
}
