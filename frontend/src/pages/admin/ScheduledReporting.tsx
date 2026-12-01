/* AN-08 — Scheduled reporting (retired shim).
 * Wave 2 nav cutover: the schedule-configuration shim control is removed and
 * /admin/scheduled-reporting redirects (replace) to the live Reports module.
 * This file stays so the path keeps resolving (pointer page, never a 404).
 * Uses the real /clients/:slug/feature-flags endpoint for the reachability
 * read; no fabricated reporting data.
 */
import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { Layout } from "@/components/Layout"
import { Alert, EmptyState, LoadingRegion, PageHeader, RetryableAlert, SectionCard, TableSkeleton } from "@/components/ui"

import { useAuth } from "@/context/AuthContext"
import api, { getClientIdBySlug } from "@/lib/api"

export default function ScheduledReporting() {
  const { user } = useAuth()

  const canWrite = user?.role === "SuperAdmin"
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState<unknown | null>(null)

  const load = useCallback(async () => {
    if (!canWrite) { setLoading(false); return }
    setLoading(true); setError(null); setNotice("")
    const id = await getClientIdBySlug()
    if (id === null) {
      setError("Could not resolve the company. Check the server connection and retry.");
      setLoading(false);
      return;
    }
    try {
      await api.get(`/onboarding-portal/clients/${id}/feature-flags`)
      setNotice("Scheduled reporting lives in Reports — this screen is retired.")
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [canWrite])
  useEffect(() => { load() }, [load])

  if (!canWrite) return <Layout><EmptyState title="Not visible for your role" description={`This screen requires SuperAdmin; your role is ${user?.role || "unknown"}.`} /></Layout>

  if (loading) return <Layout><LoadingRegion label="Scheduled Reporting"><TableSkeleton rows={4} cols={4} /></LoadingRegion></Layout>

  return (
    <Layout>
      <PageHeader compact title="Scheduled Reporting" description="AN-08 · this shim screen is retired — reporting lives in Reports." />
      <div className="max-w-3xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {!!error && <RetryableAlert err={error} title="The scheduled reporting could not be read." fallback="The scheduled reporting could not be read." onRetry={load} />}
        <SectionCard compact title="Moved to Reports" description="Schedules are managed from the live Reports module.">
          <Link to="/reports">Go to Reports</Link>
        </SectionCard>
        <div className="text-xs text-fg-muted">AN-08 · shim retired in the Wave 2 nav cutover.</div>
      </div>
    </Layout>
  )
}
