import { describe, expect, test, vi, beforeEach } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { useState } from "react"
import { ManagerPicker } from "./People"
import { searchEmployees } from "@/lib/employees"

// The manager picker (FN-18) binds an id from a debounced server search —
// never a static dropdown, never pasted text. These tests hold that rule:
// options come only from `searchEmployees`, the choice binds the numeric id,
// and the record being edited is never offered.

vi.mock("@/lib/employees", () => ({
  fetchEmployeePage: vi.fn(),
  searchEmployees: vi.fn(),
}))

vi.mock("@/lib/api", () => ({
  default: { get: vi.fn().mockRejectedValue(new Error("not found")) },
  errorMessage: (_err: unknown, fallback: string) => fallback,
}))

const ADA = { id: 1, first_name: "Ada", last_name: "Lovelace", employee_id: "EMP-001" }
const BOB = { id: 2, first_name: "Bob", last_name: "Brown", employee_id: "EMP-002" }

function Harness({ excludeId }: { excludeId?: number | null }) {
  const [value, setValue] = useState("")
  return (
    <>
      <ManagerPicker
        id="mgr"
        value={value}
        onChange={setValue}
        excludeId={excludeId}
        known={new Map()}
      />
      <output data-testid="bound">{value === "" ? "none" : value}</output>
    </>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(searchEmployees).mockResolvedValue([ADA, BOB] as never)
})

describe("ManagerPicker", () => {
  test("options come from a debounced server search, and the choice binds the id", async () => {
    render(<Harness />)
    const box = screen.getByRole("combobox")

    fireEvent.focus(box)
    expect(vi.mocked(searchEmployees)).not.toHaveBeenCalled()

    fireEvent.change(box, { target: { value: "ada" } })
    await waitFor(() =>
      expect(vi.mocked(searchEmployees)).toHaveBeenCalledWith({
        search: "ada",
        page_size: 20,
      }),
    )
    const option = await screen.findByRole("option", { name: /Ada Lovelace/ })
    fireEvent.mouseDown(option.querySelector("button") ?? option)
    expect(screen.getByTestId("bound").textContent).toBe("1")
  })

  test("the record being edited is never offered", async () => {
    render(<Harness excludeId={ADA.id} />)
    fireEvent.focus(screen.getByRole("combobox"))
    await screen.findByRole("option", { name: /Bob Brown/ })
    expect(screen.queryByRole("option", { name: /Ada Lovelace/ })).toBeNull()
  })

  test("clearing removes the binding", async () => {
    render(<Harness />)
    fireEvent.focus(screen.getByRole("combobox"))
    const option = await screen.findByRole("option", { name: /Ada Lovelace/ })
    fireEvent.mouseDown(option.querySelector("button") ?? option)
    expect(screen.getByTestId("bound").textContent).toBe("1")

    fireEvent.click(screen.getByRole("button", { name: /clear manager/i }))
    expect(screen.getByTestId("bound").textContent).toBe("none")
  })
})
