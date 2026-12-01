import { Layout } from "@/components/Layout"
import { PageHeader, SectionCard } from "@/components/ui"

/**
 * Blocked page for unknown / missing roles.
 *
 * Deliberately minimal: no KPIs, no queue counts, and no links into HR data
 * (no People/Time/Leave/Reports navigation). The workspace rail, bottom bar,
 * palette, and breadcrumbs already hide HR sections for unrecognised roles;
 * this page adds no links of its own.
 */
export default function DashboardFallback() {
  return (
    <Layout>
      <PageHeader
        compact
        title="Access restricted"
        description="Your account role isn't recognised, so there's no home screen available for you."
      />
      <SectionCard compact title="No workspace available" description="What you can do next.">
        <p className="text-sm text-fg-muted">
          Please contact your administrator to confirm your account role, then sign in again.
        </p>
      </SectionCard>
    </Layout>
  )
}
