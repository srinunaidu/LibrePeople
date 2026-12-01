# Feature: wave1-app-chrome

## Goal

Bring the Wave 1 app chrome (shared UI primitives, tenant-missing copy, role homes, People header, status tones, TopBar identity, breadcrumbs) into PRD compliance with frontend-only changes.

## Acceptance criteria

1. [UX-01] Done when no `mk-card` / `mk-chip` class string remains in app code except `components/marketing/*`, `pages/marketing/*`, and the public top-level pages Homepage, Solutions, Resources, About, Careers, Contact, Privacy, Terms, Documentation (PublicLayout marketing-kit pages where mk-card/mk-chip remain legal); leak sites fixed: `components/ui.tsx:53,93`, `components/ui/card.tsx:14,43`, `components/ui/kpi-card.tsx:49`, `components/ui/status-pill.tsx:6-12,56,60`, `components/ui/feedback.tsx:16,72,103`, `components/ui/ErrorBoundary.tsx:60`, `components/ProtectedRoute.tsx:36`, `components/platform/CreateForm.tsx:45`, `components/home/AssociateHome.tsx:324`, `components/home/NextBestActionCards.tsx:45,58` (authenticated `pages/Platform.tsx` remains in scope — not exempt; `pages/Industries.tsx` stays deleted).
2. [UX-01] Done when `KPICard` keeps name + props (`label,value,hint,icon,tone,loading,error`); `sparklineData`/`trendValue`/`trendLabel` props removed and all call sites updated; cards use surface tokens only — no gradient, no hover-lift, no hex literals.
3. [UX-02] Done when a missing company (`!found` in `context/TenantContext.tsx:271` and fetch catch at `:321`) does NOT render a global branding alert in `Layout.tsx:133-137`; `themeError` stays null for missing-company; SuperAdmin sees a setup checklist on Home, other roles see a plain sentence; the `GET /onboarding-portal/company` fetch is unchanged.
4. [UX-03] Done when no role renders four `"--"` KPIs: `pages/Dashboard.tsx:15-32` routes Employee/Manager/HR/Payroll/SuperAdmin to their PRD 4.5 homes; each home shows queue counts from live GETs, renders `Couldn't load` + `Retry` on failure, renders `0` (not `--`) for zero; `components/home/DashboardFallback.tsx` is removed or repurposed so unknown/missing role renders a blocked page with no navigation into HR data.
5. [UX-07] Done when `pages/People.tsx:1205` renders exactly one `PageHeader` titled `People`; filters + table sit on a surface container matching the active theme; distinct copy preserved: empty directory vs filtered no-results.
6. [UX-09] Done when `components/ui/status-pill.tsx:5-13` `TONE_CLASSES` maps to semantic tokens Success/Warning/Danger/Neutral/Info per PRD 4.2 (AA contrast in light + dark); the status word is always visible text and status dots stay on.
7. [FN-19] Done when `components/shell/TopBar.tsx:148-210` user badge/menu shows the person's display name (never raw `username`, never `"User"` fallback text), shows role text, and links to My profile; no `Design` / Design System links remain in the menu.
8. [FN-20] Done when breadcrumb root label is `Home` linking to `/dashboard`: `components/ui/breadcrumb.tsx:18-40` + `lib/nav.ts:644-690` `breadcrumbFor` return `[{label:"Home",href:"/dashboard"},...]`; `Layout.tsx:124` wiring passes tenant-scoped hrefs; `App.tsx:210-215` dashboard/people route entries stay unchanged.
9. [Gate] Done when `npm run verify` and `npm run test:unit` pass from `frontend/`, and the grep gate reports zero `mk-card`/`mk-chip` under `frontend/src/pages/` and app `frontend/src/components/` except components/marketing/*, pages/marketing/*, and the public top-level pages Homepage, Solutions, Resources, About, Careers, Contact, Privacy, Terms, Documentation (PublicLayout marketing-kit pages where mk-card/mk-chip remain legal) (authenticated `pages/Platform.tsx` remains gated — not exempt).
10. [Gate] Done when browser pass at 360/768/1280 in light + dark covers: TopBar identity menu, breadcrumbs Home → section, People header/filters/table (empty + no-results), each role home (live, empty-zero, error-retry), missing-company as SuperAdmin vs other role, unknown-role blocked page.

## Non-goals

- No backend, API contract, schema, migration, or seed change.
- No auth change (login, roles, guards, impersonation logic).
- No payroll calculation, payout, or ledger change.
- No nav cutover / Wave 2 sidebar, palette, or shortcut-restructure work.
- No People data-source, fetch, pagination, or mutation change (presentation/surface only).
- No status enum value change (tone mapping only; `STATUS_TONES` keys stay).
- No marketing / public-top-level pages restyle (`mk-card`/`mk-chip` remain legal there: `components/marketing/*`, `pages/marketing/*`, and the public top-level pages Homepage, Solutions, Resources, About, Careers, Contact, Privacy, Terms, Documentation — PublicLayout marketing-kit pages). Authenticated `pages/Platform.tsx` is not exempt; `pages/Industries.tsx` stays deleted.

## Files to touch

- `frontend/src/components/ui.tsx:38-109` — Alert (line 53) and EmptyState (line 93): replace `mk-card`/`mk-reveal` with surface token classes (`bg-surface border-border` etc.); keep props/signatures.
- `frontend/src/components/ui/card.tsx:10-43` — `Card` (line 14) and `SectionCard` (line 43): same token swap; keep `padded/hover/raised/compact` props.
- `frontend/src/components/ui/kpi-card.tsx:1-60` — remove `sparklineData/trendValue/trendLabel` props + Sparkline/TrendIndicator imports; line 49 `mk-card` → surface tokens; keep `label,value,hint,icon,tone,loading,error,onClick,ariaLabel`.
- `frontend/src/components/ui/status-pill.tsx:5-13,56,60` — rewrite `TONE_CLASSES` to semantic tokens; line 56 `mk-chip` → pill base; keep `status/tone/dot` props and `STATUS_TONES` keys.
- `frontend/src/components/ui/feedback.tsx:14-103` — `EmptyState` (line 16), `Alert` (line 72), `Meter` (line 103): token swap; keep props.
- `frontend/src/components/ui/ErrorBoundary.tsx:60` — token swap on fallback card; keep boundary logic.
- `frontend/src/components/ProtectedRoute.tsx:36` — token swap; keep guard logic.
- `frontend/src/components/platform/CreateForm.tsx:45` — token swap; keep form logic.
- `frontend/src/components/home/AssociateHome.tsx:324` — token swap; keep data logic.
- `frontend/src/components/home/NextBestActionCards.tsx:45,58` — token swap; keep `deriveActionCards` pure.
- `frontend/src/context/TenantContext.tsx:260-324` — on `!found` (271) and catch (321): set tenant null + loading false WITHOUT `setThemeError`; keep `GET /onboarding-portal/company` fetch and locale/theme derivation.
- `frontend/src/components/Layout.tsx:94-137` — keep breadcrumb wiring (line 94-97, 124); delete/gate the global branding alert block (133-137) so missing-company renders nothing globally.
- `frontend/src/components/home/*Home.tsx` + `pages/Dashboard.tsx:15-32` — role homes per PRD 4.5 with live GET queue counts, `Couldn't load`+`Retry`, zero→`0`; unknown role → blocked page with no HR nav.
- `frontend/src/components/home/DashboardFallback.tsx` — remove or convert to blocked page (no four-`--` KPI render).
- `frontend/src/pages/People.tsx:1202-1230` — single `PageHeader "People"`; filters+table wrapper on surface container; keep empty vs no-results copy.
- `frontend/src/components/shell/TopBar.tsx:52,148-210` — derive display name (employee record match by email → email local-part; never `user.username`, never `"User"`); role text; My-profile link (`tenantNav.to("/people/me" | "/profile" | canonical)` — use whichever canonical profile route exists, do not create one); delete Design System menu item (lines ~175-186).
- `frontend/src/components/ui/breadcrumb.tsx:18-40` — root item `Home → /dashboard`; keep link/current-page semantics.
- `frontend/src/lib/nav.ts:652-685` — `breadcrumbFor` root `{label:"Home",href:"/dashboard"}`; keep section/sub/admin matching.

## Files not to touch

- `frontend/src/components/marketing/*`, `frontend/src/pages/marketing/*`, and the public top-level pages Homepage, Solutions, Resources, About, Careers, Contact, Privacy, Terms, Documentation (PublicLayout marketing-kit pages where mk-card/mk-chip remain legal).
- `frontend/src/pages/Platform.tsx` is NOT exempt (authenticated — surface-token fix stays in scope); `frontend/src/pages/Industries.tsx` stays deleted.
- `frontend/src/App.tsx` routes (read-only reference; route entries stay).
- `backend/**`, `contracts/**`, migrations, seeds, OpenAPI.
- Auth/role definitions, `lib/nav.ts` role visibility, People fetch/mutation logic, status enum values.

## Step-by-step build plan

1. Grep gate baseline: run `grep -rn "mk-card\|mk-chip" frontend/src/pages frontend/src/components | grep -v "components/marketing" | grep -v "pages/marketing"`; record list, confirm it includes the §1 leak sites.
2. Swap `mk-card`/`mk-chip` → surface tokens in `ui.tsx`, `ui/card.tsx`, `ui/feedback.tsx`, `ui/ErrorBoundary.tsx`, `ProtectedRoute.tsx`, `platform/CreateForm.tsx`, `home/AssociateHome.tsx`, `home/NextBestActionCards.tsx` (Alert/EmptyState/Meter/Card/SectionCard keep all props; no gradient/hover-lift/hex).
3. `ui/kpi-card.tsx`: delete `sparklineData/trendValue/trendLabel` props + sparkline imports; update every call site; line 49 → surface tokens; verify `tsc` has no remaining references.
4. `ui/status-pill.tsx`: rewrite `TONE_CLASSES` (lines 5-13) to semantic Success/Warning/Danger/Neutral/Info tokens with AA contrast light+dark; line 56 `mk-chip` → token pill; keep `STATUS_TONES` keys, word always rendered, `dot` default on where PRD 4.2 requires.
5. `TenantContext.tsx` + `Layout.tsx`: remove `setThemeError` on missing-company paths (271, 321); remove/gate global branding alert (Layout 133-137); add Home-level handling only — SuperAdmin setup checklist vs other-role plain sentence; keep `/onboarding-portal/company` fetch byte-identical.
6. `Dashboard.tsx` + homes: implement per-role PRD 4.5 homes (live GET counts, `Couldn't load`+`Retry`, zero→`0`); replace `DashboardFallback` four-`--` render with unknown-role blocked page (no links into HR data).
7. `People.tsx`: collapse to one `PageHeader "People"`; wrap filters+table in surface container; verify empty-directory vs filtered no-results copy both reachable.
8. `TopBar.tsx`: display-name derivation (employee match → email local-part; never username/`"User"`), role text, My-profile link; delete Design links; fix initials to derive from display name.
9. `breadcrumb.tsx` + `nav.ts breadcrumbFor`: root `Home → /dashboard`; verify via `Layout.tsx:124` wiring and existing `App.tsx:210-215` routes (no route edits).
10. Run `cd frontend && npm run verify`, `npm run test:unit`, and the §1 grep gate (expect zero); fix failures; then browser pass 360/768/1280 light+dark over the §10 flows including empty, error-retry, and other/unknown role.

## Risks / edge cases

- `User` type has only `username/email/role` — display name must come from employee-record lookup; if lookup fails, fall back to email local-part, never raw username.
- `KPICard` prop removal can break other call sites — grep `sparklineData|trendValue|trendLabel` repo-wide after edit.
- Status tone remap must keep `STATUS_TONES` keys stable; only class values change; verify AA in both themes.
- Missing-company vs bad-colour are different states: missing → silent (Home handles copy); bad colour → existing contrast warning may remain.
- Unknown-role blocked page must not leak HR links via breadcrumbs, palette, or bottom nav.
- `mk-reveal` removal: keep reveal only where the surface-token design requires; do not break Layout's IntersectionObserver (it no-ops on zero matches).

## Test command

`cd frontend && npm run verify && npm run test:unit`
