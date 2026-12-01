# Feature: wave7-hire-docs-backup

## Goal
Deliver Tier-1 hire-to-employee flow (§5.6), durable employee documents (§5.9), and SuperAdmin logical backup + proven restore (§5.11) with no leaks, no /tmp durability claims, and no unproven buttons.

## Acceptance criteria
1. Hire transaction: `POST /offers/{id}/hire` writes employee + onboarding checklist + candidate.status=Hired + application.status=Hired + one `hire_from_offer` audit row in a single commit; retry with the same idempotency key returns the original result and creates no second employee (duplicate `employee_id` → 400).
2. Onboarding tasks are concrete booleans: every task created by hire has non-empty title, `is_completed` boolean default false, plus recorded actor and timestamp on completion; no vague/string-status tasks.
3. Offboarding last-day is a separated explicit action (distinct endpoint/action from generic termination create/update), records actor + timestamp, and is the only path that flips employee to separated/inactive.
4. Single Hire UI: exactly one Hire tab/section in Recruiting; no feature-flagged second hire form; interviews UI uses only the live interviews API (FN-16 path) — no second/static interviews list.
5. Durable storage survives restart with same bytes: ONE durable adapter (local-persistent dir OR object/R2/OCI/S3) selected by `STORAGE_BACKEND`; upload → restart process → download returns byte-identical content; install doc states the durable path and forbids claiming `/tmp` as durable.
6. Authenticated ownership-checked download: `GET /api/v1/files/{key}` requires active authenticated user; owner/HR-with-visibility on the linked `EmployeeDocument.employee_id` may download; any other authenticated user gets 403 (not 404, not bytes); unauthenticated gets 401; every employee-document download appends a `DocumentAccessLog` row.
7. Expiry queue or honest disabled state: documents carry `employee_id`, `document_type`, `title`, `expiry_date`; either (a) an on-demand or daily job/endpoint surfaces `expiry <= 30d` queue (expiring-soon + expired, backed by `data_quality documents.expiring`), OR (b) when file storage is not configured the UI shows a single "File storage not configured" disabled button and no upload control.
8. Backup restore proven: SuperAdmin logical backup produces a restorable dump artifact; documented restore into an empty DB (exact command recorded in doc/runbook) succeeds on a disposable DB; drill is recorded with timestamp + target + result (last-drill field, FN-02). No settings-read button: admin status/backup panel never exposes raw settings values.
9. FN-05 durable explicit tested: storage backend selection, restart-persistence, and cross-user 403 are covered by automated tests (lp_doc / lp_phase2_files / r2 suites), not by manual claim.
10. Migration review clean: new/changed migrations run via `scripts/migrate.py` on a fresh DB, `admin_status`/`update_system` suites pass, no schema drift (`schema_alignment`/`migration` suites green).

## Non-goals
- No second hire/flag forms, no second interviews UI, no static/mock interview data.
- No unrelated Wave 1–6 changes (payroll calc, leave accrual, MFA, notifications, reports).
- No in-app backup scheduler/retention purge changes beyond the §5.9 expiry queue and existing `retention_run` wiring; no automatic migration on status endpoint.
- No raw-settings exposure in any admin UI.

## Files to touch
- `backend/app/api/v1/endpoints/offers.py:175-306` — harden `hire_from_offer` single-txn + IdempotencyGuard replay (keep behavior; fix gaps only).
- `backend/app/crud/crud_employee.py:85-` (`stage_employee`) + `backend/app/crud/crud_onboarding.py` (`apply_default_checklist`) + `backend/app/models/onboarding.py:16-` — concrete boolean tasks with actor/time on complete.
- `backend/app/crud/crud_offboarding.py:89-` + offboarding endpoint + `backend/app/models/` offboarding (`OffboardingTask/OffboardingItem/Termination`) — separated last-day/separated action with actor/time.
- `backend/app/api/v1/endpoints/core_hr.py:438-587` (employee-documents CRUD + `upload_version`/`ack`) + `backend/app/models/core_hr.py:120-` (`EmployeeDocument/DocumentVersion/DocumentAccessLog`) + `backend/app/schemas/core_hr.py:164-` — metadata employee/type/title/expiry + versioning.
- `backend/app/main.py:335-372` (`_document_path` + `GET /api/v1/files/{path}`) — add explicit ownership check → 403 for non-owner/non-visible user; keep 401 anonymous, 404 missing; keep access-log write.
- `backend/app/storage/__init__.py` + `backend/app/storage/backends.py` (`LocalStorage/OCI/S3/s3`, `get_storage`) + `backend/app/core/config.py:142-184` (`STORAGE_BACKEND/LOCAL_STORAGE_DIR/BACKUP_*`) — ONE durable adapter; default `LOCAL_STORAGE_DIR=/tmp/karmathy-storage` must NOT be claimed durable; doc + install for persistent local path or OCI/R2.
- `backend/app/services/data_quality.py:619-651` (`documents.expiring`, currently 60d window) — add `<=30d` on-demand/daily queue surface (or narrow/wrap to 30d for this feature) + retention/jobs wiring (`app/jobs/retention.py`, `app/retention/uploads.py`).
- `backend/app/services/ops_status.py:60-174` (`collect_backup/collect_status/collect_warnings`) + admin_status endpoint (SuperAdmin) + `backend/app/services/update_manifest.py:289-` — logical-backup state (`configured/schedule/last_success_at/stale`) + last-drill record; read-only, no auto-upgrade.
- `backend/scripts/migrate.py`, `backend/scripts/seed_admin.py`, backup/restore runbook doc — logical dump command + restore-into-empty-DB command + drill procedure.
- FE: `frontend/src/pages/Recruiting.tsx` (single Hire tab), `frontend/src/pages/Onboarding.tsx`, `frontend/src/pages/Offboarding.tsx`, People/Documents documents library (`frontend/src/lib/documents-library*`, `API_PATHS`), Dashboard admin status panel, `frontend/src/pages/admin/BackupRestore.tsx` + `frontend/src/App.tsx:83,285` route — single Hire UI, expiry queue OR "File storage not configured" disabled button, backup panel with last-drill and no settings dump.

## Files not to touch
- Wave 1–6 domains: payroll, leave accrual, MFA/step-up, notifications, reports, SCIM, i18n hardening.
- Auth core (`get_current_active_user`, role gates) except calling existing `ensure_can_view_employee`/`apply_visibility` from download path.
- `collect_upgrade`/migration auto-run behavior; status endpoints stay read-only.
- Any second interviews component or flag-gated hire variant — do not create; remove if found.

## Step-by-step build plan
1. Hire txn: verify `offers.py:196-303` single commit + `IdempotencyGuard` replay returns stored result; add/keep test: double-POST same key → one employee, `onboarding_tasks_created` equal.
2. Onboarding concreteness: ensure `apply_default_checklist` emits titled boolean tasks (`is_completed=false`); completion records actor + timestamp; test via `onboarding_test_suite.py`.
3. Offboarding: expose/keep last-day as a dedicated action separate from termination CRUD; records actor/time and flips status; test separated-transition only through that action.
4. FE single-Hire: leave exactly one Hire control in Recruiting tabs; delete/guard any duplicate or flag variant; interviews tab calls live interviews API only (FN-16); verify by FE test + manual tab count.
5. Storage durability: select ONE adapter via `STORAGE_BACKEND`; document persistent `LOCAL_STORAGE_DIR` (non-/tmp) or OCI/R2 env in install doc; test: upload → restart app/process → GET same bytes (`lp_phase2_files`, `r2_storage` suites).
6. Download ownership: in `main.py:download_document`, after `_document_path`, load `EmployeeDocument by storage_key`; call `ensure_can_view_employee`/visibility; non-visible authenticated → 403; log `DocumentAccessLog`; tests: owner 200, other-user 403, anon 401, missing 404 (`lp_doc_002`).
7. Expiry: metadata required on create (employee/type/title/expiry); surface `expiry<=30d` queue via data-quality check or daily/on-demand endpoint; if storage unconfigured, render single disabled "File storage not configured" button instead of upload.
8. Backup/restore: implement/document logical dump command (env-backed `BACKUP_*`); restore command into documented empty DB; run drill on disposable DB and record last-drill (timestamp/target/result) surfaced in SuperAdmin status; no settings values rendered (FN-02 drill evidence).
9. Run full gate: `hire/lp_doc_002/lp_phase2_files/r2/admin_status/update_system/onboarding` suites + `migration/schema_alignment` + restart-bytes + cross-403 + disposable-DB drill + FE tests; fix only in-scope files.

## Risks / edge cases
- `LOCAL_STORAGE_DIR=/tmp` ephemeral by default (config.py:148) → must not claim durable; needs persistent local path or OCI/R2 + install doc.
- Download currently any-active-user-reads-any-key (`main.py:345-372` logs but never authorizes) → explicit ownership 403 required.
- No backup runner/restore proven in-repo (`ops_status.collect_backup` reads env only) → logical dump + drill on disposable DB required before any "Backup" button ships.
- No expiry scheduler (only 60d data-quality check) → on-demand/daily `<=30d` queue or honest disabled button required.
- Concurrent version upload race (`core_hr.py:542-551` 409 path) — keep conflict behavior.
- Timestamps: hire_date/offer.start_date, task completion time, last-day time, `BACKUP_LAST_SUCCESS_AT` parsing — all UTC-aware; no future-dated hires without validation.
- Leakage: storage keys opaque; no key enumeration via list endpoints; 403 vs 404 discipline (authz 403, missing 404).

## Test command
`cd backend && python -m pytest hire_test_suite.py lp_doc_002_test_suite.py lp_phase2_files_test_suite.py r2_storage_test_suite.py admin_status_test_suite.py update_system_test_suite.py onboarding_test_suite.py migration_test_suite.py schema_alignment_test_suite.py -q`
Plus manual gates: (a) upload → process restart → byte-identical download; (b) cross-user download → 403; (c) backup → restore into empty disposable DB via documented exact command → drill recorded; (d) FE: single Hire tab, expiry queue or disabled button, backup panel shows last drill with no settings values.

## Tier-1 gates (must pass, no waiver)
- No `/tmp` durability claim: default `/tmp/karmathy-storage` either overridden by documented persistent path or replaced by object backend in install doc.
- No download leak: cross-user employee-document GET returns 403 with test proof.
- No unproven backup button: Backup UI ships only with passing disposable-DB restore drill + recorded last drill + documented exact commands.
- Migration review: `scripts/migrate.py` clean on fresh DB; status/update suites green.
