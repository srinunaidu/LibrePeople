# Feature: wave4-leave-time-approvals

## Goal
Deliver Tier 1 shared approval data model driving leave (§5.3) and time (§5.4) through one queue (§5.7) with no per-module bypass.

## Acceptance criteria
1. **Leave types:** leave types are seeded/configurable and listed; manual entitlement grants create ledger entries flagged as manual copy (FN-10), no accrual job runs.
2. **Leave request validation:** overlapping request for same employee/date-range is rejected; request exceeding available balance returns 403 insufficient-balance.
3. **Leave manager decision:** manager approve/reject writes shared approval record with mandatory note on reject, sets acted-at, and approve decrements balance exactly once (no double-apply on retry/re-approve).
4. **Leave cancel rules:** requester may cancel own pending request; approved request may be cancelled by HR role only and writes an audited cancel entry.
5. **Time clock:** only one open clock-in per employee is allowed; second open clock-in is rejected; clock-out closes the open entry.
6. **Timesheet lifecycle:** timesheet submit → approve/return flows through shared approval record; corrections store orig + new values + reason and preserve history.
7. **Manual roster when solver absent:** when solver is absent (ORTOOLS unavailable), scheduling returns empty-state (not crash) and manual roster save persists entries.
8. **Shared queue drives leave + timesheet:** single approval queue lists both leave_request and timesheet subjects with age-days computed from created-at; approving/rejecting from the queue updates the underlying leave request / timesheet state (no divergent state).
9. **Delegation:** approver is the employee's manager or an HR delegate with an active date-range delegation; out-of-range or non-delegate HR/manager decision returns 403.
10. **No private bypass:** hardcoded per-module approve paths are removed and re-routed to the shared record — Leave.tsx:156,464, TimeAttendance 305,415, leave.py:380, time endpoints 253/274/315/347 (FN-01); direct per-module approve without a shared approval row fails (403/422) and no private approve route remains exposed.
11. **Shared record shape:** approval record has subject_type in {leave_request, timesheet, expense}, status in {pending, approved, rejected}, plus note (required on rejected), acted-at, approver id; expense subject_type is accepted by schema but no expense queue UI is built in this tier.
12. **Tier-1 gates pass:** migration review approved (additive Approval + backfill reviewed), balance never double-applies under retry, no privilege escalation path, solver-absent guard verified.

## Non-goals
- No payroll integration and no expenses approval queue beyond accepting `expense` as a subject_type value.
- No automatic accrual job/scheduler; entitlements are manual-copy only.
- No auth/PII changes (no new roles, no identity or PII field changes).
- No BPM/visual builder, parallel branches, SLA-timer engine, or auto-escalation (notify-only at most; queue shows age-days only).
- No changes to existing leave/timesheet status-column semantics beyond re-routing decisions through the shared record.

## Files to touch
- backend/app/models/leave.py — add FK/relationship to new Approval (leave_request subject); no status-semantics change.
- backend/app/models/time_attendance.py — add FK/relationship to new Approval (timesheet subject).
- backend/app/models/scheduling.py — roster draft/version fields consumed by manual-save path; no solver change.
- backend/app/models/approval.py (NEW, greenfield — no Approval model exists today) — subject_type/status/note/acted-at/approver/delegation fields.
- backend/app/schemas/leave.py — request overlap/insufficient-403 shapes, cancel shapes, manual-grant shape.
- backend/app/schemas/time_attendance.py + openapi/time.yaml — clock/timesheet/correction (orig+new+reason) shapes.
- backend/app/schemas/approval.py (NEW) + openapi/openapi.yaml — subject_type enum leave_request/timesheet/expense, pending/approved/rejected + note/acted-at, queue age-days.
- backend/app/services/leave.py — overlap check, balance check 403, approve balance-apply-once, requester-cancel-pending, HR-only approved-cancel.
- backend/app/services/accrual.py (or leave_accrual.py) — manual copy only (FN-10), no job; verify no auto-accrual trigger added.
- backend/app/services/scheduling.py — keep scheduling.py:205 guard; manual roster save path when solver absent.
- backend/app/services/solver.py — read-only ORTOOLS_AVAILABLE flag check; no solver logic change.
- backend/app/api/v1/endpoints/leave.py:380 — remove hardcoded approve, re-route to shared approval service (FN-01).
- backend/app/api/v1/endpoints/time_attendance.py (or time.py):253/274/315/347 — remove hardcoded approves, re-route to shared approval service (FN-01).
- backend/app/api/v1/endpoints/scheduling.py — absent-solver empty-state + manual save route.
- backend/app/api/v1/endpoints/approvals.py (NEW) — queue list (with age-days), approve/reject+note, delegation date-range check, no-bypass enforcement.
- backend/app/crud/leave.py, backend/app/crud/time.py (or time_attendance.py), backend/app/crud/scheduling.py — persistence for above, backfill support.
- migrations 0012/0016/0035 (additive only) — Approval table + FKs + backfill of existing pending/approved leave/timesheet rows; requires reviewer sign-off before apply.
- frontend/src/pages/Leave.tsx:156,464 — remove hardcoded approve buttons/handlers, call shared queue API.
- frontend/src/pages/TimeAttendance.tsx (or TimeAttendance):305,415 — remove hardcoded approve handlers, call shared queue API.
- frontend/src/pages/LeaveLedger.tsx, LeaveTypes.tsx, LeaveToPayroll.tsx — ledger shows manual-copy flag + balance-on-approve; types admin; payroll export read-only (no payroll write).
- frontend/src/pages/admin/WorkflowApproval.tsx (or Approvals queue) — single queue for leave_request + timesheet with age-days, approve/reject+note, delegation indicator.
- frontend/src/pages/admin/Timesheets.tsx, Lock.tsx, OfferApprovals.tsx — timesheet approve/return + corrections view; lock guard; offer approvals untouched except shared-component reuse if present.

## Files not to touch
- Payroll, expenses queue UI, accrual-job/scheduler, auth/RBAC definitions, PII fields.
- backend/app/services/solver.py logic (flag read only), OR-Tools dependency set.
- Existing leave/timesheet status-column semantics beyond re-routing; workflow-engine core (adapters only if needed, no core change).
- openapi.yaml beyond subject_type/approval additions; time.yaml beyond correction/queue additions.

## Step-by-step build plan
1. Add `backend/app/models/approval.py` (subject_type, subject_id, status, note, acted_at, approver_id, delegation ref) + wire imports; do not alter existing models' status columns.
2. Write additive migrations 0012/0016/0035 for Approval table + FKs + backfill script mapping existing pending/approved leave/timesheet rows; stop and get migration review sign-off before applying.
3. Implement approval service + `approvals.py` router: queue list with age-days, approve/reject (note required on reject, acted-at set), approver = manager or HR delegate with active date-range else 403, no-bypass guard rejecting direct per-module approves without an approval row.
4. Re-route leave.py:380 to approval service: overlap reject, insufficient-balance 403, balance decrement on approve exactly once (idempotency key/approved-flag check), requester-cancel-pending, HR-only approved-cancel with audit row.
5. Implement manual entitlement grant as ledger copy flagged manual (FN-10); verify no accrual job/trigger is added.
6. Re-route time endpoints 253/274/315/347 to approval service: one-open-clock enforcement, timesheet submit/approve/return, corrections persisting orig+new+reason.
7. Keep scheduling.py:205 guard on ORTOOLS_AVAILABLE; implement absent-solver empty-state response + manual roster save path (per test 244-260 expectation).
8. Update schemas + openapi.yaml (subject_type enum) + time.yaml (corrections, queue shapes).
9. FE: remove hardcoded approves in Leave.tsx:156,464 and TimeAttendance:305,415; point both to shared queue API; build/fix WorkflowApproval queue (age-days, delegation badge, approve/reject+note), Timesheets approve/return + corrections view, LeaveLedger manual flag + balance, LeaveTypes admin, Lock guard.
10. Add/extend tests: leave overlap + insufficient-403, balance-once (retry/double-approve), cancel matrix (requester-pending ok / HR-approved-cancel audited / others 403), clock one-open, timesheet + corrections history, delegation date-range + 403, no-bypass probe (direct approve → 403/422), scheduling absent-solver empty-state + manual save (cover 244-260), manager portal approvals, FE unit/verify, browser queue flows (leave + timesheet end-to-end).
11. Run full test command below; fix only in-scope files; do not widen scope to payroll/expenses queue, accrual job, or auth.

## Risks / edge cases
- Balance double-apply on approve retry / double-click — guard with single-apply flag + idempotency; covered by Tier-1 gate test.
- Migration backfill mismatch (orphan approvals, divergent leave/timesheet state) — additive migration + reviewed backfill; queue action must update domain row in same commit.
- Privilege escalation via delegation (expired/out-of-range delegate, cross-team manager) — fail-closed 403, tenant/team scoped.
- Solver absent crash vs silent wrong roster — explicit empty-state + manual-save only; never fabricate solver output; guard at scheduling.py:205 on ORTOOLS_AVAILABLE.
- Overlap edge: adjacent ranges (end == start) and half-day handling must match existing semantics; insufficient-403 must not leak other employees' balances.
- Corrections must never overwrite orig values; acted-at/note required on reject/return.

## Test command
pytest backend/leave_test_suite.py backend/leave_accrual_test_suite.py backend/app/tests/test_scheduling.py -k "244-260 or accrual or correction or violation" ; pytest backend/app/tests/test_leave.py backend/app/tests/test_time_attendance.py backend/app/tests/test_approvals.py ; npm run test -- portals-manager-approvals FE-verify unit ; npm run e2e -- queue-leave-timesheet-flows
