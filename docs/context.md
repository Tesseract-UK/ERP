# Context Log — Tesseract HRMS

> APPEND-ONLY. Never edit or delete a past entry — only add new ones below the last
> entry. decisions.md is the curated summary; this file is the diary.
> (Earlier history lives in /CONTEXT.md.)

---

## 2026-11-10
**Goal:** Merge the Google-OAuth/ERP PRs, then implement the owner's correction list:
manager-gated onboarding, manager-only approvals, conversations with @-tags + email,
company WFH days, combined Leave/WFH screen, reject confirmation, admin rules, no uploads,
full RBAC verification.
**What happened:** PRs #1/#2 came from fork `UnnayanMishra` (not visible as branches);
fetched via `pull/N/head` and merged into local `main` with local WIP (3 trivial
conflicts). Google login failed with `redirect_uri_mismatch` until the callback URI was
added to "Authorised redirect URIs" (it had been put in JS origins). Backend rewritten
per decisions D-002…D-007; frontend updated (Conversations page/modal, Leave & WFH page,
Approvals with 2-step reject, Policies company calendar, onboarding notices, admin views).
**What went well:** pytest suite (15) caught a real mailer bug: `after_rollback` does not
fire when no DB transaction began, so a queued email could leak to the next commit — fixed
with `after_soft_rollback` + ensuring a transaction in `queue_email`. API end-to-end run (22
steps) on a copy of the dev DB passed.
**What went wrong:** DB backup file was briefly included in a local commit (amended out
before any push). Browser automation unavailable, so UI was build-checked but not clicked.
**Outcome / decision:** See decisions D-001…D-007. Not pushed yet.

---

## 2026-11-10 (afternoon) — feedback from first local click-test
- Help-request recipient box looked pre-filled and listed the Admin twice (manager + admin). Replaced with server-side type-to-search picker (scales to any headcount), each person listed once.
- Added shifts 10:00–19:00, 13:30–22:30, 16:30–01:30, 17:30–02:30. Found shifts were labels only: lateness used a global 09:30 and overnight checkout would fail after midnight. Made attendance shift-aware (D-009).
- Leave balances now 0 until HR enters them; HR cannot edit their own (D-008). Fixed NumberInput not reflecting programmatic changes.
- User thought "HR Mitaly" was HR, but role was still employee (role field locked in Edit form). Promoted via admin API; added "Change role…" button inside the Edit form.
- Tests: 24 passing (9 new).

## 2026-11-10 (evening) — production readiness for Supabase + Render + Vercel
- User chose Supabase (DB), Render (API), Vercel (web).
- Ran the suite against Postgres 15 in Docker: 2 failures SQLite hid — `SELECT … FOR UPDATE` with joined eager loads is rejected by Postgres. Would have broken every approve/reject and admin attendance correction in production. Fixed with `with_for_update(of=Model)`; added a regression test (verified it fails without the fix).
- Empty DB had no way to get an Admin (seed creates demo users with a known password; Render free has no shell). Added `app/bootstrap.py`: INITIAL_ADMIN_* env creates the first Admin once; also ensures the leave-policy template.
- render.yaml no longer provisions a Render DB; DATABASE_URL is a dashboard secret (Supabase session pooler).
- Tests: 25 pass on SQLite and Postgres. `TEST_DATABASE_URL` lets the suite run on a scratch Postgres.

## 2026-11-11 — Gmail API mail backend
- User asked for a GCP email option because SMTP is blocked on Render free tier.
- Added `app/gmail_api.py` (service-account JWT → token, cached; Gmail `messages.send`, one retry on 401),
  `EMAIL_BACKEND=gmail_api` with `GMAIL_SERVICE_ACCOUNT_JSON` (raw or base64) + `GMAIL_SENDER`; config fails fast on a bad key.
- Tests: `tests/test_gmail_api.py` against a mocked Google (token claims, caching, delegation error, mailer swallows failures). 28 pass.
- Service-account key creation was blocked by org policy and the user lacks org IAM rights. Added
  refresh-token mode to `gmail_api.py` + `backend/scripts/gmail_token.py` (local loopback on the
  local GOOGLE_REDIRECT_URI, verifies signed-in email and granted scope). Service-account mode kept.
- User wants sending only, no mailbox. Switched to Resend (`mailer._send_resend`), removed Gmail API code
  and script, render.yaml now has RESEND_API_KEY instead of SMTP creds. 27 tests pass.
- Restored Gmail API backend (user: no third party, needs >100/day); removed Resend.
- 2026-11-11: Gmail token obtained for mitaly@ (sends as notifications@ alias); verified with Google (200, gmail.send).
  Created gitignored root `.env.production` = every Render var + VITE_API_URL (generated SECRET_KEY and
  INITIAL_ADMIN_PASSWORD; DATABASE_URL and INITIAL_ADMIN_EMAIL left to fill). Hardened .gitignore (.env.*, keys,
  *.db); removed unused CLERK_* from local backend/.env; history scan found no committed secrets.
- 2026-11-11: Supabase project recreated in Singapore (ap-southeast-1; first one landed in Sydney via "Auto"),
  Data API disabled. Session-pooler URL (password percent-encoded) saved in `.env.production`. Initialised from
  the Mac: 26 tables, 5 shifts, 8 policies, admin unnayan.m@ created; admin login 200, bad password 401.
  INITIAL_ADMIN_* now commented out in `.env.production`. render.yaml region = singapore.
- 2026-11-30: Performance pass (uncommitted). Measured first, fixed one at a time, each verified.
  Auth: /auth/me now renews from the refresh cookie itself (page open after idle = 1 call, was 4 with
  2-3 x 401); frontend drops the /auth/me pre-check before /auth/refresh; session load runs under the
  cross-tab Web Lock (two tabs rotating the same refresh token would trip replay revocation). Auth check
  is one query (was session + user). Dashboard 18/22/24 -> 12/12/14 queries (UNION ALL counts, snapshot
  as one query, birthday scan reads 2 columns; also fixes a Feb-29 crash in leap years). Attendance
  breaks selectin (team attendance was N+1). Conversation list uses a window query for newest comment
  (was loading every comment); output proven identical to old code for 6 roles. Attendance report
  department filter in SQL. team-history reports via subquery. Index notifications(user_id, created_at).
  GZip >1 KB. Participant backfill runs once (marker in company_settings). Frontend: employee search
  debounced + stale-response guard, shared org-data cache cleared on any write, notifications poll paused
  in hidden tabs, dashboard live-hours tick 1 s -> 15 s, lazy-loaded pages (main JS 97 -> 76 KB gz) with
  one-shot reload on missing chunk after redeploy.
  Rejected after measuring: making User relationships lazy (would add round trips; joins are cheap,
  round trips to Supabase are not); "count() carries eager joins" (it doesn't); capping pending approvals
  (would hide work). 45 tests pass (16 new in tests/test_performance.py). Chrome extension unavailable, so
  frontend verified by running the real api.js under Vite SSR against a local backend on a DB copy.
- 2026-11-30: Pushed bec3a30. Render DOES auto-deploy on push to main (new build live within a few
  minutes; detected by /auth/me 401 no longer sending WWW-Authenticate). Gzip is NOT a usable deploy
  marker — Cloudflare in front of Render compresses on its own. Frontend not deployed: local Vercel CLI
  is logged into vaishnavitesseractuk-milk (unrelated account); needs `vercel login` to the account with
  team tesseract5, then `vercel link --project frontend --scope tesseract5 && vercel --prod`.

## 2026-12-01 — Second speed pass ("as fast as Instagram")
- Swept every GET endpoint × 4 roles at 3 vs 12 extra employees, counting SQL statements: no endpoint's
  query count grows with data (max 14, the HR dashboard). Backend queries are not the bottleneck any more;
  what's left is network waits (Render sleep, sequential requests) and refetching on every page visit.
- Frontend: stale-while-revalidate read cache in api.js (`api.swr`, `api.prefetch`). Memory only,
  10 s "fresh" window, max 60 entries, emptied on every write and on session end; reads that overlap a
  write are not cached. Pages painting from it: Dashboard, Attendance, Leaves, Regularization, Approvals,
  Announcements, Policies, Organization settings, Team, Team calendar, Audit logs, conversation list,
  leave balance. Month/filter-driven loads also got a "current" guard (fixed an old race where a slow
  older response overwrote a newer one).
- Sidebar: hover/focus/touch on a link preloads that page's code + first data (src/pageRegistry.js);
  after first paint, idle time downloads the code of every page in the user's menu.
- Delivery: /assets/* served `immutable` for a year (vercel.json); React/router split into a vendor
  chunk that survives our deploys; `<link rel=preconnect>` to the API origin injected at build.
- Backend: CORS preflight max_age 86400 (was Starlette's 600 s) — fewer OPTIONS round trips on writes.
- Render sleep: added .github/workflows/keep-api-warm.yml (GitHub cron pings /health every 10 min).
- Verified: 46 backend tests; read-cache behaviour driven through the real api.js with a fake server
  (9 scenarios pass); every page module imports; production build OK. Not yet verified in a real browser.
- Considered and skipped: firing /dashboard in parallel with /auth/me (when the access cookie has
  expired it shows a wasted 401 in the network tab — the exact thing the user complained about);
  ORJSON (FastAPI still runs jsonable_encoder first, small gain); dropping pool_pre_ping (1 ms
  in-region, protects against pooler-dropped connections).

## 2026-12-01 — Speed pass 2 retested and deployed (backend)
- Retest: 46/46 backend tests on SQLite and on Postgres 16; 9/9 read-cache checks; all 16 lazy pages
  import; production build OK; end-to-end on a real local server (Postgres) × 4 roles: page open after
  idle = 1 request with no 401, hover-preload reads all 200, Dashboard opens with 0 requests after
  hover, a save forces a refetch, preflight max-age 86400, no server errors in the log.
- Harness note: the first e2e run reused one role's cached dashboard for the next role because the
  script switched users without signing out; the app itself always reloads on sign-out and clears on
  every login POST. Fixed the script, reran: pass.
- Pushed b361576 (render.yaml + alembic.ini still left out). Render live ~1.5 min later (preflight
  max-age 600 → 86400). keep-api-warm workflow active; manual run succeeded.
- Frontend still NOT deployed: Vercel CLI still logged into vaishnavitesseractuk-milk.

## 2026-12-01 — Frontend deploy stopped: production is not where we thought
- Vercel CLI now logged in as an account with team tesseract5. But tesseract5/frontend has NO custom
  domain and its last production deploy was ~110 days ago; payroll.tesseractuk.in no longer resolves.
- The real live site is https://hrms.tesseractuk.in (old build, ~5 days, bundle index-DeLIQlhy.js),
  served by a Vercel project NOT under tesseract5, and its bundle calls
  https://tesseract-hrms-api.onrender.com — a different Render service from erp-gksp.
- tesseract-hrms-api is still on the pre-performance build (sends WWW-Authenticate, preflight max-age
  600) and allows origin hrms.tesseractuk.in. erp-gksp (where our pushes auto-deploy) allows only
  payroll.tesseractuk.in, so no live user reaches it. keep-api-warm.yml pings erp-gksp (wrong target).
- Net: neither speed pass is live for real users. Stopped; owner must say which Vercel project and
  Render service are production (and on which account) before deploying.

## 2026-12-01 — Frontend deployed to tesseract5/frontend (owner approved)
- `vercel --prod` → https://frontend-36qsrepjb-tesseract5.vercel.app, aliased to payroll.tesseractuk.in
  (domain is attached to the project but has no DNS record, so it doesn't resolve).
- Verified via `vercel curl` (deployment protection is on; the CLI generated a protection-bypass token
  for the project to do this): new bundle index-BdBz4geI.js + vendor chunk, preconnect to
  erp-gksp.onrender.com, /assets served `public, max-age=31536000, immutable`, API = erp-gksp.
- Still true: real users are on hrms.tesseractuk.in → tesseract-hrms-api (old builds). To make this
  deploy the one users get: point hrms.tesseractuk.in at tesseract5/frontend (or add payroll DNS) and
  set erp-gksp CORS_ORIGINS/FRONTEND_URL to that domain.

## 2026-12-01 — Architecture review: the API and the database are in different regions
- See brainstorm.md (same date) for measurements. Headline: ~230 ms per DB round trip in production;
  requests make 4-17 round trips including 3 per-request overhead (pre_ping, BEGIN, ROLLBACK).
- Not changed in code yet; waiting on owner to confirm Render service regions and to choose the
  single production setup.
