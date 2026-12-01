/* Wave 4 — timesheet approve/return + corrections view.
 * Timesheet submit → approve/return flows through the shared approval
 * record; corrections store orig + new + reason and preserve history.
 * Real endpoints:
 *   GET  /time/timesheets?employee_id=   POST /time/timesheets/{id}/submit
 *   POST /approvals/by-subject/timesheet/{id}/approve|reject (queue API)
 *   GET  /time/corrections?employee_id= (orig/new/reason, decision_note)
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import { Button, EmptyState, LoadingRegion, PageHeader, SectionCard, Alert, Table, StatusPill } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"
import { fetchAllEmployees } from "@/lib/employees"
import type { Employee, TimeCorrection, Timesheet } from "@/types"

export default function Timesheets() {
  const { user } = useAuth()
  const canDecide = user?.role === "SuperAdmin" || user?.role === "HR" || user?.role === "Manager"
  const [employees, setEmployees] = useState<Employee[]>([])
  const [selected, setSelected] = useState<string>("")
  const [timesheets, setTimesheets] = useState<Timesheet[]>([])
  const [corrections, setCorrections] = useState<TimeCorrection[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [note, setNote] = useState("")
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")
  const [error, setError] = useState<unknown | null>(null)

  const load = useCallback(async (employeeId: string) => {
    setLoading(true); setError(null); setNotice("")
    try {
      const params = employeeId ? { employee_id: employeeId } : {}
      const [t, c] = await Promise.all([
        api.get("/time/timesheets", { params }),
        api.get("/time/corrections", { params }),
      ])
      setTimesheets(t.data ?? [])
      setCorrections(c.data ?? [])
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [])

  useEffect(() => {
    fetchAllEmployees().then(({ items }) => setEmployees(items)).catch(() => setEmployees([]))
    load("")
  }, [load])

  const act = async (key: string, fn: () => Promise<unknown>, msg: string) => {
    setBusy(key); setNotice(""); setActionError("")
    try {
      await fn()
      await load(selected)
      setNotice(msg)
    } catch (e) { setActionError(errorMessage(e, "The action could not be completed.")) } finally { setBusy("") }
  }

  const empName = (id: number) => {
    const e = employees.find((x) => x.id === id)
    return e ? `${e.first_name} ${e.last_name}` : `#${id}`
  }

  if (loading) return <Layout><LoadingRegion label="Timesheets"><p>Loading timesheets…</p></LoadingRegion></Layout>

  return (
    <Layout>
      <PageHeader compact title="Timesheets" description="Timesheet approve/return flows through the shared approval record; corrections keep orig + requested + reason history." />
      <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        {!!error && <Alert tone="error">Timesheets could not be loaded. Use Reload to retry.</Alert>}

        <SectionCard compact title="Timesheets" description="Approve via the queue API; return needs a note and reopens the sheet for resubmission.">
          <div className="flex flex-wrap items-center gap-3 mb-4">
            <label htmlFor="ts-emp" className="text-sm">Employee</label>
            <select id="ts-emp" className="input" value={selected} onChange={(e) => { setSelected(e.target.value); load(e.target.value) }}>
              <option value="">All visible</option>
              {employees.map((e) => <option key={e.id} value={e.id}>{e.first_name} {e.last_name}</option>)}
            </select>
            <input className="input" placeholder="Return note (required to return)" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Return note" />
            <Button variant="secondary" size="sm" type="button" onClick={() => load(selected)}>Reload</Button>
          </div>
          {timesheets.length === 0 ? (
            <EmptyState title="No timesheets" description="Generate and submit a timesheet first." />
          ) : (
            <Table
              columns={[
                { key: "employee", header: "Employee", accessor: (t) => empName(t.employee_id) },
                { key: "period", header: "Period", accessor: (t) => <span className="whitespace-nowrap">{t.period_start} → {t.period_end}</span> },
                { key: "hours", header: "Hours", accessor: (t) => <span className="num">{t.total_hours}</span> },
                { key: "status", header: "Status", accessor: (t) => <StatusPill status={t.status} /> },
                {
                  key: "actions", header: "Decision", accessor: (t) => (
                    t.status === "Submitted" && canDecide ? (
                      <div className="flex items-center gap-2">
                        <Button variant="primary" size="xs" className="min-h-[44px]" disabled={busy === `a${t.id}`} type="button"
                          onClick={() => act(`a${t.id}`, () => api.post(`/approvals/by-subject/timesheet/${t.id}/approve`), "Timesheet approved")}>
                          Approve
                        </Button>
                        <Button variant="ghost" size="xs" className="min-h-[44px]" disabled={busy === `r${t.id}`} type="button"
                          onClick={() => {
                            if (!note.trim()) { setActionError("A note is required to return a timesheet."); return }
                            void act(`r${t.id}`, () => api.post(`/approvals/by-subject/timesheet/${t.id}/reject`, { note }), "Timesheet returned")
                          }}>
                          Return
                        </Button>
                      </div>
                    ) : <span className="text-xs text-fg-muted">{t.status === "Submitted" ? "Awaiting decision" : "Decided"}</span>
                  ),
                },
              ]}
              data={timesheets}
              keyAccessor={(t) => t.id}
              caption="Timesheets with queue-backed decisions"
              sortable={false}
            />
          )}
        </SectionCard>

        <SectionCard compact title="Correction requests" description="Orig values are never overwritten: the entry changes, the correction keeps the before-snapshot plus the requested times and the reason.">
          {corrections.length === 0 ? (
            <EmptyState title="No correction requests" description="Corrections filed by employees appear here." />
          ) : (
            <Table
              columns={[
                { key: "employee", header: "Employee", accessor: (c) => empName(c.employee_id) },
                { key: "date", header: "Work date", accessor: (c) => c.work_date },
                {
                  key: "change", header: "Orig → requested", accessor: (c) => (
                    <span className="text-xs whitespace-nowrap">
                      {(c.original_clock_in || "—")} → {(c.requested_clock_in || "—")}
                    </span>
                  ),
                },
                { key: "reason", header: "Reason", accessor: (c) => <span className="text-fg-muted">{c.reason || "—"}</span> },
                { key: "status", header: "Status", accessor: (c) => <StatusPill status={c.status} /> },
                { key: "note", header: "Decision note", accessor: (c) => <span className="text-fg-muted">{c.decision_note || "—"}</span> },
              ]}
              data={corrections}
              keyAccessor={(c) => c.id}
              caption="Time corrections with orig/new/reason history"
              sortable={false}
            />
          )}
        </SectionCard>
      </div>
    </Layout>
  )
}
