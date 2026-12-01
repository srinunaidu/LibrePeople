/* Wave 5 — Settings → Company edit flow for an existing tenant.
 *
 * SuperAdmin only (route + backend require_roles("SuperAdmin")). This is the
 * correction path after first-run setup — a different route from the /setup
 * wizard, which is public and runs once. Every save carries §5.1 validation
 * server-side; the response reports when the accent was adjusted for AA.
 */
import { useCallback, useEffect, useState } from "react"
import { Layout } from "@/components/Layout"
import { Input, Alert, Button, EmptyState, LoadingRegion, PageHeader, SectionCard, RetryableAlert } from "@/components/ui"
import { useAuth } from "@/context/AuthContext"
import api, { errorMessage } from "@/lib/api"

const TIMEZONES = [
  "Asia/Kolkata",
  "Asia/Dubai",
  "Asia/Singapore",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Australia/Sydney",
  "UTC",
]

export default function CompanySettings() {
  const { user } = useAuth()
  const canWrite = user?.role === "SuperAdmin"
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown | null>(null)
  const [actionError, setActionError] = useState("")
  const [notice, setNotice] = useState("")
  const [form, setForm] = useState({
    name: "",
    legal_name: "",
    display_name: "",
    timezone: "Asia/Kolkata",
    locale: "en-IN",
    currency: "INR",
    logo_url: "",
    primary_color: "#2563EB",
  })

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const { data } = await api.get("/onboarding-portal/company")
      setForm({
        name: data.name || "",
        legal_name: data.legal_name || "",
        display_name: data.display_name || "",
        timezone: data.timezone || "Asia/Kolkata",
        locale: data.locale || "en-IN",
        currency: data.currency || "INR",
        logo_url: data.logo_url || "",
        primary_color: data.primary_color || "#2563EB",
      })
    } catch (e) {
      setError(e)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }))

  const save = async () => {
    if (!canWrite) return
    if (!form.name.trim()) {
      setActionError("Company name is required.")
      return
    }
    setSaving(true)
    setNotice("")
    setActionError("")
    try {
      const { data } = await api.put("/onboarding-portal/company", {
        name: form.name.trim(),
        legal_name: form.legal_name.trim() || null,
        display_name: form.display_name.trim() || null,
        timezone: form.timezone,
        locale: form.locale,
        currency: form.currency,
        logo_url: form.logo_url.trim() || null,
        primary_color: form.primary_color,
      })
      setNotice(
        data?.accent_adjusted_for_AA
          ? `Saved. The accent did not meet WCAG AA contrast, so ${data.primary_color} is stored instead.`
          : "Company saved.",
      )
      await load()
    } catch (e) {
      setActionError(errorMessage(e, "The company could not be saved."))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Layout>
      <PageHeader title="Company" description="Company identity, locale and branding (SuperAdmin). First-run setup lives at /setup; this edits an existing tenant." />
      {loading ? (
        <LoadingRegion label="Company"><p className="text-sm text-text-secondary">Loading company…</p></LoadingRegion>
      ) : error ? (
        <RetryableAlert err={error} title="Company could not be loaded" fallback="The company could not be loaded." onRetry={() => load()} />
      ) : !canWrite ? (
        <EmptyState title="Not visible for your role" description={`Company settings require SuperAdmin; your role is ${user?.role || "unknown"}.`} />
      ) : (
        <SectionCard title="Company profile" description="Timezone, locale and currency default to India (Asia/Kolkata, en-IN, INR).">
          <div className="grid gap-4">
            {actionError && <Alert tone="error" title="Could not save">{actionError}</Alert>}
            {notice && <Alert tone="success" title="Saved">{notice}</Alert>}
            <div>
              <label htmlFor="company-name" className="block text-sm font-medium mb-1.5">Company name *</label>
              <Input id="company-name" value={form.name} onChange={set("name")} disabled={saving} />
            </div>
            <div className="grid sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="company-legal" className="block text-sm font-medium mb-1.5">Legal name</label>
                <Input id="company-legal" value={form.legal_name} onChange={set("legal_name")} disabled={saving} placeholder="Registered entity name" />
              </div>
              <div>
                <label htmlFor="company-display" className="block text-sm font-medium mb-1.5">Display name</label>
                <Input id="company-display" value={form.display_name} onChange={set("display_name")} disabled={saving} placeholder="Shown in the product" />
              </div>
            </div>
            <div className="grid sm:grid-cols-3 gap-4">
              <div>
                <label htmlFor="company-tz" className="block text-sm font-medium mb-1.5">Timezone</label>
                <select id="company-tz" className="input" value={form.timezone} onChange={set("timezone")} disabled={saving}>
                  {TIMEZONES.map((z) => <option key={z} value={z}>{z}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="company-locale" className="block text-sm font-medium mb-1.5">Locale</label>
                <Input id="company-locale" value={form.locale} onChange={set("locale")} disabled={saving} />
              </div>
              <div>
                <label htmlFor="company-currency" className="block text-sm font-medium mb-1.5">Currency</label>
                <Input id="company-currency" value={form.currency} onChange={set("currency")} disabled={saving} maxLength={3} />
              </div>
            </div>
            <div>
              <label htmlFor="company-logo" className="block text-sm font-medium mb-1.5">Logo URL</label>
              <Input id="company-logo" value={form.logo_url} onChange={set("logo_url")} disabled={saving} placeholder="https://…/logo.svg" />
            </div>
            <div>
              <label htmlFor="company-accent" className="block text-sm font-medium mb-1.5">Accent colour</label>
              <Input id="company-accent" value={form.primary_color} onChange={set("primary_color")} disabled={saving} className="font-mono" />
              <p className="text-xs text-text-secondary mt-1">
                Must meet WCAG AA contrast. A failing colour is adjusted automatically and the stored value is reported.
              </p>
            </div>
            <div>
              <Button onClick={save} disabled={saving}>{saving ? "Saving…" : "Save company"}</Button>
            </div>
          </div>
        </SectionCard>
      )}
    </Layout>
  )
}
