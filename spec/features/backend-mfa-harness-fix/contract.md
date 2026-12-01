# Feature: backend-mfa-harness-fix

## Goal
Fix MFA fixtures in 4 backend harnesses to match wave5 enforced-MFA login pattern with zero production code change.

## Acceptance criteria
1. wave4_approvals harness is green with 68 tests passing.
2. payroll_execution harness is green with 130 tests passing.
3. payroll_pipeline harness is green with 156 tests passing.
4. expenses harness is green with 90 tests passing.
5. Security matrix harness is green with no regressions.
6. Production diff is empty for backend auth and dependency logic, verified via git diff on prod paths.

## Non-goals
Out-of-scope — do NOT do any of the following:
- No change to production auth logic in any auth.py or deps.py file.
- No change to wave1-7 business logic, endpoints, schemas, or migrations.
- No MFA bypass, flag-off, skip, mock-token injection, or weakening of enforcement.
- No change to security headers, superadmin gate, onboarding, admin_status, or wave5 suites except as read-only references.

## Files to touch
Fixture-only changes in exactly these 4 harnesses:
- backend/wave4_approvals_test_suite.py:117-157 — replace static _user and _headers helpers with wave5 MFA-aware login fixture pattern.
- backend/payroll_execution_test_suite.py:82-91,163-167 — replace login helper and any direct token assertion with MFA-aware helper handling 202 path.
- backend/payroll_pipeline_test_suite.py:54-59,120-127 — replace login helper and header builder with MFA-aware pattern.
- backend/expenses_test_suite.py:122-158 — replace user and header fixtures with MFA-aware pattern.

## Files not to touch
Read-only references — do NOT modify:
- backend/app/api/v1/endpoints/auth.py:260-318 — MFA challenge and verify canonical logic.
- backend/app/api/deps.py:233-295 — MFA enforcement choke points.
- backend/app/core/security.py:100-126 — TOTP generate and encrypt helpers.
- backend/superadmin_write_gate_test_suite.py:96-112 — enforced-role reference pattern.
- backend/onboarding_test_suite.py:160-175 — MFA fixture reference pattern.
- backend/app/api/v1/endpoints/admin_status.py:137 — unenrolled non-enforced-role allowance reference.
- backend/wave5_setup_auth_audit_test_suite.py:161,209 and backend/tests/test_wave5_mfa_audit_chain.py — canonical 202 then challenge then 200 pattern.
- Any frontend files, contracts, migrations, or other backend suites.

## Step-by-step build plan
1. Read wave5 canonical pattern at wave5_setup_auth_audit_test_suite lines 161 and 209 plus auth.py lines 260-318 and deps.py lines 233-295 to confirm the two allowed fixture shapes and do not copy code beyond understanding.
2. In backend/wave4_approvals_test_suite.py lines 117-157, update the _user helper to create a real TOTP secret via generate plus encrypt, and update the _headers helper to perform initial login, branch on 202 mfa_required with null-token assertion then POST to mfa challenge with current TOTP value to obtain 200 token, or use unenrolled non-enforced-role only where deps choke allows.
3. In backend/payroll_execution_test_suite.py lines 82-91 and 163-167, apply the same fixture update to the login and header helpers, preserving existing role assignments and asserting null token on any 202 response.
4. In backend/payroll_pipeline_test_suite.py lines 54-59 and 120-127, apply the same fixture update, preserving pipeline-specific user roles and run scoping.
5. In backend/expenses_test_suite.py lines 122-158, apply the same fixture update, preserving expense-specific roles.
6. Verify no production file was modified via git diff limited to backend app paths and confirm empty output.
7. Run the 4 harnesses plus security matrix plus frontend verify in the order listed under Test plan and record counts.

## Risks / edge cases
- TOTP clock skew causing flaky challenge — must use current time-based value per attempt, no hardcoded codes.
- Asserting a token exists on a 202 response hides the bug — must assert null token on 202 before challenging.
- Using an enforced role without enrollment will correctly 403 — only unenrolled non-enforced roles may skip challenge where deps choke allows, per admin_status line 137 reference.
- Copying wave5 logic into prod or adding bypass flags violates this contract — fixtures only.
- Timestamps, leakage, costs, slippage, and no-trade rules are not applicable — this is an auth harness fix with no trading strategy change.

## Test command
Run in order and expect the listed counts with zero failures:
- wave4 approvals 68
- payroll execution 130
- payroll pipeline 156
- expenses 90
- security matrix green
- frontend expenses verify green
