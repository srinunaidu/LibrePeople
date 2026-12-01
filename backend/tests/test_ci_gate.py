"""Tier-1 CI gate for wave5-setup-auth-audit (contract test plan).

Run:  CI_GATE=strict pytest backend/tests/test_ci_gate.py -q   (from repo root)

Outside CI_GATE=strict the gate skips: it is a release check, not a unit
test. Under strict it proves the Tier-1 gates that must hold (fail = block
ship): no auth bypass, no enumeration, no second audit stack, no hardcoded
bootstrap secret, and the served mounts the UI calls.
"""
import os
import pathlib
import sys
import tempfile

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("CI_GATE") != "strict",
    reason="Tier-1 gate runs only under CI_GATE=strict",
)

_BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

DB_DIR = tempfile.mkdtemp(prefix="ci_gate_")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_DIR}/ci_gate.db"
os.environ["SECRET_KEY"] = "local-test-secret-key-not-for-production-0123456789"
os.environ["MIGRATE_ON_STARTUP"] = "false"
os.environ["BACKEND_CORS_ORIGINS"] = ""
os.environ["ALLOW_SELF_REGISTRATION"] = "false"
os.environ["LOG_LEVEL"] = "CRITICAL"
os.environ["FIELD_ENCRYPTION_KEYS"] = "lp-test-key:local-test-field-encryption-secret-0123456789"
os.environ["FIELD_ENCRYPTION_ACTIVE_KEY_ID"] = "lp-test-key"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import Base, engine, SessionLocal  # noqa: E402
from app.core.mfa import generate_totp_secret  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.core.security import create_access_token, encrypt_secret, get_password_hash  # noqa: E402
from app.main import app  # noqa: E402
from app.models.audit import AuditLog  # noqa: E402
from app.models.user import User  # noqa: E402

REPO = _BACKEND_ROOT
PASSWORD = "CiGatePass123"
LOGIN = "/api/v1/auth/login"
GENERIC_CODE = "unauthenticated"
GENERIC_MESSAGE = "Incorrect username or password"


def _stable_shape(r) -> tuple:
    body = r.json()
    error = body.get("error", {})
    return (
        r.status_code,
        sorted(body.keys()),
        sorted(k for k in error.keys() if k != "request_id"),
        error.get("code"),
        error.get("message"),
    )

Base.metadata.create_all(bind=engine)

_ADMIN_SECRET = generate_totp_secret()
_db = SessionLocal()
for _username, _role, _kw in [
    ("cig_plain", "Associate", {}),
    ("cig_inactive", "Associate", {"is_active": False}),
    ("cig_lock", "Associate", {}),
    ("cig_nosecret", "Associate", {"mfa_enabled": True}),
    ("cig_admin", "SuperAdmin", {"mfa_enabled": True, "mfa_secret_hash": encrypt_secret(_ADMIN_SECRET)}),
    ("cig_assoc", "Associate", {}),
]:
    if _db.query(User).filter(User.username == _username).first() is None:
        _kw.setdefault("is_active", True)
        _db.add(User(
            username=_username, email=f"{_username}@example.com",
            hashed_password=get_password_hash(PASSWORD), role=_role,
            **_kw,
        ))
_db.commit()
_db.close()

client = TestClient(app, raise_server_exceptions=False)


def _login(username: str, password: str):
    return client.post(LOGIN, json={"username": username, "password": password})


# --- structural gates (no DB needed) ----------------------------------------

def test_ci_gate_startup_no_hardcoded_bootstrap_secret() -> None:
    haystacks = [
        REPO / "app" / "main.py",
        REPO / "scripts" / "seed_admin.py",
        REPO / "scripts" / "reset_admin_password.py",
        REPO / "app" / "models" / "user.py",
    ]
    leaks = [
        f"{p.name}:{pat}"
        for p in haystacks if p.exists()
        for pat in ("admin123", "password123", "changeme", "adminpass123", "test123")
        if pat in p.read_text().lower()
    ]
    assert not leaks, str(leaks)
    seed = (REPO / "scripts" / "seed_admin.py").read_text()
    assert "ADMIN_INITIAL_PASSWORD" in seed and "is not set" in seed


def test_ci_gate_single_audit_stack_only() -> None:
    import subprocess as _sp

    tables = {t for t in Base.metadata.tables if "audit" in t}
    assert tables <= {"audit_logs", "audit_chain_head"}, str(tables)
    writers = _sp.run(
        ["grep", "-rl", r"audit_v2\|audit_log2\|AuditLog2", "app", "scripts"],
        capture_output=True, text=True, cwd=str(REPO),
    ).stdout.strip()
    assert writers == "", writers


def test_ci_gate_startup_served_mounts_match_ui() -> None:
    text = (REPO / "app" / "api" / "v1" / "api.py").read_text()
    assert 'admin_audit.router, prefix="/admin/audit"' in text
    assert 'auth.router, prefix="/auth"' in text
    paths = sorted(app.openapi()["paths"].keys())
    assert "/api/v1/auth/login" in paths
    assert "/api/v1/admin/audit/" in paths
    assert "/api/v1/admin/audit/verify" in paths


# --- live gates ---------------------------------------------------------------

def test_ci_gate_security_login_parity_four_cases() -> None:
    limiter.reset("login", "testclient")
    for _ in range(5):
        _login("cig_lock", "WrongPass123")
    cases = [
        _login("no-such-user", "WrongPass123"),
        _login("cig_plain", "WrongPass123"),
        _login("cig_inactive", PASSWORD),
        _login("cig_lock", PASSWORD),
    ]
    assert [r.status_code for r in cases] == [401] * 4
    shapes = [_stable_shape(r) for r in cases]
    assert all(s == shapes[0] for s in shapes), shapes
    assert shapes[0][3] == GENERIC_CODE and shapes[0][4] == GENERIC_MESSAGE
    assert all("retry-after" not in r.headers for r in cases)


def test_ci_gate_secretless_mfa_flag_gets_no_tokens() -> None:
    limiter.reset("login", "testclient")
    r = _login("cig_nosecret", PASSWORD)
    assert r.status_code == 401
    shape = _stable_shape(r)
    assert shape[3] == GENERIC_CODE and shape[4] == GENERIC_MESSAGE
    assert "access_token" not in r.json()


def test_ci_gate_audit_anonymous_is_403() -> None:
    assert client.get("/api/v1/admin/audit/").status_code == 403
    assert client.get("/api/v1/admin/audit/verify").status_code == 403
    assoc = {"Authorization": f"Bearer {create_access_token(subject='cig_assoc')}"}
    assert client.get("/api/v1/admin/audit/", headers=assoc).status_code == 403
    admin = {"Authorization": f"Bearer {create_access_token(subject='cig_admin')}"}
    assert client.get("/api/v1/admin/audit/", headers=admin).status_code == 200
    before = SessionLocal().query(AuditLog).count()
    r = client.get("/api/v1/admin/audit/verify", headers=admin)
    assert r.status_code == 200 and r.json().get("verified") is True
    assert SessionLocal().query(AuditLog).count() == before + 1
