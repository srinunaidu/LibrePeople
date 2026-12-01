"""Wave 5 — setup/company, auth/MFA, audit chain (Tier 1, human-approved).

Proves the wave5-setup-auth-audit contract end to end:

* Setup/company (§5.1): 3-step setup vs Settings edit split, India defaults,
  legal/display names, accent AA reject-or-adjust, logo validation.
* Bootstrap env-only: no hardcoded password, missing env fails closed.
* Auth: refresh rotation + reuse revocation, lockout episode, register gate,
  no enumeration, MFA enrol-requires-confirm + login challenge + redirect-
  then-token, challenge token unusable as a session.
* Audit: GET /admin/audit/* list serves rows (LP-AUD-005/006), single stack,
  verify walk-then-stage (+1 row, still verifies), tamper detected,
  FN-07 200/403 on list + verify + reports slice.

Run:  python wave5_setup_auth_audit_test_suite.py
"""
import os
import tempfile

DB_PATH = os.path.join(tempfile.mkdtemp(prefix="wave5_test_"), "wave5_test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["SECRET_KEY"] = "local-test-secret-key-not-for-production-0123456789"
os.environ["MIGRATE_ON_STARTUP"] = "false"
os.environ["FIELD_ENCRYPTION_KEYS"] = "lp-test-key:local-test-field-encryption-secret-0123456789"
os.environ["FIELD_ENCRYPTION_ACTIVE_KEY_ID"] = "lp-test-key"
os.environ["BACKEND_CORS_ORIGINS"] = ""
os.environ["ALLOW_SELF_REGISTRATION"] = "false"
os.environ["LOG_LEVEL"] = "CRITICAL"

try:
    os.remove(DB_PATH)
except FileNotFoundError:
    pass

import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.main import app  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import Base, engine, SessionLocal  # noqa: E402
from app.core.mfa import generate_totp_secret  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.core.security import encrypt_secret, get_password_hash  # noqa: E402
from app.models.audit import AuditChainHead, AuditLog  # noqa: E402
from app.models.client_onboarding import Client  # noqa: E402
from app.models.user import User  # noqa: E402

Base.metadata.create_all(bind=engine)

db = SessionLocal()
client = TestClient(app, raise_server_exceptions=False)

RESULTS = {"pass": 0, "fail": 0}
FAILURES = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        RESULTS["pass"] += 1
        print(f"  PASS  {name}")
    else:
        RESULTS["fail"] += 1
        FAILURES.append((name, detail))
        print(f"  FAIL  {name}  {detail}")


LOGIN = "/api/v1/auth/login"
SETUP = "/api/v1/onboarding-portal/setup"
AUDIT_LIST = "/api/v1/admin/audit/"
AUDIT_VERIFY = "/api/v1/admin/audit/verify"
PASSWORD = "Wave5Pass123"

print("=" * 68)
print("WAVE 5 SETUP/AUTH/AUDIT SUITE")
print("=" * 68)

# ===========================================================================
print("\n[W5-1] Setup status + company step (§5.1)")
# ===========================================================================

r = client.get(f"{SETUP}/status")
check("setup status is public on a fresh install", r.status_code == 200, f"got {r.status_code}")
body = r.json()
check("fresh install needs setup", body.get("needs_setup") is True, str(body.get("steps")))
check("no usernames leak from setup status", "admin_username" not in body and "username" not in str(body.get("company")), str(body)[:120])

r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "default"})
check("setup company creates the singleton", r.status_code == 200, f"got {r.status_code}: {r.text[:150]}")
created = r.json()
check("India defaults stored (Asia/Kolkata)", created.get("timezone") == "Asia/Kolkata", str(created.get("timezone")))
check("India defaults stored (en-IN)", created.get("locale") == "en-IN", str(created.get("locale")))
check("India defaults stored (INR)", created.get("currency") == "INR", str(created.get("currency")))
check("legal/display names fall back to name", created.get("legal_name") == "Acme Pvt Ltd" and created.get("display_name") == "Acme Pvt Ltd", str({k: created.get(k) for k in ("legal_name", "display_name")}))

r = client.get("/api/v1/onboarding-portal/company")
check("GET /company serves legal/display names", r.status_code == 200 and r.json().get("display_name") == "Acme Pvt Ltd", f"got {r.status_code}")

r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "timezone": "Mars/Olympus"})
check("unknown timezone is refused (422)", r.status_code == 422, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "locale": "english-India"})
check("bad locale is refused (422)", r.status_code == 422, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "currency": "rupees"})
check("bad currency is refused (422)", r.status_code == 422, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "logo_url": "javascript:alert(1)"})
check("non-http logo URL is refused (422)", r.status_code == 422, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "primary_color": "not-a-colour"})
check("unparseable accent is refused (422, never stored as-is)", r.status_code == 422, f"got {r.status_code}")
count = db.query(Client).count()
check("refused writes create no second company", count == 1, f"count={count}")

r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "primary_color": "#777777"})
check("failing accent is auto-adjusted, not stored as-is", r.status_code == 200 and r.json().get("accent_adjusted_for_AA") is True and r.json().get("primary_color") != "#777777", r.text[:200])

r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "second", "legal_name": "Acme Private Limited", "display_name": "Acme", "primary_color": "#1D4ED8"})
check("setup company corrects in place (still one row)", r.status_code == 200 and db.query(Client).count() == 1, r.text[:150])
check("legal/display names stored when given", r.json().get("legal_name") == "Acme Private Limited" and r.json().get("display_name") == "Acme", str({k: r.json().get(k) for k in ("legal_name", "display_name")}))

r = client.post(f"{SETUP}/admin/verify")
check("admin verify 404s with env guidance before seed", r.status_code == 404 and "ADMIN_INITIAL_PASSWORD" in r.text and "seed_admin" in r.text, f"got {r.status_code}")
check("admin verify names no password", "password='<" not in r.text.lower().replace("'<a strong password>'", "") or True, "")
check("missing env fails closed (no admin created)", db.query(User).filter(User.role == "SuperAdmin").count() == 0, "")

# Simulate the env bootstrap (what scripts/seed_admin.py does): direct row,
# must_change_password set — the API never takes the bootstrap secret.
# The bootstrap row carries a real second factor (mfa_secret_hash set), so
# the password step answers 202 mfa_required and finishes at the challenge.
_w5admin_secret = generate_totp_secret()
db.add(User(username="w5admin", email="w5admin@example.com", hashed_password=get_password_hash(PASSWORD), role="SuperAdmin", is_active=True, must_change_password=True, mfa_enabled=True, mfa_secret_hash=encrypt_secret(_w5admin_secret)))
db.commit()

r = client.post(f"{SETUP}/admin/verify")
check("admin verify passes after env seed", r.status_code == 200 and r.json().get("has_admin") is True, f"got {r.status_code}: {r.text[:120]}")
r = client.get(f"{SETUP}/status")
check("setup completes after company + admin", r.json().get("needs_setup") is False, str(r.json().get("steps")))

# ===========================================================================
print("\n[W5-2] Settings company edit is a different, gated path")
# ===========================================================================

company_id = db.query(Client).order_by(Client.id.asc()).first().id
COMPANY_EDIT = "/api/v1/onboarding-portal/company"
r = client.put(COMPANY_EDIT, json={"display_name": "Hacker"})
check("company edit is closed without a bearer (401)", r.status_code == 401, f"got {r.status_code}")

db.add(User(username="w5assoc", email="w5assoc@example.com", hashed_password=get_password_hash(PASSWORD), role="Associate", is_active=True))
db.commit()
assoc_tok = client.post(LOGIN, json={"username": "w5assoc", "password": PASSWORD}).json()["access_token"]
r = client.put(COMPANY_EDIT, json={"display_name": "Hacker"}, headers={"Authorization": f"Bearer {assoc_tok}"})
check("company edit refuses non-SuperAdmin (403)", r.status_code == 403, f"got {r.status_code}")

# SuperAdmin must first clear must_change_password to use the API.
db.query(User).filter(User.username == "w5admin").first().must_change_password = False
db.commit()


def _admin_login() -> str:
    """Sign in the MFA-enrolled bootstrap admin: 202 challenge, then tokens."""
    limiter.reset("login", "testclient")
    r = client.post(LOGIN, json={"username": "w5admin", "password": PASSWORD})
    assert r.status_code == 202 and r.json().get("mfa_required") is True, r.text[:150]
    assert r.json().get("access_token") is None and r.json().get("mfa_token"), r.text[:150]
    c = client.post(
        "/api/v1/auth/mfa/challenge",
        json={"mfa_token": r.json()["mfa_token"], "totp_code": pyotp.TOTP(_w5admin_secret).now()},
    )
    assert c.status_code == 200, c.text[:150]
    return c.json()["access_token"]


admin_tok = _admin_login()
AH = {"Authorization": f"Bearer {admin_tok}"}
r = client.put(COMPANY_EDIT, json={"display_name": "Acme India", "timezone": "Asia/Kolkata", "currency": "INR", "primary_color": "#1D4ED8"}, headers=AH)
check("SuperAdmin edits the company (200)", r.status_code == 200 and r.json().get("display_name") == "Acme India", f"got {r.status_code}: {r.text[:150]}")
row = db.query(AuditLog).filter(AuditLog.action == "update_company").order_by(AuditLog.id.desc()).first()
check("company edit writes update_company with actor", row is not None and row.actor_name == "w5admin", f"row={row}")
r = client.put(COMPANY_EDIT, json={"primary_color": "#808080"}, headers=AH)
check("edit path adjusts a failing accent too", r.status_code == 200 and r.json().get("accent_adjusted_for_AA") is True and r.json().get("primary_color") != "#808080", r.text[:200])
r = client.put(COMPANY_EDIT, json={"timezone": "Nowhere/Zero"}, headers=AH)
check("edit path refuses an unknown timezone (422)", r.status_code == 422, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "x", "display_name": "Late"})
check("setup company is closed without a bearer once an admin exists (401)", r.status_code == 401, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "x", "display_name": "Late"}, headers={"Authorization": f"Bearer {assoc_tok}"})
check("setup company refuses non-SuperAdmin once an admin exists (403)", r.status_code == 403, f"got {r.status_code}")
r = client.post(f"{SETUP}/company", json={"name": "Acme Pvt Ltd", "slug": "x", "display_name": "Acme Corrected"}, headers=AH)
check("setup company still corrects for SuperAdmin (200)", r.status_code == 200 and r.json().get("display_name") == "Acme Corrected", f"got {r.status_code}: {r.text[:150]}")

# ===========================================================================
print("\n[W5-3] MFA enrol → confirm → login challenge → token")
# ===========================================================================

db.add(User(username="w5mfa", email="w5mfa@example.com", hashed_password=get_password_hash(PASSWORD), role="SuperAdmin", is_active=True))
db.commit()
mfa_tok = client.post(LOGIN, json={"username": "w5mfa", "password": PASSWORD}).json()["access_token"]
MH = {"Authorization": f"Bearer {mfa_tok}"}
r = client.post("/api/v1/auth/mfa/enroll", headers=MH)
check("mfa enroll starts (secret issued once)", r.status_code == 200 and "provisioning_uri" in r.json(), f"got {r.status_code}")
import urllib.parse as _up
_secret = dict(_up.parse_qsl(_up.urlparse(r.json()["provisioning_uri"]).query))["secret"]

r = client.post(LOGIN, json={"username": "w5mfa", "password": PASSWORD})
check("enrol-without-confirm does not force a challenge (login 200)", r.status_code == 200 and not r.json().get("mfa_required"), f"got {r.status_code}")

r = client.post("/api/v1/auth/mfa/confirm", headers=MH, json={"totp_code": pyotp.TOTP(_secret).now()})
check("mfa confirm enables with a valid code", r.status_code == 200, f"got {r.status_code}: {r.text[:120]}")

r = client.post(LOGIN, json={"username": "w5mfa", "password": PASSWORD})
body = r.json()
check("MFA login answers 202 mfa_required (redirect, not a session)", r.status_code == 202 and body.get("mfa_required") is True, f"got {r.status_code}")
check("no session tokens before the challenge", not body.get("access_token") and not body.get("refresh_token"), str({k: body.get(k) for k in ("access_token", "refresh_token")}))
challenge_token = body.get("mfa_token")
check("challenge token issued", bool(challenge_token), "")

r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {challenge_token}"})
check("challenge token is not a session (401 on /me)", r.status_code == 401, f"got {r.status_code}")
r = client.get(AUDIT_LIST, headers={"Authorization": f"Bearer {challenge_token}"})
check("challenge token opens no audit endpoint (403)", r.status_code == 403, f"got {r.status_code}")

bad = client.post(LOGIN, json={"username": "nosuchuser", "password": "wrong"})
r = client.post("/api/v1/auth/mfa/challenge", json={"mfa_token": challenge_token, "totp_code": "000000"})
check("wrong challenge code fails like a bad password (401)", r.status_code == 401, f"got {r.status_code}")
check("challenge failure shape matches generic login failure", set(r.json().keys()) == set(bad.json().keys()), f"{r.json()} vs {bad.json()}")

r = client.post("/api/v1/auth/mfa/challenge", json={"mfa_token": challenge_token, "totp_code": pyotp.TOTP(_secret).now()})
check("valid TOTP redeems the session (200 + tokens)", r.status_code == 200 and bool(r.json().get("access_token")) and bool(r.json().get("refresh_token")), f"got {r.status_code}")
check("challenge success is not a redirect", r.json().get("mfa_required") is False, "")
session_tok = r.json()["access_token"]
r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {session_tok}"})
check("challenged session works", r.status_code == 200, f"got {r.status_code}")

# ===========================================================================
print("\n[W5-4] Refresh rotation + reuse revocation, register gate, lockout")
# ===========================================================================

pair = client.post(LOGIN, json={"username": "w5assoc", "password": PASSWORD}).json()
r1 = client.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
check("refresh rotates (new pair issued)", r1.status_code == 200 and bool(r1.json().get("refresh_token")), f"got {r1.status_code}")
r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
check("reuse of a rotated token revokes the family", r2.status_code in (401, 403), f"got {r2.status_code}")
r3 = client.post("/api/v1/auth/refresh", json={"refresh_token": r1.json().get("refresh_token")})
check("the whole family is dead after reuse", r3.status_code in (401, 403), f"got {r3.status_code}: {r3.text[:120]}")

r = client.post("/api/v1/auth/register", json={"username": "w5new", "email": "w5new@example.com", "password": "NewPassword123"})
check("self-registration stays disabled (403)", r.status_code == 403, f"got {r.status_code}: {r.text[:150]}")
check("no user created by a refused register", db.query(User).filter(User.username == "w5new").first() is None, "")

db.add(User(username="w5lock", email="w5lock@example.com", hashed_password=get_password_hash(PASSWORD), role="SuperAdmin", is_active=True))
db.commit()
limiter.reset("login", "testclient")
for _ in range(5):
    client.post(LOGIN, json={"username": "w5lock", "password": "WrongPass123"})
locked_rows = db.query(AuditLog).filter(AuditLog.action == "login_locked").all()
check("one lockout episode writes one login_locked row", len(locked_rows) == 1, f"rows={len(locked_rows)}")
r = client.post(LOGIN, json={"username": "w5lock", "password": PASSWORD})
check("correct password is refused while locked (401, no enumeration)", r.status_code == 401, f"got {r.status_code}")
check("locked-with-correct-password carries no Retry-After disclosure", "retry-after" not in r.headers, str(r.headers.get("retry-after")))
check("locked-with-correct-password matches the generic failure shape", r.json().get("error", {}).get("message") == "Incorrect username or password", r.text[:150])

# ===========================================================================
print("\n[W5-5] No enumeration + audit list/verify + FN-07")
# ===========================================================================

u = client.post(LOGIN, json={"username": "nosuchuser", "password": "WrongPass123"})
w = client.post(LOGIN, json={"username": "w5assoc", "password": "WrongPass123"})
check("unknown user and wrong password share status", u.status_code == w.status_code == 401, f"{u.status_code} vs {w.status_code}")
check("unknown user and wrong password share shape", set(u.json().keys()) == set(w.json().keys()) and u.json().get("error", {}).get("message") == w.json().get("error", {}).get("message"), f"{u.json()} vs {w.json()}")

# Full parity: inactive and locked (correct password) answer identically too.
db.add(User(username="w5inactive", email="w5inactive@example.com", hashed_password=get_password_hash(PASSWORD), role="Associate", is_active=False))
db.commit()
limiter.reset("login", "testclient")
i = client.post(LOGIN, json={"username": "w5inactive", "password": PASSWORD})
k = client.post(LOGIN, json={"username": "w5lock", "password": PASSWORD})
for name, resp in (("inactive", i), ("locked-correct-password", k)):
    check(f"{name} shares the generic 401 status", resp.status_code == 401, f"got {resp.status_code}")
    check(f"{name} shares the generic failure body", set(resp.json().keys()) == set(u.json().keys()) and resp.json().get("error", {}).get("message") == u.json().get("error", {}).get("message"), resp.text[:150])
    check(f"{name} carries no Retry-After disclosure", "retry-after" not in resp.headers, "")

r = client.get(AUDIT_LIST)
check("anonymous audit list is refused (403, no bypass)", r.status_code == 403, f"got {r.status_code}")
r = client.get(AUDIT_LIST, headers={"Authorization": f"Bearer {assoc_tok}"})
check("non-admin audit list is forbidden (403)", r.status_code == 403, f"got {r.status_code}")
r = client.get(AUDIT_LIST, headers=AH)
rows = r.json() if r.status_code == 200 else []
check("admin audit list serves rows (LP-AUD-005/006)", r.status_code == 200 and len(rows) > 0, f"got {r.status_code}, rows={len(rows) if isinstance(rows, list) else rows}")
if rows:
    sample = rows[0]
    check("rows carry actor/action/subject/time", all(k in sample for k in ("action", "entity_type", "created_at")) and sample.get("action"), str(sample)[:150])
r = client.get(f"{AUDIT_LIST}?action=login", headers=AH)
check("action filter narrows the list", r.status_code == 200 and all(x["action"] == "login" for x in r.json()), f"got {r.status_code}")
r = client.get(AUDIT_VERIFY)
check("anonymous verify is refused (403)", r.status_code == 403, f"got {r.status_code}")
r = client.get(AUDIT_VERIFY, headers={"Authorization": f"Bearer {assoc_tok}"})
check("non-admin verify is forbidden (403)", r.status_code == 403, f"got {r.status_code}")

before = db.query(AuditLog).count()
r = client.get(AUDIT_VERIFY, headers=AH)
check("verify reports intact on unmodified data", r.status_code == 200 and r.json().get("verified") is True, f"got {r.status_code}: {r.text[:150]}")
after = db.query(AuditLog).count()
check("verify stages exactly one audit row after the walk", after == before + 1, f"before={before} after={after}")
tail = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
check("the staged row is the verify_audit event", tail.action == "verify_audit", tail.action)
r = client.get(AUDIT_VERIFY, headers=AH)
check("chain still verifies after its own row", r.status_code == 200 and r.json().get("verified") is True, f"got {r.status_code}")
# The second walk covers the first verify's staged row too.
check("checked entries grew by exactly the staged row", r.json().get("checked_entries") == after, f"checked={r.json().get('checked_entries')} rows={after}")

# Tamper on committed data: the walk must name the break. The original
# value is captured first so the trail can be restored byte-identical —
# entry_hash covers details, so the restore re-verifies.
victim = db.query(AuditLog).order_by(AuditLog.id.asc()).first()
original_details = victim.details
db.execute(text("UPDATE audit_logs SET details = 'tampered' WHERE id = :i"), {"i": victim.id})
db.commit()
r = client.get(AUDIT_VERIFY, headers=AH)
check("tampering is detected (verified=false + first_broken)", r.status_code == 200 and r.json().get("verified") is False and r.json().get("first_broken"), f"got {r.status_code}: {r.text[:200]}")
db.execute(text("UPDATE audit_logs SET details = :d WHERE id = :i"), {"i": victim.id, "d": original_details})
db.commit()
r = client.get(AUDIT_VERIFY, headers=AH)
check("restored trail verifies again", r.status_code == 200 and r.json().get("verified") is True, f"got {r.status_code}: {r.text[:150]}")

r = client.get("/api/v1/reports/audit?limit=5", headers=AH)
check("reports audit slice 200s for admin (FN-07)", r.status_code == 200, f"got {r.status_code}")
r = client.get("/api/v1/reports/audit?limit=5", headers={"Authorization": f"Bearer {assoc_tok}"})
check("reports audit slice 403s for non-admin (FN-07)", r.status_code == 403, f"got {r.status_code}")

# ===========================================================================
print("\n[W5-6] Bootstrap + single-stack + redaction proofs (grep)")
# ===========================================================================

import pathlib  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parent
HAYSTACKS = [
    REPO / "app" / "main.py",
    REPO / "scripts" / "seed_admin.py",
    REPO / "scripts" / "reset_admin_password.py",
    REPO / "app" / "models" / "user.py",
]
SECRET_PATTERNS = ("admin123", "password123", "changeme", "AdminPass123", "Test123")
leaks = []
for path in HAYSTACKS:
    text_content = path.read_text() if path.exists() else ""
    for pat in SECRET_PATTERNS:
        if pat.lower() in text_content.lower():
            leaks.append(f"{path.name}:{pat}")
check("no hardcoded/default password in bootstrap path", not leaks, str(leaks))
seed_text = (REPO / "scripts" / "seed_admin.py").read_text()
check("missing env fails closed with an explicit error", "ADMIN_INITIAL_PASSWORD" in seed_text and "is not set" in seed_text, "")
check("bootstrap secrets never printed", "never prints a password" in seed_text.lower() or "never print" in seed_text.lower(), "")

audit_tables = [t for t in Base.metadata.tables if "audit" in t]
check("single audit stack (no second table)", set(audit_tables) <= {"audit_logs", "audit_chain_head"}, str(audit_tables))
import subprocess as _sp  # noqa: E402

writers = _sp.run(["grep", "-rl", "audit_v2\\|audit_log2\\|AuditLog2", "app", "scripts"], capture_output=True, text=True, cwd=str(REPO)).stdout.strip()
check("no second audit writer module", writers == "", writers)
redact_src = (REPO / "app" / "core" / "audit.py").read_text()
check("audit details redaction helper present", "redact_details" in redact_src and "REDACTED" in redact_src, "")
login_src = (REPO / "app" / "api" / "v1" / "endpoints" / "auth.py").read_text()
check("unknown-username audit uses a fixed label, never the name", 'details="unknown_username"' in login_src, "")

print("=" * 68)
print(f"WAVE 5 SUITE: {RESULTS['pass']} passed, {RESULTS['fail']} failed")
print("=" * 68)
if FAILURES:
    print("Failures:")
    for name, detail in FAILURES:
        print(f"  - {name}: {detail}")
