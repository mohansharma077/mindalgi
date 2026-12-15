# Going live

What to change before real users (and TikTok's reviewers) use Mindalgi on the internet. Work through it
top to bottom; each item says why it matters.

## 1. Before anything else: backups

- [ ] **Back up the database on a schedule.** From `backend`:

  ```powershell
  .venv\Scripts\python -m app.manage backup --to D:\MindalgiBackups --keep 14
  ```

  It copies the database consistently while the app is running, checks the copy, and keeps the newest 14.
  On Windows, add it to **Task Scheduler** as a daily task (Program: `backend\.venv\Scripts\python.exe`,
  Arguments: `-m app.manage backup --to D:\MindalgiBackups`, Start in: the `backend` folder).
  Put the folder on a different disk or a synced drive. A backup on the same disk doesn't survive a disk failure.

  **On this PC it's automatic:** `deploy/start-mindalgi.ps1` (run by the "Mindalgi server" task every 5 minutes)
  makes a backup whenever the newest one is over 20 hours old, so there's one a day whenever the PC is on,
  whatever the time. They go to `%OneDrive%\Mindalgi Backups` (synced to the cloud, outside the project folder);
  the newest 14 are kept. Each run is logged in `backend/data/logs/start.log` ("backup: …" or "backup FAILED").
  (The older "Mindalgi daily backup" task at 13:00 never ran because the PC was off then; it's disabled.)
  **To restore:** stop the backend, copy a `mindalgi-*.db` over `backend/data/viralmind.db` (delete the `-wal`
  and `-shm` files next to it), make sure the same `.master_key` is in place, start again. Tested 2026-12-15:
  the backup opened clean and all 12 saved API keys decrypted.
- [ ] **Keep a separate, safe copy of the encryption key**, `backend/data/.master_key` (or set
  `MINDALGI_MASTER_KEY`). It isn't in the database backups on purpose. Without it, a restored database can't
  read any saved API key, email password or TikTok connection. Store it in a password manager, not next to the
  backups.
- [ ] **Media** (`backend/data/media`) holds rendered videos. Back it up too if you'd want them after a disk
  failure. They are large, so a weekly copy is usually enough.

## 2. Hosting

**How Mindalgi is hosted now: this PC plus a Cloudflare Tunnel.**

```
visitor → Cloudflare (HTTPS, mindalgi.studio) → tunnel → cloudflared on this PC
        → frontend  127.0.0.1:3100  (Next.js production build)
        → backend   127.0.0.1:8000  (API, worker, rendering)
```

Nothing listens on the internet directly: both servers accept connections from this PC only, and Cloudflare
reaches them through the outbound tunnel.

- **Start / stop:** `deploy\start-mindalgi.ps1` starts whichever server isn't running, and
  `deploy\stop-mindalgi.ps1` stops both. The Task Scheduler task **Mindalgi server** runs the start script
  every time you sign in to Windows. Logs are in `backend\data\logs\`.
- **After changing frontend code:** run `npm run build` in `frontend`, then stop and start.
- **Development** still uses ports 3000 (frontend) and 8000 (backend). Development and production share the
  backend, so a stop also stops the backend the development frontend uses.
- **The site is only up while this PC is on and signed in.** Turn off sleep in Windows' power settings
  (Settings → System → Power) so it doesn't sleep. When the PC is off, Cloudflare shows an error page, and
  scheduled posts go out when it comes back.
- **The tunnel** is `mindalgi-pc` (locally managed: `%USERPROFILE%\.cloudflared\config.yml` routes
  mindalgi.studio and www to 127.0.0.1:3100; the credentials file next to it is secret). cloudflared lives in
  `%USERPROFILE%\cloudflared\` and the start script runs it; its log is `backend\data\logs\tunnel.log`.
  Cloudflare's **Always Use HTTPS** is on, so http:// redirects to https://.
- **Production settings** in `backend/.env`: `ENVIRONMENT=production` (HTTPS-only sign-in cookie),
  `FRONTEND_ORIGIN` and `PUBLIC_BACKEND_URL` = `https://mindalgi.studio` (links in emails, TikTok and Stripe
  callbacks). The previous file is saved as `backend/data/env-before-golive.bak`.
- **Real visitor addresses:** Cloudflare sends each visitor's address in `CF-Connecting-IP`, and the rate
  limits use it.


- [ ] **A server that stays on.** The worker inside the backend publishes scheduled posts and polls TikTok, so
  nothing scheduled happens while the backend is off. Run **one** backend process: rate limits and the worker
  are in-memory, per process.
- [ ] **Your own domain with HTTPS** in front of both apps (Caddy or nginx, or a Cloudflare Tunnel). Only the
  frontend needs to be public. It forwards `/api/*` to the backend, so keep the backend on `127.0.0.1:8000`.
- [ ] **The proxy must overwrite `X-Forwarded-For`, not append to it**, e.g. nginx
  `proxy_set_header X-Forwarded-For $remote_addr;`. The sign-in rate limits use the first address in that
  header. An appended header would let a visitor send a fake address and dodge the limits.
- [ ] **Build the frontend for production**: `npm run build`, then `npm run start`, not `npm run dev`.
  Production builds don't ship source maps.

## 3. Settings (`backend/.env`)

- [ ] `ENVIRONMENT=production`: makes the session cookie `Secure` (HTTPS only).
- [ ] `FRONTEND_ORIGIN=https://yourdomain.com`: used in email links (confirm, reset) and redirects.
- [ ] `PUBLIC_BACKEND_URL=https://yourdomain.com`: used for the TikTok and Stripe callback URLs.
- [ ] Restart the backend after editing `.env`.

## 4. Email from your domain

- [ ] Switch from Gmail to a transactional email service (Brevo, Postmark, Amazon SES, Resend…) and send from
  an address like `Mindalgi <no-reply@yourdomain.com>`. Gmail caps you at about 500 emails a day, and other
  providers treat mail sent through a personal Gmail account as less trustworthy.
- [ ] In your domain's DNS, add the **SPF**, **DKIM** and **DMARC** records the provider gives you. Without
  them, confirmation emails tend to land in spam.
- [ ] Enter the new server, username, key and From address in **Admin → Integrations → Email**, then press **Test**.
- [ ] Sign up with a spare address and check that the confirmation and password-reset emails arrive.

## 5. Pages TikTok, Stripe and the law expect

- [ ] **Terms of Service** and **Privacy Policy** pages, linked in the site footer so they're visible without
  opening a menu. TikTok's review requires both, and Stripe expects them. Mindalgi doesn't include these
  because they're legal documents for your business: write them with a generator you trust or a lawyer. They
  need to cover the data Mindalgi stores: account email, TikTok profile and video stats, uploaded media, and
  payment records held by Stripe.
- [ ] A real home page that describes the product. TikTok rejects a site that is only a login page.

## 6. Integrations on the live domain

- [ ] **TikTok:** add `https://yourdomain.com/api/tiktok/callback` as the redirect URI and verify your URLs
  in the developer portal, then submit for review. See `docs/TIKTOK_SETUP.md` §5.
- [ ] **Stripe:** test the full flow with **test keys** first (Admin → Integrations → Stripe → Test shows
  "test" or "live" mode). Then add a webhook endpoint `https://yourdomain.com/api/billing/webhook`, save its
  signing secret, and only then switch to live keys.
- [ ] **Anthropic:** make sure the account has credits and a monthly limit you're comfortable with, then turn AI
  generation on in Settings. The studio's own budget caps still apply.

## 7. Final checks

- [ ] Sign up and confirm the email, sign in, use forgot password, and sign out, all on the live domain.
- [ ] As a normal user, open `/admin`: it must refuse.
- [ ] Run `python -m app.manage backup` once by hand and open the file to check it's there.
- [ ] Keep `git` up to date: commit after each change, so you can always roll back.
