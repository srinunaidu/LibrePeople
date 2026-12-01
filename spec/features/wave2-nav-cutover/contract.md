# Feature: wave2-nav-cutover

## Goal
Cut over navigation to the Wave 2 IA with frontend-only hide/redirect changes; no route, component, or backend deletion.

## Acceptance criteria
1. [UX-04] Done when the rail (`shell/WorkspaceRail`, driven by `lib/nav.ts:62-361`) shows exactly the 7 PRD 4.4 primaries (Home/dashboard, People, Time, Leave, Pay, Hire, More) for the current role lens; People tabs do not duplicate rail entries (no tab links to a rail primary `to`); no `New expense` nav item exists in rail, drawer, bottom bar, palette, or TopBar paths.
2. [UX-05] Done when `Design`, `Theme`/`ThemeStudio`, and `Gallery`/`DesignGallery` appear in neither the rail nor the TopBar menu (`components/shell/TopBar.tsx:49-235`); route files (`pages/Design*`, `pages/Theme*`, `pages/DesignGallery*`, `ThemeStudio`) stay live via direct URL; Branding remains reachable at `/admin/branding`.
3. [UX-06] Done when `/project-status` is not listed in rail, drawer, bottom bar, palette, or TopBar menu, but direct navigation to `/project-status` still renders the page (no 404, no redirect).
4. [UX-08] Done when the command palette (`components/shell/CommandPalette.tsx:14-82`) lists only allowed pages (current role's `paletteItemsFor` — no aliases, no hidden-role items) plus scoped people search over name/number/email that is debounced, permission-scoped (same visibility as People directory), and navigates to the selected person; `⌘K`/`Ctrl+K` opens, arrows move, `Enter` runs, `Esc` closes, focus returns to the trigger element.
5. [FN-12] Done when repo-wide grep for SCIM nav confirms zero hits (`SCIM`, `scim`, `provisioning` nav labels/routes) — verified absent, and no SCIM nav item, route, or alias is added.
6. [FN-13] Done when the scheduled-report shim control is removed from `pages/admin/ScheduledReporting.tsx` (no shim toggle/UI); visiting `/admin/scheduled-reporting` redirects (replace) to the live Reports canonical route; no nav entry points at the shim path.
7. [FN-15/FN-17] Done when flag-only admin screens are hidden from all nav surfaces (rail, drawer, bottom bar, palette, TopBar, `ADMIN_GROUPS` in `lib/nav.ts:434-553`): `admin/EmployerContributions`, `admin/ESSProfile` flag header, `onboarding/OnboardingConfig` not-yet-served sections, `admin/ScheduledReporting`; each hidden route redirects exactly once — either to its real module canonical route or to the single shared Not-in-release page; no second Not-in-release implementation is created.
8. [FN-21] Done when every short-code alias in `ADMIN_ALIASES` (`lib/nav.ts:370-400`: `ad-03/ad-09/rc-03/hr-01/hr-05/lv-01/rc-05/sc-04/sc-07/sc-10/tm-02/tm-03/tm-04/tm-05/an-06/bn-02/ai-02/ob-04` etc.) plus the `App.tsx:277-306` alias block redirects exactly once via the single shared `AliasRedirect` component to its canonical target; no duplicate redirect implementation exists; no nav/palette/drawer/shortcut/breadcrumb points at an alias path.
9. [Gate] Done when `cd frontend && npm run verify` and `npm run test:unit` pass, including `nav-config`, `single-tenant`, and `portals-slice5` suites with no skipped alias/redirect assertions.
10. [Gate] Done when grep gates report zero hits in nav surfaces for `Design`, `Theme`/`ThemeStudio`, `Gallery`/`DesignGallery`, `Project-Status`/`project-status`, `New Expense`/`new-expense`, `SCIM`, shim `ScheduledReporting` nav labels, and alias paths used as nav `to` values (`lib/nav.ts`, `WorkspaceRail`, `TopBar`, `CommandPalette`, `Layout`, `App.tsx` nav blocks); and alias-redirect check confirms every `ADMIN_ALIASES` key has exactly one `AliasRedirect` route entry resolving to its canonical value.
11. [Gate] Done when browser pass at 360/768/1280 in light + dark covers rail, mobile drawer, bottom bar, and palette: 7 primaries only, no banned entries, `⌘K`/arrows/`Enter`/`Esc`/focus-return works, people search debounced + scoped, direct URLs (`/project-status`, `/design*`, `/theme*`, branding, hidden admin routes) behave per §2–§8.

## Non-goals
- No route file, component file, backend, API, schema, migration, or seed deletion or change.
- No auth/role/guard change (five roles, lenses, `roles` enforcement mirror unchanged).
- No People data-source, fetch, pagination, or mutation change (palette people search reuses existing directory visibility/fetch).
- No payroll calculation, payout, ledger, or reporting-engine change (ScheduledReporting redirect only).
- No new SCIM UI, API, or provisioning work of any kind.
- No second Not-in-release page and no second alias-redirect implementation.
- `/project-status`, `/design*`, `/theme*`, `/design-gallery` URLs stay live (hide from nav only); `/admin/branding` stays.
- No Wave 1 chrome, status-tone, breadcrumb-label, or marketing-pages restyle work.

## Files to touch
- `frontend/src/lib/nav.ts:62-361` — primaries/sections config: enforce 7 primaries, remove New expense item, drop Design/Theme/Gallery and /project-status entries, drop flag-only admin items; keep canonical `to` values only.
- `frontend/src/lib/nav.ts:370-400` — `ADMIN_ALIASES`: keep short-code map complete; no nav `to` may equal an alias key.
- `frontend/src/lib/nav.ts:434-553` — `ADMIN_GROUPS`/admin console items: remove hidden flag-only screens (EmployerContributions, ESSProfile flag header, OnboardingConfig not-yet-served, ScheduledReporting shim); keep `/admin/branding`.
- `frontend/src/lib/nav.ts:653-708` — palette/shortcut/breadcrumb helpers (`paletteItemsFor`, `allPaletteItems`, keyword maps): allowed-pages-only, no aliases; add scoped people-search hookup.
- `frontend/src/App.tsx:175-400` — route table + alias block (`277-306`): keep all route components live; convert hidden/shim/alias paths to single `AliasRedirect` replace-routes to canonical or Not-in-release; no component deletion.
- `frontend/src/components/shell/WorkspaceRail.tsx` — rail render: 7 primaries from nav config only; no hardcoded Design/Theme/Gallery/Project-Status/New-expense entries.
- `frontend/src/components/shell/TopBar.tsx:49-235` — menu/trigger: remove Design/Theme/Gallery entries; keep palette trigger (`⌘K`) and focus-return wiring.
- `frontend/src/components/shell/CommandPalette.tsx:14-82` — allowed-pages list + debounced permission-scoped people search (name/number/email); keep `⌘K`/`Ctrl+K`, arrows, `Enter`, `Esc`, focus-return; conversational parsing must not surface hidden/alias items.
- `frontend/src/components/Layout.tsx:94-221` — drawer + bottom bar wiring (`visibleSections`, `visibleAdminGroups`, `bottomNavSections`): inherits nav config; no hardcoded banned entries; max-5 bottom-bar rule kept.
- `frontend/src/pages/admin/EmployerContributions.tsx` — hide from nav only; route redirects once (real module or Not-in-release); component file kept.
- `frontend/src/pages/admin/ESSProfile.tsx` — remove flag header from nav surfaces; route redirects once where flagged-off; file kept.
- `frontend/src/pages/admin/ScheduledReporting.tsx` — remove shim control; route redirects to live Reports; file kept.
- `frontend/src/pages/onboarding/OnboardingConfig.tsx` — hide not-yet-served sections from nav; route redirects once; file kept.
- `frontend/src/pages/Design*`, `pages/Theme*`, `ThemeStudio`, `pages/DesignGallery*` — nav references removed only; route files kept live.

## Files not to touch
- `backend/**`, `contracts/**`, migrations, seeds, OpenAPI — no backend change.
- Auth/role definitions, guards, `ProtectedRoute` role lists (except redirect target of an already-hidden route), impersonation logic.
- People fetch/mutation logic, payroll/ledger/reporting engines, branding route at `/admin/branding`.
- `pages/ProjectStatus*` (`/project-status` component), Design/Theme/Gallery route components — keep live, direct URL only.
- Marketing/public pages; Wave 1 chrome tokens, status tones, breadcrumb labels.
- No new files under `pages/admin/*SCIM*`, no SCIM routes/aliases/nav.

## Step-by-step build plan
1. Baseline gates: from `frontend/`, run `npm run verify`; run greps for `Design|ThemeStudio|Gallery|project-status|New [Ee]xpense|SCIM|ScheduledReporting` scoped to `src/lib/nav.ts src/components/shell/WorkspaceRail* src/components/shell/TopBar.tsx src/components/shell/CommandPalette.tsx src/components/Layout.tsx src/App.tsx`; record hits.
2. `lib/nav.ts:62-361`: reduce rail sections to 7 primaries (Home/dashboard, People, Time, Leave, Pay, Hire, More); delete New expense item; delete Design/Theme/Gallery and `/project-status` section entries; ensure People tabs' `to` values do not equal any rail primary `to`.
3. `lib/nav.ts:434-553` + `:653-708`: remove flag-only admin items (EmployerContributions, ESSProfile flag header, OnboardingConfig not-yet-served, ScheduledReporting) from groups/palette/shortcuts; keep `/admin/branding`; assert no `to` equals an `ADMIN_ALIASES` key.
4. `lib/nav.ts:370-400`: verify short-code alias map is complete (`ad-*/rc-*/hr-*/lv-*/sc-*/tm-*/an-*/bn-*/ai-*/ob-04` → canonical); do not add/remove canonical routes here.
5. `App.tsx:175-400` (alias block `277-306`): route every `ADMIN_ALIASES` key plus hidden/shim paths through the single shared `AliasRedirect` (replace) to canonical or the one existing Not-in-release page; delete any duplicate redirect logic; keep all component imports live.
6. `WorkspaceRail`, `TopBar.tsx:49-235`, `Layout.tsx:94-221`: remove hardcoded banned entries; rail/drawer/bottom-bar render purely from `visibleSections`/`visibleAdminGroups`/`bottomNavSections`; TopBar keeps palette trigger + focus-return.
7. `CommandPalette.tsx:14-82`: restrict items to `paletteItemsFor(role)` (no aliases/hidden); add debounced permission-scoped people search (name/number/email, reuses People visibility); keep `⌘K`/`Ctrl+K`, arrows, `Enter`, `Esc`, focus-return; update `parseConversationalQuery` mappings so banned/hidden/alias ids never resolve.
8. `pages/admin/ScheduledReporting.tsx`: delete shim control UI; rely on `App.tsx` redirect to live Reports; file stays.
9. FN-12 check: repo-wide `grep -Rni "scim" frontend/src` and nav-label grep must show zero nav/route hits; if a non-nav comment mentions SCIM, leave it — add nothing.
10. Run `cd frontend && npm run verify && npm run test:unit` (must include `nav-config`, `single-tenant`, `portals-slice5` green); run §11 grep + alias-redirect gates (expect zero banned nav hits; every alias key → exactly one `AliasRedirect` entry); fix and re-run.
11. Browser pass at 360/768/1280, light + dark: rail (7 primaries, no banned), drawer, bottom bar (≤5), palette keyboard + people search scoping/debounce, direct-URL checks (`/project-status` renders, `/design*`+`/theme*` render, `/admin/branding` renders, hidden admin paths redirect once, aliases redirect once).

## Risks / edge cases
- Hiding vs deleting: every hidden path must still resolve (render or single redirect) — never 404 a previously live URL except via the intentional canonical/Not-in-release redirect.
- One redirect only: hidden/alias paths must not chain (alias → alias, or redirect → Not-in-release → redirect); `AliasRedirect` is the sole implementation.
- People tabs vs rail: tabs are sub-navigation — reusing a rail primary `to` recreates the duplicate; use distinct sub-paths or anchors.
- Palette leakage: conversational/keyword fallback (`parseConversationalQuery`, substring filter) must not match hidden/alias labels, descriptions, or keywords — audit keyword lists.
- People search scoping: must respect role visibility and debounce (no unscoped directory dump, no per-keystroke fetch storm).
- Bottom bar overflow at 360px: max 5 items, `bottomNavPriority` lowest-first; removing primaries must not promote a banned item.
- Light + dark: hidden-item removal must not leave orphaned active-state styles or empty admin groups (collapse empty groups).
- `ADMIN_ALIASES` short codes (`bn-02` → employer-contributions, `project-status`, `design-gallery`, `theme`) are redirects, not nav — tests in `nav-config`/`single-tenant` assert nav never points at them.

## Test command
`cd frontend && npm run verify && npm run test:unit`
