/* Wave 4 — leave types admin (seeded/configured types, manual grants).
 * Types are listed and managed here; entitlements are manual copies
 * (FN-10): the ledger flags them, and no accrual job runs.
 * Real endpoints (backend/app/api/v1/endpoints/leave.py):
 *   GET/POST /leave/types   PUT /leave/types/{id}
 *   POST /leave/entitlements/manual-grant {employee_id, leave_type_id,
 *     entitlement_year, days, description?} → reference_type manual_grant
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import { Button, EmptyState, LoadingRegion, PageHeader, SectionCard, Alert, Table, StatusPill } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"
import { fetchAllEmployees } from "@/lib/employees"
import type { Employee } from "@/types"

interface LeaveType {
  id: number
  name: string
  code: string
  is_paid: boolean
  max_days_per_year: number
  is_active: boolean
}

export default function LeaveTypes() {
  const { user } = useAuth()
  const canWrite = user?.role === "SuperAdmin" || user?.role === "HR"
  const [types, setTypes] = useState<LeaveType[]>([])
  const [employees, setEmployees] = useState<Employee[]>([])
  const [form, setForm] = useState({ name: "", code: "", max_days_per_year: 20, is_paid: true })
  const [grant, setGrant] = useState({ employee_id: "", leave_type_id: "", entitlement_year: new Date().getFullYear(), days: 1, description: "" })
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState("")
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")
  const [error, setError] = useState<unknown | null>(null)

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const { data } = await api.get("/leave/types")
      setTypes(data ?? [])
      fetchAllEmployees().then(({ items }) => setEmployees(items)).catch(() => setEmployees([]))
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])

  const save = async () => {
    if (!form.name.trim() || !form.code.trim()) { setActionError("Name and code are required."); return }
    setBusy("save"); setNotice(""); setActionError("")
    try {
      await api.post("/leave/types", form)
      setForm({ name: "", code: "", max_days_per_year: 20, is_paid: true })
      await load()
      setNotice("Leave type saved.")
    } catch (e) { setActionError(errorMessage(e, "The leave type could not be saved.")) } finally { setBusy("") }
  }

  const manualGrant = async () => {
    if (!grant.employee_id || !grant.leave_type_id || grant.days <= 0) {
      setActionError("Choose an employee, a type and a positive number of days.")
      return
    }
    setBusy("grant"); setNotice(""); setActionError("")
    try {
      await api.post("/leave/entitlements/manual-grant", {
        employee_id: Number(grant.employee_id),
        leave_type_id: Number(grant.leave_type_id),
        entitlement_year: Number(grant.entitlement_year),
        days: Number(grant.days),
        description: grant.description || undefined,
      })
      await load()
      setNotice("Manual grant recorded as a flagged ledger copy (FN-10) — no accrual job involved.")
    } catch (e) { setActionError(errorMessage(e, "The grant could not be recorded.")) } finally { setBusy("") }
  }

  if (!canWrite) return <Layout><EmptyState title="Not visible for your role" description={`Leave types require SuperAdmin or HR; your role is ${user?.role || "unknown"}.`} /></Layout>
  if (loading) return <Layout><LoadingRegion label="Leave types"><p>Loading leave types…</p></LoadingRegion></Layout>

  return (
    <Layout>
      <PageHeader compact title="Leave types" description="Seeded and configurable types; manual entitlement grants are ledger copies flagged as manual." />
      <div className="max-w-5xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        {!!error && <Alert tone="error">Leave types could not be loaded. Use Reload to retry.</Alert>}

        <SectionCard compact title="Types" description="From /leave/types — the same list the Leave page reads.">
          {types.length === 0 ? (
            <EmptyState title="No leave types" description="Seed the first type below." />
          ) : (
            <Table
              columns={[
                { key: "code", header: "Code", accessor: (t) => <span className="font-mono">{t.code}</span> },
                { key: "name", header: "Name", accessor: (t) => t.name },
                { key: "days", header: "Days/year", accessor: (t) => <span className="num">{t.max_days_per_year}</span> },
                { key: "paid", header: "Paid", accessor: (t) => (t.is_paid ? "Yes" : "No") },
                { key: "status", header: "Status", accessor: (t) => <StatusPill status={t.is_active ? "Active" : "Inactive"} /> },
              ]}
              data={types}
              keyAccessor={(t) => t.id}
              caption="Configured leave types"
              sortable={false}
            />
          )}
          <div className="grid sm:grid-cols-2 gap-3 mt-4">
            <input className="input" placeholder="Name (e.g. Annual)" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} aria-label="Type name" />
            <input className="input font-mono" placeholder="Code (e.g. ANNUAL)" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} aria-label="Type code" />
            <input className="input" type="number" placeholder="Days per year" value={form.max_days_per_year} onChange={(e) => setForm({ ...form, max_days_per_year: Number(e.target.value) })} aria-label="Days per year" />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.is_paid} onChange={(e) => setForm({ ...form, is_paid: e.target.checked })} /> Paid
            </label>
          </div>
          <Button className="mt-4" disabled={busy === "save"} type="button" onClick={save}>{busy === "save" ? "Saving…" : "Save leave type"}</Button>
        </SectionCard>

        <SectionCard compact title="Manual entitlement grant" description="A ledger copy flagged as manual (FN-10). Verify it on the Leave ledger: the row carries reference_type manual_grant.">
          <div className="grid sm:grid-cols-2 gap-3">
            <select className="input" value={grant.employee_id} onChange={(e) => setGrant({ ...grant, employee_id: e.target.value })} aria-label="Employee">
              <option value="">Employee…</option>
              {employees.map((e) => <option key={e.id} value={e.id}>{e.first_name} {e.last_name}</option>)}
            </select>
            <select className="input" value={grant.leave_type_id} onChange={(e) => setGrant({ ...grant, leave_type_id: e.target.value })} aria-label="Leave type">
              <option value="">Leave type…</option>
              {types.map((t) => <option key={t.id} value={t.id}>{t.code}</option>)}
            </select>
            <input className="input" type="number" placeholder="Year" value={grant.entitlement_year} onChange={(e) => setGrant({ ...grant, entitlement_year: Number(e.target.value) })} aria-label="Year" />
            <input className="input" type="number" min={0.5} step={0.5} placeholder="Days" value={grant.days} onChange={(e) => setGrant({ ...grant, days: Number(e.target.value) })} aria-label="Days" />
            <input className="input sm:col-span-2" placeholder="Description (optional)" value={grant.description} onChange={(e) => setGrant({ ...grant, description: e.target.value })} aria-label="Description" />
          </div>
          <Button className="mt-4" disabled={busy === "grant"} type="button" onClick={manualGrant}>{busy === "grant" ? "Granting…" : "Record manual grant"}</Button>
        </SectionCard>
      </div>
    </Layout>
  )
}
