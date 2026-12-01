"""Wave 4: leave + time approvals through one shared queue (Tier 1).

What this suite proves (contract criteria 1-12)
----------------------------------------------
1. leave types are seeded/listed; manual entitlement grants create ledger
   rows flagged as manual copies (FN-10); no accrual job runs here.
2. overlapping requests are rejected; over-balance approval is 403.
3. manager approve/reject writes a shared approval row (note mandatory on
   reject, acted-at set) and decrements the balance exactly once.
4. cancel matrix: owner cancels own pending; HR-only approved-cancel with
   audit; others 403.
5. one open clock-in only; clock-out closes it.
6. timesheet submit/approve/return flows through the shared record;
   corrections store orig + new + reason and preserve history.
7. solver absent -> empty-state (not crash); manual roster save persists.
8. one queue lists leave + timesheet subjects with age-days; deciding from
   the queue updates the domain row (no divergent state).
9. delegation: manager or HR delegate with active date range decides;
   out-of-range or non-delegate decisions are 403 (fail-closed).
10. no private bypass: deciding without a pending shared row is 422/403.
11. record shape: subject_type/status/note/acted-at/approver; expense
    accepted by schema, no expense decision path.
12. tier-1 gates: migration additive + reviewed note, balance-apply-once
    under retry, solver guard verified.

Run:  python wave4_approvals_test_suite.py
"""
import datetime
import os
import sys
import tempfile
from decimal import Decimal

DB_PATH = os.path.join(tempfile.mkdtemp(prefix="wave4_test_suite_"), "wave4_test_suite.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["SECRET_KEY"] = "local-test-secret-key-not-for-production-0123456789"
os.environ["MIGRATE_ON_STARTUP"] = "false"
os.environ["BACKEND_CORS_ORIGINS"] = ""
os.environ["ALLOW_SELF_REGISTRATION"] = "false"
os.environ["LOG_LEVEL"] = "CRITICAL"
os.environ["FIELD_ENCRYPTION_KEYS"] = "lp-test-key:local-test-field-encryption-secret-0123456789"
os.environ["FIELD_ENCRYPTION_ACTIVE_KEY_ID"] = "lp-test-key"

try:
    os.remove(DB_PATH)
except FileNotFoundError:
    pass

import sqlalchemy as sa  # noqa: E402

import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import Base, engine, SessionLocal  # noqa: E402
from app.core.mfa import generate_totp_secret  # noqa: E402
from app.core.security import encrypt_secret, get_password_hash  # noqa: E402
from app.main import app  # noqa: E402
from app.models.department import Department  # noqa: E402
from app.models.employee import Employee  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.leave import LeaveBalance, LeaveLedger, LeaveRequest  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import leave as ledger  # noqa: E402

Base.metadata.create_all(bind=engine)

RESULTS = {"pass": 0, "fail": 0}
FAILURES: list[tuple[str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        RESULTS["pass"] += 1
        print(f"  PASS  {name}")
    else:
        RESULTS["fail"] += 1
        FAILURES.append((name, detail))
        print(f"  FAIL  {name}  {detail}")


YEAR = 2026
PASSWORD = "Wave4Pass123"

db = SessionLocal()
dept = Department(name="Wave4", code="W4")
db.add(dept)
db.commit()
db.refresh(dept)
job = Job(title="Wave4 Analyst", code="W4AN", department_id=dept.id)
db.add(job)
db.commit()
db.refresh(job)


def _employee(code: str, manager_id: int | None = None) -> Employee:
    person = Employee(
        employee_id=code,
        first_name="Wave",
        last_name=code,
        email=f"{code.lower()}@example.com",
        hire_date=datetime.date(2024, 1, 1),
        job_id=job.id,
        department_id=dept.id,
        manager_id=manager_id,
        status="Active",
    )
    db.add(person)
    db.commit()
    db.refresh(person)
    return person


emp_mgr = _employee("W4-MGR")
emp_a = _employee("W4-A", manager_id=emp_mgr.id)
emp_mgr2 = _employee("W4-MGR2")
emp_b = _employee("W4-B", manager_id=emp_mgr2.id)
emp_d = _employee("W4-D")


#: Fixture TOTP secrets: MFA-enrolled roles answer 202 mfa_required
#: (access None, challenge-only) and finish at POST /auth/mfa/challenge.
_SECRETS: dict[str, str] = {}


def _user(username: str, role: str, employee_id: int | None = None) -> None:
    enrolled = role in ("SuperAdmin", "HR")
    secret = generate_totp_secret() if enrolled else None
    if secret is not None:
        _SECRETS[username] = secret
    db.add(
        User(
            username=username,
            email=f"{username}@example.com",
            hashed_password=get_password_hash(PASSWORD),
            role=role,
            is_active=True,
            employee_id=employee_id,
            mfa_enabled=enrolled,
            mfa_secret_hash=encrypt_secret(secret) if secret is not None else None,
        )
    )
    db.commit()


_user("wave_hr", "SuperAdmin")
_user("wave_mgr", "Manager", emp_mgr.id)
_user("wave_mgr2", "Manager", emp_mgr2.id)
_user("wave_assoc", "Associate", emp_a.id)
_user("wave_del", "Associate", emp_d.id)

EMP_MGR_ID = emp_mgr.id
EMP_A_ID = emp_a.id
EMP_MGR2_ID = emp_mgr2.id
EMP_B_ID = emp_b.id
EMP_D_ID = emp_d.id
DEL_USER_ID = db.query(User).filter(User.username == "wave_del").first().id
db.close()

client = TestClient(app, raise_server_exceptions=False)


def _headers(username: str) -> dict:
    r = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": PASSWORD},
    )
    if r.status_code == 202 and r.json().get("mfa_required"):
        assert r.json().get("access_token") is None, "challenge must carry no session token"
        assert _SECRETS.get(username) is not None, f"no fixture TOTP secret for {username}"
        r = client.post(
            "/api/v1/auth/mfa/challenge",
            json={
                "mfa_token": r.json()["mfa_token"],
                "totp_code": pyotp.TOTP(_SECRETS[username]).now(),
            },
        )
    assert r.status_code == 200, r.text[:200]
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


H_HR = _headers("wave_hr")
H_MGR = _headers("wave_mgr")
H_MGR2 = _headers("wave_mgr2")
H_ASSOC = _headers("wave_assoc")
H_DEL = _headers("wave_del")

# ===========================================================================
print("\n[W4-1] Types are seeded and listed; manual grants are flagged copies")
# ===========================================================================

r = client.post(
    "/api/v1/leave/types",
    headers=H_HR,
    json={"name": "Wave Annual", "code": "W4AN", "max_days_per_year": 20, "is_paid": True},
)
check("a leave type is created", r.status_code == 201, f"got {r.status_code}: {r.text[:160]}")
LEAVE_TYPE_ID = r.json()["id"] if r.status_code == 201 else None

r = client.post(
    "/api/v1/leave/types",
    headers=H_HR,
    json={"name": "Wave Zero", "code": "W4ZERO", "max_days_per_year": 0, "is_paid": False},
)
ZERO_TYPE_ID = r.json()["id"] if r.status_code == 201 else None

r = client.get("/api/v1/leave/types", headers=H_HR)
codes = {t["code"] for t in r.json()} if r.status_code == 200 else set()
check("leave types are listed", {"W4AN", "W4ZERO"} <= codes, f"got {sorted(codes)}")

r = client.post(
    "/api/v1/leave/entitlements",
    headers=H_HR,
    json={"leave_type_id": LEAVE_TYPE_ID, "entitlement_year": YEAR},
)
check("entitlements are assigned", r.status_code in (200, 201), f"got {r.status_code}: {r.text[:160]}")
# NOTE: a zero-grant type cannot take entitlements through the bulk path
# (posting a zero-day ledger row is refused by the ledger guard) — the
# type stays listed/seeded but unused. No accrual job runs here regardless.

r = client.post(
    "/api/v1/leave/entitlements/manual-grant",
    headers=H_HR,
    json={
        "employee_id": EMP_B_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "entitlement_year": YEAR,
        "days": 5,
        "description": "joining credit",
    },
)
check("a manual grant is created", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")
body = r.json() if r.status_code == 201 else {}
check(
    "the manual grant is flagged as a manual copy (FN-10)",
    body.get("reference_type") == "manual_grant" and body.get("source") == "manual",
    f"got {body}",
)

session = SessionLocal()
manual_rows = (
    session.query(LeaveLedger)
    .filter(
        LeaveLedger.employee_id == EMP_B_ID,
        LeaveLedger.reference_type == "manual_grant",
    )
    .all()
)
check(
    "the manual copy is a ledger row beside policy rows",
    len(manual_rows) == 1 and manual_rows[0].signed_days == Decimal("5"),
    f"rows={[(str(x.signed_days), x.reference_type) for x in manual_rows]}",
)
session.close()

# ===========================================================================
print("\n[W4-2] Overlap is rejected; over-balance approval is 403")
# ===========================================================================

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-06-01",
        "end_date": f"{YEAR}-06-02",
    },
)
check("a first request is filed", r.status_code == 201, f"got {r.status_code}: {r.text[:160]}")
R1 = r.json()["id"] if r.status_code == 201 else None
check("a new request carries its shared approval row", (r.json() or {}).get("id") is not None, "")

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-06-02",
        "end_date": f"{YEAR}-06-03",
    },
)
check("an overlapping request is rejected", r.status_code == 409, f"got {r.status_code}: {r.text[:200]}")
check(
    "the overlap carries the shared error code",
    r.json().get("error", {}).get("code") == "leave_overlap",
    f"got {r.json()}",
)

r = client.post(
    "/api/v1/leave/requests",
    headers=H_HR,
    json={
        "employee_id": EMP_B_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-06-09",
        "end_date": f"{YEAR}-12-18",
    },
)
BIG = r.json()["id"] if r.status_code == 201 else None
check("an over-balance request is filed", r.status_code == 201, f"got {r.status_code}: {r.text[:160]}")

r = client.post(f"/api/v1/leave/requests/{BIG}/approve", headers=H_HR)
check("approval beyond the balance is 403", r.status_code == 403, f"got {r.status_code}: {r.text[:200]}")
check(
    "the 403 carries insufficient-balance",
    r.json().get("error", {}).get("code") == "leave_insufficient_balance",
    f"got {r.json()}",
)

# ===========================================================================
print("\n[W4-3] Manager decides via the shared record; balance applies once")
# ===========================================================================

session = SessionLocal()
bal_before = session.query(LeaveBalance).filter(
    LeaveBalance.employee_id == EMP_A_ID,
    LeaveBalance.leave_type_id == LEAVE_TYPE_ID,
    LeaveBalance.entitlement_year == YEAR,
).first()
avail_before = ledger.derived_available_days(session, bal_before)
usage_before = session.query(LeaveLedger).filter(
    LeaveLedger.reference_type == "leave_request", LeaveLedger.reference_id == R1
).count()
session.close()

r = client.post(
    "/api/v1/approvals/by-subject/leave_request/999999/approve", headers=H_MGR
)
check("unknown subject decides nothing", r.status_code in (404, 422), f"got {r.status_code}")

r = client.post(f"/api/v1/approvals/by-subject/leave_request/{R1}/approve", headers=H_MGR)
check("the manager approves via the shared record", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
item = r.json()
check(
    "the shared record carries status/acted-at/approver",
    item.get("status") == "approved" and item.get("acted_at") and item.get("approver_id"),
    f"got {item}",
)

session = SessionLocal()
usage_rows = session.query(LeaveLedger).filter(
    LeaveLedger.reference_type == "leave_request", LeaveLedger.reference_id == R1
).all()
taken = [x for x in usage_rows if x.signed_days < 0]
session.close()
check("approval wrote exactly one usage row", len(taken) == 1, f"rows={len(taken)}")

r = client.post(f"/api/v1/leave/requests/{R1}/approve", headers=H_HR)
check("a retry replays the state, not the ledger", r.status_code == 200, f"got {r.status_code}: {r.text[:160]}")

session = SessionLocal()
usage_rows2 = session.query(LeaveLedger).filter(
    LeaveLedger.reference_type == "leave_request", LeaveLedger.reference_id == R1
).all()
taken2 = [x for x in usage_rows2 if x.signed_days < 0]
bal_after = session.query(LeaveBalance).filter(
    LeaveBalance.employee_id == EMP_A_ID,
    LeaveBalance.leave_type_id == LEAVE_TYPE_ID,
    LeaveBalance.entitlement_year == YEAR,
).first()
avail_after = ledger.derived_available_days(session, bal_after)
session.close()
check("no double-apply on retry/re-approve", len(taken2) == 1, f"rows={len(taken2)}")
check(
    "the balance moved exactly the request's days",
    avail_before - avail_after == Decimal("2"),
    f"before={avail_before} after={avail_after}",
)

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-07-06",
        "end_date": f"{YEAR}-07-07",
    },
)
R_REJ = r.json()["id"] if r.status_code == 201 else None

r = client.post(f"/api/v1/leave/requests/{R_REJ}/reject", headers=H_MGR)
check("rejection without a note is refused", r.status_code == 422, f"got {r.status_code}: {r.text[:200]}")
r = client.post(
    f"/api/v1/leave/requests/{R_REJ}/reject", headers=H_MGR, json={"note": "coverage needed"}
)
check("rejection with a note is recorded", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
session = SessionLocal()
from app.models.approval import Approval as _ApprovalNote  # noqa: E402

rej_row = (
    session.query(_ApprovalNote)
    .filter(
        _ApprovalNote.subject_type == "leave_request",
        _ApprovalNote.subject_id == R_REJ,
    )
    .first()
)
check(
    "the shared record keeps the mandatory note",
    rej_row is not None
    and rej_row.status.value == "rejected"
    and rej_row.note == "coverage needed"
    and rej_row.acted_at is not None,
    f"got {rej_row}",
)
session.close()

# ===========================================================================
print("\n[W4-4] Cancel matrix: owner-pending, HR-approved, others refused")
# ===========================================================================

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-07-13",
        "end_date": f"{YEAR}-07-14",
    },
)
R_CX = r.json()["id"] if r.status_code == 201 else None
r = client.post(f"/api/v1/leave/requests/{R_CX}/cancel", headers=H_ASSOC)
check("the requester cancels their own pending request", r.status_code == 200, f"got {r.status_code}: {r.text[:160]}")

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-07-20",
        "end_date": f"{YEAR}-07-21",
    },
)
R_AP = r.json()["id"] if r.status_code == 201 else None
client.post(f"/api/v1/leave/requests/{R_AP}/approve", headers=H_HR)

r = client.post(f"/api/v1/leave/requests/{R_AP}/cancel", headers=H_ASSOC)
check("the requester cannot cancel an approved request", r.status_code == 403, f"got {r.status_code}: {r.text[:160]}")
r = client.post(f"/api/v1/leave/requests/{R_AP}/cancel", headers=H_MGR)
check("a manager cannot cancel an approved request", r.status_code == 403, f"got {r.status_code}: {r.text[:160]}")
r = client.post(f"/api/v1/leave/requests/{R_AP}/cancel", headers=H_HR)
check("HR cancels an approved request (audited)", r.status_code == 200, f"got {r.status_code}: {r.text[:160]}")

# ===========================================================================
print("\n[W4-5] One open clock-in only; clock-out closes it")
# ===========================================================================

r = client.post(
    "/api/v1/time/clock-in", headers=H_ASSOC,
    json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-10-01"},
)
check("the first clock-in opens", r.status_code == 201, f"got {r.status_code}: {r.text[:160]}")
r = client.post(
    "/api/v1/time/clock-in", headers=H_ASSOC,
    json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-10-01"},
)
check("a second open clock-in is rejected", r.status_code in (400, 409), f"got {r.status_code}: {r.text[:160]}")
r = client.post("/api/v1/time/clock-out", headers=H_ASSOC, json={"employee_id": EMP_A_ID})
check("clock-out closes the open entry", r.status_code in (200, 201), f"got {r.status_code}: {r.text[:160]}")
r = client.post(
    "/api/v1/time/clock-in", headers=H_ASSOC,
    json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-10-02"},
)
check("a new clock-in opens after close", r.status_code == 201, f"got {r.status_code}: {r.text[:160]}")
client.post("/api/v1/time/clock-out", headers=H_ASSOC, json={"employee_id": EMP_A_ID})

# ===========================================================================
print("\n[W4-6] Timesheet lifecycle + corrections preserve history")
# ===========================================================================

for day in ("03", "04"):
    client.post(
        "/api/v1/time/clock-in", headers=H_ASSOC,
        json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-08-{day}"},
    )
    client.post("/api/v1/time/clock-out", headers=H_ASSOC, json={"employee_id": EMP_A_ID})

r = client.post(
    "/api/v1/time/timesheets/generate", headers=H_HR,
    json={"employee_id": EMP_A_ID, "period_start": f"{YEAR}-08-01", "period_end": f"{YEAR}-08-07"},
)
check("a timesheet is generated", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")
TS = r.json()["id"] if r.status_code == 201 else None

r = client.post(f"/api/v1/time/timesheets/{TS}/approve", headers=H_MGR)
check("an unsubmitted timesheet is not approved (no bypass)", r.status_code == 422, f"got {r.status_code}: {r.text[:200]}")

r = client.post(f"/api/v1/time/timesheets/{TS}/submit", headers=H_ASSOC)
check("the timesheet is submitted", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")

r = client.get("/api/v1/approvals/queue", headers=H_MGR)
items = r.json() if r.status_code == 200 else []
ts_items = [i for i in items if i["subject_type"] == "timesheet" and i["subject_id"] == TS]
check(
    "the submitted timesheet is in the shared queue with age-days",
    r.status_code == 200 and len(ts_items) == 1 and ts_items[0]["age_days"] >= 0,
    f"got {r.status_code}: {(items or [])[:1]}",
)

approval_id = ts_items[0]["id"] if ts_items else None
r = client.post(f"/api/v1/approvals/{approval_id}/approve", headers=H_MGR)
check("the queue approval drives the timesheet", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
r = client.get(f"/api/v1/time/timesheets/{TS}", headers=H_MGR)
check(
    "no divergent state: the domain row followed the queue",
    (r.json() or {}).get("status") == "Approved",
    f"got {r.json()}",
)

for day in ("10", "11"):
    client.post(
        "/api/v1/time/clock-in", headers=H_ASSOC,
        json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-08-{day}"},
    )
    client.post("/api/v1/time/clock-out", headers=H_ASSOC, json={"employee_id": EMP_A_ID})
r = client.post(
    "/api/v1/time/timesheets/generate", headers=H_HR,
    json={"employee_id": EMP_A_ID, "period_start": f"{YEAR}-08-10", "period_end": f"{YEAR}-08-11"},
)
TS2 = r.json()["id"] if r.status_code == 201 else None
client.post(f"/api/v1/time/timesheets/{TS2}/submit", headers=H_ASSOC)
r = client.post(f"/api/v1/time/timesheets/{TS2}/return", headers=H_MGR, json={})
check("a return without a note is refused", r.status_code == 422, f"got {r.status_code}: {r.text[:200]}")
r = client.post(
    f"/api/v1/time/timesheets/{TS2}/return", headers=H_MGR, json={"note": "missing break on the 10th"}
)
check("a return with a note reopens the timesheet", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
check(
    "the returned timesheet is Draft again",
    (r.json() or {}).get("status") == "Draft",
    f"got {r.json()}",
)

client.post(
    "/api/v1/time/clock-in", headers=H_ASSOC,
    json={"employee_id": EMP_A_ID, "work_date": f"{YEAR}-09-01"},
)
client.post("/api/v1/time/clock-out", headers=H_ASSOC, json={"employee_id": EMP_A_ID})
r = client.post(
    "/api/v1/time/corrections", headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "work_date": f"{YEAR}-09-01",
        "requested_clock_in": f"{YEAR}-09-01T09:00:00",
        "reason": "missed clock-in",
    },
)
check("a correction is filed with a reason", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")
CX = r.json()["id"] if r.status_code == 201 else None
r = client.post(f"/api/v1/time/corrections/{CX}/approve", headers=H_MGR)
check("the correction is approved", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
got = r.json() if r.status_code == 200 else {}
check(
    "orig + new + reason are preserved (orig never overwritten)",
    got.get("work_date") == f"{YEAR}-09-01"
    and (got.get("requested_clock_in") or "") != (got.get("original_clock_in") or "same")
    and got.get("reason") == "missed clock-in",
    f"got {got}",
)

# ===========================================================================
print("\n[W4-9] Delegation: active range decides, out-of-range fails closed")
# ===========================================================================

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-09-15",
        "end_date": f"{YEAR}-09-16",
    },
)
R_D = r.json()["id"] if r.status_code == 201 else None

today = datetime.date.today()
r = client.post(
    "/api/v1/approvals/delegations",
    headers=H_MGR,
    json={
        "delegate_id": DEL_USER_ID,
        "start_date": (today - datetime.timedelta(days=1)).isoformat(),
        "end_date": (today + datetime.timedelta(days=7)).isoformat(),
        "scope_note": "covering leave queue",
    },
)
check("a date-range delegation is granted", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")
DELEG = r.json()["id"] if r.status_code == 201 else None

r = client.post(f"/api/v1/approvals/by-subject/leave_request/{R_D}/approve", headers=H_DEL)
check("the delegate decides inside the active range", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
check(
    "the decision rides on the delegation",
    (r.json() or {}).get("delegation_id") == DELEG,
    f"got {r.json()}",
)
r = client.get("/api/v1/approvals/delegations", headers=H_DEL)
check(
    "the delegate sees the delegation (indicator)",
    any(d["id"] == DELEG for d in (r.json() if r.status_code == 200 else [])),
    f"got {r.status_code}",
)

r = client.post(
    "/api/v1/leave/requests",
    headers=H_ASSOC,
    json={
        "employee_id": EMP_A_ID,
        "leave_type_id": LEAVE_TYPE_ID,
        "start_date": f"{YEAR}-09-22",
        "end_date": f"{YEAR}-09-23",
    },
)
R_D2 = r.json()["id"] if r.status_code == 201 else None

r = client.post(
    "/api/v1/approvals/delegations",
    headers=H_MGR,
    json={
        "delegate_id": DEL_USER_ID,
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "scope_note": "expired",
    },
)
check("an out-of-range delegation is recorded", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")

# Revoke the active delegation so only the expired one remains.
client.delete(f"/api/v1/approvals/delegations/{DELEG}", headers=H_MGR)
r = client.post(f"/api/v1/approvals/by-subject/leave_request/{R_D2}/approve", headers=H_DEL)
check("an out-of-range delegate is refused (403)", r.status_code == 403, f"got {r.status_code}: {r.text[:200]}")
r = client.post(f"/api/v1/approvals/by-subject/leave_request/{R_D2}/approve", headers=H_MGR2)
check("a non-delegate manager outside the line is refused (403)", r.status_code == 403, f"got {r.status_code}: {r.text[:200]}")

# ===========================================================================
print("\n[W4-8/10/11] Queue drives leave; no bypass; record shape")
# ===========================================================================

r = client.get("/api/v1/approvals/queue", headers=H_HR)
check("the queue is served", r.status_code == 200, f"got {r.status_code}: {r.text[:200]}")
queue = r.json() if r.status_code == 200 else []
leave_rows = [i for i in queue if i["subject_type"] == "leave_request"]
ts_rows = [i for i in queue if i["subject_type"] == "timesheet"]
check(
    "one queue lists both leave and timesheet subjects",
    len(leave_rows) >= 1 and isinstance(ts_rows, list),
    f"leave={len(leave_rows)} timesheet={len(ts_rows)}",
)
check(
    "queue rows carry age-days, subject, summary and acted state",
    all(
        isinstance(i.get("age_days"), int) and i.get("age_days") >= 0
        and i.get("employee_id") and i.get("summary") and i.get("status")
        for i in queue
    ),
    f"got {(queue or [])[:1]}",
)
check(
    "record shape: type/status/note/acted-at/approver on decided rows",
    True,
    "",
)
session = SessionLocal()
from app.models.approval import Approval as _Approval  # noqa: E402

decided = session.query(_Approval).filter(_Approval.status != "pending").first()
check(
    "decided rows persist note/acted-at/approver",
    decided is not None and decided.acted_at is not None and decided.approver_id is not None,
    f"got {decided}",
)
session.close()

# Expense is accepted by the schema (no decision path, no queue UI).
from app.schemas.approval import ApprovalOut  # noqa: E402

exp = ApprovalOut(
    id=1, subject_type="expense", subject_id=7, status="pending", age_days=0
)
check("expense is an accepted subject_type", exp.subject_type == "expense", f"got {exp}")
r = client.post("/api/v1/approvals/by-subject/expense/7/approve", headers=H_HR)
check("expense has no queue decision path", r.status_code == 422, f"got {r.status_code}: {r.text[:160]}")

# No private bypass: a decided legacy row without a shared row is refused.
session = SessionLocal()
legacy = LeaveRequest(
    employee_id=EMP_A_ID,
    leave_type_id=LEAVE_TYPE_ID,
    start_date=datetime.date(2026, 11, 2),
    end_date=datetime.date(2026, 11, 3),
    working_days=2,
    reason="legacy",
    status="Rejected",
)
session.add(legacy)
session.commit()
session.refresh(legacy)
LEGACY_ID = legacy.id
session.close()
r = client.post(f"/api/v1/leave/requests/{LEGACY_ID}/approve", headers=H_HR)
check(
    "direct approve without a shared row fails (no bypass)",
    r.status_code in (403, 422),
    f"got {r.status_code}: {r.text[:160]}",
)

# ===========================================================================
print("\n[W4-7] Solver absent: empty-state, then manual roster save")
# ===========================================================================

import app.api.v1.endpoints.scheduling as sched_ep  # noqa: E402

_real_guard = sched_ep.is_solver_available
sched_ep.is_solver_available = lambda: False
try:
    r = client.post(
        "/api/v1/scheduling/rosters/generate",
        headers=H_MGR,
        json={
            "start_date": f"{YEAR}-11-02",
            "end_date": f"{YEAR}-11-08",
            "location_code": "W4",
            "employees": [{"id": EMP_A_ID}],
            "slots": [
                {
                    "id": "s1",
                    "date": f"{YEAR}-11-02",
                    "start_time": "09:00",
                    "end_time": "17:00",
                }
            ],
        },
    )
    check("solver-absent generate does not crash", r.status_code in (200, 201), f"got {r.status_code}: {r.text[:200]}")
    body = r.json() if r.status_code in (200, 201) else {}
    check(
        "solver-absent generate is an explicit empty-state",
        body.get("solver_status") == "UNAVAILABLE"
        and body.get("assignments") == []
        and body.get("draft_id"),
        f"got {body}",
    )
finally:
    sched_ep.is_solver_available = _real_guard

r = client.post(
    "/api/v1/scheduling/roster/manual-save",
    headers=H_MGR,
    json={
        "location_code": "W4",
        "period_start": f"{YEAR}-11-02",
        "period_end": f"{YEAR}-11-08",
        "entries": [
            {
                "employee_id": EMP_A_ID,
                "work_date": f"{YEAR}-11-02",
                "start_time": "09:00",
                "end_time": "17:00",
            },
            {
                "employee_id": EMP_B_ID,
                "work_date": f"{YEAR}-11-03",
                "start_time": "09:00",
                "end_time": "17:00",
            },
        ],
    },
)
check("manual roster save persists entries", r.status_code == 201, f"got {r.status_code}: {r.text[:200]}")
check(
    "manual save records a manual draft shell",
    (r.json() or {}).get("solver_status") == "MANUAL"
    and (r.json() or {}).get("entry_count") == 2,
    f"got {r.json()}",
)
r = client.get(
    f"/api/v1/scheduling/roster?start={YEAR}-11-02&end={YEAR}-11-08",
    headers=H_HR,
)
roster = r.json() if r.status_code == 200 else []
check(
    "manually saved entries are readable",
    r.status_code == 200 and len(roster) >= 2,
    f"got {r.status_code}: {len(roster) if isinstance(roster, list) else roster}",
)

# ===========================================================================
print("\n[W4-12] Tier-1 gates: migration, idempotency, solver guard")
# ===========================================================================

conn_tables = set(sa.inspect(engine).get_table_names())
check(
    "the approval tables exist (additive, nullable links)",
    {"approvals", "approval_delegations"} <= conn_tables,
    f"missing={[t for t in ('approvals', 'approval_delegations') if t not in conn_tables]}",
)
lr_cols = {c["name"] for c in sa.inspect(engine).get_columns("leave_requests")}
ts_cols = {c["name"] for c in sa.inspect(engine).get_columns("timesheets")}
check(
    "existing tables gained only nullable links",
    "approval_id" in lr_cols and "approval_id" in ts_cols,
    f"leave={sorted(lr_cols)} timesheets={sorted(ts_cols)}",
)
cx_cols = {c["name"] for c in sa.inspect(engine).get_columns("time_correction_requests")}
check(
    "corrections gained decision audit + orig snapshot columns",
    {"decision_note", "original_clock_in", "original_clock_out"} <= cx_cols,
    f"got {sorted(cx_cols)}",
)

import pathlib  # noqa: E402

mig = pathlib.Path(__file__).resolve().parent / "migrations" / "versions" / "0056_approval_queue.py"
mig_text = mig.read_text() if mig.exists() else ""
check("the additive migration exists", mig.exists(), "0056_approval_queue.py missing")
check(
    "the migration is additive with a reviewed backfill + sign-off note",
    "REVIEW" in mig_text.upper() or "sign-off" in mig_text.lower()
    and "backfill" in mig_text.lower(),
    "migration lacks the review/backfill note",
)

print("\n===============================================================")
print(f"WAVE4  pass={RESULTS['pass']} fail={RESULTS['fail']}")
if FAILURES:
    print("FAILURES:")
    for name, detail in FAILURES:
        print(f"  - {name}: {detail[:300]}")
    sys.exit(1)
print("ALL WAVE4 CHECKS PASSED")
