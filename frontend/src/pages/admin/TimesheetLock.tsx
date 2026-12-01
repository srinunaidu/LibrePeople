/* Wave 4 — attendance period lock guard.
 * A locked period refuses every time write inside it; reopening flips the
 * flag rather than deleting the row, so lock history is kept.
 * Real endpoints (backend/app/api/v1/endpoints/time_attendance.py):
 *   GET  /time/period-locks/status?period_start=&period_end=
 *   POST /time/period-locks/lock    POST /time/period-locks/reopen
 */
import { useState } from "react"
import { Layout } from "@/components/Layout"
import { Button, EmptyState, PageHeader, SectionCard, Alert, StatusPill } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"

export default function TimesheetLock() {
  const { user } = useAuth()
  const canWrite = user?.role === "SuperAdmin" || user?.role === "HR"
  const [start, setStart] = useState("")
  const [end, setEnd] = useState("")
  const [locked, setLocked] = useState<boolean | null>(null)
  const [busy, setBusy] = useState("")
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")

  const check = async () => {
    if (!start || !end) { setActionError("Choose a period start and end first."); return }
    setBusy("check"); setNotice(""); setActionError("")
    try {
      const { data } = await api.get("/time/period-locks/status", { params: { period_start: start, period_end: end } })
      setLocked(data.is_locked)
      setNotice(`Period ${start} → ${end} is ${data.is_locked ? "locked: time writes inside it are refused" : "open"}.`)
    } catch (e) { setActionError(errorMessage(e, "The lock status could not be read.")) } finally { setBusy("") }
  }

  const lock = async (reopen: boolean) => {
    if (!start || !end) { setActionError("Choose a period start and end first."); return }
    setBusy(reopen ? "reopen" : "lock"); setNotice(""); setActionError("")
    try {
      await api.post(`/time/period-locks/${reopen ? "reopen" : "lock"}`, { period_start: start, period_end: end })
      setLocked(!reopen)
      setNotice(reopen ? "Period reopened — the lock row is kept as history." : "Period locked — time writes inside it are now refused.")
    } catch (e) { setActionError(errorMessage(e, "The lock could not be changed.")) } finally { setBusy("") }
  }

  if (!canWrite) {
    return <Layout><EmptyState title="Not visible for your role" description={`Period locks require SuperAdmin or HR; your role is ${user?.role || "unknown"}.`} /></Layout>
  }

  return (
    <Layout>
      <PageHeader compact title="Timesheet lock" description="Lock guard: a locked attendance period refuses clock, entry, timesheet and correction writes inside it." />
      <div className="max-w-3xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        <SectionCard compact title="Period lock" description="Locks close every work day from start through end, inclusive.">
          <div className="flex flex-wrap items-end gap-3 mb-4">
            <div className="field">
              <label htmlFor="tl-start" className="field-label">Period start</label>
              <input id="tl-start" type="date" className="input" value={start} onChange={(e) => setStart(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="tl-end" className="field-label">Period end</label>
              <input id="tl-end" type="date" className="input" value={end} onChange={(e) => setEnd(e.target.value)} />
            </div>
            <Button variant="secondary" disabled={busy === "check"} type="button" onClick={check}>Check status</Button>
            <Button variant="primary" disabled={busy === "lock"} type="button" onClick={() => lock(false)}>Lock</Button>
            <Button variant="ghost" disabled={busy === "reopen"} type="button" onClick={() => lock(true)}>Reopen</Button>
          </div>
          {locked !== null && (
            <p className="text-sm">Status: <StatusPill status={locked ? "Locked" : "Open"} /></p>
          )}
        </SectionCard>
      </div>
    </Layout>
  )
}
