/* Wave 4 — shared approval queue UI (one queue, §5.7).
 * WorkflowApproval lists leave + timesheet subjects with age-days, decides
 * through the queue API, requires a note on reject, and shows the
 * delegation indicator. No network: api is mocked.
 */
import { describe, expect, test, vi, beforeEach } from "vitest"
import { render, screen, fireEvent, waitFor } from "@testing-library/react"
import "@testing-library/jest-dom/vitest"
import { MemoryRouter } from "react-router-dom"
import WorkflowApproval from "../WorkflowApproval"

const authBox = vi.hoisted(() => ({ user: null as unknown }))

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({ user: authBox.user as never }),
}))

vi.mock("@/context/TenantContext", () => ({
  useTenant: () => ({ tenant: null }),
}))

vi.mock("@/lib/tenantPath", () => ({
  useTenantNav: () => ({ to: (p: string) => p, path: (p: string) => p }),
  barePath: (p: string) => p,
}))

const apiMocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>
  return {
    ...actual,
    default: { get: apiMocks.get, post: apiMocks.post, put: vi.fn(), delete: vi.fn(), patch: vi.fn() },
    errorMessage: (e: unknown, fb: string) => fb,
  }
})

const QUEUE = [
  {
    id: 11, subject_type: "leave_request", subject_id: 3, status: "pending",
    note: null, acted_at: null, approver_id: null, age_days: 4,
    employee_id: 7, summary: "Leave 2026-06-01 → 2026-06-02 (2d, Pending)", delegated: false,
  },
  {
    id: 12, subject_type: "timesheet", subject_id: 5, status: "pending",
    note: null, acted_at: null, approver_id: null, age_days: 0,
    employee_id: 9, summary: "Timesheet 2026-08-01 → 2026-08-07 (40.0h, Submitted)", delegated: true,
  },
]

function role(r: string) {
  authBox.user = { id: 1, username: "u", email: "u@x.test", role: r, is_active: true } as never
}

beforeEach(() => {
  vi.clearAllMocks()
  role("HR")
  apiMocks.get.mockImplementation((url: string) => {
    if (url === "/approvals/queue") return Promise.resolve({ data: QUEUE })
    if (url === "/approvals/delegations") return Promise.resolve({ data: [] })
    return Promise.resolve({ data: [] })
  })
  apiMocks.post.mockResolvedValue({ data: {} })
})

function renderPage() {
  return render(
    <MemoryRouter>
      <WorkflowApproval />
    </MemoryRouter>,
  )
}

describe("Wave 4 approval queue", () => {
  test("lists leave + timesheet subjects with age-days", async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText(/Leave #3/)).toBeInTheDocument())
    expect(screen.getByText(/Timesheet #5/)).toBeInTheDocument()
    // Age-days column values render beside the subjects.
    expect(screen.getByText("4")).toBeInTheDocument()
    // Delegation indicator for the delegated row.
    expect(screen.getByText("delegate")).toBeInTheDocument()
    // Decisions go through the shared queue API.
    expect(apiMocks.get).toHaveBeenCalledWith("/approvals/queue", expect.anything())
  })

  test("approve posts to the queue API", async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText(/Leave #3/)).toBeInTheDocument())
    const buttons = screen.getAllByText("Approve")
    fireEvent.click(buttons[0])
    await waitFor(() =>
      expect(apiMocks.post).toHaveBeenCalledWith("/approvals/11/approve", { note: undefined }),
    )
  })

  test("reject without a note is refused client-side", async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText(/Leave #3/)).toBeInTheDocument())
    const buttons = screen.getAllByText("Reject")
    fireEvent.click(buttons[0])
    await waitFor(() =>
      expect(screen.getByText(/A note is required to reject/)).toBeInTheDocument(),
    )
    expect(apiMocks.post).not.toHaveBeenCalled()
  })

  test("reject with a note posts to the queue API", async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText(/Leave #3/)).toBeInTheDocument())
    const notes = screen.getAllByLabelText(/Decision note for approval 11/)
    fireEvent.change(notes[0], { target: { value: "coverage needed" } })
    fireEvent.click(screen.getAllByText("Reject")[0])
    await waitFor(() =>
      expect(apiMocks.post).toHaveBeenCalledWith("/approvals/11/reject", { note: "coverage needed" }),
    )
  })

  test("non-deciding roles see the gate, not the queue", async () => {
    role("Associate")
    renderPage()
    await waitFor(() =>
      expect(screen.getByText(/Not visible for your role/)).toBeInTheDocument(),
    )
    expect(apiMocks.get).not.toHaveBeenCalled()
  })
})
