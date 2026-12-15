# TikTok app review — what to submit

Prepared 15 December 2026 against TikTok's *App Review Guidelines* and *Content Sharing Guidelines* (both last
updated 30 November 2026) and *Content Posting API – Get started* (15 December 2026). TikTok decides; it says a
review takes "several days to two weeks". The longer background is in `docs/TIKTOK_SETUP.md` §5.

## 0. Before you open the form (developer portal, all yours)

- [ ] **Sandbox:** the app has never been approved, so the demo must use the **Sandbox**. Add your own TikTok
      account as a sandbox target user.
- [ ] **Redirect URI** (Login Kit → Web): exactly `https://mindalgi.studio/api/tiktok/callback`
- [ ] **URL properties** (Manage apps → URL properties): verify `https://mindalgi.studio/` (domain), so the
      website, Terms and Privacy are covered.
- [ ] **Products:** Login Kit, Display API, Content Posting API (with **Direct Post** switched on).
- [ ] **Scopes** — exactly these six, no others: `user.info.basic`, `user.info.profile`, `user.info.stats`,
      `video.list`, `video.upload`, `video.publish`.
- [ ] **Client key / secret** in Mindalgi (Admin → Integrations → TikTok) are the ones for this app, and
      **Test** there is green.

## 1. App details

| Field | What to enter |
|---|---|
| App name | `Mindalgi` |
| Icon | `docs/tiktok-review/mindalgi-icon-1024.png` (1024×1024 PNG, the site's own icon) |
| Category | Video / Content creation tools (closest option offered) |
| Platform | Web |
| Website URL | `https://mindalgi.studio` |
| Terms of Service URL | `https://mindalgi.studio/terms` |
| Privacy Policy URL | `https://mindalgi.studio/privacy` |

**Description** (paste):

> Mindalgi is an online studio where short-form video creators plan, make and publish their own original
> videos. Creators sign up at mindalgi.studio, research topics in their niche, turn ideas into scripts, produce
> vertical videos (AI-assisted visuals, voice-over and captions, or clips cut from long videos they own), and
> plan their posting calendar. With TikTok connected, a creator can send a finished video to their TikTok inbox
> as a draft or post it directly, and see how their posts perform. Nothing is published without the creator
> reviewing and approving that specific post. Mindalgi signs in only through TikTok's Login Kit, never asks for
> a TikTok password, and doesn't copy content from other platforms. It is a paid product with a free plan, open
> to any creator.

## 2. Products and scopes — "how each one works and improves the experience" (paste per item)

**Login Kit** — Creators connect their own TikTok account from the TikTok Account page. They're sent to
TikTok's consent screen, approve the listed permissions, and return to Mindalgi. Tokens are stored encrypted and
removed when they press Disconnect. This lets each creator use Mindalgi with their own account, without ever
sharing their password.

- `user.info.basic` — shows the creator's display name and avatar on the TikTok Account page, and the
  nickname on the posting screen ("Posting to …"), so they can see which account they're publishing to.
- `user.info.profile` — shows the creator's @username next to their name, to confirm the right account is
  connected.
- `user.info.stats` — shows follower, following, likes and video counts on the TikTok Account page and tracks
  follower growth over time on the Analytics page.

**Display API**

- `video.list` — lists the creator's own posted videos with their view, like, comment and share counts on the
  Analytics page, so they can see which of their videos performed best and plan the next ones. Refreshed every
  few hours and when they press "Sync from TikTok".

**Content Posting API**

- `video.upload` — "Send to TikTok inbox (draft)": after the creator approves a post, Mindalgi uploads the
  video to their TikTok inbox; they add sounds or edits and post it themselves in the TikTok app.
- `video.publish` — "Direct post via API": the posting screen shows the creator's nickname from creator_info,
  a preview, an editable caption, privacy options taken from TikTok with none preselected, Comment/Duet/Stitch
  all off by default (disabled when TikTok says so), the commercial content disclosure, and the Music Usage
  Confirmation. The video is uploaded only after the creator approves that post, and the status is checked until
  TikTok reports it published.

## 3. Demo video script

Record on **https://mindalgi.studio** (the domain must match), in a normal browser window at a readable size,
with your TikTok account in the **Sandbox**. One continuous recording, or up to 5 files of at most 50 MB each.
No narration needed; move slowly enough that each screen can be read. About 4–6 minutes.

1. **The website.** Open `https://mindalgi.studio` signed out. Scroll the home page slowly to the footer so
   *Terms of Service* and *Privacy Policy* are seen. Click each one briefly, then back.
2. **Sign up / sign in** as a creator (a normal, non-admin test account is best: it shows what customers see).
3. **Connect TikTok** (`Login Kit`). Sidebar → *TikTok Account* → the list of permissions → *Continue to TikTok*
   → TikTok's consent screen (pause so the scopes are readable) → approve → back in Mindalgi showing your name,
   avatar and @username (`user.info.basic`, `user.info.profile`) and follower/likes/video counts
   (`user.info.stats`).
4. **Analytics** (`video.list`). Sidebar → *Analytics* → *Sync from TikTok* → your videos with views, likes,
   comments and shares.
5. **A finished video.** *Video Editor* → open a finished vertical video you own (or *AI Video Clipper* → a
   rendered clip; there the button is called *Publish to TikTok*).
6. **Draft upload** (`video.upload`). *Schedule / publish* → choose *Send to TikTok inbox (draft)* → *Queue for
   approval* → *Publishing Calendar* → *Approve* → status changes → open the TikTok app (phone camera or screen
   mirror) and show the draft in the inbox.
7. **Direct post** (`video.publish`). Same video → *Direct post via API*. Pause on the screen and point at, in
   order: "Posting to *your nickname*", the video preview, the editable caption (change a word), *Who can see
   this post* (open it: no default, only TikTok's options — in the sandbox only *Only me*), Comment / Duet /
   Stitch unticked, the commercial content switch (turn it on, show *Your brand* → "Promotional content" and
   *Branded content* → "Paid partnership", the disabled button until one is chosen, then turn it off), the
   Music Usage Confirmation line, and the note that processing can take a few minutes. Choose *Only me* →
   *Queue for approval*.
8. **Approve and publish.** *Publishing Calendar* → *Approve* → *Check status* until it shows published → show
   the private post on the TikTok profile.
9. **Disconnect.** *TikTok Account* → *Disconnect* (shows the creator stays in control).

Don't show the Admin area, API keys or the developer portal in the video.

## 4. After you submit

- Before approval: direct posts are private (*Only me*) and at most 5 creators can post a day; drafts and
  manual upload work normally. Customers see a plain note about this on the TikTok Account page.
- If rejected: read *Review comments* under the app's **History**, tell me what they say, fix, resubmit.
