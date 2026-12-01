import { useAuth } from "@/context/AuthContext"
import { useTenant } from "@/context/TenantContext"
import { Layout } from "@/components/Layout"
import { PageHeader, SectionCard, Button } from "@/components/ui"
import { useTenantNav } from "@/lib/tenantPath"
import { useNavigate } from "react-router-dom"
import AssociateHome from "@/components/home/AssociateHome"
import ManagerHome from "@/components/home/ManagerHome"
import HRHome from "@/components/home/HRHome"
import PayrollHome from "@/components/home/PayrollHome"
import SuperAdminHome from "@/components/home/SuperAdminHome"
import DashboardFallback from "@/components/home/DashboardFallback"

/**
 * Role-based home screen.
 *
 * The dashboard route stays the same; the component rendered depends on the
 * user's role. Unknown / missing roles fall back to a blocked page with no
 * navigation into HR data. A missing company record is handled here (not in
 * the global shell): SuperAdmin sees a setup checklist, other roles see a
 * plain sentence.
 */
export default function Dashboard() {
  const { user } = useAuth()
  const { tenant, loading: tenantLoading } = useTenant()
  const role = user?.role

  // Missing company (GET /onboarding-portal/company returned nothing or the
  // request failed): no global branding alert — Home owns the copy.
  if (!tenantLoading && tenant === null) {
    return role === "SuperAdmin" ? <MissingCompanySetup /> : <MissingCompanyNotice />
  }

  switch (role) {
    case "Associate":
    case "Employee":
      return <AssociateHome />
    case "Manager":
      return <ManagerHome />
    case "HR":
      return <HRHome />
    case "PayrollViewer":
      return <PayrollHome />
    case "SuperAdmin":
      return <SuperAdminHome />
    default:
      return <DashboardFallback />
  }
}

function MissingCompanySetup() {
  const navigate = useNavigate()
  const tenantNav = useTenantNav()
  return (
    <Layout>
      <PageHeader
        compact
        title="Set up your company"
        description="Your company record isn't set up yet. Complete these steps to finish onboarding."
      />
      <SectionCard compact title="Setup checklist" description="Complete each step to activate the workspace.">
        <ul className="divide-y divide-border-subtle">
          <li className="flex items-center justify-between gap-3 px-5 py-3">
            <span className="text-sm text-fg">Add your company details</span>
            <Button size="sm" variant="secondary" onClick={() => navigate("/setup")}>
              Open setup wizard
            </Button>
          </li>
          <li className="flex items-center justify-between gap-3 px-5 py-3">
            <span className="text-sm text-fg">Configure company branding</span>
            <Button size="sm" variant="secondary" onClick={() => navigate(tenantNav.to("/admin/branding"))}>
              Open branding
            </Button>
          </li>
          <li className="flex items-center justify-between gap-3 px-5 py-3">
            <span className="text-sm text-fg">Invite users to the workspace</span>
            <Button size="sm" variant="secondary" onClick={() => navigate(tenantNav.to("/admin/users"))}>
              Open user admin
            </Button>
          </li>
        </ul>
      </SectionCard>
    </Layout>
  )
}

function MissingCompanyNotice() {
  return (
    <Layout>
      <PageHeader
        compact
        title="Workspace not ready"
        description="Your company workspace isn't set up yet. Please contact your administrator."
      />
    </Layout>
  )
}
