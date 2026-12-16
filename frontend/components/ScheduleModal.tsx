"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button, Field, Input, Modal, Notice, Select, Textarea, Toggle, toast } from "./ui";

function localInput(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

const PRIVACY_LABELS: Record<string, string> = {
  PUBLIC_TO_EVERYONE: "Everyone",
  MUTUAL_FOLLOW_FRIENDS: "Friends",
  FOLLOWER_OF_CREATOR: "Followers",
  SELF_ONLY: "Only me",
};
const MUSIC = "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en";
const BRANDED = "https://www.tiktok.com/legal/page/global/bc-policy/en";

type CreatorInfo = {
  creator_nickname?: string; creator_username?: string; privacy_level_options?: string[];
  comment_disabled?: boolean; duet_disabled?: boolean; stitch_disabled?: boolean; max_video_post_duration_sec?: number;
};

function Check({ checked, onChange, disabled, label, title }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string; title?: string }) {
  return (
    <label title={title} className={`flex items-center gap-2 text-sm ${disabled ? "cursor-not-allowed text-faint" : "cursor-pointer text-soft"}`}>
      <input type="checkbox" className="h-4 w-4 accent-violet-500" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

export default function ScheduleModal({ video, open, onClose }: { video: any; open: boolean; onClose: (created?: boolean) => void }) {
  const [caption, setCaption] = useState("");
  const [tags, setTags] = useState("");
  const [when, setWhen] = useState("");
  const [mode, setMode] = useState("draft");
  const [privacy, setPrivacy] = useState("");
  const [ai, setAi] = useState(true);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState<boolean | null>(null);
  const [reviewPending, setReviewPending] = useState(false);
  const [creator, setCreator] = useState<CreatorInfo | null>(null);
  const [creatorError, setCreatorError] = useState<string | null>(null);
  const [allow, setAllow] = useState({ comment: false, duet: false, stitch: false });
  const [commercial, setCommercial] = useState(false);
  const [ownBrand, setOwnBrand] = useState(false);
  const [branded, setBranded] = useState(false);

  useEffect(() => {
    if (!open || !video) return;
    setCaption(video.caption || video.title || "");
    setTags((video.hashtags || []).join(" "));
    setPrivacy(""); // TikTok: the creator must choose; no default
    setAllow({ comment: false, duet: false, stitch: false });
    setCommercial(false); setOwnBrand(false); setBranded(false);
    Promise.all([api("/api/calendar"), api("/api/tiktok/capabilities")]).then(([c, s]) => {
      const isConnected = !!s.connected;
      setConnected(isConnected);
      setReviewPending(!!s.review_pending);
      setMode(isConnected ? s.recommended_mode : "manual");
      setCreator(s.creator_info || null);
      setCreatorError(s.creator_info_error || null);
      setAi(video.ai_generated === false ? false : c.publishing.ai_disclosure_default);
      const next = c.plan.find((x: any) => !x.taken);
      setWhen(localInput(next ? new Date(next.slot + "Z") : new Date(Date.now() + 3600e3)));
    });
  }, [open, video?.id]); // by id: callers may pass a fresh object each render, which would reset the form

  if (!video) return null;
  const direct = mode === "direct";
  // Before TikTok approves the app it refuses everything but Only me, even when creator_info offers more.
  const offered: string[] = creator?.privacy_level_options || [];
  const options = reviewPending ? offered.filter((p) => p === "SELF_ONLY") : offered;
  const maxLen = creator?.max_video_post_duration_sec;
  const tooLong = direct && !!maxLen && !!video.duration_s && video.duration_s > maxLen;
  const commercialIncomplete = commercial && !ownBrand && !branded;
  const blocked = direct && (!creator || !privacy || commercialIncomplete || tooLong);
  const label = branded ? "Paid partnership" : ownBrand ? "Promotional content" : null;

  return (
    <Modal open={open} onClose={() => onClose()} title="Queue for publishing">
      <div className="space-y-3">
        <Field label="Caption" hint={`${caption.length}/2200`}><Textarea value={caption} onChange={(e) => setCaption(e.target.value)} /></Field>
        <Field label="Hashtags"><Input value={tags} onChange={(e) => setTags(e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Publish at (your local time)">
            <div className="flex items-center gap-1.5">
              <div className="min-w-0 flex-1"><Input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></div>
              <Button type="button" size="sm" variant="ghost" className="shrink-0" title="Post as soon as you approve it" onClick={() => setWhen(localInput(new Date()))}>Now</Button>
            </div>
          </Field>
          <Field label="Method">
            <Select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="draft" disabled={!connected}>Send to TikTok inbox (draft)</option>
              <option value="direct" disabled={!connected}>Direct post via API</option>
              <option value="manual">Manual upload (download + copy)</option>
            </Select>
          </Field>
        </div>

        {direct && (
          <div className="space-y-3 rounded-xl border border-line p-3">
            {creatorError && <Notice tone="error">TikTok didn't confirm this account can post right now: {creatorError}. Try again later, or use draft or manual mode.</Notice>}
            {creator && (
              <p className="text-sm text-soft">
                Posting to <span className="font-semibold text-cream">{creator.creator_nickname}</span>
                {creator.creator_username && <span className="text-faint"> @{creator.creator_username}</span>}
              </p>
            )}
            {video.url && <video src={video.url} controls playsInline className="mx-auto max-h-64 rounded-lg bg-black" />}
            {tooLong && <Notice tone="error">This video is {Math.round(video.duration_s)}s. This TikTok account can post videos up to {maxLen}s.</Notice>}

            {reviewPending && (
              <Notice>Until TikTok finishes reviewing Mindalgi, direct posts only work if your <b>TikTok account is private</b>, and they post as Only me. To make it private: TikTok app → Profile → menu → Settings and privacy → Privacy → Private account. Or send it as a draft to your TikTok inbox instead.</Notice>
            )}
            <Field label="Who can see this post">
              <Select value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
                <option value="" disabled>Choose…</option>
                {options.map((p) => {
                  const off = branded && p === "SELF_ONLY";
                  return <option key={p} value={p} disabled={off} title={off ? "Branded content visibility cannot be set to private." : undefined}>
                    {PRIVACY_LABELS[p] || p}{off ? " (not allowed for branded content)" : ""}
                  </option>;
                })}
              </Select>
            </Field>

            <div>
              <div className="mb-1.5 text-xs font-medium text-faint">Allow users to</div>
              <div className="flex flex-wrap gap-4">
                <Check label="Comment" checked={allow.comment} disabled={creator?.comment_disabled} title={creator?.comment_disabled ? "Turned off in your TikTok settings" : undefined} onChange={(v) => setAllow({ ...allow, comment: v })} />
                <Check label="Duet" checked={allow.duet} disabled={creator?.duet_disabled} title={creator?.duet_disabled ? "Turned off in your TikTok settings" : undefined} onChange={(v) => setAllow({ ...allow, duet: v })} />
                <Check label="Stitch" checked={allow.stitch} disabled={creator?.stitch_disabled} title={creator?.stitch_disabled ? "Turned off in your TikTok settings" : undefined} onChange={(v) => setAllow({ ...allow, stitch: v })} />
              </div>
            </div>

            <div className="space-y-2">
              <Toggle checked={commercial} onChange={(v) => { setCommercial(v); if (!v) { setOwnBrand(false); setBranded(false); } }} label="Disclose commercial content (this post promotes a brand, product or service)" />
              {commercial && (
                <div className="space-y-2 pl-12">
                  <Check label="Your brand: you're promoting yourself or your own business" checked={ownBrand} onChange={setOwnBrand} />
                  <Check label="Branded content: you're promoting another brand or a third party" checked={branded} onChange={(v) => { setBranded(v); if (v && privacy === "SELF_ONLY") setPrivacy(""); }} />
                  {label && <p className="text-xs text-soft">Your video will be labeled &ldquo;{label}&rdquo;.</p>}
                  {commercialIncomplete && <p className="text-xs text-amber-300">You need to indicate if your content promotes yourself, a third party, or both.</p>}
                </div>
              )}
            </div>
          </div>
        )}

        <Toggle checked={ai} onChange={setAi} label="Label as AI-generated content (recommended for AI visuals/voice)" />
        {video.uses_placeholder_media && <Notice tone="warn">This video uses placeholder visuals from the local generator. Consider re-rendering with a real image provider before posting publicly.</Notice>}
        {direct && (
          <p className="text-xs text-faint">
            By posting, you agree to TikTok&apos;s{" "}
            {branded && <><a className="underline" href={BRANDED} target="_blank" rel="noreferrer">Branded Content Policy</a> and </>}
            <a className="underline" href={MUSIC} target="_blank" rel="noreferrer">Music Usage Confirmation</a>.
            {" "}After it&apos;s published, it can take a few minutes for the video to process and appear on your profile.
          </p>
        )}
        <Notice>Nothing is uploaded or published until you approve it in the Publishing Calendar.</Notice>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={() => onClose()}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={blocked} title={commercialIncomplete ? "You need to indicate if your content promotes yourself, a third party, or both." : undefined} onClick={async () => {
            setBusy(true);
            try {
              await api("/api/publications", { body: {
                video_id: video.id, caption, hashtags: tags.split(/\s+/).filter(Boolean), scheduled_at: new Date(when).toISOString(),
                mode, privacy_level: direct ? privacy : undefined, ai_disclosure: ai,
                allow_comment: allow.comment, allow_duet: allow.duet, allow_stitch: allow.stitch,
                commercial, brand_organic: ownBrand, brand_content: branded,
              } });
              toast.ok("Queued — awaiting your approval");
              onClose(true);
            } catch (e: any) { toast.error(e.message); } finally { setBusy(false); }
          }}>Queue for approval</Button>
        </div>
      </div>
    </Modal>
  );
}
