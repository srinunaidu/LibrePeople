/* PY-05 — Historical record + controlled correction (depends PY-04 + AD-07)
 * E-UX-02: the former random "record id" and discard-on-save note were removed.
 * Correction notes now persist per tenant via /clients/:id/settings
 * (keys historical_record_id / historical_correction_note, SuperAdmin only).
 * The PY-05 record endpoint is not shipped; this screen stores operator notes.
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import { Input,Alert, Button, EmptyState, LoadingRegion, PageHeader, SectionCard, RetryableAlert, TableSkeleton} from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { getClientIdBySlug, errorMessage } from "@/lib/api"

type AuditRow = {
  id: number
  actor_name?: string | null
  action: string
  entity_type: string
  entity_id?: number | null
  created_at?: string | null
}

function AuditTrailSection() {
  const [rows, setRows] = useState<AuditRow[] | null>(null)
  const [denied, setDenied] = useState(false)
  const [failed, setFailed] = useState<unknown | null>(null)
  const [chain, setChain] = useState<{ verified: boolean; checked_entries: number; head: string | null } | null>(null)
  const [chainError, setChainError] = useState<string | null>(null)
  const [busy, setBusy] = useState(true)

  const load = useCallback(async () => {
    setBusy(true)
    setFailed(null)
    setDenied(false)
    try {
      const { data } = await api.get("/admin/audit/?limit=25")
      setRows(data)
    } catch (e: any) {
      // FN-07: an unauthorised or anonymous caller gets 403 here (the
      // backend requires ADMIN_ROLES) — the section names the reason
      // instead of silently listing nothing.
      if (e?.response?.status === 403) {
        setDenied(true)
        setRows(null)
      } else {
        setFailed(e)
      }
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const verifyChain = async () => {
    setChainError(null)
    try {
      const { data } = await api.get("/admin/audit/verify")
      setChain({ verified: data.verified, checked_entries: data.checked_entries, head: data.head })
    } catch (e) {
      setChainError(errorMessage(e, "The chain could not be verified."))
    }
  }

  return (
    <SectionCard compact title="Audit trail" description="The 25 most recent recorded actions from the hash-chained trail (GET /admin/audit/*).">
      {busy ? (
        <LoadingRegion label="Audit trail"><TableSkeleton rows={4} cols={4} /></LoadingRegion>
      ) : denied ? (
        <EmptyState title="Not authorised" description="Your role cannot read the audit trail. It requires an admin role; anonymous and unauthorised callers get 403." />
      ) : failed ? (
        <RetryableAlert err={failed} title="The audit trail could not be read." fallback="The audit trail could not be read." onRetry={load} />
      ) : (
        <>
          <div className="flex items-center gap-3 mb-3">
            <Button variant="secondary" onClick={verifyChain}>Verify the chain</Button>
            {chain && (
              <p className="text-sm" role="status">
                {chain.verified
                  ? `Intact — ${chain.checked_entries} entries verified, head ${chain.head}.`
                  : "Broken — investigate before trusting these rows."}
              </p>
            )}
            {chainError && <p className="text-sm text-[var(--semantic-status-error)]">{chainError}</p>}
          </div>
          <ul className="divide-y divide-border text-sm">
            {(rows || []).map((r) => (
              <li key={r.id} className="py-2 flex flex-wrap gap-x-3 gap-y-1">
                <span className="font-mono text-text-secondary">#{r.id}</span>
                <span className="font-medium">{r.action}</span>
                <span className="text-text-secondary">{r.entity_type}{r.entity_id != null ? ` ${r.entity_id}` : ""}</span>
                {r.actor_name && <span className="text-text-secondary">by {r.actor_name}</span>}
                {r.created_at && <span className="text-text-secondary ml-auto">{new Date(r.created_at).toLocaleString()}</span>}
              </li>
            ))}
            {(rows || []).length === 0 && (
              <li className="py-2 text-text-secondary">No audit rows yet.</li>
            )}
          </ul>
        </>
      )}
    </SectionCard>
  )
}

export default function HistoricalRecord() {
  const { user } = useAuth()
  const [clientId, setClientId] = useState<number | null>(null)
  const canWrite = user?.role === "SuperAdmin"
  const [recordId, setRecordId] = useState("")
  const [correction, setCorrection] = useState("")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState("")
  const [actionError, setActionError] = useState("")
  const [error, setError] = useState<unknown | null>(null)

  const load = useCallback(async () => {
    if (!canWrite) { setLoading(false); return }
    setLoading(true); setError(null); setNotice("")
    const id = await getClientIdBySlug()
    setClientId(id)
    if (id === null) {
      setError("Could not resolve the company. Check the server connection and retry.");
      setLoading(false);
      return;
    }
    try {
      const { data } = await api.get(`/onboarding-portal/clients/${id}/settings`)
      const m: Record<string, string> = {}
      for (const s of data || []) (m as any)[s.key] = s.value
      setRecordId(m["historical_record_id"] || "")
      setCorrection(m["historical_correction_note"] || "")
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [canWrite])
  useEffect(() => { load() }, [load])

  const save = async () => {
    if (clientId === null) return
    if (!recordId.trim()) { setActionError("Record ID is required (e.g. a payslip or pay-run reference)."); return }
    if (!correction.trim()) { setActionError("Correction note is required."); return }
    setSaving(true); setNotice(""); setActionError("")
    try {
      await api.put(`/onboarding-portal/clients/${clientId}/settings/historical_record_id`, { value: recordId.trim() })
      await api.put(`/onboarding-portal/clients/${clientId}/settings/historical_correction_note`, { value: correction.trim() })
      await load()
      setNotice("Correction note saved.")
    } catch (e) { setActionError(errorMessage(e, "The correction note could not be saved.")) } finally { setSaving(false) }
  }

  if (loading) return <Layout><LoadingRegion label="Historical Record"><TableSkeleton rows={4} cols={4} /></LoadingRegion></Layout>

  // FN-07: the route admits SuperAdmin and HR (App.tsx); the correction
  // form stays SuperAdmin-only, while the audit trail below is readable by
  // either admin role and answers 403 to everyone else — including a direct
  // API call with no admin bearer.
  return (
    <Layout>
      <PageHeader compact title="Historical Record + Controlled Correction" description="PY-05 · operator correction notes persist via /clients/:id/settings (SuperAdmin). The PY-05 record endpoint is not shipped; notes are stored, not applied to payroll records." />
      <div className="max-w-3xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {actionError && <Alert tone="error">{actionError}</Alert>}
        {!!error && <RetryableAlert err={error} title="The historical correction note could not be read." fallback="The historical correction note could not be read." onRetry={load} />}
        {!canWrite && <EmptyState title="Corrections need SuperAdmin" description={`Correction notes require SuperAdmin; your role is ${user?.role || "unknown"}. The audit trail below is still available to admin roles.`} />}
        {canWrite && (
        <SectionCard compact title="Record correction" description="Operator notes stored per tenant; persisted across refresh and re-login.">
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="hr-record">Record ID</label>
              <Input id="hr-record" value={recordId} onChange={e => setRecordId(e.target.value)} disabled={!canWrite || saving || !clientId} className="font-medium" placeholder="e.g. payslip #123" />
            </div>
            <div>
              <label htmlFor="hr-note">Correction note</label>
              <Input id="hr-note" value={correction} onChange={e => setCorrection(e.target.value)} disabled={!canWrite || saving || !clientId} placeholder="e.g. Payroll period adjustment for Q3 …" />
            </div>
          </div>
          <Button onClick={save} disabled={!canWrite || saving || !clientId} className="mt-4">{saving ? "Saving…" : "Save correction"}</Button>
        </SectionCard>
        )}
        <AuditTrailSection />
        <div className="text-xs text-fg-muted">PY-05 · R3 · depends PY-04 + AD-07 · operator-noted changes only.</div>
      </div>
    </Layout>
  )
}