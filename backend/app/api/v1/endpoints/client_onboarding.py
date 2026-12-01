from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_roles
from app.core.audit import record_audit
from app.core.security import decode_token
from app.core.tenancy import DEFAULT_TENANT_SLUG, tenant_id_for, tenant_matches
from app.crud import crud_client_onboarding as crud
from app.models.client_onboarding import Client, OnboardingStep
from app.models.user import User
from app.schemas.client_onboarding import (
    ClientCreate,
    ClientSettingCreate,
    ClientSettingOut,
    ClientUpdate,
    FeatureFlagOut,
    FeatureFlagUpdate,
    IntegrationCreate,
    IntegrationOut,
    IntegrationUpdate,
    MigrationJobOut,
    MigrationStart,
    OnboardingProgress,
    OnboardingStepCreate,
    OnboardingStepOut,
)

router = APIRouter()


def _scoped_client_or_404(db: Session, client_id: int) -> Any:
    """Load one client, refusing cross-tenant access fail-closed.

    * Unknown id -> 404 (no existence signal beyond the id itself).
    * No resolved tenant -> 401 tenant_unresolvable (never default to a
      real tenant; the legacy ``default`` slug is the only default and it
      is set explicitly by ``resolve_tenant``).
    * Resolved ``default`` tenant -> the legacy global admin view; every
      registry row is visible so existing SuperAdmin tooling keeps working.
    * Any other resolved tenant -> only the row whose ``slug`` matches the
      tenant; anything else -> 403 (fail-closed: the row itself is never
      disclosed, though the 403-vs-404 distinction confirms it exists to a
      caller who is already authorised for the whole registry — every
      endpoint behind this gate is SuperAdmin-only).
    """
    client = crud.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    tenant_id = tenant_id_for(db)
    if tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tenant could not be resolved",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if tenant_id == DEFAULT_TENANT_SLUG:
        return client
    if not tenant_matches(client.slug, tenant_id):
        raise HTTPException(status_code=403, detail="You do not have access to this tenant")
    return client


def _client_or_404(db: Session, client_id: int) -> Any:
    client = crud.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


# --- Single company (single-tenant install) ---------------------------------- #


@router.get("/company", operation_id="onboardingPortalGetCompany")
def get_company(db: Session = Depends(get_db)) -> Any:
    """Return the install's single company (public branding subset).

    Single-tenant installs have exactly one org. This replaces the removed
    per-slug lookup and registry list: the frontend resolves the company id
    and branding from here. Field set mirrors the removed public per-slug lookup
    (plus ``id`` and ``currency``), so no additional exposure.
    Deterministic: the lowest-id Client row is the install's company.
    """
    company = db.query(Client).order_by(Client.id.asc()).first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return _company_out(company)


# --- Setup / company §5.1 ------------------------------------------------------ #
#
# Fresh-install setup runs a 3-step wizard (company → admin → verify) that is
# a different path from the Settings → Company edit flow below:
#
# * ``GET /setup/status`` — public, first-run only in effect. Reports whether
#   the install still needs setup (no company row, or no active SuperAdmin).
#   Post-setup it answers ``needs_setup: false`` with no usernames.
# * ``POST /setup/company`` — creates (or, when an admin already exists,
#   SuperAdmin-only updates) the singleton company with §5.1 validation.
#   When no active SuperAdmin exists yet the call is unauthenticated: there
#   is nobody to authenticate as. The moment an admin exists, the same
#   endpoint requires one.
# * ``POST /setup/admin/verify`` — confirms the env-bootstrapped SuperAdmin
#   exists. It never creates credentials: the bootstrap secret travels only
#   via ``ADMIN_INITIAL_PASSWORD`` (see scripts/seed_admin.py). A missing
#   admin is a 404 that names the env var, never a password.
# * ``PUT /clients/{client_id}`` — the Settings → Company edit flow for an
#   existing tenant (SuperAdmin only), with the same §5.1 validation.
#
# Company validation (§5.1): timezone must be a real IANA zone, locale
# ``ll`` or ``ll-CC``, currency an ISO 4217 code, logo an http(s) URL, and
# the accent colour must meet WCAG AA contrast against a light or a dark
# surface. A failing accent is auto-adjusted toward the nearer pole and the
# adjustment is reported — it is never stored as submitted when it fails.


#: India-first install defaults (§5.1). Applied to fresh rows by the model
#: and schema defaults; reads fall back to the same values in memory.
INDIA_TIMEZONE = "Asia/Kolkata"
INDIA_LOCALE = "en-IN"
INDIA_CURRENCY = "INR"

#: WCAG AA contrast for normal text. An accent that reaches this against
#: white or against near-black stays usable on at least one surface.
ACCENT_AA_MIN_CONTRAST = 4.5

_ACCENT_POLE_LIGHT = (255, 255, 255)
_ACCENT_POLE_DARK = (17, 24, 39)


def _company_out(company: Client) -> dict[str, Any]:
    """The public company shape with §5.1 identity + India fallbacks.

    ``legal_name``/``display_name`` fall back to ``name`` for rows predating
    0057; timezone/locale/currency fall back in memory when unset. Nothing
    is written back: the read path never migrates data.
    """
    return {
        "id": company.id,
        "slug": company.slug,
        "name": company.name,
        "legal_name": company.legal_name or company.name,
        "display_name": company.display_name or company.name,
        "primary_color": company.primary_color,
        "secondary_color": company.secondary_color,
        "logo_url": company.logo_url,
        "timezone": company.timezone or INDIA_TIMEZONE,
        "locale": company.locale or INDIA_LOCALE,
        "currency": company.currency or INDIA_CURRENCY,
        "status": company.status,
    }


def _parse_hex_color(value: str) -> tuple[int, int, int]:
    text = (value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        raise ValueError(f"expected #RRGGBB, got {value!r}")
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        raise ValueError(f"not a hex colour: {value!r}") from None


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _relative_luminance(a), _relative_luminance(b)
    lighter, darker = (la, lb) if la >= lb else (lb, la)
    return (lighter + 0.05) / (darker + 0.05)


def _to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(
        max(0, min(255, int(round(rgb[0])))),
        max(0, min(255, int(round(rgb[1])))),
        max(0, min(255, int(round(rgb[2])))),
    )


def ensure_accent_usable(value: str) -> tuple[str, bool]:
    """Validate an accent colour, auto-adjusting a failing one.

    Returns ``(stored_hex, adjusted)``. A colour that already reaches
    ``ACCENT_AA_MIN_CONTRAST`` against white or near-black is stored as-is.
    A failing colour is mixed toward the nearer pole until it passes; an
    unparseable colour raises ``ValueError`` (the caller answers 422). A
    failing accent is therefore never stored as submitted.
    """
    rgb = _parse_hex_color(value)
    if (
        _contrast_ratio(rgb, _ACCENT_POLE_LIGHT) >= ACCENT_AA_MIN_CONTRAST
        or _contrast_ratio(rgb, _ACCENT_POLE_DARK) >= ACCENT_AA_MIN_CONTRAST
    ):
        return _to_hex(rgb), False
    # Walk toward the pole with the better contrast until AA is reached.
    target = (
        _ACCENT_POLE_LIGHT
        if _contrast_ratio(rgb, _ACCENT_POLE_LIGHT)
        >= _contrast_ratio(rgb, _ACCENT_POLE_DARK)
        else _ACCENT_POLE_DARK
    )
    mixed = rgb
    for step in range(1, 21):
        t = step / 20.0
        mixed = tuple(round(c + (p - c) * t) for c, p in zip(rgb, target))
        if (
            _contrast_ratio(mixed, _ACCENT_POLE_LIGHT) >= ACCENT_AA_MIN_CONTRAST
            or _contrast_ratio(mixed, _ACCENT_POLE_DARK) >= ACCENT_AA_MIN_CONTRAST
        ):
            return _to_hex(mixed), True
    raise ValueError(f"accent {value!r} cannot be adjusted to AA contrast")


def validate_logo_url(value: str | None) -> str | None:
    """Validate a company logo URL. Empty/None means no logo (allowed)."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > 500:
        raise ValueError("logo URL exceeds 500 characters")
    lowered = text.lower()
    if not (lowered.startswith("https://") or lowered.startswith("http://")):
        raise ValueError("logo URL must start with https:// (or http://)")
    return text


def _validate_company_field(field: str, value: Any) -> Any:
    """Validate one §5.1 company field, returning the stored value."""
    import re
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if value is None:
        return None
    if field == "timezone":
        try:
            ZoneInfo(str(value))
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise HTTPException(
                status_code=422, detail=f"Unknown timezone: {value!r}"
            ) from None
        return str(value)
    if field == "locale":
        if not re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", str(value)):
            raise HTTPException(
                status_code=422,
                detail=f"Locale must look like 'en-IN', got {value!r}",
            )
        return str(value)
    if field == "currency":
        if not re.fullmatch(r"[A-Z]{3}", str(value)):
            raise HTTPException(
                status_code=422,
                detail=f"Currency must be an ISO 4217 code like 'INR', got {value!r}",
            )
        return str(value)
    if field in ("primary_color", "accent_color"):
        try:
            stored, _adjusted = ensure_accent_usable(str(value))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        return stored
    if field in ("logo_url", "logo"):
        try:
            return validate_logo_url(str(value))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
    if field in ("legal_name", "display_name", "name"):
        text = str(value).strip()
        if not text:
            raise HTTPException(
                status_code=422, detail=f"{field} must not be blank"
            )
        if len(text) > 200:
            raise HTTPException(
                status_code=422, detail=f"{field} exceeds 200 characters"
            )
        return text
    return value


def _apply_company_validation(payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Validate §5.1 fields in a company payload.

    Returns ``(stored_values, accent_adjusted)``. ``accent_adjusted`` is
    True when the submitted accent failed AA and was moved toward a pole —
    the caller reports it so the UI can show what was stored.
    """
    stored: dict[str, Any] = {}
    adjusted = False
    for field, value in payload.items():
        if value is None:
            continue
        if field in ("primary_color", "accent_color"):
            try:
                hex_value = _parse_hex_color(str(value))
                _ = hex_value
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
            out_key = "primary_color"
            try:
                new_value, was_adjusted = ensure_accent_usable(str(value))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
            stored[out_key] = new_value
            adjusted = adjusted or was_adjusted
        elif field in (
            "timezone",
            "locale",
            "currency",
            "logo_url",
            "logo",
            "legal_name",
            "display_name",
            "name",
        ):
            out_key = "logo_url" if field == "logo" else field
            stored[out_key] = _validate_company_field(field, value)
        else:
            stored[field] = value
    return stored, adjusted


def _setup_open(db: Session) -> bool:
    """True while first-run setup is still allowed (no active SuperAdmin)."""
    return (
        db.query(User)
        .filter(User.role == "SuperAdmin", User.is_active == True)  # noqa: E712
        .first()
        is None
    )


def _setup_actor(request: Request, db: Session) -> User | None:
    """The actor for setup/company writes: None during open first-run.

    While no active SuperAdmin exists there is nobody to authenticate as,
    so the call proceeds unauthenticated and the audit row carries no actor.
    Once an admin exists, the same endpoints require a SuperAdmin bearer.
    """
    if _setup_open(db):
        return None
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in as SuperAdmin to change the company.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(auth.split(" ", 1)[1].strip())
        user = (
            db.query(User).filter(User.username == payload.get("sub")).first()
        )
    except Exception:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or token invalid. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    if user is None or not user.is_active or user.role != "SuperAdmin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a SuperAdmin may change the company.",
        )
    return user


@router.get("/setup/status", operation_id="onboardingPortalGetSetupStatus")
def setup_status(db: Session = Depends(get_db)) -> Any:
    """First-run setup state: which of company → admin → verify is done.

    Public by necessity: a fresh install has no credentials yet, and the
    answer (booleans only, no usernames) lets the setup wizard render step
    1, 2 or 3. Post-setup it answers ``needs_setup: false`` and nothing
    that names an account.
    """
    company = db.query(Client).order_by(Client.id.asc()).first()
    admin = (
        db.query(User)
        .filter(User.role == "SuperAdmin", User.is_active == True)  # noqa: E712
        .order_by(User.id.asc())
        .first()
    )
    company_done = company is not None and bool(company.name)
    admin_done = admin is not None
    return {
        "needs_setup": not (company_done and admin_done),
        "steps": {
            "company": company_done,
            "admin": admin_done,
            # Verify is done when the operator has reviewed both facts;
            # the wizard records nothing extra — the company and admin rows
            # plus their audit entries are the evidence.
            "verify": company_done and admin_done,
        },
        "company": _company_out(company) if company else None,
        "has_admin": admin_done,
    }


@router.post("/setup/company", operation_id="onboardingPortalSetupCompany")
def setup_company(
    payload: ClientCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> Any:
    """Step 1 of first-run setup: create (or correct) the singleton company.

    Open while no active SuperAdmin exists; SuperAdmin-only after that, so
    the step doubles as the correction path before the admin step runs.
    Every write carries §5.1 validation; the row is audited as
    ``setup_company`` in the same transaction.
    """
    actor = _setup_actor(request, db)
    stored, adjusted = _apply_company_validation(
        payload.model_dump(exclude_unset=True)
    )
    # The singleton install has exactly one company: correct it, don't fork.
    company = db.query(Client).order_by(Client.id.asc()).first()
    if company is None:
        if "slug" not in stored:
            stored["slug"] = "default"
        if "name" not in stored:
            raise HTTPException(status_code=422, detail="Company name is required")
        company = Client(**stored)
        db.add(company)
        db.flush()
    else:
        for field, value in stored.items():
            if field == "slug":
                continue
            setattr(company, field, value)
    record_audit(
        db,
        actor,
        "setup_company",
        "Client",
        company.id,
        details=(
            f"name={company.name} timezone={company.timezone} "
            f"locale={company.locale} currency={company.currency}"
            + (" accent_adjusted_for_AA" if adjusted else "")
        ),
    )
    db.commit()
    db.refresh(company)
    out = _company_out(company)
    out["accent_adjusted_for_AA"] = adjusted
    return out


@router.post("/setup/admin/verify", operation_id="onboardingPortalVerifySetupAdmin")
def setup_admin_verify(db: Session = Depends(get_db)) -> Any:
    """Step 2 of first-run setup: confirm the env-bootstrapped admin exists.

    The SuperAdmin is created only via ``ADMIN_INITIAL_PASSWORD`` (see
    ``scripts/seed_admin.py``); this endpoint never accepts or creates a
    credential. A missing admin is a 404 that names the env var so the
    operator knows the one command to run.
    """
    admin = (
        db.query(User)
        .filter(User.role == "SuperAdmin", User.is_active == True)  # noqa: E712
        .order_by(User.id.asc())
        .first()
    )
    if admin is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "No active SuperAdmin yet. Create one with "
                "ADMIN_INITIAL_PASSWORD='<a strong password>' "
                "python -m scripts.seed_admin, then retry."
            ),
        )
    return {
        "has_admin": True,
        "must_change_password": bool(admin.must_change_password),
    }


@router.put("/company", operation_id="onboardingPortalUpdateCompany")
def update_company(
    payload: ClientUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    """Settings → Company edit flow for an existing tenant (SuperAdmin only).

    This is the correction path after setup is complete — a different route
    from ``POST /setup/company`` so the wizard and the settings screen can
    never be confused. The singleton install has exactly one company (the
    lowest-id row), so no id travels in the path and the removed per-id
    registry CRUD stays removed. §5.1 validation applies identically; the
    write is audited as ``update_company`` with the actor in the same
    transaction.
    """
    company = db.query(Client).order_by(Client.id.asc()).first()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    stored, adjusted = _apply_company_validation(
        payload.model_dump(exclude_unset=True)
    )
    for field, value in stored.items():
        if field == "slug":
            continue
        setattr(company, field, value)
    record_audit(
        db,
        current_user,
        "update_company",
        "Client",
        company.id,
        details=(
            f"name={company.name} timezone={company.timezone} "
            f"locale={company.locale} currency={company.currency}"
            + (" accent_adjusted_for_AA" if adjusted else "")
        ),
    )
    db.commit()
    db.refresh(company)
    out = _company_out(company)
    out["accent_adjusted_for_AA"] = adjusted
    return out


# --- Tenant lifecycle: REMOVED (single-tenant install) ------------------------- #
# The client registry CRUD, tenant aliases, and the tenant lifecycle FSM
# were removed. Per-install company settings, feature flags, integrations,
# migrations, and onboarding steps below are unchanged.


# --- Settings --------------------------------------------------------------- #

@router.get("/clients/{client_id}/settings", response_model=list[ClientSettingOut], operation_id="onboardingPortalListOnboardingportalclientssettings")
def list_settings(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    return crud.list_settings(db, client_id)


@router.put("/clients/{client_id}/settings/{key}", response_model=ClientSettingOut, operation_id="onboardingPortalUpdateOnboardingportalclientssettings")
def upsert_setting(
    client_id: int,
    key: str,
    payload: ClientSettingCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    company = _scoped_client_or_404(db, client_id)
    value = payload.value
    # Branding keys share the §5.1 accent/logo rule with the company
    # endpoints: a failing accent is adjusted, never stored as-is, and an
    # invalid logo URL is refused. The settings keys stay the write path the
    # branding screen uses; the singleton Client columns mirror them so the
    # shell (which reads GET /company) actually applies what was saved.
    if key == "brand_primary_hex" and value:
        try:
            stored, _adjusted = ensure_accent_usable(value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        value = stored
        company.primary_color = stored
    elif key == "logo_url" and value:
        try:
            value = validate_logo_url(value)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        company.logo_url = value
    setting = crud.upsert_setting(db, client_id, key, value)
    record_audit(db, current_user, "upsert_setting", "ClientSetting", setting.id, details=key)
    db.commit()
    return setting


# --- Feature flags ---------------------------------------------------------- #

@router.get("/clients/{client_id}/feature-flags", response_model=list[FeatureFlagOut], operation_id="onboardingPortalListOnboardingportalclientsfeatureflags")
def list_flags(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    return crud.list_flags(db, client_id)


@router.put("/clients/{client_id}/feature-flags/{key}", response_model=FeatureFlagOut, operation_id="onboardingPortalUpdateOnboardingportalclientsfeatureflags")
def update_flag(
    client_id: int,
    key: str,
    payload: FeatureFlagUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    flag = crud.upsert_flag(db, client_id, key, payload.enabled, payload.config)
    record_audit(db, current_user, "update_feature_flag", "FeatureFlag", flag.id, details=key)
    db.commit()
    return flag


# --- Integrations ----------------------------------------------------------- #

@router.get("/clients/{client_id}/integrations", response_model=list[IntegrationOut], operation_id="onboardingPortalListOnboardingportalclientsintegrations")
def list_integrations(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    integrations = crud.list_integrations(db, client_id)
    out = []
    for i in integrations:
        data = IntegrationOut.from_orm(i) if False else None
        out.append(
            IntegrationOut(
                id=i.id,
                client_id=i.client_id,
                name=i.name,
                kind=i.kind,
                endpoint=i.endpoint,
                username=i.username,
                status=i.status,
                last_tested_at=i.last_tested_at,
                last_sync_at=i.last_sync_at,
                last_error=i.last_error,
                notes=i.notes,
                has_secret=bool(i.secret),
            )
        )
    return out


@router.post("/clients/{client_id}/integrations", response_model=IntegrationOut, status_code=201, operation_id="onboardingPortalCreateOnboardingportalclientsintegrations")
def create_integration(
    client_id: int,
    payload: IntegrationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    integration = crud.create_integration(db, client_id, payload)
    record_audit(db, current_user, "create_integration", "Integration", integration.id)
    db.commit()
    return IntegrationOut(
        id=integration.id,
        client_id=integration.client_id,
        name=integration.name,
        kind=integration.kind,
        endpoint=integration.endpoint,
        username=integration.username,
        status=integration.status,
        last_tested_at=integration.last_tested_at,
        last_sync_at=integration.last_sync_at,
        last_error=integration.last_error,
        notes=integration.notes,
        has_secret=bool(integration.secret),
    )


@router.put("/clients/{client_id}/integrations/{integration_id}", response_model=IntegrationOut, operation_id="onboardingPortalUpdateOnboardingportalclientsintegrations")
def update_integration(
    client_id: int,
    integration_id: int,
    payload: IntegrationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    integration = crud.get_integration(db, integration_id)
    if not integration or integration.client_id != client_id:
        raise HTTPException(status_code=404, detail="Integration not found")
    integration = crud.update_integration(db, integration, payload)
    record_audit(db, current_user, "update_integration", "Integration", integration.id)
    db.commit()
    return IntegrationOut(
        id=integration.id,
        client_id=integration.client_id,
        name=integration.name,
        kind=integration.kind,
        endpoint=integration.endpoint,
        username=integration.username,
        status=integration.status,
        last_tested_at=integration.last_tested_at,
        last_sync_at=integration.last_sync_at,
        last_error=integration.last_error,
        notes=integration.notes,
        has_secret=bool(integration.secret),
    )


@router.delete("/clients/{client_id}/integrations/{integration_id}", operation_id="onboardingPortalDeleteOnboardingportalclientsintegrations")
def delete_integration(
    client_id: int,
    integration_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    integration = crud.get_integration(db, integration_id)
    if not integration or integration.client_id != client_id:
        raise HTTPException(status_code=404, detail="Integration not found")
    crud.delete_integration(db, integration)
    record_audit(db, current_user, "delete_integration", "Integration", integration_id)
    db.commit()
    return {"msg": "deleted"}


@router.post("/clients/{client_id}/integrations/{integration_id}/test", response_model=IntegrationOut, operation_id="onboardingPortalCreateOnboardingportalclientsintegrationstest")
def test_integration(
    client_id: int,
    integration_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _scoped_client_or_404(db, client_id)
    integration = crud.get_integration(db, integration_id)
    if not integration or integration.client_id != client_id:
        raise HTTPException(status_code=404, detail="Integration not found")
    integration = crud.test_integration(db, integration)
    record_audit(db, current_user, "test_integration", "Integration", integration.id)
    db.commit()
    return IntegrationOut(
        id=integration.id,
        client_id=integration.client_id,
        name=integration.name,
        kind=integration.kind,
        endpoint=integration.endpoint,
        username=integration.username,
        status=integration.status,
        last_tested_at=integration.last_tested_at,
        last_sync_at=integration.last_sync_at,
        last_error=integration.last_error,
        notes=integration.notes,
        has_secret=bool(integration.secret),
    )


# --- Migration jobs --------------------------------------------------------- #

@router.get("/clients/{client_id}/migrations", response_model=list[MigrationJobOut], operation_id="onboardingPortalListOnboardingportalclientsmigrations")
def list_migrations(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    return crud.list_jobs(db, client_id)


@router.post("/clients/{client_id}/migrations", response_model=MigrationJobOut, status_code=201, operation_id="onboardingPortalCreateOnboardingportalclientsmigrations")
def start_migration(
    client_id: int,
    payload: MigrationStart,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    job = crud.start_job(db, client_id, payload)
    record_audit(db, current_user, "start_migration", "MigrationJob", job.id, details=payload.entity)
    db.commit()
    return job


@router.post("/clients/{client_id}/migrations/{job_id}/run", response_model=MigrationJobOut, operation_id="onboardingPortalCreateOnboardingportalclientsmigrationsrun")
def run_migration(
    client_id: int,
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    job = crud.get_job(db, job_id)
    if not job or job.client_id != client_id:
        raise HTTPException(status_code=404, detail="Migration job not found")
    job = crud.run_job(db, job)
    record_audit(db, current_user, "run_migration", "MigrationJob", job.id)
    db.commit()
    return job


@router.post("/clients/{client_id}/migrations/{job_id}/cancel", response_model=MigrationJobOut, operation_id="onboardingPortalCreateOnboardingportalclientsmigrationscancel")
def cancel_migration(
    client_id: int,
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    job = crud.get_job(db, job_id)
    if not job or job.client_id != client_id:
        raise HTTPException(status_code=404, detail="Migration job not found")
    job = crud.cancel_job(db, job)
    record_audit(db, current_user, "cancel_migration", "MigrationJob", job.id)
    db.commit()
    return job


# --- Onboarding steps ------------------------------------------------------- #

@router.get("/clients/{client_id}/onboarding", response_model=OnboardingProgress, operation_id="onboardingPortalGetOnboardingportalclientsonboarding")
def onboarding_progress(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    return crud.progress(db, client_id)


@router.post("/clients/{client_id}/onboarding/steps", response_model=OnboardingStepOut, status_code=201, operation_id="onboardingPortalCreateOnboardingportalclientsonboardingsteps")
def create_step(
    client_id: int,
    payload: OnboardingStepCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    step = OnboardingStep(client_id=client_id, **payload.model_dump())
    db.add(step)
    db.commit()
    db.refresh(step)
    record_audit(db, current_user, "create_onboarding_step", "OnboardingStep", step.id)
    db.commit()
    return step


@router.post("/clients/{client_id}/onboarding/steps/{step_id}/complete", response_model=OnboardingStepOut, operation_id="onboardingPortalCreateOnboardingportalclientsonboardingstepscomplete")
def complete_step(
    client_id: int,
    step_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("SuperAdmin")),
) -> Any:
    _client_or_404(db, client_id)
    step = crud.get_step(db, step_id)
    if not step or step.client_id != client_id:
        raise HTTPException(status_code=404, detail="Step not found")
    step = crud.complete_step(db, step)
    record_audit(db, current_user, "complete_onboarding_step", "OnboardingStep", step.id)
    db.commit()
    return step


# --- Documentation ---------------------------------------------------------- #

@router.get("/docs/migration-api", operation_id="onboardingPortalGetOnboardingportaldocsmigrationapi")
def migration_api_docs(current_user: User = Depends(require_roles("SuperAdmin"))) -> Any:
    """Serve the migration API connection documentation."""
    from pathlib import Path

    for candidate in (
        Path(__file__).resolve().parents[5] / "docs" / "CLIENT_ONBOARDING.md",
        Path(__file__).resolve().parents[4] / "docs" / "CLIENT_ONBOARDING.md",
        Path(__file__).resolve().parents[3] / "docs" / "CLIENT_ONBOARDING.md",
        Path("/app/docs/CLIENT_ONBOARDING.md"),
    ):
        if candidate.exists():
            return {"content": candidate.read_text()}
    return {"content": "Documentation not found."}
