# Mindalgi — AI TikTok Creator Studio

A self-hosted studio for the whole short-form lifecycle:
**discover → research → ideate → script → generate visuals/voice → animate → render → review → publish → measure → learn → repeat.**

It does not promise virality. It makes it fast to produce well-crafted, original, honest videos and
to learn from what your own audience actually does.

---

## Quick start (Windows, PowerShell)

Prerequisites: Python 3.11+ and Node 20+. FFmpeg is bundled through `imageio-ffmpeg`; no database
server is needed (SQLite by default).

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open <http://localhost:3000>. The API is at <http://localhost:8000/docs> (also proxied through the frontend at `/api`).

Run the tests:

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

---

### Optional: free natural-sounding voice (Piper)
The installer adds the Piper engine. Its voice models are not committed, so download the CC0-licensed
"Joe" voice (~63 MB) once into `backend/data/voices`:

```powershell
New-Item -ItemType Directory -Force backend/data/voices
```
```powershell
Invoke-WebRequest https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx -OutFile backend/data/voices/en_US-joe-medium.onnx
```
```powershell
Invoke-WebRequest https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx.json -OutFile backend/data/voices/en_US-joe-medium.onnx.json
```
Only voices whose model card licence allows publishing are enabled (others in that repo are
non-commercial or all-rights-reserved). Female styles keep the Windows voice until a suitably licensed
female voice is added, or use OpenAI / ElevenLabs.

## Making and publishing your first video

1. **Settings → Credentials**: add `ANTHROPIC_API_KEY` for live AI ideas, scripts and storyboards. For real
   AI footage add `RUNWAYML_API_SECRET` (Runway: Gen-4 Turbo image→video $0.05/s, Gen-4.5 text→video
   $0.12/s) and/or `FAL_KEY` (Kling v3 Pro, $0.14/s; also cheap FLUX keyframes). An image key (`FAL_KEY`,
   `REPLICATE_API_TOKEN` or `OPENAI_API_KEY`) gives real keyframes for image→video shots.
   Without keys everything still works using a curated offline idea bank, template scripts, procedural
   placeholder art and a local Windows voice, and each of those is labelled as such.
2. **Discover → Run research cycle**: collects live signals and generates scored ideas. With Claude
   configured you are shown an upper-bound cost and asked to approve it first.
3. **Viral Ideas**: open an idea, optionally generate 3 creative approaches, then **Write script**.
4. **Script Studio**: tighten lines, swap in an alternative hook, tick each factual claim once it is verified.
5. **AI Video Studio → Storyboard**: every narration line becomes 1–3 planned shots (AI text→video, AI
   image→video, camera move over a keyframe, or a motion graphic: kinetic text, stat counter, split-screen,
   rotating 3D object, title). Edit any shot, generate keyframes, check the per-shot cost for each mode,
   then **Render animatic (free)** to preview the cut before spending anything.
6. **Render final** (Storyboard or **Video Editor**): choose *Hero shots* (AI video for the hook and up to two
   key shots) or *Full AI video*. You confirm the estimate first; clips are cached so A/B variants cost nothing
   extra. Review, go through the pre-publish checklist, then **Approve** → **Schedule / publish**.
7. **Publishing Calendar**: approve the publication. With TikTok connected it uploads at the scheduled
   time as an inbox draft or a direct post. Without TikTok, use the manual workflow (download, copy the
   caption, post it yourself, then paste the link back).
8. **Analytics / AI Strategy**: metrics sync every 6h. Enter saves, watch time and completion from TikTok
   Studio. After 3 or more videos have data, lessons are generated and fed into new ideas and scripts.

## Clipping Studio (long video → short clips)

**Clipping Studio** in the sidebar turns a podcast, interview, talk or stream into TikTok clips.

1. **Add a source.** Upload a file (up to 4 GB by default), or paste a *direct* link to a video file that you
   have the rights to. Links to platform pages (YouTube, TikTok, Instagram, Facebook, X, Twitch, Vimeo…) are
   refused, because downloading from them breaks their terms. Export the file from your own account and
   upload it instead. Links to private or local network addresses are also refused. Every source needs a
   rights confirmation.
2. **Analyse** (1 credit per started source minute). Everything runs locally:
   - speech is transcribed with Whisper `base.en`, with word timings (download in the setup step below);
   - loudness is measured against the speaker's own baseline to find reactions, laughter and crowd noise;
   - faces, lip movement, motion and scene cuts are scanned.
   Each candidate window is scored on hook, payoff, energy, reactions, substance, pacing, structure and
   visuals. Clips must start on a usable opener and end on a finished sentence. Clips that are intros,
   housekeeping or hand-overs, or that run into the next question, are pushed down. Each clip shows *why* it
   was chosen. Turning on Claude (optional, cost shown and confirmed first) re-ranks the clips and writes the
   titles; otherwise rule-based copy is used and labelled.
   **Re-score with these settings (free)** reuses the stored transcript to try other lengths or quality bars.
3. **Edit & render** (2 credits per started output minute).
   - Framing: speaker tracking (face plus lip activity, with hysteresis), centre crop, or fit with a blurred
     background.
   - Pauses and "um/uh" fillers are removed at word boundaries, with punch-in zooms on the jump cuts.
   - Captions in three styles (pop, clean, karaoke) with highlighted keywords, plus a hook card and a
     progress bar. Colour looks, trims, titles, descriptions and hashtags are all editable.
   - **Variations** creates a tight cut, a "skip the setup" cut and an alternate style.
   - Output uses the same render engine as everything else (1080×1920, −14 LUFS, validated).
4. **Preview, download or publish.** Rendered clips appear in the Content Library and go through the same
   approval-first TikTok publishing (or the manual workflow). Clips from real footage are not labelled as
   AI-generated.

**Credits.** Clipping uses the workspace's credit wallet (see *Accounts, plans and billing* below). Failed
jobs are refunded automatically. The longest source you can analyse depends on your plan.

Download the transcription model once (about 145 MB, MIT licence):
```powershell
cd backend; .venv\Scripts\python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-base.en', local_dir='data/models/faster-whisper-base.en')"
```

**Limits.**
- Transcription is English-only with `base.en`.
- Speaker tracking uses classic face detection. It works well on interviews and talks, but profile or very
  small faces fall back to motion tracking or a centre crop.
- Analysis runs in the single job queue. A 10-minute video took about 3 minutes on this machine, and other
  jobs wait while it runs.

---

## Accounts, plans and billing

The studio is now a multi-user SaaS. Everyone signs in with email and password; content, credits and
settings belong to a **workspace**, and a workspace can have a team.

**Roles.** Every account has one platform role, stored on the user and checked on the server for every
request:

- **USER**: what every public sign-up gets. They use the studio within their plan, see their own plan,
  credits and usage (Billing page), and manage their own profile, workspace and team. They can't reach the
  admin dashboard, admin APIs, platform settings, credentials, or any other workspace's data.
- **ADMIN**: everything a user can do, plus the Admin dashboard (`/admin`) and `/api/admin/*`.

No request can make someone an admin: the sign-up form ignores any `role` or `is_admin` field. Admins are
created only:

```
cd backend
.venv\Scripts\python -m app.manage create-admin --email you@yourdomain.com --name "You"
.venv\Scripts\python -m app.manage promote --email existing@yourdomain.com
.venv\Scripts\python -m app.manage demote --email someone@yourdomain.com
.venv\Scripts\python -m app.manage list-admins
```

You can also do it from Admin → Customers → Make admin, which existing admins can use. The password is
typed at a hidden prompt, or read from `MINDALGI_ADMIN_PASSWORD` for unattended setup. `--adopt-legacy`
gives the new admin's workspace any content created before accounts existed. The last active admin can't
be demoted, suspended or deleted. Existing installs keep their admin: accounts that had `is_admin` became
`ADMIN` when the database was upgraded.

**Permission service** (`backend/app/services/permissions.py`). Roles, plans, features, limits and
credits are all defined there, and nothing else hard-codes them:

- **Platform roles** map to permissions (`platform.users`, `platform.roles`, `platform.credits`,
  `platform.settings`, `platform.integrations`, ...).
- **Workspace roles** (owner, admin, editor, viewer) map to `content.read`, `content.write`,
  `billing.manage` and `team.manage`.
- **Features**: each studio route maps to one (ideas, scripts, ai_video, ai_images, editor, clipping,
  publishing, analytics, community, auto_publish, premium_models).
- **Limits** are kept per plan.

Every studio request goes through `authorize_request` (role → workspace permission → plan feature), and
every costly action checks its quota first: renders, clipping sources, posts, storage and daily credits.
So calling the API directly can't get round a plan. A new feature, limit or role is one entry in that
file; admins switch features and change limits per plan in Admin → Plans & pricing.

Paid plans include the whole studio. Only automatic publishing (Starter and up) and premium models
(Creator Pro and up) are plan extras. Limits:

| Plan | Credits / day | Renders / cycle | New clip sources / cycle | Posts / day | Storage |
|---|---|---|---|---|---|
| Free | 50 | 10 | 3 | 3 | 2 GB |
| Starter | 400 | 60 | 15 | 10 | 20 GB |
| Creator Pro | 1,000 | 200 | 50 | 25 | 100 GB |
| Studio | 2,500 | 600 | 150 | 60 | 300 GB |
| Agency | 6,000 | 2,000 | 500 | 200 | 1 TB |

When a subscription lapses (cancelled, or unpaid past the grace period), the workspace drops to Free
features and limits straight away. Automatic publishing stops and posts wait for approval again; nothing
is deleted. Upgrading applies the new plan's features and limits as soon as Stripe confirms payment.

**Sign-in and email verification.**

- **Sign-up** checks the email format and whether it's already registered. It then creates an *unverified*
  account and emails a one-time confirmation link. No one can sign in or use the studio until they open it.
- **Links:** confirmation links last 24 hours and reset links 60 minutes. Each link is 256-bit, single-use,
  and stored only as a SHA-256 hash. Asking for a new link cancels the old one. The token sits after a `#` in
  the URL, so it never reaches server logs or `Referer` headers.
- **Sign-in messages:**
  - an unknown email gets "No account found with this email. Please create an account.";
  - a wrong password gets "The password is incorrect.";
  - an unconfirmed account gets "Please verify your email before logging in.", with a resend button.

  The unconfirmed message only appears once the password is right, so anyone can learn whether an email is
  registered, but not whether it's confirmed. After signing in, admins go to `/admin` and users to the studio.
- **Forgot password** always gives the same reply, whether or not the email is registered, and the email is
  sent in the background. A reset:
  - signs the account out on every device;
  - clears any lockout;
  - emails a "your password was changed" notice;
  - confirms the address, since opening the link proves ownership.
- **Rate limits:** per email and per real client IP (the Next.js proxy forwards the browser's address) on
  sign-in, sign-up, verification, resend, forgot-password and reset. Accounts also lock for 15 minutes after
  8 wrong passwords.
- **Passwords** are hashed with Argon2id when the `argon2-cffi` package is installed. Otherwise they use
  scrypt at OWASP's cost (N=2^17, r=8, p=1). Older hashes upgrade automatically at the next sign-in.
- **Sessions:** httpOnly, SameSite=Lax cookie (Secure in production), 30-day sliding expiry, and only a hash
  is stored on the server.
- Accounts that existed before verification was required were marked verified when the database upgraded.

**Email (required for sign-ups).** Set it up in Admin → Integrations → Email (SMTP): server, port, security,
username, password and From address. Then press **Test**, which really connects and signs in. Any SMTP
provider works, e.g. Postmark, SendGrid, Amazon SES, Mailgun, or Gmail with an App Password. Until email is
set up:

- new accounts are told plainly that the confirmation email couldn't be sent;
- admins can confirm an address by hand in Admin → Customers → Mark verified (audited);
- password-reset emails can't go out.

**Secrets.**

- **Storage:** API keys, payment keys, the webhook secret and the SMTP password are encrypted on the server
  (Fernet). The master key is in `backend/data/.master_key` or `MINDALGI_MASTER_KEY` (the older `VIRALMIND_MASTER_KEY` also works).
- **Who sees them:** only admins manage them, in Admin → Integrations. There they can add, rotate, remove,
  switch an integration off (the studio then treats it as unset) and run a live **Test**. Each test is a free,
  read-only request to the provider: list models, read the account, or get an app token. The result is
  whatever the provider said. Providers with no such check (fal.ai, TikTok Research) say so instead of
  pretending.
- **What's shown:** values are only ever shown masked, e.g. `sk-••••••••1234`. No API response contains a
  full secret, including responses to admins. Generic serialisers always drop hashes, tokens and encrypted
  columns.
- **Logs and errors:** every log line and traceback passes through a redaction filter (known secret values
  plus key-shaped patterns). Provider error messages returned to the UI are redacted too.
- **Users** never need keys: the backend calls providers for them, within their plan.
- **Frontend:** the bundle contains no secrets, production builds have no browser source maps, and both
  servers send `nosniff`, `DENY` framing and `no-referrer`. Account, billing and admin API responses are
  `no-store`.

 (user create, edit, suspend and delete, role changes, credit adjustments,
plan and setting changes) are recorded with who did them (`admin:<id>`, or `cli`). They appear in
Admin → Activity log and in each user's Activity view.

**Plans** (prices include VAT; annual = 10× monthly, so two months free):

| Plan | Monthly | Credits / month | AI video / month | Seats | TikTok accounts | Premium models | Queue |
|---|---|---|---|---|---|---|---|
| Free | £0 | 50 | 10 s | 1 | 1 | – | standard, 1 job |
| Starter | £9 | 600 | 60 s | 1 | 1 | – | faster, 2 jobs |
| Creator Pro | £24 | 2,000 | 4 min | 2 | 3 | ✓ | priority, 4 jobs |
| Studio | £59 | 5,500 | 10 min | 5 | 5 | ✓ | high, 6 jobs |
| Agency | £149 | 15,000 | 25 min | 15 | 25 | ✓ | top, 10 jobs |

Every plan, Free included, has **every tool**. Plans differ in credits, AI-video seconds, clip-source
length, parallel jobs, queue priority, seats, TikTok accounts and premium models (Kling v3 Pro, Runway
Gen-4.5, ElevenLabs, Claude Opus; other plans fall back to standard models). Credit packs: 500 for £8,
1,500 for £20, 5,000 for £59. Admins can change all of this under **Admin → Plans & pricing**.

**How credits are priced.** Paid AI calls cost 250 credits per $1 of the provider's list price (rounded up),
so credits always cover what you pay the provider. Local work costs 1 credit per source minute analysed and
2 credits per output minute rendered. The admin page shows each plan's **worst-case margin**: every
credit spent on the most expensive provider, after VAT and card fees. A plan or pack is flagged under 40%.
Nothing is unlimited: the admin API refuses unlimited, negative or absurd allowances. A platform-wide daily
and monthly AI budget ($50 / $800 by default) stops paid calls if something goes wrong.

**Credit rules.**
- Plan credits arrive at the start of each cycle and expire at its end. They don't roll over.
- Annual plans are billed once a year but get their credits monthly.
- Pack credits last 12 months, never change your plan, and survive renewals, plan changes and cancellation.
- Credits that expire soonest are spent first.
- Failed generations are refunded.
- If a call costs more than its estimate, the difference is taken even if the balance goes slightly below
  zero; that overdraft is repaid from the next grant.
- Free credits go only to a person's first workspace (extra workspaces don't farm Free credits).

**Subscription lifecycle.**
- **Upgrade:** immediate. Stripe charges the prorated difference, and you get the extra credits for the rest
  of the cycle. If the card is declined, nothing changes.
- **Downgrade, or annual → monthly:** scheduled for the end of the paid period (and can be undone).
- **Cancel:** at period end; you keep the plan and its credits until then and can resume. Afterwards you are
  on Free and keep your packs.
- **Failed renewal:** status *past due*. The plan stays usable for 7 grace days while Stripe retries, but no
  new credits are granted. After the grace period you are limited to Free; when Stripe gives up, the
  subscription ends.
- **Refunds** made in Stripe take back unused credits pro rata.

**Security.**
- Plans and credits change only from **Stripe webhooks** with a verified signature, or from a server-side
  check of the Checkout session with Stripe. The success page never grants anything on its own.
- Each webhook event is processed once (duplicates are ignored).
- Card details never touch this app: payment happens on Stripe Checkout and in the Stripe Customer Portal.
- Passwords are hashed with scrypt. Sessions use an httpOnly cookie and lock out after repeated failed
  logins.
- Every database query is filtered to your workspace, including media files.

### Connecting Stripe (start in test mode)
1. In the Stripe Dashboard (test mode), copy the **secret key** (`sk_test_…`). In the studio, go to
   **Settings → Credentials → Billing** and save it as `STRIPE_SECRET_KEY`.
2. For local testing, install the Stripe CLI and run:
   ```powershell
   stripe listen --forward-to localhost:8000/api/billing/webhook
   ```
   Save the `whsec_…` it prints as `STRIPE_WEBHOOK_SECRET`. In production, add a webhook endpoint at
   `https://<your-backend>/api/billing/webhook` with these events: `checkout.session.completed`,
   `checkout.session.async_payment_succeeded`, `invoice.paid`, `invoice.payment_failed`,
   `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`,
   `customer.subscription.paused`, `customer.subscription.resumed`, `charge.refunded`. (A scheduled
   downgrade shows up as a `customer.subscription.updated` at renewal.)
3. Open **Admin → Overview → Sync plans to Stripe**. This creates the products, monthly and annual prices,
   pack prices and a Customer Portal configuration. Run it again after you change any price.
4. Buy a plan from **Pricing** with Stripe's test card `4242 4242 4242 4242`. Then try a decline (`4000 0000 0000 0341`), an upgrade, a
   downgrade, cancel/resume and a pack, and watch them on **Plan & credits** and **Admin → Stripe events**.

**Limits of this version.**
- There's no email service, so there's no email verification or password-reset email. Invites are links you
  copy and send yourself, and admins can issue a one-time temporary password.
- VAT is handled simply: prices are VAT-inclusive and margins assume one rate (20%). Stripe Tax isn't set
  up.
- Live Stripe hasn't been exercised from here. The full lifecycle is tested against a faithful Stripe
  simulator with real signed webhooks (`backend/tests/test_billing.py`). Run your own test-mode purchase
  before going live.

---

## What is implemented

| Area | Status |
|---|---|
| Dashboard: all 13 sections, dark responsive UI, charts, notifications, job progress | **Working** |
| Settings, encrypted credential vault (Fernet, write-only), budgets, audit log, rate limit, optional bearer auth | **Working** |
| Trend research: Hacker News (live, verified), YouTube Data API, NewsAPI, Wikipedia pageviews | HN and Wikipedia **working** (Wikipedia needs `RESEARCH_CONTACT` set in `backend/.env`, per Wikimedia's User-Agent policy). YouTube/NewsAPI need keys (untested) |
| Idea generator: 30/cycle, 8-dimension opportunity score, duplicate detection, 3 approaches, 8-status database | **Working** (offline bank without a key; Claude path needs a key) |
| Script engine: hook→payoff framework, alt hooks, scenes, SFX, music direction, captions, hashtags, claim list | **Working** (template without a key; Claude path needs a key) |
| Render pipeline: FFmpeg, 1080×1920 H.264 High/AAC 48k, motion, xfade transitions, colour grades, word-by-word animated captions, ducked music, SFX, −14 LUFS loudness, validation, thumbnails, A/B variants, 3 edit styles | **Working**, verified end to end |
| Image providers: local procedural (working); fal / Replicate / OpenAI | Remote: **implemented, needs keys, untested** |
| Storyboard planner: shot-by-shot plan per narration line (shot type, method, camera, transition, keyframe + motion prompts, graphics), editable, approvable, per-shot cost per mode; Claude planner or rule-based | **Working** (rule-based verified; Claude planner needs a key) |
| Motion graphics engine (local, free): kinetic typography, stat counters, split-screen comparison, rotating 3D particle objects, title reveals | **Working**, verified |
| Shot-level assembly: AI clips (scaled/slowed/held to fit voice timing), camera moves incl. orbit/tilt/3D dolly, 8 transition types, captions auto-move above graphics, free animatic mode | **Working**, verified end to end (free mode) |
| AI video: Runway (Gen-4 Turbo i2v, Gen-4.5 t2v), fal Kling v3 Pro (t2v + i2v), Replicate Kling i2v | **Implemented from current docs (Dec 2026), request shapes unit-tested with mocked HTTP; needs keys, untested live**; falls back to a free shot on failure |
| Voice: Piper neural TTS running locally, free (voice "Joe", CC0, used for male styles); Windows SAPI fallback for female styles; OpenAI TTS; ElevenLabs with real word timestamps | Piper **working**, verified. Remote: **implemented, needs keys, untested** |
| Music/SFX: original procedurally generated beds & effects (working); upload licensed tracks with a recorded licence | **Working** |
| Cost control: estimates, confirmation gate, daily/monthly/per-video limits, usage log, asset caching, prompt caching | **Working** |
| TikTok OAuth, profile, draft upload, direct post, status polling, metrics sync, disconnect/revoke | **Implemented per official docs; needs your TikTok app credentials and approval (untested live)** |
| TikTok permission check: scopes TikTok actually granted + live creator_info; picks direct/draft/manual automatically and blocks modes your app isn't approved for | **Implemented** (unit-tested; live check needs a connected account) |
| Approval-first publishing, scheduler, daily cap, duplicate prevention, backoff retries, manual workflow | **Working** (tested; live TikTok upload untested) |
| Analytics: baseline comparison, outliers, poor retention, by topic/style/duration/edit/shot pacing/video mode, A/B hook tests, posting-time recommendations | **Working** with manual or API metrics |
| Feedback into production: winning hooks feed script prompts; pacing/retention/video-mode results set the storyboard's shot length, graphic frequency and number of paid hero shots | **Working** (needs published videos with metrics to move off defaults) |
| Strategy loop: data-driven lessons + optional Claude synthesis, injected into future prompts | **Working** (Claude part needs a key) |
| Clipping Studio: upload/direct-link intake, Whisper word transcription, audio + face/motion/scene signals, moment scoring with reasons, silence/filler removal, speaker-tracking 9:16 reframe, animated captions with keywords, variations, editor, credits ledger | **Working**, verified on a synthetic talk and a real 11-minute public-domain NASA Q&A (Claude re-ranking needs a key) |
| Accounts & billing: email/password sign-in, workspaces and teams (owner/admin/editor/viewer, seat limits, invite links), five plans with monthly/annual Stripe Checkout, Customer Portal, upgrades/downgrades/cancel/resume, payment-failure grace, credit wallet with expiring lots and packs, usage history, cost estimates, admin dashboard with margins | **Working** against a Stripe simulator with signed webhooks; needs your Stripe test keys for a live run |
| Community: comment import, spam/category heuristics, Claude triage and reply drafts (approval only) | **Working** (Claude part needs a key) |

### Needs your credentials
`ANTHROPIC_API_KEY` · `RUNWAYML_API_SECRET` and/or `FAL_KEY` (AI video) · any of `FAL_KEY` / `REPLICATE_API_TOKEN` / `OPENAI_API_KEY` (keyframe images) ·
`ELEVENLABS_API_KEY` or `OPENAI_API_KEY` (voices) · `YOUTUBE_API_KEY`, `NEWSAPI_KEY` (research) ·
`TIKTOK_CLIENT_KEY` + `TIKTOK_CLIENT_SECRET` · `STRIPE_SECRET_KEY` + `STRIPE_WEBHOOK_SECRET` (billing).

### Needs TikTok developer approval
Login Kit, Display API, Content Posting API. Public Direct Posts need TikTok's audit; until then posts
are private (`SELF_ONLY`) or go to your inbox as drafts. See [docs/TIKTOK_SETUP.md](docs/TIKTOK_SETUP.md).

---

## Architecture

```
frontend/  Next.js (App Router) + React + TypeScript + Tailwind v4 + Recharts + lucide
           └─ /api/* is proxied to the backend (one origin for the browser)
backend/   FastAPI + SQLAlchemy 2 (SQLite by default; Postgres via DATABASE_URL)
  app/config.py        env settings          app/security.py   Fernet vault, audit, bearer auth
  app/models.py        all tables            app/worker.py     durable DB job queue + scheduler thread
  app/services/        llm (Claude), trends, ideas (+idea_bank), scripts, media, render (FFmpeg),
                       tiktok, publishing, analytics, strategy, comments, costs, app_settings
  app/providers/       images, video (i2v), voice, audio_synth  ← swap or add providers here
  app/routers/         core, content, distribution
  data/                viralmind.db, .master_key (back it up), media/
```

Design choices:
- **Providers are modular.** Each capability resolves `auto → cheapest configured → free local fallback`,
  so adding a provider is one function plus a registry entry.
- **Job queue without Redis.** Jobs persist in the DB, survive restarts and retry with backoff. One job
  runs at a time because renders are CPU-heavy. Redis/Celery can replace `worker.py` later without changing services.
- **Claude usage.** Premium tier `claude-opus-5-5` for ideas, scripts and strategy, with adaptive thinking,
  configurable effort and server-side refusal fallback. Cheap tier `claude-haiku-5-5` for triage and credential
  tests. Stable system prompts are prompt-cached. Both tiers are configurable in Settings.
- **Honesty rules in code.** Unconfigured sources and unavailable metrics are shown as such. Offline outputs
  and placeholder media are flagged through to the publish screen. Nothing auto-publishes unless you
  explicitly enable it, with an acknowledgement that is recorded with a timestamp.

## Content safety built in
Original scripts with a claim-verification checklist. No reposting or scraping. A licence must be recorded
for every uploaded asset, and generated assets record their provider's terms. An AI-content label can be
set on every post. Prompts forbid depicting real people. Community replies are suggestions only, and no
fake engagement of any kind is generated.

## Implementation checklist
- [x] Phase 1: architecture, models, dashboard, settings, encrypted credentials, docs
- [x] Phase 2: trend research, idea generation & scoring, scriptwriting, content database
- [x] Phase 3: image/video/voice provider adapters, captions, FFmpeg rendering, preview & approval
- [x] Phase 4: TikTok OAuth, publishing workflow, scheduling, status (live test pending your app approval)
- [x] Phase 5: metrics collection, historical reporting, retention (manual), recommendations, strategy loop
- [x] Phase 6: calendar, approval workflow, scheduled tasks, notifications, cost controls
- [ ] Verify remote media providers with real keys (first paid run)
- [ ] Verify TikTok OAuth + upload in Sandbox with your account
- [ ] Optional: Postgres + Redis/Celery for heavier parallel workloads; S3-compatible object storage for media
