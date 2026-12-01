/* Wave 2 nav cutover — frontend-only hide/redirect (contract:
 * spec/features/wave2-nav-cutover/contract.md).
 *
 * Proves the acceptance criteria at unit level:
 * - rail shows exactly the 7 PRD 4.4 primaries per role lens, no People-tab
 *   duplication, no New expense item anywhere
 * - Design/Theme/Gallery + /project-status hidden from nav but live by URL
 * - palette is allowed-pages only (no aliases, no hidden items) and the
 *   conversational parser never resolves banned/hidden/alias ids
 * - palette people search is debounced, permission-scoped, and navigates to
 *   the selected person; Esc closes and focus returns to the trigger
 * - SCIM nowhere; shim control gone; hidden routes redirect once via the
 *   single shared AliasRedirect; every alias key has exactly one
 *   AliasRedirect route entry resolving to its canonical value
 */
import { readFileSync } from "fs"
import { join } from "path"
import { describe, expect, test, vi, beforeEach } from "vitest"
import { render, screen, fireEvent, act, waitFor } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { MemoryRouter, Routes, Route, useLocation, useNavigate } from "react-router-dom"
import { WorkspaceRail } from "@/components/shell/WorkspaceRail"
import People from "@/pages/People"
import { CommandPalette, parseConversationalQuery } from "@/components/shell/CommandPalette"
import {
  ADMIN_ALIASES,
  HIDDEN_REDIRECTS,
  NAV_SECTIONS,
  allAdminTargets,
  paletteItemsFor,
  visibleSections,
  type NavRole,
} from "@/lib/nav"

const authBox = vi.hoisted(() => ({ user: null as unknown }))
const empMocks = vi.hoisted(() => ({ fetchEmployeePage: vi.fn() }))

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({
    user: authBox.user,
    isAuthenticated: !!authBox.user,
    mustChangePassword: false,
  }),
}))

vi.mock("@/context/TenantContext", () => ({
  useTenant: () => ({
    tenant: {
      slug: "acme",
      name: "Acme",
      primary_color: "#2563EB",
      secondary_color: "#1F2737",
      timezone: "Asia/Kolkata",
      locale: "en-IN",
      currency: "INR",
      status: "Active",
    },
    loading: false,
    isMultiTenant: false,
    themeError: null,
  }),
}))

vi.mock("@/lib/employees", () => ({
  fetchEmployeePage: empMocks.fetchEmployeePage,
}))

vi.mock("@/lib/api", () => ({
  default: {
    get: vi.fn(async () => ({ data: [] })),
    post: vi.fn(async () => ({ data: {} })),
    patch: vi.fn(async () => ({ data: {} })),
    delete: vi.fn(async () => ({})),
  },
  errorMessage: (_err: unknown, fallback: string) => fallback,
}))

function setRole(role: string | null) {
  authBox.user = role
    ? ({ id: 1, username: "u", email: "u@x.test", role, is_active: true } as never)
    : (null as never)
}

const read = (p: string) => readFileSync(join(process.cwd(), p), "utf8")

function LocationProbe() {
  const { pathname, search } = useLocation()
  return <div data-testid="loc">{`${pathname}${search}`}</div>
}

beforeEach(() => {
  vi.clearAllMocks()
  setRole("SuperAdmin")
  empMocks.fetchEmployeePage.mockResolvedValue({ items: [], meta: { total: 0, total_pages: 0 } })
})

/** Banned nav labels/paths — may live only in redirect tables, never as nav. */
const BANNED = ["design", "theme", "gallery", "project-status", "new expense", "new-expense", "scim"]

function navSurfaceText(role: string): string {
  const palette = paletteItemsFor(role as NavRole)
    .map((i) => `${i.id} ${i.label} ${i.to} ${i.keywords.join(" ")} ${i.description ?? ""}`)
    .join("\n")
  const sections = NAV_SECTIONS.map(
    (s) => `${s.section} ${s.label} ${s.to} ${(s.keywords ?? []).join(" ")} ${(s.sub ?? []).map((sub) => `${sub.label} ${sub.to}`).join(" ")}`
  ).join("\n")
  const console = allAdminTargets().join("\n")
  return `${palette}\n${sections}\n${console}`.toLowerCase()
}

describe("UX-04: exactly the 7 Wave 2 primaries", () => {
  test("NAV_SECTIONS is exactly the 7 primaries", () => {
    expect(NAV_SECTIONS.map((s) => s.section)).toEqual([
      "home",
      "people",
      "hire",
      "time",
      "leave",
      "pay",
      "more",
    ])
    expect(NAV_SECTIONS.map((s) => s.to)).toEqual([
      "/dashboard",
      "/people",
      "/recruiting",
      "/time",
      "/leave",
      "/platform/payroll",
      "/reports",
    ])
  })

  test("each lens sees its filtered subset of the 7 (admin sees all 7)", () => {
    expect(visibleSections("SuperAdmin").map((s) => s.section)).toEqual([
      "home", "people", "hire", "time", "leave", "pay", "more",
    ])
    expect(visibleSections("HR").map((s) => s.section)).toEqual([
      "home", "people", "hire", "time", "leave", "pay", "more",
    ])
    expect(visibleSections("Manager").map((s) => s.section)).toEqual([
      "home", "people", "hire", "time", "leave", "more",
    ])
    expect(visibleSections("Associate").map((s) => s.section)).toEqual([
      "home", "people", "time", "leave",
    ])
    expect(visibleSections("PayrollViewer").map((s) => s.section)).toEqual([
      "home", "time", "leave", "pay", "more",
    ])
  })

  test("rail renders the 7 primaries for the admin lens", () => {
    setRole("SuperAdmin")
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <WorkspaceRail />
      </MemoryRouter>
    )
    const hrefs = screen
      .getAllByRole("link")
      .map((a) => (a as HTMLAnchorElement).getAttribute("href") ?? "")
    for (const to of ["/dashboard", "/people", "/recruiting", "/time", "/leave", "/platform/payroll", "/reports"]) {
      expect(hrefs, to).toContain(to)
    }
  })

  test("People tabs never duplicate a rail primary", () => {
    const primaries = new Set(NAV_SECTIONS.map((s) => s.to))
    for (const s of NAV_SECTIONS) {
      for (const sub of s.sub ?? []) {
        expect(primaries.has(sub.to), `${s.section} tab ${sub.to}`).toBe(false)
      }
    }
  })

  test("no New expense item in any nav surface for any role", () => {
    for (const role of ["SuperAdmin", "HR", "Manager", "Associate", "PayrollViewer"]) {
      expect(navSurfaceText(role)).not.toMatch(/new expense|new-expense/)
      expect(navSurfaceText(role)).not.toContain("/expenses/new")
    }
  })
})

describe("UX-05/UX-06: hidden-but-live routes", () => {
  test("banned terms appear nowhere in the nav surfaces", () => {
    for (const role of ["SuperAdmin", "HR", "Manager", "Associate", "PayrollViewer"]) {
      const text = navSurfaceText(role)
      for (const term of BANNED) expect(text, `${role}: ${term}`).not.toContain(term)
      expect(text).not.toContain("scheduled reporting")
      expect(text).not.toContain("ess profile")
      expect(text).not.toContain("employer contributions")
      expect(text).not.toContain("onboarding config")
    }
  })

  test("TopBar/WorkspaceRail/CommandPalette/Layout have no banned nav entries", () => {
    // Scoped to nav entries (routes, labels, `to` values) — generic words
    // like the TopBar theme toggle or CSS theme variables are not nav.
    const bannedNavRefs = [
      '"/design"',
      '"/theme"',
      '"/design-gallery"',
      '"/project-status"',
      '"/expenses/new"',
      "Design System",
      "Theme Studio",
      "Design Gallery",
      "Project Status",
      "New Expense",
      "/admin/scheduled-reporting",
      "/admin/essprofile",
      "/admin/employer-contributions",
      '"/onboarding-config"',
    ]
    for (const f of [
      "src/components/shell/WorkspaceRail.tsx",
      "src/components/shell/TopBar.tsx",
      "src/components/shell/CommandPalette.tsx",
      "src/components/Layout.tsx",
    ]) {
      const src = read(f)
      for (const ref of bannedNavRefs) expect(src, `${f}: ${ref}`).not.toContain(ref)
      expect(src, f).not.toMatch(/scim/i)
    }
  })

  test("hidden routes stay live in App.tsx; branding stays", () => {
    const app = read("src/App.tsx")
    for (const p of ["/project-status", "/design", "/theme", "/design-gallery", "/admin/branding"]) {
      expect(app, p).toContain(`path="${p}"`)
    }
  })
})

describe("UX-08: allowed-pages palette + scoped people search", () => {
  test("palette holds no alias and no hidden path for any role", () => {
    const aliases = new Set(Object.keys(ADMIN_ALIASES))
    const hidden = new Set(Object.keys(HIDDEN_REDIRECTS))
    for (const role of ["SuperAdmin", "HR", "Manager", "Associate", "PayrollViewer"]) {
      for (const item of paletteItemsFor(role)) {
        expect(aliases.has(item.to), `${role}: ${item.to}`).toBe(false)
        expect(hidden.has(item.to), `${role}: ${item.to}`).toBe(false)
        expect(Object.values(ADMIN_ALIASES).includes(item.to) || item.to.startsWith("/"), item.to).toBe(true)
      }
    }
  })

  test("conversational parsing resolves the new primaries, never banned/hidden", () => {
    expect(parseConversationalQuery("show pending leaves", "SuperAdmin")?.id).toBe("leave")
    expect(parseConversationalQuery("show my payslip", "SuperAdmin")?.id).toBe("pay")
    expect(parseConversationalQuery("dashboard", "SuperAdmin")?.id).toBe("home")
    expect(parseConversationalQuery("show reports", "SuperAdmin")?.id).toBe("more")
    // Banned/hidden/alias phrases must never resolve to a hidden item.
    // They either resolve to nothing or to an allowed Wave 2 primary
    // (e.g. "scheduled reporting" shares the "schedule" keyword with Time).
    const allowedIds = new Set(["home", "people", "hire", "time", "leave", "pay", "more"])
    for (const q of [
      "design system",
      "theme studio",
      "design gallery",
      "new expense",
      "project status",
      "scheduled reporting",
      "scim provisioning",
      "employer contributions",
      "ess profile",
      "onboarding config",
    ]) {
      const hit = parseConversationalQuery(q, "SuperAdmin")
      expect(hit === null || allowedIds.has(hit.id), q).toBe(true)
    }
  })

  test("people search is permission-scoped and navigates to the person", async () => {
    setRole("SuperAdmin")
    empMocks.fetchEmployeePage.mockResolvedValue({
      items: [{ id: 7, first_name: "Aarav", last_name: "Sharma", employee_id: "E-007", email: "aarav@x.test" }],
    })
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <CommandPalette />
        <Routes><Route path="*" element={<LocationProbe />} /></Routes>
      </MemoryRouter>
    )
    act(() => {
      window.dispatchEvent(new CustomEvent("karmathy:open-command-palette"))
    })
    const input = screen.getByPlaceholderText("Search pages and people…")
    fireEvent.change(input, { target: { value: "Aarav" } })
    // Debounced: no fetch on the keystroke itself.
    expect(empMocks.fetchEmployeePage).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByText("Aarav Sharma")).toBeInTheDocument(), { timeout: 3000 })
    expect(empMocks.fetchEmployeePage).toHaveBeenCalledWith(
      expect.objectContaining({ search: "Aarav" })
    )
    fireEvent.click(screen.getByText("Aarav Sharma"))
    await waitFor(() =>
      expect(screen.getByTestId("loc").textContent).toBe("/people?search=E-007")
    )
  })

  test("PayrollViewer gets no people search (same gate as the directory)", async () => {
    setRole("PayrollViewer")
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <CommandPalette />
      </MemoryRouter>
    )
    act(() => {
      window.dispatchEvent(new CustomEvent("karmathy:open-command-palette"))
    })
    fireEvent.change(screen.getByPlaceholderText("Search pages and people…"), {
      target: { value: "Aarav" },
    })
    await act(async () => {
      await new Promise((r) => setTimeout(r, 400))
    })
    expect(empMocks.fetchEmployeePage).not.toHaveBeenCalled()
    expect(screen.queryByText("People")).toBeNull()
  })

  test("Esc closes the palette and focus returns to the trigger", async () => {
    setRole("SuperAdmin")
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <button
          type="button"
          onClick={() => window.dispatchEvent(new CustomEvent("karmathy:open-command-palette"))}
        >
          open-palette
        </button>
        <CommandPalette />
      </MemoryRouter>
    )
    const trigger = screen.getByText("open-palette")
    trigger.focus()
    act(() => {
      fireEvent.click(trigger)
    })
    expect(await screen.findByPlaceholderText("Search pages and people…")).toBeInTheDocument()
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" })
    await waitFor(() =>
      expect(screen.queryByPlaceholderText("Search pages and people…")).toBeNull()
    )
    expect(document.activeElement).toBe(trigger)
  })
})

describe("FN-12/FN-13/FN-15: SCIM, shim and hidden routes", () => {
  test("repo-wide SCIM check: no SCIM nav item, route or alias", () => {
    const nav = read("src/lib/nav.ts")
    const app = read("src/App.tsx")
    expect(`${nav}\n${app}`.toLowerCase()).not.toMatch(/scim/)
    for (const key of Object.keys(ADMIN_ALIASES)) {
      expect(key.toLowerCase()).not.toMatch(/scim/)
    }
  })

  test("shim control is removed from ScheduledReporting", () => {
    const src = read("src/pages/admin/ScheduledReporting.tsx")
    expect(src).not.toMatch(/sr-freq|Save schedule|Schedule frequency|Report types/)
    expect(src).toContain("/reports")
  })

  test("hidden routes redirect once via AliasRedirect to their canonical", () => {
    const app = read("src/App.tsx")
    for (const [from, to] of Object.entries(HIDDEN_REDIRECTS)) {
      const line = app.split("\n").find((l) => l.includes(`path="${from}"`))
      expect(line, from).toBeTruthy()
      expect(line, from).toContain(`<AliasRedirect to="${to}"`)
    }
    // Hidden paths render no component of their own anymore.
    for (const name of ["<EmployerContributions", "<ESSProfile", "<ScheduledReporting"]) {
      const hits = app.split("\n").filter((l) => l.includes("<Route") && l.includes(name))
      expect(hits, name).toEqual([])
    }
  })
})

describe("FN-21: single shared AliasRedirect for every alias", () => {
  test("every ADMIN_ALIASES key has exactly one AliasRedirect route to its canonical", () => {
    const app = read("src/App.tsx")
    for (const [alias, canonical] of Object.entries(ADMIN_ALIASES)) {
      const matches = app.split("\n").filter((l) => l.includes(`path="${alias}"`))
      expect(matches.length, alias).toBe(1)
      expect(matches[0], alias).toContain(`<AliasRedirect to="${canonical}"`)
    }
  })

  test("alias values resolve to registered routes and never chain", () => {
    const app = read("src/App.tsx")
    const routes = new Set(
      [...app.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1])
    )
    const aliasKeys = new Set(Object.keys(ADMIN_ALIASES))
    for (const [alias, canonical] of Object.entries(ADMIN_ALIASES)) {
      expect(routes.has(alias), alias).toBe(true)
      expect(routes.has(canonical), canonical).toBe(true)
      expect(aliasKeys.has(canonical), `${alias} chains`).toBe(false)
    }
    for (const [from, to] of Object.entries(HIDDEN_REDIRECTS)) {
      expect(routes.has(from), from).toBe(true)
      expect(routes.has(to), to).toBe(true)
    }
  })

  test("AliasRedirect is implemented exactly once", () => {
    const impl = read("src/components/AliasRedirect.tsx")
    expect(impl.match(/export function AliasRedirect/g)?.length).toBe(1)
    for (const f of ["src/App.tsx", "src/lib/nav.ts", "src/components/Layout.tsx"]) {
      expect(read(f), f).not.toContain("function AliasRedirect")
    }
    // No leftover inline alias redirects; TenantRedirect (legacy /t/:slug
    // compatibility) is the only other Navigate in App.tsx.
    const staticNavigates = read("src/App.tsx").match(/<Navigate to="\//g) ?? []
    expect(staticNavigates.length).toBe(0)
  })

  test("no nav surface points at an alias path", () => {
    const aliasKeys = new Set(Object.keys(ADMIN_ALIASES))
    const linked = new Set([
      ...NAV_SECTIONS.map((s) => s.to),
      ...NAV_SECTIONS.flatMap((s) => (s.sub ?? []).map((sub) => sub.to)),
      ...allAdminTargets(),
    ])
    for (const a of aliasKeys) expect(linked.has(a), a).toBe(false)
    for (const role of ["SuperAdmin", "HR", "Manager", "Associate", "PayrollViewer"]) {
      for (const item of paletteItemsFor(role)) {
        expect(aliasKeys.has(item.to), `${role}: ${item.to}`).toBe(false)
      }
    }
  })
})

describe("People ?search= sync (palette handoff)", () => {
  test("init ?search= seeds the directory query", async () => {
    setRole("SuperAdmin")
    render(
      <MemoryRouter initialEntries={["/people?search=E-007"]}>
        <People />
      </MemoryRouter>
    )
    expect(await screen.findByPlaceholderText("Name, employee number or email")).toHaveValue("E-007")
  })

  test("in-place /people?search=A -> /people?search=B updates query, keeps filters", async () => {
    setRole("SuperAdmin")
    function NavButtons() {
      const navigate = useNavigate()
      return (
        <>
          <button type="button" onClick={() => navigate("/people?search=B")}>
            go-b
          </button>
        </>
      )
    }
    render(
      <MemoryRouter initialEntries={["/people?search=A"]}>
        <People />
        <NavButtons />
      </MemoryRouter>
    )
    const input = (await screen.findByPlaceholderText(
      "Name, employee number or email"
    )) as HTMLInputElement
    expect(input).toHaveValue("A")
    // Set a sibling filter, then navigate in place.
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "Active" } })
    expect(screen.getByLabelText("Status")).toHaveValue("Active")
    fireEvent.click(screen.getByText("go-b"))
    await waitFor(() => expect(input).toHaveValue("B"))
    // Other filters are untouched by the search-param sync.
    expect(screen.getByLabelText("Status")).toHaveValue("Active")
  })
})
