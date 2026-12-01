# Feature: wave6-payroll-honesty

## Goal
Make payroll, filings, and expenses honest for Tier-1 money+statutory: only verified FY25-26 in-standard runs can pay, with maker-checker, own-payslip, Payroll-only bank file, FY26-27 withheld, no gratuity payout, Download-not-Filed filings, and queue-or-hide expenses.

## Acceptance criteria
1. Golden period run: FY25-26 verified in-standard rule-pack run processes only approved timesheets + approved unpaid-leave inputs via `_approved_inputs`; unapproved/provisional inputs are excluded and listed as not-included with reason.
2. Maker-checker enforced: `approve` requires a second person different from creator/processor; self-approve returns 403/422; `finalize` blocked until approved; `payment` blocked until finalized.
3. Own-payslip only: payslip PDF/HTML download returns 200 for self; any other employee id returns 403; non-finalized run returns 404/422, no leak.
4. Bank Payroll-only: bank download allowed only for finalized Payroll runs with bank account PII masked in UI/preview (e.g. `****1234`); non-Payroll or unfinalized returns 422/403.
5. FY26-27 409 gate (UI+API, IN-only): any IN (jurisdiction==IN) FY26-27 period (Apr 2026-Mar 2027) returns 409 with withheld banner copy; no process/approve/finalize/payment/payslip/bank proceeds; QQ/ZZ/RR own calendars gated only when verified FY26-27 packs exist; FN-03 gate kept.
6. Gratuity off: gratuity is not calculated and not labelled as payable; FnF/recon surfaces show `not_calculated` / explanatory label; no gratuity payout path exists.
7. Filings Download-not-Filed: `filings.py` GET returns Download artifact only; POST `records/transition` never claims Filed; no challan generation and no challan-pay; PT subset limited to KA/MH/TN/TG/WB; status model stays Draft/Submitted/Accepted for 24Q/Form16/PF_ECR/ESI/PT_challan.
8. Expenses queue-or-hide: when expense queue is live, submit (category/date/note) → shared queue → approve → HR paid works with no travel/corporate categories; when queue not live, `/expenses` route is hidden and API returns 404/409 with not-live reason.
9. Bank PII mask: all bank account numbers in API responses, previews, logs, and reports are masked except last 4; full numbers never leave server.
10. No compliant claim: no UI copy, API message, or report claims "compliant / filed / paid-statutory" for anything not actually verified/paid; demo/draft packs never pay.
11. Recon/FnF honesty: recon and FnF endpoints label excluded/unverified amounts and never include gratuity or unverified inputs in payable totals.

## Non-goals
- No new statutory rates, slabs, or rule-pack math changes.
- No FY26-27 verification or pay enablement; FY26-27 stays 409 withheld.
- No gratuity calculation engine.
- No filing submission to any authority and no challan payment integration.
- No travel/corporate expense categories, no new expense policy engine.
- No bank disbursement integration beyond masked Payroll download file.

## Tier-1 gates (must hold, coder must not break)
- G1 No unverified pay: `payment` requires verified in-standard FY25-26 + approved + finalized; otherwise 409/422. FY26-27 withholding enforced per-jurisdiction starting IN (Apr 2026-Mar 2027); QQ/ZZ/RR own calendars gated only when verified FY26-27 packs exist; code stays IN-only (payroll.py jurisdiction==IN).
- G2 No gratuity payout: gratuity amount never enters payable/net-pay/bank totals.
- G3 No Filed claim: never return `Filed` status or "filed/compliant" copy; only Download + Draft/Submitted/Accepted.
- G4 No demo-pack pay: `demo`/`draft` and `fy2627 skeleton` packs always 409/422 on process/approve/finalize/payment.
- G5 Bank DL: bank download only after finalize, Payroll type only, PII masked, audit-logged.

## Files to touch
- `backend/app/routers/payroll.py:198-1655` — runs/process/approve/finalize/payment/payslip/pdf/fnf/recon honesty wiring
- `backend/app/routers/payroll.py:990-1071` — `_approved_inputs` approved-timesheet/unpaid-leave filter + not-included list
- `backend/app/routers/payroll.py:387-414` — approve maker-checker second-person check
- `backend/app/routers/payroll.py:421-440` — finalize approved-only gate
- `backend/app/routers/payroll.py:448-620` — payment finalized+verified-only gate + bank Payroll-only
- `backend/app/routers/payroll.py:637-680,1141-1199,1452-1469` — 409 FY26-27 withheld gate (FN-03)
- `backend/app/routers/payroll.py:745,1259-1281,1632` — gratuity not-calculated label
- `backend/app/services/payroll_engine.py` — enforce in-standard verified vs fy2627-skeleton vs demo-draft never-pay
- `backend/app/models/payroll.py`, `models/leave.py`, `models/time.py` — approved inputs source of truth (no schema change unless needed)
- `backend/app/schemas/payroll.py` — not-included, masked bank, withheld-banner response shapes
- `backend/app/rule_packs/*` — keep in-standard verified runnable; fy2627 skeleton + demo draft never-pay
- `backend/app/routers/filings.py:421,488,544` — GET Download + POST records/transition Download-not-Filed (FN-04)
- `backend/app/models/filing_record.py` — Draft/Submitted/Accepted for 24q/form16/pf_ecr/esi/pt_challan KA/MH/TN/TG/WB only
- `backend/app/routers/reports.py:388-783` — payroll-summary/register masked + no compliant claim
- `backend/app/routers/expenses.py` — submit/l1/approve/paid queue-live only (§5.8)
- `backend/app/models/expense.py`, `schemas/expense.py` — category/date/note, no travel/corporate
- `frontend/src/pages/PayRuns/*, PayRunDetail/*, Overview/*, Setup/*` — withheld banner, not-included list, masked bank
- `frontend/src/pages/shared/PayslipDetail/*, inputs/*` — own-download only, PDF/HTML
- `frontend/src/App.tsx:52-64` — hide `/expenses` when queue not live
- `frontend/src/pages/expenses/Expenses/*, Detail/*, New/*` — queue-live submit/approve/paid, no travel/corporate
- `openapi/payroll.yaml`, `events/payroll_runs.yaml` — Download-not-Filed, 409, masked contracts

## Files not to touch
- Statutory rate tables / new FY slabs outside in-standard verified pack
- Bank disbursement / payment gateway integrations
- Government filing submission / challan-pay integrations
- Gratuity engine math
- Auth/session, tenant isolation, unrelated wave1-wave5 routes
- Licensing, notifications, workflow-engine unrelated code

## Step-by-step build plan
1. Payroll inputs: in `_approved_inputs (990-1071)` filter to approved timesheets + approved unpaid-leave only; return `not_included[]` with reason; wire into process/run path (198-~380).
2. Maker-checker: in `approve (387-414)` reject self-approve (403/422, second-person required); in `finalize (421-440)` require approved state; in `payment (448-620)` require finalized + verified in-standard FY25-26, else 409/422.
3. 409 gate (FN-03): in `409 blocks (637-680,1141-1199,1452-1469)` + engine check, return 409 withheld for any FY26-27 period and for demo/draft/skeleton packs on process/approve/finalize/payment/payslip/bank.
4. Payslip/bank: own-download check on payslip PDF/HTML (403 other, 404/422 unfinalized); bank download Payroll-finalized-only with `****1234` masking in API/preview/logs.
5. Gratuity off: at `745,1259-1281,1632` + FnF/recon return `gratuity: not_calculated` label; assert gratuity excluded from net-pay/bank/recon totals.
6. Filings (FN-04): in `filings.py GET Download + POST 421/488/544` serve Download artifact only, keep Draft/Submitted/Accepted, PT KA/MH/TN/TG/WB only, no challan-pay path.
7. Reports: in `reports.py:388-783` mask bank PII and remove any "compliant/filed" copy.
8. Expenses (§5.8): gate `expenses.py submit/l1/approve/paid` on queue-live flag; hide `/expenses` in `App 52-64` + Expenses/Detail/New when not live; allow only category/date/note, no travel/corporate.
9. FE payroll: add FY26-27 withheld banner, not-included list display, masked bank, own-payslip download in PayRuns/PayRunDetail/Overview/Setup/shared PayslipDetail/inputs.
10. Contracts: update `openapi/payroll.yaml + events/payroll_runs.yaml` for 409, Download-not-Filed, masked, not-included shapes.
11. Run test plan below; fix only in-scope regressions; do not add new rates/engines.

## Risks / edge cases
- Partial approvals mid-period → must appear in not-included, never silently paid.
- Self-approve bypass via direct finalize/payment call → API gates must reject independently of UI.
- Payslip id-guessing → 403 not 404 for other employee to avoid oracle, no data leak.
- Bank file export caching full PAN/account → mask at serialization, not just UI.
- FY boundary off-by-one (Mar/Apr FY25-26 vs FY26-27) → period parser must map to correct FY before 409.
- Demo data leaking into golden run → pack check on every mutating transition.
- PT states outside KA/MH/TN/TG/WB requesting challan → 422 subset error, no challan artifact.
- Expenses queue flag flip mid-approval → in-flight items freeze with not-live reason, no paid transition.

## Test command
`pytest backend/tests/test_india.py -q` (114) + `pytest backend/tests/test_payroll_execution.py backend/tests/test_payroll_pipeline.py backend/tests/test_payroll_golden.py -q` + `pytest backend/tests/test_expenses.py -q` + `npm run test -- --run frontend/src/pages/payroll frontend/src/pages/expenses` + `npm run e2e -- payroll-honesty` + `curl 409 probes: FY26-27 process/approve/finalize/payment/payslip/bank expect 409 withheld; demo-pack pay expect 409/422`
