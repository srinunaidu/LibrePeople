/* Wave7 criterion 4 — single Hire UI, live interviews only (frontend contract).
 *
 * Covers, by reading the sources (no rendering):
 * R1 exactly one Hire control in Recruiting: one hire dialog, one opener,
 *   one hire API call site — no second hire form, no feature-flagged
 *   hire variant.
 * R2 interviews UI uses only the live interviews API (FN-16 path):
 *   InterviewScheduling reads through listInterviews/createInterview/
 *   updateInterview from @/lib/api (GET/POST/PUT /api/v1/interviews) and
 *   carries no mock/static interview data.
 */
import { readFileSync } from "fs"
import { join } from "path"
import { describe, expect, test } from "vitest"

const RECRUITING = readFileSync(join(process.cwd(), "src/pages/Recruiting.tsx"), "utf8")
const INTERVIEWS_UI = readFileSync(
  join(process.cwd(), "src/pages/admin/InterviewScheduling.tsx"),
  "utf8",
)
const API_LIB = readFileSync(join(process.cwd(), "src/lib/api.ts"), "utf8")

describe("R1 single Hire control in Recruiting", () => {
  test("one hire dialog", () => {
    expect(
      [...RECRUITING.matchAll(/\{hireOfferId !== null && \(/g)].length,
      "hire dialog blocks",
    ).toBe(1)
  })

  test("one dialog opener (the Hire button in the Offers tab)", () => {
    expect(
      [...RECRUITING.matchAll(/setHireOfferId\(o\.id\)/g)].length,
      "dialog openers",
    ).toBe(1)
  })

  test("one hire API call site (POST /offers/{id}/hire)", () => {
    expect(
      [...RECRUITING.matchAll(/api\.post\(`\/offers\/\$\{oid\}\/hire`/g)].length,
      "hire API call sites",
    ).toBe(1)
  })

  test("no feature-flagged second hire form", () => {
    expect(RECRUITING).not.toMatch(/feature[_-]?flag/i)
    // The word "Hire" as a control label appears exactly twice: the Hire
    // button that opens the dialog and the confirm button inside that
    // same dialog — one control, not two forms.
    expect(
      [...RECRUITING.matchAll(/>\s*Hire\s*</g)].length,
      "Hire buttons",
    ).toBe(2)
  })
})

describe("R2 interviews UI is live-API only", () => {
  test("reads and writes through the live interviews helpers", () => {
    expect(INTERVIEWS_UI).toContain("listInterviews(")
    expect(INTERVIEWS_UI).toContain("createInterview(")
    expect(INTERVIEWS_UI).toContain("updateInterview(")
  })

  test("the helpers hit the live interviews API", () => {
    expect(API_LIB).toContain('api.get<InterviewOut[]>("/interviews"')
    expect(API_LIB).toContain('api.post<InterviewOut>("/interviews"')
  })

  test("no mock or static interview data in the UI", () => {
    expect(INTERVIEWS_UI).not.toMatch(/mock/i)
    expect(INTERVIEWS_UI).not.toMatch(/fixture/i)
    expect(INTERVIEWS_UI).not.toMatch(/hardcod/i)
  })
})
