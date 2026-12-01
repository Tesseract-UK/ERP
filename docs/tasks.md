# Tasks — Tesseract HRMS

## Open
- [x] Email token for mitaly@ (sends as notifications@) — in `.env.production`.
- [ ] Fill DATABASE_URL + INITIAL_ADMIN_EMAIL in `.env.production`, paste into Render; VITE_API_URL into Vercel.
- [ ] Google Console: add `https://erp-gksp.onrender.com/auth/google/callback` as a redirect URI.
- [ ] Render env: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`,
      `FRONTEND_URL`, `CORS_ORIGINS`; remove old Clerk vars.
- [x] Assign managers to existing users without one — local DB done 2026-11-10 (dev2@, unnayan.m@ → Admin). Production still needs the same check after deploy.
- [ ] Click-through UI test in a browser (automated browser was unavailable; API flow verified).
- [ ] Push `main` and deploy backend + frontend (frontend deploys manually — see CONTEXT.md).
- [ ] After deploy: HR must enter leave/WFH allocations for every existing employee (balances are 0 until set).
- [ ] Delete stray `client_secret_*.json` from the repo root (gitignored).

- [x] Backend of the 2026-11-30 performance pass deployed (Render auto-deploys on push).
- [ ] Frontend of the performance pass: deploy to Vercel (needs login to the tesseract5 account).
- [ ] Render sleep: keep-api-warm.yml GitHub cron added 2026-12-01 (active once pushed). Paid instance is the reliable fix.
- [ ] Owner decision: serve API at api.tesseractuk.in (same site as frontend) to avoid third-party-cookie
      blocking in Safari. Needs DNS + Render custom domain + relaxing the COOKIE_SAMESITE=none check in config.py.
- [ ] Click-through of the lazy-loaded pages in a real browser after deploy (also: page revisit is instant, hover preloads, nothing stale after approve/apply).
- [x] 2026-12-01 speed pass pushed (b361576), backend live, keep-warm active.
- [x] Frontend deployed to tesseract5/frontend 2026-12-01 (not the domain users use — see context.md).
- [ ] Decide production: hrms.tesseractuk.in → tesseract5/frontend + erp-gksp (CORS_ORIGINS, FRONTEND_URL, Google redirect), or deploy to the existing hrms project + tesseract-hrms-api.

## Done (2026-11-10)
- Manager-gated onboarding, manager-only approvals + admin override, conversations with
  @-tagging, email layer, company WFH days, combined Leave & WFH screen, reject confirmation,
  uploads removed, Clerk removed, pytest suite.
