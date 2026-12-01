# Brainstorm — Tesseract HRMS

> APPEND-ONLY working memory for non-trivial decisions.

---

## 2026-11-10 — How to model "onboarding pending"
**Options:** (a) new `onboarding_status` column set by HR; (b) derive from `manager_id IS NULL`
for non-admins; (c) reuse `profile_completed`.
**Edge cases:** admin demoted to employee (no manager) → must become pending; manager
deactivated with reports → blocked already; legacy rows without manager → become pending
on deploy (visible to HR on the dashboard list).
**Chosen:** (b). One source of truth; the rule "no one but admin without a manager" *is*
the onboarding gate. `profile_completed` is set true when a manager is assigned, for
compatibility only.

## 2026-11-10 — Who can be a manager?
If only role=manager can manage, the top manager has no valid manager (only Admins are
exempt) → contradiction. Allow Admins as managers. HR stays non-managing.

## 2026-11-10 — Email delivery semantics
Send inside the request = slow + emails for rolled-back work. Outbox table = durable but
needs a worker. Chosen: in-session outbox flushed on `after_commit` to a small thread
pool; at-most-once, in-app notification stays the source of truth. Revisit (outbox table
+ retry) if delivery reliability becomes a requirement.

## 2026-12-01 — Why is production still slow? (architecture review)
Measured from India (Mumbai Cloudflare edge, 18 ms connect):
- /health (no DB): ~330 ms TTFB on both Render services, while Vercel static TTFB is ~75 ms. The
  ~250 ms Cloudflare→Render→back gap looks like a US region, not Singapore (BOM↔SIN is ~60 ms).
- One DB lookup (refresh with a made-up session id; no state change) adds ~700 ms on erp-gksp and
  ~950 ms on tesseract-hrms-api ≈ 3 driver round trips ≈ 230 ms each. API and Supabase (Singapore) are
  NOT in the same region.
- Local Postgres statement log: every request = SELECT 1 (pool_pre_ping) + BEGIN + queries + ROLLBACK.
  /leaves 5 round trips, /notifications 6, /approvals/pending 4-7, /team/attendance 4-7, /dashboard 14-17.
- So production cost ≈ round trips × 230 ms: /leaves ~1.5 s, HR dashboard ~4.2 s on the new build
  (~6 s on the old build users are on). Every other optimisation is noise next to this.
Options:
1. Co-locate: run the API in Render Singapore (region can't be changed in place → new service; that is
   why render.yaml's `region: singapore` never took effect on the existing services). ~1-2 ms/round trip.
2. Move DB to the API's region: worse for Indian users (the browser→API leg grows). Rejected.
3. Shave per-request overhead in code (drop pre_ping for pool_recycle + keepalive; autocommit reads to
   skip BEGIN/ROLLBACK): saves 2-3 round trips, but autocommit breaks SELECT … FOR UPDATE in refresh
   rotation and stale-connection errors become user-visible. Only worth it if (1) is delayed.
Conclusion: (1) first; it is infra, not code. Then one production definition (render.yaml + Vercel Git),
same-site API domain, Server-Timing header for visibility.
