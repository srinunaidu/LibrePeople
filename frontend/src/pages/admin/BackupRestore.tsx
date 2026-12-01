/* Wave7 — Backup & restore verification (SuperAdmin only).
 *
 * Reads GET /api/v1/admin/status (backup block + warnings): whether a
 * backup is arranged, when the last one succeeded, whether it is stale,
 * and the last PROVEN restore drill (at/target/result). No settings are
 * read and none are rendered — the panel never exposes raw settings
 * values (criterion 8 / FN-02). There is no "Run backup" button: the
 * backup itself is an operator procedure (docs/runbooks/logical-backup-drill.md);
 * this screen proves the arrangement and the drill, it does not claim to
 * perform one.
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import {Alert, Button, EmptyState, LoadingRegion, PageHeader, SectionCard, RetryableAlert, StatusPill} from "@/components/ui"
import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"

type LastDrill = { at: string | null; target: string | null; result: string | null } | null
type BackupBlock = {
  configured: boolean
  schedule: string
  last_success_at: string | null
  stale: boolean | null
  last_drill: LastDrill
}

export default function BackupRestore() {
  const { user } = useAuth()
  const canView = user?.role === "SuperAdmin"

  const [backup, setBackup] = useState<BackupBlock | null>(null)
  const [warnings, setWarnings] = useState<{ code: string; message: string }[]>([])
  const [checkedAt, setCheckedAt] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState<unknown | null>(null)

  const load = useCallback(async () => {
    if (!canView) { setLoading(false); return }
    setLoading(true); setError(null); setNotice("")
    try {
      const { data } = await api.get("/admin/status")
      setBackup(data?.backup ?? null)
      setWarnings(Array.isArray(data?.warnings) ? data.warnings : [])
      setCheckedAt(data?.checked_at ?? null)
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [canView])

  useEffect(() => { load() }, [load])

  if (!canView) return <Layout><EmptyState title="Not visible for your role" description={`This screen requires SuperAdmin; your role is ${user?.role || "unknown"}.`} /></Layout>

  if (loading) return <Layout><LoadingRegion label="Backup & Restore">Loading backup status…</LoadingRegion></Layout>

  const drill = backup?.last_drill ?? null
  const backupWarnings = warnings.filter((w) => w.code === "backup_not_configured" || w.code === "backup_stale")

  return (
    <Layout>
      <PageHeader compact title="Backup & Restore" description="Wave7 · backup arrangement + last proven restore drill from GET /admin/status. No settings are read or shown." />
      <div className="max-w-3xl mx-auto px-6 py-10 space-y-8">
        {notice && <Alert tone="success">{notice}</Alert>}
        {!!error && <RetryableAlert err={error} title="The backup status could not be read." fallback="The backup status could not be read." onRetry={load} />}

        <SectionCard compact title="Backup arrangement" description="Operator-arranged backups, reported by the status endpoint (read-only).">
          <div className="grid sm:grid-cols-3 gap-4 text-sm">
            <div><div className="text-xs text-fg-muted">Configured</div><div className="font-semibold">{backup?.configured ? "Yes" : "No"}</div></div>
            <div><div className="text-xs text-fg-muted">Schedule</div><div className="font-semibold">{backup?.schedule ?? "—"}</div></div>
            <div><div className="text-xs text-fg-muted">Last success</div><div className="font-semibold">{backup?.last_success_at ?? "—"}</div></div>
          </div>
          <div className="mt-3 flex items-center gap-2">
            <span className="text-xs text-fg-muted">Freshness</span>
            {backup?.stale == null ? <StatusPill status="Unknown" /> : backup.stale ? <StatusPill status="Stale" /> : <StatusPill status="Fresh" />}
          </div>
          {backupWarnings.map((w) => <Alert tone="warning" key={w.code}>{w.message}</Alert>)}
        </SectionCard>

        <SectionCard compact title="Last proven restore drill" description="Timestamp + disposable target + result. A drill that was never recorded is shown as none — never invented.">
          {drill ? (
            <div className="grid sm:grid-cols-3 gap-4 text-sm">
              <div><div className="text-xs text-fg-muted">When</div><div className="font-semibold">{drill.at ?? "—"}</div></div>
              <div><div className="text-xs text-fg-muted">Target</div><div className="font-semibold break-all">{drill.target ?? "—"}</div></div>
              <div><div className="text-xs text-fg-muted">Result</div><div className="font-semibold">{drill.result ?? "—"}</div></div>
            </div>
          ) : (
            <EmptyState title="No restore drill recorded" description="Run the drill in docs/runbooks/logical-backup-drill.md against a disposable database, then record BACKUP_LAST_DRILL_* so this panel can prove it." />
          )}
        </SectionCard>

        <SectionCard compact title="Operator procedure" description="Backups and restores run outside the app (the status endpoint is read-only by design).">
          <ol className="list-decimal ml-5 space-y-1 text-sm text-fg-muted">
            <li>Dump: <code className="font-mono">cd backend &amp;&amp; python -m scripts.backup_logical --out &lt;artifact&gt;</code></li>
            <li>Restore into an <em>empty</em> database (exact commands in the runbook), then <code className="font-mono">python -m scripts.migrate status</code> on it.</li>
            <li>Record the drill (<code className="font-mono">BACKUP_LAST_DRILL_AT / _TARGET / _RESULT</code>) — this panel proves it.</li>
          </ol>
          <div className="mt-4 flex items-center gap-2">
            <Button variant="secondary" onClick={async () => { await load(); setNotice("Backup status refreshed.") }}>Refresh status</Button>
            {checkedAt && <span className="text-xs text-fg-muted">Checked at {checkedAt}</span>}
          </div>
        </SectionCard>

        <div className="text-xs text-fg-muted">Wave7 · backup status + drill evidence from /admin/status; no settings values are read or rendered.</div>
      </div>
    </Layout>
  )
}
