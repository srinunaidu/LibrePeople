# Feature: wave3-people-import

## Goal
Deliver Tier-1 PII-safe People directory + employee CSV import (template/dry-run/commit) with role-scoped visibility, masking, and pool-safe batching — nothing more.

## Acceptance criteria

### §5.2 People directory / profile / history (§5.2)
1. `GET /employees` directory supports search + filter (name/email/employee_id/department/status) with pagination, and returns only visibility-allowed rows per caller role — Assoc sees self-only, Mgr sees team (+self), HR/Admin sees all (§5.2 role scopes).
2. `GET /employees/{id}` profile + `GET /employees/{id}/history` return full history chain (migration `0026_history` shape) only when caller is authorized for that employee id; unauthorized id returns 404 (403/404 oracle-safe, no existence oracle, per `core/visibility.py:131-133,189-190`; pinned suites `visibility:193,201`, `history:571,575`), unknown id returns 404 (§5.2 profile/history).
3. Deactivation is status-transition only via PATCH to `Terminated` (allowed `EMPLOYEE_STATUSES` per `schemas/employee.py:96`: Active/On Leave/Terminated/Rehired — no `inactive` value, no new status), no hard delete; deactivated (`Terminated`) employees are excluded from default directory listing and appear only with explicit `status=Terminated|all` filter (§5.2 deactivate-as-status).
4. Duplicate create (same tenant + email or employee_id, case-insensitive) returns 409 with field-level error body, not 400/500 (§5.2 dup-409).
5. Manager field is set via searchable picker (async typeahead against `GET /employees` search, debounced, paginated) — never a raw free-text id input and never a full-table `select *` load (maps §5.2 + FN-18).

### §5.10 Employee CSV import (§5.10)
6. `GET /api/v1/import-export/employee-template.csv` (mounted per `api.py:85`, via `imports/templates.py`) downloads the canonical employee CSV template with exactly the spec'd columns/order; template change requires `imports/spec.py` update in lockstep.
7. Dry-run mode validates the whole file and returns per-row errors `{row, column, code, message}` (row-error key is `column`, not `field`, per `imports/errors.py:101-120`, `imports/runner.py:776`, `Import.tsx:656`) without persisting any employee row (no partial writes on dry-run).
8. Commit mode with a 200-row CSV succeeds end-to-end (template → dry-run clean → commit → directory reflects rows) and surfaces row-errors for invalid rows without aborting valid-row reporting; commit is single-transaction intent with pool-safe batching (see Tier-1 gates).
9. Import progress endpoint (`imports/progress.py` + `models/imports.py` job row) reports `pending/running/done/error` + counts; UI `Import.tsx` polls it and never blocks on the commit request.

### FN-06 Pool safety (FN-06)
10. 200-row commit does not exhaust the DB pool: batched flushes + bounded session/connection lifetime via `imports/runner.py` + `imports/apply.py`; concurrent import + directory-list run passes the 54-test import QueuePool suite with zero `QueuePool exhausted / timeout` errors.

### FN-08 ESS security + masks (FN-08)
11. ESS `GET /ess/hr/*` (`ess_hr.py:57-91`) IDOR probe: Assoc token requesting another employee's record returns 404 (403/404 oracle-safe, not 200 — 403 only where explicitly specified e.g. notification-ack) without existence oracle; cross-tenant request (valid token, foreign tenant id) returns 404 (403/404 oracle-safe) without leaking existence; masks stay green.
12. Sensitive omission + mask rule holds on every people/import surface: unauthorized callers never receive raw sensitive values (`core/sensitive_fields.py` + `core/encryption.py`); masked values match the canonical mask format and `visibility` suite (29 tests) stays green; no new sensitive/status field is exposed without migration review (Tier-1 gate).

### FN-18 Searchable people picker (FN-18)
13. Every place this wave touches people (People directory manager picker; Import row manager-reference resolution; any employee FK picker in scope) uses the searchable people picker pattern (typeahead + server search + `id` binding); no static dropdown of all employees, no pasted free-text email-as-id.

## Non-goals
- No payroll, leave, time/attendance, scheduling, auth/session, or tenant-provisioning changes.
- No marketing pages, nav chrome, shell redesign, or design-system work.
- No new sensitive or employment-status fields, no new employee history event types, no mask-format changes, no write-guard bypass.
- No bulk-edit UI, no org-chart, no document upload, no ESS profile-write expansion beyond §5.2/§5.10 scope.
- No OpenAPI/postman contract reshaping beyond `employees`/`imports` touched endpoints.

## Files to touch
- `backend/app/api/v1/endpoints/employees.py:181,270,381,565,609` — directory search/filter/pagination, profile, history, create-409, deactivate-as-status-transition; enforce visibility + sensitive omission at response boundary.
- `backend/app/models/employee.py:66,209` + migration `0026_history` — read-only reference for history shape; touch only if a missing column/index blocks §5.2 (migration review required).
- `backend/app/schemas/employee.py` — request/response shapes for directory/profile/create/picker option; keep sensitive fields omitted/masked per role.
- `backend/app/crud/crud_employee.py` — scoped queries (self-only/team/all), dup-check (409), status-transition deactivate, history insert.
- `backend/app/core/visibility.py` + `backend/app/core/sensitive_fields.py` + `backend/app/core/encryption.py` — role scopes + omission/mask enforcement; no bypass, no format change.
- `backend/app/api/v1/endpoints/ess_hr.py:57-91` — ESS self-only guard + cross-tenant 404 (403/404 oracle-safe, no existence oracle) + mask application; regression anchor for FN-08.
- `backend/app/api/v1/endpoints/import_export.py` — template/dry-run/commit/progress wiring; pool-safe delegation to runner/apply.
- `backend/app/imports/runner.py`, `backend/app/imports/apply.py`, `backend/app/imports/spec.py`, `backend/app/imports/templates.py`, `backend/app/imports/progress.py` — CSV spec, template bytes, validation/row-errors, batched commit, progress counts (plus siblings `parser/headers/validation/errors/ledger/analyse/config.py` only as called).
- `backend/app/models/imports.py` — import job row (status/counts/errors); no schema change without migration review.
- `frontend/src/pages/People.tsx` (~1347/1861 selects) — directory search/filter/pagination, profile/history view, deactivate action, searchable manager picker.
- `frontend/src/pages/Import.tsx` — template download, file upload, dry-run table, row-errors display, commit + progress poll.
- `frontend/src/lib/employees.ts`, `frontend/src/lib/imports.ts` — typed API clients for above; no direct fetch duplication.
- `contracts/openapi/employees.yaml`, `contracts/openapi/imports.yaml` — update only touched paths/schemas to match implementation.

## Files not to touch
- `backend/app/api/v1/endpoints/payroll*.py`, `leave*.py`, `time*.py`, `scheduling*.py`, `auth*.py`, tenant/provisioning — out of scope.
- `backend/app/core/security.py`, session/JWT issuance, password flows — no auth changes.
- `frontend/src/**/marketing/**`, shell/nav chrome, design-system tokens — no chrome changes.
- Alembic history other than `0026_history` reference; no new migration unless Tier-1 gate review approves.
- `contracts/openapi/{payroll,leave,time,scheduling,auth,admin}.yaml`, Postman collections — read-only.

## Step-by-step build plan
1. Backend read-only pass: read `endpoints/employees.py` around :181/:270/:381/:565/:609, `models/employee.py:66/209`, `schemas/employee.py`, `crud/crud_employee.py`, `core/visibility.py`, `core/sensitive_fields.py`, `ess_hr.py:57-91`; record current scope/mask/409/deactivate behavior. No edits.
2. Backend import read-only pass: read `endpoints/import_export.py`, `imports/{spec,templates,runner,apply,progress}.py`, `models/imports.py`; record template columns, dry-run vs commit paths, batching/transaction boundaries.
3. Frontend read-only pass: read `People.tsx` (~1347/1861 selects), `Import.tsx`, `lib/employees.ts`, `lib/imports.ts`, `contracts/openapi/employees.yaml`, `contracts/openapi/imports.yaml`; record picker + import UX gaps.
4. Fix `crud_employee.py` scoped queries first: Assoc=self-only, Mgr=team+self, HR=all; wire through directory/profile/history endpoints; keep deactivated excluded by default.
5. Fix create path: case-insensitive tenant-scoped dup-check → 409 body; convert deactivate to PATCH `Terminated` status-transition + history insert (no `inactive` value, no new status); verify 404 vs 403/404 mapping (unknown=404, unauthorized=404 oracle-safe, no existence oracle).
6. Enforce response masks: apply `visibility` + `sensitive_fields` omission/mask at employees + ess_hr boundaries; add/adjust tests for Assoc/Mgr/HR mask matrices. Do not change mask format.
7. Fix import chain: align `spec.py` ↔ `templates.py` columns; implement dry-run (validate-all, persist-none, row-errors `{row,column,code,message}`); implement commit with single-txn intent + pool-safe batched flushes in `runner.py`/`apply.py`; expose progress via `progress.py`.
8. Frontend: convert manager inputs to searchable picker (debounced typeahead → `GET /employees` search → bind `id`); wire directory search/filter/pagination + deactivate + history view in `People.tsx` via `lib/employees.ts`.
9. Frontend import: wire `Import.tsx` via `lib/imports.ts` — template download, upload, dry-run error table, commit, progress poll to done/error.
10. Sync `contracts/openapi/employees.yaml` + `imports.yaml` for touched paths only; run backend suites then frontend verify/unit then e2e import+lifecycle where harness exists; fix green-only, no scope creep.

## Risks / edge cases
- Tier-1 PII leak via new field or log: no new sensitive/status fields without migration + visibility review; never log raw PII; masks must stay green.
- Mask/write-guard bypass in picker or import manager-resolution: picker binds `id` only; import resolves manager by scoped lookup, never trusts raw FK or writes sensitive columns directly.
- Pool exhaustion on 200-row commit: single-txn intent with pool-safe batching (bounded flush size, short-lived session, no per-row commit storm, no unbounded `select *` in picker or import).
- 403 vs 404 leakage: unauthorized id → 404 (403/404 oracle-safe, no existence oracle; 403 only where explicitly specified e.g. notification-ack), unknown id → 404, cross-tenant → 404 (403/404 oracle-safe) without existence oracle; ESS IDOR suite must pass.
- Dup-409 case variance (`Foo@x.com` vs `foo@X.com`) and blank/whitespace manager cells in CSV → 409 / row-error, not 500.
- Deactivate-then-search: default list hides `Terminated`; `status=all/Terminated` reveals; history shows transition event.
- Frontend empty/error states: no results, 403/404 oracle-safe masked view, dry-run with 0 valid rows, commit progress failure — must render, not hang.

## Tier-1 gates (must hold; stop and escalate on conflict)
- G1 — No new sensitive or employment-status fields, no history event-type additions, without migration + visibility/mask review.
- G2 — No mask omission bypass and no write-guard bypass on any people/import path (endpoints, CRUD, ESS, picker, CSV manager resolution).
- G3 — Import commit keeps single-transaction intent with pool-safe batching (bounded batch flush via runner/apply, bounded session lifetime, no full-table loads); 200-row commit must pass QueuePool suite clean.

## Test command
Backend (run in order, all must be green): `pytest backend/tests/test_employees* -q` (64 employees) + `pytest backend/tests/test_import* -q` (54 import incl. QueuePool) + `pytest backend/tests/test_security* backend/tests/test_*idor* -q` (ESS IDOR + cross-403) + `pytest backend/tests/test_visibility* -q` (29 visibility/mask) + `pytest backend/tests -k "history or cross_tenant" -q`; Frontend: `npm run verify` (or `tsc --noEmit` where harness uses it) + unit suite for People/Import; e2e where harness exists: import template→dry-run→commit (200-row) + people lifecycle (create→409→search/filter→picker-set-manager→deactivate→history) across Assoc/Mgr/HR browser states (self-only/team/all + masks).
