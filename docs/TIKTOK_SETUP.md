# TikTok integration — setup, approvals and limits

ViralMind uses only TikTok's official developer platform. It never asks for your TikTok
password, never automates a browser, and never bypasses TikTok's security.

## 1. Create the app

1. Sign in at <https://developers.tiktok.com/> → **Manage apps** → **Connect an app**.
2. Fill in app details (name, icon, category, description, Terms/Privacy URLs — TikTok requires these
   for review; simple pages on any site you control are fine).
3. Choose platform **Web**.
4. Add products:
   - **Login Kit** — OAuth sign-in (required)
   - **Display API** — profile stats and video metrics (recommended)
   - **Content Posting API** — upload drafts; enable **Direct Post** if you want API publishing
5. Add scopes:

   | Scope | Used for |
   |---|---|
   | `user.info.basic` | name, avatar, open_id |
   | `user.info.profile` | username |
   | `user.info.stats` | followers / likes / video count (follower growth) |
   | `video.list` | your videos + view/like/comment/share counts (analytics) |
   | `video.upload` | "Send to TikTok inbox" (draft) publishing |
   | `video.publish` | Direct Post |

6. **Redirect URI**: register exactly the value shown on the dashboard's *TikTok Account* page
   (default `http://localhost:8000/api/tiktok/callback`).
   TikTok's console may require an **HTTPS** redirect URI. If it rejects the localhost URL, run an HTTPS
   tunnel to port 8000 (for example Cloudflare Tunnel: `cloudflared tunnel --url http://localhost:8000`),
   set `PUBLIC_BACKEND_URL` in `backend/.env` to the tunnel's https URL, restart the backend, and register
   `<tunnel-url>/api/tiktok/callback`.
7. Copy **Client key** and **Client secret** into *Admin → Integrations → TikTok* (stored encrypted, admin-only),
   then press **Test** there: it asks TikTok for an app token, which proves the pair is valid.

## 2. Sandbox vs. review

- Until TikTok approves your app, use **Sandbox** mode and add your own TikTok account as a target user.
- **Unaudited Direct Post clients can only post as `SELF_ONLY` (private).** TikTok returns
  `unaudited_client_can_only_post_to_private_accounts` otherwise. ViralMind defaults to `SELF_ONLY` and
  the *draft* (inbox) method, which lets you finish and make the post public inside the TikTok app.
- To post publicly through the API, submit the app for review (TikTok checks the UX shows the creator's
  nickname, privacy options from `creator_info`, interaction toggles, and explicit user consent before posting —
  ViralMind's approval step and options cover these, but TikTok decides).

## 3. What works where

| Capability | How ViralMind does it | Requirement |
|---|---|---|
| Connect / disconnect | OAuth v2 with CSRF `state`; tokens encrypted (Fernet); revoke on disconnect | Login Kit |
| Profile & follower stats | `GET /v2/user/info/` | user.info.* |
| Upload as draft | `POST /v2/post/publish/inbox/video/init/` + chunked PUT | video.upload |
| Direct Post | `creator_info/query` → `video/init` (`is_aigc` label supported) + chunked PUT | video.publish (+ audit for public) |
| Publish status | `POST /v2/post/publish/status/fetch/` polled by the worker | either posting scope |
| Scheduling | **Local**: the worker uploads at the scheduled time (backend must be running). TikTok's API has no server-side schedule. | — |
| Views, likes, comments, shares | `POST /v2/video/query/` every 6h + on demand | video.list |
| Saves, watch time, completion, retention | **Not in the API** → enter from TikTok Studio (Analytics → "Enter") | — |
| Reading comments | **Not available** to regular apps → paste into AI Strategy → Community | — |
| Trend lists | **No public API** → Discover → Manual research links | Research API only for approved researchers |

## 4. Manual workflow (always available)

Choose **Manual upload** when scheduling. After approval the calendar shows *Publish manually*:
download the MP4, copy the caption, post in the TikTok app (toggle "AI-generated content" if labelled),
then paste the live link so analytics can track it.

## 5. Getting through TikTok's app review

Checked against TikTok's developer docs (*App Review Guidelines*, *Content Sharing Guidelines*, *Register your
app*, *Content Posting API – Get started*), all updated November 2026. TikTok decides; this list only covers
what those pages ask for. They don't say how long a review takes.

### Before you submit

- [ ] **The app must be a real product for other creators, not a private tool.** TikTok rejects apps that are
      for personal use, testing, or that only upload to accounts you or your team manage. Describe ViralMind as
      a studio that creators sign up for and use to publish **their own original** videos.
- [ ] **A public website** at your own domain. It must be a real site, not just a landing or login page. It
      also needs **Terms of Service** and **Privacy Policy** links that are visible without opening a menu.
      Localhost can't be reviewed, so this needs the go-live step first (see `docs/GO_LIVE.md`).
- [ ] **Verify every URL** in the developer portal (Domain or URL-prefix verification): the website, Terms and
      Privacy. Apps that use the Content Posting API must verify them whatever their age.
- [ ] **App name and icon:** 1024×1024 PNG or JPG, at most 5 MB. Don't mention TikTok or other social networks
      in the name, and don't use an icon that resembles a known brand.
- [ ] **Request only the scopes you use.** ViralMind uses all six in the table above. Remove `video.publish` if
      you'll only send drafts: every scope you list must appear in the demo video.
- [ ] **Explain each product and scope** in the review form. For example: "`video.list`: shows creators the
      views, likes, comments and shares of their own posts on the Analytics page".

### The demo video (1–5 videos, at most 50 MB each)

Record it on your live domain, not localhost, because the domain shown must match the website URL. For a first
review, use the app in TikTok's **Sandbox**. Show every scope, in this order:

1. Sign up for ViralMind and confirm your email.
2. **TikTok Account** page → Connect → TikTok's consent screen → back in ViralMind with your name and avatar
   (`user.info.basic`, `user.info.profile`) and follower counts (`user.info.stats`).
3. **Analytics** showing your videos' view, like, comment and share counts (`video.list`).
4. A finished video → **Schedule / publish** → **Send to TikTok inbox**, then approve it in the Calendar. Show
   the draft arriving in the TikTok app (`video.upload`).
5. **Direct post via API** (`video.publish`). The dialog already does everything TikTok's rules require, so
   show it:
   - the creator's nickname ("Posting to …");
   - a preview of the video;
   - an editable caption;
   - **Who can see this post** with no option preselected, offering only the options TikTok returned;
   - Comment, Duet and Stitch, all unticked, with any the creator turned off in TikTok greyed out;
   - the **commercial content** switch, off by default. Turned on, it offers *Your brand* ("Promotional
     content") and *Branded content* ("Paid partnership"). It blocks queueing until one is picked, and branded
     content can't be private;
   - the Music Usage Confirmation (and Branded Content Policy) consent line;
   - the processing notice.
6. Approve it in the Calendar and show the status changing to published. Nothing is uploaded until you approve.

### After review

- **Before approval:** Direct Post works only as **Only me**, for at most 5 users a day. Drafts and manual
  upload work normally.
- **After approval:** public posting works. TikTok still caps posts per creator per day (it says this is
  "typically around 15") and the number of active creators per app (based on your audit form).
- **If rejected:** the review comments are on the app page under History. Fix what they name and resubmit.
- **Not covered:** the pages above don't describe Login Kit's or the Display API's own review steps. TikTok
  reviews them as part of the same submission; follow whatever its review comments say.
