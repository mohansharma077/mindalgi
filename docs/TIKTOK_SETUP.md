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
7. Copy **Client key** and **Client secret** into *Settings → Credentials* (stored encrypted).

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
