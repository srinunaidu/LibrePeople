"""Wave 5 reviewer round-2 proofs: no-enumeration, MFA bypass closure, audit 403s.

Proves, against the served API (contract spec/features/wave5-setup-auth-audit):

* security/no-enum — unknown username vs wrong password vs inactive account
  vs locked account (correct password) share one 401 status + body, with no
  Retry-After disclosure; each case still writes its own server-side row;
  one lockout episode writes one login_locked row.
* mfa — an account flagged mfa_enabled without a verifiable secret never
  gets build_token_pair (generic 401 + audit); an enrolled account answers
  202 mfa_required with access/refresh None (challenge-only) and mints
  session tokens only after a valid TOTP at /mfa/challenge.
* admin_audit — anonymous callers get 403 (not 401) on /admin/audit/* list
  and verify; wrong-role gets 403; an authorized admin gets 200.
* chain/lp_phase2 — verify walks then stages exactly one verify_audit row
  (head advances by one, chain still verifies); LP-AUD-005/006: the list
  serves rows when rows exist; tampering is detected with first_broken.
* startup — the served mounts keep auth at /auth and the single audit stack
  at /admin/audit (what the UI calls).

Run:  pytest tests/test_wave5_mfa_audit_chain.py -q   (from backend/)
  or: pytest tests -k "mfa or audit or chain or admin_audit or security or lp_phase2 or startup" -q
"""
import os
import sys
import tempfile
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

DB_DIR = tempfile.mkdtemp(prefix="wave5_fix2_")
DB_PATH = os.path.join(DB_DIR, "wave5_fix2.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["SECRET_KEY"] = "local-test-secret-key-not-for-production-0123456789"
os.environ["MIGRATE_ON_STARTUP"] = "false"
os.environ["BACKEND_CORS_ORIGINS"] = ""
os.environ["ALLOW_SELF_REGISTRATION"] = "false"
os.environ["LOG_LEVEL"] = "CRITICAL"
os.environ["FIELD_ENCRYPTION_KEYS"] = "lp-test-key:local-test-field-encryption-secret-0123456789"
os.environ["FIELD_ENCRYPTION_ACTIVE_KEY_ID"] = "lp-test-key"

import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import Base, engine, SessionLocal  # noqa: E402
from app.core.mfa import generate_totp_secret  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.core.security import (  # noqa: E402
    create_access_token,
    encrypt_secret,
    get_password_hash,
)
from app.main import app  # noqa: E402
from app.models.audit import AuditChainHead, AuditLog  # noqa: E402
from app.models.user import User  # noqa: E402

Base.metadata.create_all(bind=engine)

PASSWORD = "Wave5Fix2Pass123"
LOGIN = "/api/v1/auth/login"
AUDIT_LIST = "/api/v1/admin/audit/"
AUDIT_VERIFY = "/api/v1/admin/audit/verify"
GENERIC_MESSAGE = "Incorrect username or password"
GENERIC_CODE = "unauthenticated"


def _stable_shape(r) -> tuple:
    """The response parts that must not vary between login outcomes.

    The envelope carries a per-request ``request_id`` correlation id, which
    is unique by design; everything else — status, envelope keys, error code
    and message — must be identical or the outcome leaks.
    """
    body = r.json()
    error = body.get("error", {})
    return (
        r.status_code,
        sorted(body.keys()),
        sorted(k for k in error.keys() if k != "request_id"),
        error.get("code"),
        error.get("message"),
    )

_ADMIN_SECRET = generate_totp_secret()


def _seed() -> None:
    db = SessionLocal()
    try:
        def _user(username: str, role: str, **kw) -> None:
            if db.query(User).filter(User.username == username).first() is None:
                kw.setdefault("is_active", True)
                db.add(User(
                    username=username,
                    email=f"{username}@example.com",
                    hashed_password=get_password_hash(PASSWORD),
                    role=role,
                    **kw,
                ))
        _user("w5t_plain", "Associate")
        _user("w5t_inactive", "Associate", is_active=False)
        _user("w5t_lock", "Associate")
        _user("w5t_lock2", "Associate")
        _user("w5t_nosecret", "Associate", mfa_enabled=True)
        _user("w5t_mfa", "SuperAdmin")
        _user("w5t_assoc", "Associate")
        _user(
            "w5t_admin", "SuperAdmin",
            mfa_enabled=True,
            mfa_secret_hash=encrypt_secret(_ADMIN_SECRET),
        )
        db.commit()
    finally:
        db.close()


_seed()
client = TestClient(app, raise_server_exceptions=False)


def _reset_login_budget() -> None:
    limiter.reset("login", "testclient")


def _login(username: str, password: str):
    return client.post(LOGIN, json={"username": username, "password": password})


def _challenge(username: str, password: str, secret: str):
    r = _login(username, password)
    assert r.status_code == 202, f"expected 202 challenge, got {r.status_code}: {r.text[:150]}"
    return client.post(
        "/api/v1/auth/mfa/challenge",
        json={"mfa_token": r.json()["mfa_token"], "totp_code": pyotp.TOTP(secret).now()},
    )


def _admin_headers() -> dict:
    return {"Authorization": f"Bearer {create_access_token(subject='w5t_admin')}"}


def _rows(action: str) -> list:
    db = SessionLocal()
    try:
        return db.query(AuditLog).filter(AuditLog.action == action).all()
    finally:
        db.close()


# ===========================================================================
# security — no user enumeration across all four login outcomes
# ===========================================================================

def test_security_noenum_parity_four_cases_share_status_and_body() -> None:
    _reset_login_budget()
    # Lock w5t_lock first (five wrong passwords = one episode).
    for _ in range(5):
        _login("w5t_lock", "WrongPass123")
    unknown = _login("no-such-user", "WrongPass123")
    wrong = _login("w5t_plain", "WrongPass123")
    inactive = _login("w5t_inactive", PASSWORD)
    locked = _login("w5t_lock", PASSWORD)
    shapes = [_stable_shape(r) for r in (unknown, wrong, inactive, locked)]
    assert [r.status_code for r in (unknown, wrong, inactive, locked)] == [401] * 4
    assert all(s == shapes[0] for s in shapes), shapes
    assert shapes[0][3] == GENERIC_CODE and shapes[0][4] == GENERIC_MESSAGE
    assert all("retry-after" not in r.headers for r in (unknown, wrong, inactive, locked))
    # Server-side only: each case wrote its own audit row.
    assert _rows("login_failed"), "expected login_failed rows"
    assert _rows("login_blocked_inactive"), "expected login_blocked_inactive row"
    assert _rows("login_blocked_locked"), "expected login_blocked_locked row"


def test_security_lockout_episode_writes_one_row_and_stays_generic() -> None:
    _reset_login_budget()
    before = len(_rows("login_locked"))
    for _ in range(5):
        _login("w5t_lock2", "WrongPass123")
    assert len(_rows("login_locked")) == before + 1
    blocked = _login("w5t_lock2", PASSWORD)
    assert blocked.status_code == 401, f"got {blocked.status_code}"
    shape = _stable_shape(blocked)
    assert shape[3] == GENERIC_CODE and shape[4] == GENERIC_MESSAGE, shape
    assert "retry-after" not in blocked.headers
    assert len(_rows("login_blocked_locked")) >= 1


# ===========================================================================
# mfa — secretless flag never mints tokens; enrolled flow is 202-then-tokens
# ===========================================================================

def test_mfa_secretless_flag_gets_no_tokens_and_generic_failure() -> None:
    _reset_login_budget()
    r = _login("w5t_nosecret", PASSWORD)
    assert r.status_code == 401, f"got {r.status_code}: {r.text[:150]}"
    shape = _stable_shape(r)
    assert shape[3] == GENERIC_CODE and shape[4] == GENERIC_MESSAGE, shape
    assert "access_token" not in r.json()
    assert _rows("login_mfa_secret_missing"), "expected login_mfa_secret_missing row"


def _ensure_mfa_enrolled(username: str) -> str:
    """Enrol + confirm `username` through the API if needed; return the secret."""
    import urllib.parse as _up

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        enrolled = bool(user and user.mfa_enabled and user.mfa_secret_hash)
    finally:
        db.close()
    if enrolled:
        return ""
    headers = {"Authorization": f"Bearer {_login(username, PASSWORD).json()['access_token']}"}
    r = client.post("/api/v1/auth/mfa/enroll", headers=headers)
    assert r.status_code == 200, f"enroll failed: {r.status_code}: {r.text[:150]}"
    secret = dict(_up.parse_qsl(_up.urlparse(r.json()["provisioning_uri"]).query))["secret"]
    r = client.post("/api/v1/auth/mfa/confirm", headers=headers, json={"totp_code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200, f"confirm failed: {r.status_code}: {r.text[:150]}"
    return secret


def test_mfa_enrolled_login_is_202_challenge_only_then_tokens() -> None:
    _reset_login_budget()
    _ensure_mfa_enrolled("w5t_mfa")

    r = _login("w5t_mfa", PASSWORD)
    assert r.status_code == 202, f"got {r.status_code}: {r.text[:150]}"
    body = r.json()
    assert body.get("mfa_required") is True
    assert body.get("access_token") is None, "challenge must carry no session token"
    assert body.get("refresh_token") is None, "challenge must carry no refresh token"
    assert body.get("mfa_token"), "challenge-only: mfa_token required"

    bad_token = body["mfa_token"]
    unknown_shape = _stable_shape(_login("no-such-user", "WrongPass123"))
    bad = client.post("/api/v1/auth/mfa/challenge", json={"mfa_token": bad_token, "totp_code": "000000"})
    assert bad.status_code == 401 and _stable_shape(bad) == unknown_shape

    # The fixture secret is readable only via the DB row the enrol API wrote.
    db = SessionLocal()
    try:
        from app.core.security import decrypt_secret as _dec

        live_secret = _dec(db.query(User).filter(User.username == "w5t_mfa").first().mfa_secret_hash)
    finally:
        db.close()
    good = client.post("/api/v1/auth/mfa/challenge", json={"mfa_token": bad_token, "totp_code": pyotp.TOTP(live_secret).now()})
    assert good.status_code == 200, f"got {good.status_code}: {good.text[:150]}"
    assert good.json().get("access_token") and good.json().get("refresh_token")
    assert good.json().get("mfa_required") is False
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {good.json()['access_token']}"}).status_code == 200
    # The challenge token is not a session credential.
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_token}"}).status_code == 401


def test_lp_phase2_mfa_202_shape_access_none_challenge_only() -> None:
    _reset_login_budget()
    _ensure_mfa_enrolled("w5t_mfa")
    r = _login("w5t_mfa", PASSWORD)
    assert r.status_code == 202, f"got {r.status_code}"
    body = r.json()
    assert (body.get("access_token"), body.get("refresh_token"), body.get("mfa_required")) == (None, None, True)
    assert isinstance(body.get("mfa_token"), str) and body["mfa_token"]


# ===========================================================================
# admin_audit — anonymous 403, wrong-role 403, authorized 200
# ===========================================================================

def test_admin_audit_anonymous_callers_get_403_not_401() -> None:
    assert client.get(AUDIT_LIST).status_code == 403
    assert client.get(AUDIT_VERIFY).status_code == 403


def test_admin_audit_wrong_role_gets_403_authorized_gets_200() -> None:
    assoc = {"Authorization": f"Bearer {create_access_token(subject='w5t_assoc')}"}
    assert client.get(AUDIT_LIST, headers=assoc).status_code == 403
    assert client.get(AUDIT_VERIFY, headers=assoc).status_code == 403
    admin = _admin_headers()
    r = client.get(AUDIT_LIST, headers=admin)
    assert r.status_code == 200, f"got {r.status_code}: {r.text[:150]}"
    assert isinstance(r.json(), list)
    r = client.get(AUDIT_VERIFY, headers=admin)
    assert r.status_code == 200 and r.json().get("verified") is True


def test_lp_phase2_audit_list_serves_rows_with_actor_action_subject_time() -> None:
    r = client.get(AUDIT_LIST, headers=_admin_headers())
    assert r.status_code == 200 and len(r.json()) > 0, "LP-AUD-005/006: list must serve rows"
    sample = r.json()[0]
    assert all(k in sample for k in ("action", "entity_type", "created_at")), str(sample)[:150]


# ===========================================================================
# chain — verify walks, then stages exactly one row; tamper is detected
# ===========================================================================

def test_audit_chain_verify_stages_one_row_and_still_verifies() -> None:
    db = SessionLocal()
    try:
        before = db.query(AuditLog).count()
    finally:
        db.close()
    r = client.get(AUDIT_VERIFY, headers=_admin_headers())
    assert r.status_code == 200 and r.json().get("verified") is True
    db = SessionLocal()
    try:
        after = db.query(AuditLog).count()
        tail = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    finally:
        db.close()
    assert after == before + 1, f"before={before} after={after}"
    assert tail.action == "verify_audit"
    r2 = client.get(AUDIT_VERIFY, headers=_admin_headers())
    assert r2.status_code == 200 and r2.json().get("verified") is True
    assert r2.json().get("checked_entries") == after


def test_audit_chain_tamper_detected_and_named() -> None:
    db = SessionLocal()
    try:
        victim = db.query(AuditLog).order_by(AuditLog.id.asc()).first()
        original = victim.details
        vid = victim.id
    finally:
        db.close()
    db = SessionLocal()
    try:
        db.execute(text("UPDATE audit_logs SET details = 'tampered' WHERE id = :i"), {"i": vid})
        db.commit()
    finally:
        db.close()
    r = client.get(AUDIT_VERIFY, headers=_admin_headers())
    assert r.status_code == 200 and r.json().get("verified") is False
    assert r.json().get("first_broken"), "tamper must be named"
    db = SessionLocal()
    try:
        db.execute(text("UPDATE audit_logs SET details = :d WHERE id = :i"), {"i": vid, "d": original})
        db.commit()
    finally:
        db.close()
    assert client.get(AUDIT_VERIFY, headers=_admin_headers()).json().get("verified") is True


# ===========================================================================
# startup — served mounts keep auth at /auth and the single stack at /admin/audit
# ===========================================================================

def test_startup_served_mounts_match_contract_single_stack() -> None:
    paths = sorted(app.openapi()["paths"].keys())
    assert "/api/v1/auth/login" in paths, "auth must mount at /auth"
    assert "/api/v1/admin/audit/" in paths, "audit list must mount at /admin/audit"
    assert "/api/v1/admin/audit/verify" in paths
    assert not any("audit_v2" in p or "audit_log2" in p for p in paths)
    tables = {t for t in Base.metadata.tables if "audit" in t}
    assert tables <= {"audit_logs", "audit_chain_head"}, str(tables)
