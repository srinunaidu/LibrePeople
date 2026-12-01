# Feature: wave5-setup-auth-audit

## Goal
Deliver Tier-1 setup/company, auth/MFA, and audit chain so first-run bootstrap, login lifecycle, and tamper-evident audit work end-to-end (spec §5.1, §5.12, §5.13, FN-07).

## Acceptance criteria

### A. Setup / company (§5.1)
1. Company has legal_name, display_name, timezone=`Asia/Kolkata`, locale=`en-IN`, currency=`INR`, logo URL, accent color; accent failing AA contrast is rejected or auto-adjusted, never stored as-is.
2. Bootstrap superadmin is created only via env vars (no hardcoded/default password in repo, seed script, or migration); missing env fails closed with explicit error.
3. Fresh install runs 3-step setup wizard (company → admin → verify) distinct from Settings → Company edit flow for existing tenants.
4. No UX-02 placeholder/demo banner renders anywhere in setup or company flows.
5. `document.title` reflects configured company display_name and INR context (e.g. includes company name; currency-sensitive pages show INR/₹).

### B. Auth / MFA / lockout / no-enumeration (§5.13)
6. Login, logout, and refresh work: refresh rotates refresh_token on every use; reuse of a rotated token revokes the token family and forces re-login.
7. MFA enrol + confirm + challenge works for Superadmin and Payroll roles: MFA-enforced roles cannot complete login without passing MFA challenge; enrolment without confirm does not enable MFA.
8. Account lockout after N failed attempts for SA/Payroll (windowed counter, lock timestamp, per-episode audit row `login_locked`); lockout auto-expires and successful login resets counters.
9. No user enumeration: unknown username vs wrong password vs locked vs MFA-required all return the same generic failure shape/status (only `MFA_REQUIRED`-style redirect signal where spec mandates MFA-redirect, with no disclosure of which users exist).
10. MFA-required login returns MFA-redirect flow (not a session token); session/refresh tokens are issued only after MFA challenge succeeds.
11. Self-registration endpoint stays disabled unless `ALLOW_SELF_REGISTRATION` is explicitly enabled; superadmin-only role assignment is enforced server-side.

### C. Audit mount / chain / writes / FN-07 (§5.12)
12. Backend audit mount path matches what UI calls: `GET /admin/audit/*` served from `api.py:97` (`admin_audit.router` prefix `/admin/audit`); LP-AUD-005/006 regression fixed — audit list endpoints that previously returned `[]` now return rows when rows exist.
13. Single audit chain only: `core/audit.py` + `core/audit_chain.py` is the one hash-chained writer/verifier; no second stack/table/writer is introduced; `verify_chain` + `GET /admin/audit/verify` (`admin_audit.py:84`) report intact chain on unmodified data.
14. All §5.1–§5.11 mutations write actor/action/subject/timestamp rows (actor id, action name, subject type+id, UTC timestamp, request/details); approval actions (leave/time/expense/approval) appear in audit with approver identity.
15. `GET /admin/audit/verify` itself writes an audited `verify_audit` row staged after the walk (head advances by exactly one, chain still verifies).
16. FN-07: audit UI (`Reports`/HistoricalRecord audit views) gets HTTP 200 for authorized roles and HTTP 403 for unauthorized/anonymous; no auth bypass via direct API call.
17. Audit write path is queued/non-blocking for request path (no request deadlock on audit failure); audit failure never grants access and is surfaced/logged.

## Non-goals (out of scope)
- No payroll calculation, leave/time accrual, or expense policy changes beyond writing their approval/mutation audit rows.
- No user-management beyond the MFA enrol/challenge gate (no new roles, invites, SCIM, profile editing).
- No marketing pages, navigation redesign, theme system, or UX work beyond setup/company/branding/MFA/audit screens listed below.
- No new audit storage backend, crypto algorithm change, or log-export pipeline.

## Files to touch
Backend — auth lifecycle:
- `backend/app/api/v1/endpoints/auth.py:99-260` — login/logout/refresh/register, `_generic_login_failure`, lockout helpers, MFA enrol+confirm/challenge wiring; keep generic errors.
- `backend/app/core/security.py` — password verify/hash-upgrade, access/refresh token issue/verify; no bypass branches.
- `backend/app/core/mfa.py:36-60` — TOTP issue/verify, `is_mfa_enforced_role`; enrol-requires-confirm invariant.
- `backend/app/core/rate_limit.py` — per-IP `login` limiter `check/record_failure`; keep stuffing protection.
- `backend/app/core/password_policy.py` — policy enforcement on setup/reset/register.
- `backend/app/models/user.py` — failed-login counter/window/locked_until, mfa_secret/confirmed flags.
- `backend/app/models/refresh_token.py:58+` — rotation/reuse-revocation family fields.
- `backend/alembic/versions/0002_*.py, 0003_*.py, 0009_*.py, 0048_*.py` — user/MFA/refresh-token/audit columns only; no data seeds with passwords.
- `backend/app/main.py:_seed_admin_users` + `backend/scripts/seed_admin.py` + `backend/scripts/reset_admin.py` — env-only bootstrap, fail-closed.
Backend — company/setup:
- `backend/app/api/v1/endpoints/client_onboarding.py:72` (`/onboarding-portal`) + `onboarding.py:59` (`/onboarding`) + `company.py` (Settings Company) — 3-step setup vs edit separation, §5.1 fields, AA accent rule.
Backend — audit (single stack):
- `backend/app/api/v1/api.py:46,97` — keep `auth` at `/auth` and `admin_audit` at `/admin/audit`; mount must match UI.
- `backend/app/api/v1/endpoints/admin_audit.py:60,84-110` — list/query + `verify` walk-then-stage `record_audit(verify_audit)`; fix LP-AUD-005/006 `[]` cause.
- `backend/app/api/v1/endpoints/reports.py:63` — audit-report path must call same chain reader, not a parallel query.
- `backend/app/core/audit.py` — sole `record_audit(db, actor, action, subject, ...)` writer with UTC timestamp.
- `backend/app/core/audit_chain.py` — sole `verify_chain`/`ChainVerification`; no new hasher.
- `backend/app/models/audit.py` + `backend/app/schemas/audit.py:AuditVerification` — hash/prev-hash linkage fields.
- `backend/scripts/verify_audit_chain.py` — CLI parity with API verify (shell workaround documented in admin_audit header).
Frontend:
- `frontend/src/App.tsx` — routes `/login`, `/mfa`, `/setup/branding`, `/reports`, `/historical`; no UX-02 banner route.
- `frontend/src/pages/Login.tsx` + `frontend/src/pages/Mfa.tsx` — generic error copy, MFA-redirect handling, no enum leakage in messages.
- `frontend/src/pages/Reports.tsx` + `HistoricalRecord.tsx` — FN-07 audit views (200/403 handling, show verify status).
- `frontend/src/pages/UserAdmin.tsx` — MFA enrol gate surface only, no extra user features.
- `frontend/src/context/AuthContext.tsx` + `TenantContext.tsx` + `TenantBranding.tsx` — session/refresh, company display_name/INR, `document.title` update.
- `frontend/src/components/Layout.tsx` + `ProtectedRoute.tsx` — auth gate, MFA gate, 403 path for audit routes.

## Files not to touch
- Payroll/leave/time/expense calculation engines and policy tables.
- Marketing, navigation shell, design-system tokens outside company accent/logo.
- Alembic migrations outside 0002/0003/0009/0048; no editing of already-applied migration history semantics.
- Any second audit table/writer/verifier; do not add `audit_v2`, `audit_log2`, parallel hash util, or new export service.

## Step-by-step build plan
1. Setup/company BE: enforce §5.1 schema (timezone default `Asia/Kolkata`, locale `en-IN`, currency `INR`), AA accent reject/adjust, logo URL validation; split setup-wizard vs Settings Company paths.
2. Bootstrap: make `_seed_admin_users` + `seed_admin`/`reset_admin` env-only, no hardcoded password; grep to prove no default secret; missing env → fail-closed error.
3. Auth hardening: wire login→lockout helpers→generic failure, rate limiter, hash-upgrade, refresh rotation + reuse-revocation, register gate, SA-only role guard in `auth.py`.
4. MFA: enrol (secret issue, unverified) → confirm (verify code → enable) → login challenge → MFA-redirect → token issuance only after challenge; enforce for SA/Payroll via `is_mfa_enforced_role`.
5. Audit single-stack fix: confirm `api.py:97` mount equals UI fetch URL; fix LP-AUD-005/006 `[]` root cause in `admin_audit.py` list handler; ensure `reports.py:63` uses same reader.
6. Audit writes: add `record_audit` calls to every §5.1–§5.11 mutation + approval with actor/action/subject/time; verify `verify` stages exactly one row after walk.
7. FN-07 + FE: AuthContext/ProtectedRoute gates, Login/Mfa no-enum copy + redirect, TenantBranding/title INR, Reports/Historical verify UI with 200/403 states; remove any UX-02 banner import/render.
8. Run full test plan below; fix failures without adding scope; re-run chain + e2e lifecycle before handoff.

## Risks / edge cases
- Timezones: store UTC, render `Asia/Kolkata`; DST/leakage — never use local-now for lockout/audit timestamps.
- Token reuse race: concurrent refresh must revoke family exactly once, no double-issue.
- MFA enrol-without-confirm must not count as enabled; backup-code absence must not lock out SA permanently — audited break-glass only.
- Audit verify row changes head hash — verifiers must walk-then-stage, not stage-then-walk.
- Accent AA check needs deterministic threshold; borderline colors adjust, not silently accept.
- `document.title` must update on tenant switch, not just first load.

## Tier-1 gates (must hold; fail = block ship)
- No auth bypass: no token issuance before MFA challenge; no register/role-escalation path; 403 on audit for anon/unauthorized via both UI and direct API.
- No enumeration: login/MFA/reset responses byte-similar for existent vs non-existent users (status + shape + timing not leaking).
- Break-glass (if any) is audited, time-bounded, single-use, SA-only — otherwise no backdoor/seed credential.
- No second audit stack: one writer (`audit.py`), one chain (`audit_chain.py`), one mount (`/admin/audit`).
- Redaction: passwords, MFA secrets, full tokens never in audit details/logs/UI; unknown-username log uses `unknown_username`, never echoes credential.

## Test command
Backend: `pytest backend/tests -k "mfa or audit or chain or admin_audit or security or lp_phase2 or startup" -q` + `CI_GATE=strict pytest backend/tests/test_ci_gate.py -q`; Frontend: `npm run verify && npm run test:unit -- --run && npm run check-routes` (from `frontend/`); E2E: full setup→login→MFA→logout→refresh-reuse→lockout→audit-verify lifecycle spec.

## Test plan (coder must run, no skipping)
- `backend/tests/test_mfa*.py` — enrol/confirm/challenge, unenforced-role pass-through, SA/Payroll enforcement.
- `backend/tests/test_audit*.py` + `test_admin_audit*.py` — mount 200/403 (FN-07), LP-AUD-005/006 non-empty, writes contain actor/action/subject/time, approval rows present.
- `backend/tests/test_*chain*.py` + `python -m scripts.verify_audit_chain` — intact verifies, tamper detected, verify-row advances head by one.
- `backend/tests/test_security*.py` — no-enum shape parity, lockout episode single row, refresh-reuse revocation, register gate, no hardcoded password grep.
- `backend/tests/test_lp_phase2*.py` — LP-AUD-005/006 regression closed.
- `backend/tests/test_startup*.py` + `test_ci_gate.py` (`CI_GATE=strict`) — setup wizard vs Settings split, env-bootstrap fail-closed, title/INR/branding seeds.
- FE `npm run verify`, `test:unit`, `check-routes` — no UX-02 banner string, routes resolve, 403 UI path.
- E2E lifecycle (manual or Playwright if present): setup → login → MFA enrol/confirm → logout → refresh-reuse-denied → lockout → unlock → audit list + verify intact.
