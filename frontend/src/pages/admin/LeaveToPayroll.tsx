/* Wave 4 — approved leave → payroll (read-only).
 * The leave lane's half of the handoff: the approved leave of a period,
 * quantified. The payroll lane consumes it; nothing here writes payroll.
 * Real endpoint (backend/app/api/v1/endpoints/leave.py):
 *   GET /leave/payroll-input?period_start=&period_end=
 */
import { useState } from "react"
import { Layout } from "@/components/Layout"
import { Button, EmptyState, PageHeader, SectionCard, Alert, Table } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"

interface PayrollEntry {
  employee_id: number
  leave_type_id: number
  leave_type_code: string
  is_paid: boolean
  leave_request_id: number
  start_date: string
  end_date: string
  quantity_days: number
}

export default function LeaveToPayroll() {
  const { user } = useAuth()
  const canRead = user?.role === "SuperAdmin" || user?.role === "HR" || user?.role === "PayrollViewer"
  const [start, setStart] = useState("")
  const [end, setEnd] = useState("")
  const [entries, setEntries] = useState<PayrollEntry[]>([])
  const [total, setTotal] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")

  const load = async () => {
    if (!start || !end) { setActionError("Choose a period start and end first."); return }
    setBusy(true); setNotice(""); setActionError("")
    try {
      const { data } = await api.get("/leave/payroll-input", { params: { period_start: start, period_end: end } })
      setEntries(data.entries ?? [])
      setTotal(data.total_days ?? 0)
      setNotice(`Read-only export: ${data.entries?.length ?? 0} approved leave rows, ${data.total_days ?? 0} days. Nothing here writes payroll.`)
    } catch (e) { setActionError(errorMessage(e, "The payroll input could not be read.")) } finally { setBusy(false) }
  }

  if (!canRead) {
    return <Layout><EmptyState title="Not visible for your role" description={`The payroll input requires SuperAdmin, HR or PayrollViewer; your role is ${user?.role || "unknown"}.`} /></Layout>
  }

  return (
    <Layout>
      <PageHeader compact title="Leave → payroll" description="Approved leave of a period, quantified, for the payroll lane. Read-only: this screen never writes payroll." />
      <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        <SectionCard compact title="Payroll input" description="Straddling leave is split between periods, so a pay run never takes the whole of it.">
          <div className="flex flex-wrap items-end gap-3 mb-4">
            <div className="field">
              <label htmlFor="lp-start" className="field-label">Period start</label>
              <input id="lp-start" type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="lp-end" className="field-label">Period end</label>
              <input id="lp-end" type="date" className="input" value={end} onChange={(e) => setEnd(e.target.value)} />
            </div>
            <Button disabled={busy} type="button" onClick={load}>{busy ? "Reading…" : "Read payroll input"}</Button>
          </div>
          {entries.length === 0 ? (
            <EmptyState title="No rows yet" description="Read a period to see the approved leave it holds." />
          ) : (
            <>
              <Table
                columns={[
                  { key: "employee", header: "Employee", accessor: (e) => `#${e.employee_id}` },
                  { key: "type", header: "Type", accessor: (e) => <span className="font-mono">{e.leave_type_code}</span> },
                  { key: "window", header: "In period", accessor: (e) => <span className="whitespace-nowrap">{e.start_date} → {e.end_date}</span> },
                  { key: "qty", header: "Days", accessor: (e) => <span className="num font-medium">{e.quantity_days}</span> },
                  { key: "paid", header: "Paid", accessor: (e) => (e.is_paid ? "Yes" : "No") },
                ]}
                data={entries}
                keyAccessor={(e) => `${e.leave_request_id}-${e.start_date}`}
                caption="Approved leave quantified for payroll (read-only)"
                sortable={false}
              />
              <p className="text-sm mt-3">Total: <span className="num font-medium">{total}d</span></p>
            </>
          )}
        </SectionCard>
      </div>
    </Layout>
  )
}
