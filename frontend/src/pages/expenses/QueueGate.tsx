/* Expense queue gate (§5.8, wave-6 honesty).
 * When the shared expense queue is not live, /expenses is hidden: the gate
 * renders a not-live notice instead of the claims UI, and the API refuses
 * the money path (create/submit/approve/mark-paid) with 409
 * expense_queue_not_live. The server is authoritative; this is only the UI.
 */
import { useEffect, useState, type ReactNode } from "react"
import { Layout } from "@/components/Layout"
import { Alert, LoadingRegion, PageHeader, TableSkeleton } from "@/components/ui"
import api, { errorMessage } from "@/lib/api"

export const QUEUE_NOT_LIVE_COPY =
  "The expense queue is not live. Claims cannot be created, submitted, approved or marked paid until the queue is enabled. In-flight claims are frozen."

export function useExpenseQueueLive(): { live: boolean | null; error: unknown } {
  const [live, setLive] = useState<boolean | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    let cancelled = false
    api
      .get("/expenses/queue-status")
      .then((res) => {
        if (!cancelled) setLive(res.data?.live !== false)
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err)
          // Fail open: a status read that fails is not proof the queue is
          // down. The money endpoints still gate server-side.
          setLive(true)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])
  return { live, error }
}

export function ExpenseQueueGate({ children }: { children: ReactNode }) {
  const { live, error } = useExpenseQueueLive()
  if (live === null) {
    return (
      <Layout>
        <LoadingRegion label="Checking the expense queue">
          <TableSkeleton rows={5} cols={5} />
        </LoadingRegion>
      </Layout>
    )
  }
  if (!live) {
    return (
      <Layout>
        <PageHeader compact title="Expenses" description="The shared expense queue." />
        <Alert tone="warning" title="The expense queue is not live">
          {error ? `${errorMessage(error, QUEUE_NOT_LIVE_COPY)} ` : ""}
          {QUEUE_NOT_LIVE_COPY}
        </Alert>
      </Layout>
    )
  }
  return <>{children}</>
}
