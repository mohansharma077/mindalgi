# TikTok Direct Post audit — draft answers

Prepared 18 December 2026. The app review passed ("Live in production" since 18 Dec 04:23), but TikTok still
restricts Direct Post until this separate audit passes:

- every post is **Only me**;
- the TikTok account must be **Private** when posting;
- at most **5 creators** can post through Mindalgi in any 24 hours.

The audit lifts these restrictions. It checks the posting screen against TikTok's *Content Sharing Guidelines*
(updated 30 Nov 2026).

**Where:** in the developer portal, open Production → Content Posting API → Direct Post → **Apply**. That opens
`https://developers.tiktok.com/application/content-posting-api`, a 4-step form:

1. General Information
2. API client information
3. Supporting documents
4. Review

Only step 1 can be seen without filling it in, so the answers for steps 2 and 3 below are written for the
questions such forms usually ask. Use whichever parts match what the form actually asks. **You fill in your
own details and click Submit.**

Nothing below may be inflated. Usage numbers are estimates, and are labelled as such.

---

## Step 1 — General Information

| Field | What to enter |
|---|---|
| Full Name | Your own name |
| Organization name * | `Mindalgi`, or your business name if you trade under one |
| Organization website * | `https://mindalgi.studio/` |
| Describe your organization's work as it relates to TikTok * | the text below |
| TikTok representative email address | Leave empty: you don't have a TikTok contact |

**Describe your organization's work as it relates to TikTok:**

```
Mindalgi (https://mindalgi.studio) is a web studio for independent creators who make their own short-form videos. Creators research ideas, write scripts, edit videos and cut long recordings they own (podcasts, talks, streams) into vertical clips, then post them to their own TikTok account. Creators sign in with their own Mindalgi account and connect TikTok through Login Kit; Mindalgi never asks for TikTok passwords. Nothing is posted automatically: every post is reviewed and approved by the creator first, on a posting screen built to TikTok's Direct Post UX guidelines. Mindalgi does not copy content from other platforms, does not add watermarks or Mindalgi branding to videos, and does not generate engagement. Mindalgi is open to the public with free and paid plans; it is not an internal tool.
```

---

## Step 2 — API client information

**App / client:**

- App ID `7717750922851600436`
- App name `Mindalgi`
- Website `https://mindalgi.studio/`
- Products: Login Kit and Content Posting API (Direct Post), already live in production.

**Use case / how creators use Direct Post** (shorten if the field is limited):

```
A creator finishes a video in Mindalgi (their own edit, or a clip cut from a long recording they own), opens "Publish to TikTok" and sees the posting screen. Mindalgi queries creator_info each time this screen opens and shows the nickname of the TikTok account the video will post to, plus a preview of the video. The creator edits the caption and hashtags, picks a privacy level from the options creator_info returns (no option is preselected), and chooses Allow Comment / Duet / Stitch, all off by default and greyed out when disabled in their TikTok settings. A commercial content toggle (off by default) offers "Your brand" and "Branded content" with TikTok's labels; branded content can't be set to Only me, and Post stays disabled until a choice is made. The Music Usage Confirmation (and Branded Content Policy when relevant) is shown above the button. The creator then approves the post; only then is the video sent. Videos longer than max_video_post_duration_sec are blocked, and posting stops with a "try again later" message if creator_info says the creator can't post now. After sending, Mindalgi tells the creator it may take a few minutes to appear and polls publish/status/fetch until it is published or failed.
```

**How content is created:**

```
Creators' own content only: videos they edit in Mindalgi, or clips from long recordings they upload and confirm they own or have permission to use. Mindalgi does not import or repost videos from TikTok, YouTube, Instagram or other platforms; links to those platforms are refused with instructions to export the creator's own file.
```

**Media transfer method:**

```
PULL_FROM_URL. Finished videos are on our server, so TikTok pulls each one from a short-lived signed link (expires after 2 hours, one video per link, not cached) under our verified URL prefix https://mindalgi.studio/. FILE_UPLOAD (chunked) is used only as a fallback if TikTok cannot pull the URL.
```

**Usage estimates.** TikTok uses these numbers to set Mindalgi's daily creator cap, so they should be honest
and realistic. **You choose the numbers.** Suggested starting point:

| Question | Suggested answer | Basis |
|---|---|---|
| Creators posting per day (now) | under 10 | Launched December 2026; no paying creators yet |
| Creators posting per day (in 3–6 months) | about 100 | Plan target; TikTok can raise the cap later |
| Posts per creator per day | 1–3 | Free plan allows 3 posts a day; most creators post 1–2 |
| Total posts per day (in 3–6 months) | about 200 | 100 creators × 2 |

**Data handling / security**, if asked:

```
TikTok tokens are encrypted at rest and never sent to the browser. client_secret is stored encrypted on the server, shown only masked to admins, and never shared. Creators can disconnect at any time, which deletes their tokens and asks TikTok to revoke them; deleting a Mindalgi account deletes its TikTok data. Privacy policy: https://mindalgi.studio/privacy
```

---

## Step 3 — Supporting documents

The auditor checks the posting screen. Attach a **short screen recording, about 1–2 minutes**, of the Production
app on https://mindalgi.studio. Your Dec 16 review demo (`tiktok sandbox-part2.mp4`) already shows most of this
and can be attached too.

Record these steps on the posting screen:

1. Open a finished video → **Publish to TikTok** → method **Direct post via API**.
2. Pause on the top of the screen: the **TikTok nickname** ("Posting to …") and the **video preview**.
3. Edit the caption and a hashtag, so it's clear the preset text can be edited.
4. Open the **privacy dropdown**: "Choose…" is selected, there is no default, and the options are the ones
   TikTok offers.
5. Show **Comment / Duet / Stitch** unticked; tick one.
6. Turn on **commercial content disclosure**:
   - Post is disabled; hover it to show the "You need to indicate…" note.
   - Tick **Your brand** to show the "Promotional content" label.
   - Tick **Branded content** to show the "Paid partnership" label, Only me disabled with its hover note, and
     the declaration changing to include the Branded Content Policy.
   - Turn the toggle off again.
7. Show the **Music Usage Confirmation** line above the button.
8. Choose **Only me**. The account must still be Private, because the audit hasn't passed yet. Queue it, then
   **Approve** in Publishing Calendar.
9. Show the "may take a few minutes" note and the status changing to **Published**.

Don't show the Admin area, API keys or the developer portal.

---

## After TikTok approves the audit

1. Tell Claude. Claude turns on the admin switch (TikTok Account page → "TikTok has approved Mindalgi"), so
   Public and Friends become available.
2. You can then make your TikTok account public again.
