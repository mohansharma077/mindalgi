# TikTok app review — what to submit

Prepared 15 December 2026 against TikTok's *App Review Guidelines* and *Content Sharing Guidelines* (both last
updated 30 November 2026) and *Content Posting API – Get started* (15 December 2026). Updated 16 December 2026
after setting up the Sandbox and testing the flow end to end. TikTok decides; it says a review takes "several
days to two weeks". The longer background is in `docs/TIKTOK_SETUP.md` §5.

## 0. Where things stand (developer portal, app ID 7717750922851600436)

Production can't be saved until a demo video is attached, so everything is set up in a Sandbox first and
copied across with **Import from Sandbox**.

- [x] **URL properties:** `https://mindalgi.studio/` verified (signature file
      `frontend/public/tiktokAvQQPGS97KLX5hiFAm4xHRU49CtPHkiQ.txt` — keep it online). Covers the website, Terms
      and Privacy.
- [x] **Sandbox "Mindalgi review demo"** saved with: name `Mindalgi`, the icon, category *Photo & Video*,
      description, Terms/Privacy/website links, platform Web.
- [x] **Products:** Login Kit (redirect URI exactly `https://mindalgi.studio/api/tiktok/callback`) and Content
      Posting API with **Direct Post** on. There is no separate Display API product any more: `video.list` is a
      Login Kit scope. Domain verification for `pull_by_url` isn't needed — Mindalgi uploads the file.
- [x] **Scopes** — exactly these six: `user.info.basic`, `user.info.profile`, `user.info.stats`, `video.list`,
      `video.upload`, `video.publish`.
- [x] **Target user:** your TikTok account `mohanbikram077`.
- [x] **Mindalgi uses the Sandbox client key/secret** (Admin → Integrations → TikTok) for the recording.
      Tested 16 Dec: consent screen, profile, stats, creator_info and the posting screen all work.
- [ ] Record the demo (section 3).
- [ ] **Production:** *Import from Sandbox* → check the name reads `Mindalgi` → paste the scope explanation
      (section 2) → attach the video → **Submit for review** (your click).
- [ ] **After approval:** put the Production client key/secret (key ends `mswz`) back in Admin → Integrations.

## 1. App details (already in the Sandbox; Import copies them)

| Field | Value |
|---|---|
| App name | `Mindalgi` |
| Icon | `docs/tiktok-review/mindalgi-icon-1024.png` (1024×1024 PNG, the site's own icon) |
| Category | Photo & Video |
| Platform | Web |
| Web/Desktop URL | `https://mindalgi.studio/` (trailing slash, to match the verified prefix) |
| Terms of Service URL | `https://mindalgi.studio/terms` |
| Privacy Policy URL | `https://mindalgi.studio/privacy` |

**Description** (the form allows 120 characters; this is 117):

> Mindalgi is a studio where creators plan, make and post their own short videos to TikTok, approving every post first.

## 2. Scope explanation (Production → App review; the field allows 1000 characters, this is 989)

```
Login Kit: creators connect their own TikTok account on Mindalgi's TikTok Account page via TikTok's consent screen; Mindalgi never sees their password.
user.info.basic: shows the creator's name and avatar, and the nickname on the posting screen, so they know which account they post to.
user.info.profile: shows their @username to confirm the right account.
user.info.stats: shows follower, likes and video counts and follower growth on Analytics.
video.list: lists the creator's own videos with views, likes, comments and shares on Analytics, to see what worked.
video.upload: after the creator approves a post, sends the video to their TikTok inbox as a draft to finish in the app.
video.publish: Direct Post after approval. The posting screen shows creator_info nickname, a preview, an editable caption, TikTok's privacy options with none preselected, comment/duet/stitch off by default, commercial content disclosure and the Music Usage Confirmation; status is checked until published.
```

## 3. Demo video script

Record on **https://mindalgi.studio** (the domain must match), in a normal browser window at a readable size,
with your TikTok account in the **Sandbox**. One continuous recording, or up to 5 files of at most 50 MB each.
No narration needed; move slowly enough that each screen can be read. About 4–6 minutes.

**Before you start**

- Mindalgi is still connected to TikTok from testing: *TikTok Account* → **Disconnect** first, so the
  recording shows connecting from scratch.
- **Set your TikTok account to Private** (TikTok app → Profile → menu → Settings and privacy → Privacy →
  Private account). Until the review passes, TikTok refuses Direct Posts to public accounts
  (`unaudited_client_can_only_post_to_private_accounts`), even when the post is set to Only me.
- Analytics only shows something if the TikTok account has at least one **public** video. Post one from the
  TikTok app beforehand, or accept "No public videos returned" (an honest, real answer).
- Don't show the Admin area, API keys or the developer portal at any point.

**Steps**

1. **The website.** Open `https://mindalgi.studio` signed out (a private/incognito window is easiest). Scroll
   to the footer so *Terms of Service* and *Privacy Policy* are seen; click each briefly, then back.
2. **Sign in.** Your own account is fine; if an *Admin* link shows in the sidebar, just don't open it.
3. **Connect TikTok** (Login Kit). Sidebar → *TikTok Account* → *Continue to TikTok* → TikTok's consent screen
   (pause so the permissions are readable) → *Continue* → back in Mindalgi showing your name, @username
   (`user.info.basic`, `user.info.profile`) and follower/likes/video counts (`user.info.stats`).
4. **Analytics** (`video.list`). Sidebar → *Analytics* → *Sync from TikTok* → your videos with views, likes,
   comments and shares.
5. **A finished video.** *AI Video Clipper* → the JFK source → clip #1 → *Edit & render* → *Publish to TikTok*
   (or *Video Editor* → a finished video → *Schedule / publish*).
6. **Draft upload** (`video.upload`). Method *Send to TikTok inbox (draft)* → *Queue for approval* →
   *Publishing Calendar* → *Approve* → show the draft arriving in the TikTok app's inbox (phone camera or screen
   mirroring).
7. **Direct post** (`video.publish`). Same clip → *Direct post via API*. Pause on each, in order:
   "Posting to mohanbikram077 @mohanbikram077", the video preview, the caption (edit a word), *Who can see this
   post* (open it: nothing preselected; the Sandbox offers all three options), Comment / Duet / Stitch
   unticked, the commercial content switch (turn it on, show *Your brand* → "Promotional content" and *Branded
   content* → "Paid partnership", the button disabled until one is chosen, then turn it off), the Music Usage
   Confirmation line and the processing note. Choose **Only me** → *Queue for approval*.
8. **Approve and publish.** *Publishing Calendar* → *Approve* → *Check status* until it shows published → show
   the private post on your TikTok profile.
9. **Disconnect.** *TikTok Account* → *Disconnect* (shows the creator stays in control).

Steps 6 and 8 create real content on your TikTok account (a draft, and a private post); delete them in the
TikTok app afterwards if you like.

## 4. After you submit

- Before approval: direct posts are private (*Only me*) and at most 5 creators can post a day; drafts and
  manual upload work normally. Customers see a plain note about this on the TikTok Account page.
- If rejected: read *Review comments* under the app's **History**, tell me what they say, fix, resubmit.
- After approval: switch Mindalgi back to the Production client key/secret (section 0).
