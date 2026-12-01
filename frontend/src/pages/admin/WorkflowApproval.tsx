/* Wave 4 — the shared approval queue (§5.7).
 * One queue driving leave (§5.3) and time (§5.4): leave_request + timesheet
 * subjects with age-days, approve/reject (+mandatory note on reject), and
 * a delegation indicator. No expense queue UI in this tier.
 * Real endpoints (backend/app/api/v1/endpoints/approvals.py):
 *   GET  /approvals/queue?status=&subject_type=
 *   POST /approvals/{id}/approve  POST /approvals/{id}/reject {note!}
 *   GET/POST/DELETE /approvals/delegations (date-range delegation)
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import { Button, EmptyState, LoadingRegion, PageHeader, SectionCard, Alert, Table, StatusPill } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"

interface QueueItem {
  id: number
  subject_type: "leave_request" | "timesheet"
  subject_id: number
  status: string
  note?: string | null
  acted_at?: string | null
  approver_id?: number | null
  delegation_id?: number | null
  created_at?: string | null
  age_days: number
  employee_id?: number | null
  summary?: string | null
  delegated: boolean
}

interface Delegation {
  id: number
  delegator_id: number
  delegate_id: number
  start_date: string
  end_date: string
  is_active: boolean
  scope_note?: string | null
}

const canDecide = (role?: string) =>
  role === "SuperAdmin" || role === "HR" || role === "Manager"

export default function WorkflowApproval() {
  const { user } = useAuth()
  const [items, setItems] = useState<QueueItem[]>([])
  const [delegations, setDelegations] = useState<Delegation[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [noteById, setNoteById] = useState<Record<number, string>>({})
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")
  const [error, setError] = useState<unknown | null>(null)
  const [subjectFilter, setSubjectFilter] = useState("")

  const load = useCallback(async () => {
    setLoading(true); setError(null); setNotice("")
    try {
      const [q, d] = await Promise.all([
        api.get("/approvals/queue", { params: subjectFilter ? { subject_type: subjectFilter } : {} }),
        api.get("/approvals/delegations").catch(() => ({ data: [] })),
      ])
      setItems(q.data ?? [])
      setDelegations(d.data ?? [])
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [subjectFilter])

  useEffect(() => { if (canDecide(user?.role)) load() }, [load, user?.role])

  const decide = async (id: number, approved: boolean) => {
    const note = (noteById[id] || "").trim()
    if (!approved && !note) {
      setActionError("A note is required to reject — it is stored on the shared record.")
      return
    }
    setBusy(`${approved ? "a" : "r"}${id}`); setNotice(""); setActionError("")
    try {
      await api.post(`/approvals/${id}/${approved ? "approve" : "reject"}`, { note: note || undefined })
      setNoteById((m) => ({ ...m, [id]: "" }))
      await load()
      setNotice(`Approval #${id} ${approved ? "approved" : "rejected"}. The leave/timesheet record was updated in the same commit.`)
    } catch (e) { setActionError(errorMessage(e, "The decision could not be recorded.")) } finally { setBusy("") }
  }

  if (!canDecide(user?.role)) {
    return <Layout><EmptyState title="Not visible for your role" description={`The approval queue requires a deciding role (SuperAdmin, HR, Manager); your role is ${user?.role || "unknown"}.`} /></Layout>
  }

  if (loading) return <Layout><LoadingRegion label="Approval queue"><p>Loading the shared queue…</p></LoadingRegion></Layout>

  const today = new Date().toISOString().slice(0, 10)
  const activeDelegations = delegations.filter((d) => d.is_active && d.start_date <= today && d.end_date >= today)

  return (
    <Layout>
      <PageHeader compact title="Approval queue" description="One shared queue for leave requests and timesheets (§5.7). Deciding here updates the leave/timesheet record in the same commit — there is no divergent state. Rejections require a note." />
      <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        {!!error && <Alert tone="error">The queue could not be loaded. Use Reload to retry.</Alert>}

        <SectionCard compact title="Queue" description="Age-days is notify-only: no timers, no auto-escalation in this tier.">
          <div className="flex flex-wrap items-center gap-3 mb-4">
            <label htmlFor="wf-subject" className="text-sm">Subject</label>
            <select id="wf-subject" className="input" value={subjectFilter} onChange={(e) => setSubjectFilter(e.target.value)}>
              <option value="">leave + timesheet</option>
              <option value="leave_request">leave requests</option>
              <option value="timesheet">timesheets</option>
            </select>
            <Button variant="secondary" size="sm" type="button" onClick={load}>Reload</Button>
          </div>
          {items.length === 0 ? (
            <EmptyState title="Queue is clear" description="No pending leave requests or timesheets." />
          ) : (
            <Table
              columns={[
                { key: "age", header: "Age (days)", accessor: (i) => <span className="num font-medium">{i.age_days}</span> },
                { key: "subject", header: "Subject", accessor: (i) => <span className="whitespace-nowrap">{i.subject_type === "leave_request" ? "Leave" : "Timesheet"} #{i.subject_id}</span> },
                { key: "summary", header: "Detail", accessor: (i) => <span className="text-fg-muted">{i.summary || "—"}</span> },
                { key: "status", header: "Status", accessor: (i) => <StatusPill status={i.status} /> },
                {
                  key: "via", header: "Decides as", accessor: (i) => (
                    i.delegated
                      ? <span className="text-xs font-medium text-violet-600">delegate{(i.delegation_id ? ` #${i.delegation_id}` : "") || ""}</span>
                      : <span className="text-xs text-fg-muted">own authority</span>
                  ),
                },
                {
                  key: "actions", header: "Decision", accessor: (i) => (
                    <div className="flex flex-col gap-2 min-w-[220px]">
                      <input
                        className="input"
                        placeholder={i.status === "pending" ? "Note (required to reject)" : "Decision note"}
                        value={noteById[i.id] || ""}
                        onChange={(e) => setNoteById((m) => ({ ...m, [i.id]: e.target.value }))}
                        aria-label={`Decision note for approval ${i.id}`}
                      />
                      <div className="flex items-center gap-2">
                        <Button variant="primary" size="xs" className="min-h-[44px]" disabled={busy === `a${i.id}`} type="button"
                          onClick={() => decide(i.id, true)}>
                          Approve
                        </Button>
                        <Button variant="ghost" size="xs" className="min-h-[44px]" disabled={busy === `r${i.id}`} type="button"
                          onClick={() => decide(i.id, false)}>
                          Reject
                        </Button>
                      </div>
                    </div>
                  ),
                },
              ]}
              data={items}
              keyAccessor={(i) => i.id}
              caption="Shared approval queue: leave requests and timesheets"
              sortable={false}
            />
          )}
        </SectionCard>

        <SectionCard compact title="Active delegations" description="Date-range grants of approval authority. Out-of-range or revoked delegations fail closed (403).">
          {activeDelegations.length === 0 ? (
            <EmptyState title="No active delegations" description="A manager or HR member can grant one; the delegate then decides exactly what the delegator could decide, only inside the range." />
          ) : (
            <Table
              columns={[
                { key: "delegator", header: "From (user)", accessor: (d) => `#${d.delegator_id}` },
                { key: "delegate", header: "To (user)", accessor: (d) => `#${d.delegate_id}` },
                { key: "range", header: "Active range", accessor: (d) => <span className="whitespace-nowrap">{d.start_date} → {d.end_date}</span> },
                { key: "scope", header: "Scope", accessor: (d) => <span className="text-fg-muted">{d.scope_note || "—"}</span> },
              ]}
              data={activeDelegations}
              keyAccessor={(d) => d.id}
              caption="Active approval delegations"
              sortable={false}
            />
          )}
        </SectionCard>
      </div>
    </Layout>
  )
}
