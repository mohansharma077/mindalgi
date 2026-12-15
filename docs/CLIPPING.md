# AI Video Clipper: design

The AI Video Clipper is one product inside Mindalgi Studio. It has its own code module but shares everything
platform-wide: users, sign-in, workspaces and roles, plans, credits, Stripe billing, the job queue, media
storage, notifications, the audit log and the admin panel.

## Audit: what already existed (before this change)

| Area | Already in place |
|---|---|
| Import | Upload (MP4/MOV/MKV/WebM/AVI) and direct file links, with private-network (SSRF) guard, size and length limits per plan |
| Analysis | Local Whisper transcription (faster-whisper, word timings), audio energy/laughter/applause bursts, OpenCV scene cuts, motion and face/lip-activity tracks |
| Moments | Rule scoring for hooks, complete thoughts, payoffs, Q&A, reactions; optional Claude ranking that writes titles, hooks, descriptions and hashtags (paid; cost shown first) |
| Editing | Trim, silence and filler removal, punch-in zooms on jump cuts, three caption presets, hook card, progress bar, colour looks, variations |
| Rendering | FFmpeg (bundled via imageio-ffmpeg), speaker-tracking 9:16 reframe, loudness normalisation |
| Platform | Credits (analysis per source minute, render per output minute), refunds on failure, plan quotas (sources/month, renders/month, storage, longest source), feature gate `clipping`, publishing to TikTok with approval |

## What this change adds

1. **Its own module.** `backend/app/modules/clipping/` (models, service, sources, signals, moments, render,
   live, router, admin) and `frontend/modules/clipping/`. A module registry (`app/modules/__init__.py`)
   mounts each product's routes, job handlers and admin routes, so the next product plugs in the same way.
2. **Modular sources.** One registry of import sources, each with a status, its limits and, where direct
   import isn't allowed, the official way to get your file (e.g. YouTube Studio → Download). Admins can switch
   sources on or off.
   - Working: file upload, direct file links, live/recorded HLS streams (`.m3u8`) the user is authorised to record.
   - YouTube, Twitch, TikTok, Instagram, Facebook, X, Vimeo: **export-and-upload**. Their terms don't permit
     third-party downloading and none offers an official media-download API to apps like this, so links to
     them are refused with instructions. Encrypted (DRM/AES) streams and platform video CDNs are refused.
3. **Editor.** Output formats 9:16, 1:1 and 16:9; custom caption colours, size and font; logo overlay
   (workspace brand logo, position, size, opacity); 720p/1080p export; an interactive timeline with draggable
   in/out handles over the audio energy and the words.
4. **Live stream clipping.** Records an authorised HLS stream in one-minute segments on a dedicated recorder
   thread (the job queue runs one job at a time), detects highlights per segment while recording
   (transcript, reactions, energy), shows them as timestamped markers, and when the stream ends or you stop it
   joins the segments into a normal source you can analyse and clip. Capped at the plan's longest-source limit.
5. **Admin → Clipping.** Jobs (filter by status, retry failed ones, cancel queued ones), failed imports and
   exports, clipping credits and AI cost per workspace, storage per workspace, source switches, and clipping
   limits. Only platform admins reach it; API keys stay in Admin → Integrations.

## Costs

| Step | Runs on | Cost |
|---|---|---|
| Transcription | this PC (faster-whisper) | none; CPU time (~0.1–0.3× real time with `base.en`) |
| Visual and audio signals | this PC (OpenCV, FFmpeg) | none |
| Claude ranking and copy (optional) | Anthropic API | about $0.01–0.05 per source; shown and confirmed before it runs |
| Rendering | this PC (FFmpeg) | none |
| Live recording | this PC | none; disk space counts toward the plan's storage limit |

Users pay in Mindalgi credits (analysis per source minute, render per output minute), rates set in
Admin → Plans & pricing. No separate payment system.

## Status (2026-12-15)

Verified on a copy of the live database (never on the live data):

| Area | How it was checked | Result |
|---|---|---|
| Upload → transcribe → AI highlights | 142 s talk, faster-whisper base.en | 2 clips, titles/hashtags/scores, 34 s |
| Render 9:16 / 1:1 / 16:9, captions, logo | three renders + frame check, and a 1:1 + logo render from the editor UI | valid files 1080×1920, 1080×1080, 1280×720 |
| Timeline trim | dragged the in-handle in the editor | snapped to a word, saved, re-planned |
| Live HLS recording | 2.5 min of a public test stream | recorded, 3 chunks analysed, 7 clip candidates, 5 credits |
| Admin → AI Clipper | jobs, failures, usage, live, sources | real data shown; retry/cancel credit handling tested |
| Tests | `pytest` (123), incl. `tests/test_clip_module.py` | all pass |

Known limits, stated in the app too:
- YouTube, Twitch, TikTok, Instagram, Facebook, X and Vimeo links are **export & upload** only: no official API lets another app download their media, so the clipper shows each platform's own export steps.
- Live clipping records **unencrypted HLS with muxed audio** (e.g. your own encoder/CDN). Encrypted/DRM streams and separate-audio streams are refused with a message.
- Claude ranking of highlights is wired and budget-guarded but **not yet exercised** (the Anthropic account has no credit); without it, the rules-based ranker is used and labelled as such.
- A steady repeating sound (a beat, beeps) is not treated as a "reaction" highlight; on such streams highlights come from speech only.
