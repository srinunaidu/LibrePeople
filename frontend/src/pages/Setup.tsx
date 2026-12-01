/* Wave 5 — first-run setup wizard (company → admin → verify).
 *
 * This is the fresh-install path and nothing else: it is public because a
 * fresh install has no credentials yet, it redirects to /login once
 * GET /onboarding-portal/setup/status reports needs_setup: false, and it
 * never confuses itself with Settings → Company (/admin/company), which is
 * the SuperAdmin-only edit flow for an existing tenant.
 *
 * The admin step never takes a password: the SuperAdmin is created only via
 * ADMIN_INITIAL_PASSWORD (scripts/seed_admin.py). This screen only verifies
 * the env-bootstrapped account exists. No demo or placeholder content is
 * rendered anywhere in this flow.
 */
import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Button, Input, Alert, PageHeader, SectionCard, LoadingRegion, RetryableAlert } from "@/components/ui"
import api, { errorMessage } from "@/lib/api"

type SetupStatus = {
  needs_setup: boolean
  steps: { company: boolean; admin: boolean; verify: boolean }
  company: Record<string, any> | null
  has_admin: boolean
}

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

export default function Setup() {
  const navigate = useNavigate()
  const [status, setStatus] = useState<SetupStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<unknown | null>(null)
  const [step, setStep] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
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

  const load = async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const { data } = await api.get<SetupStatus>("/onboarding-portal/setup/status")
      setStatus(data)
      if (data.company) {
        setForm((f) => ({
          ...f,
          name: data.company?.name || f.name,
          legal_name: data.company?.legal_name || "",
          display_name: data.company?.display_name || "",
          timezone: data.company?.timezone || f.timezone,
          locale: data.company?.locale || f.locale,
          currency: data.company?.currency || f.currency,
          logo_url: data.company?.logo_url || "",
          primary_color: data.company?.primary_color || f.primary_color,
        }))
      }
      // Resume where the install left off.
      if (!data.steps.company) setStep(1)
      else if (!data.steps.admin) setStep(2)
      else setStep(3)
    } catch (e) {
      setLoadError(e)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }))

  const saveCompany = async () => {
    if (!form.name.trim()) {
      setError("Company name is required.")
      return
    }
    setBusy(true)
    setError(null)
    setNotice("")
    try {
      const payload: Record<string, string> = {
        name: form.name.trim(),
        slug: "default",
        timezone: form.timezone,
        locale: form.locale,
        currency: form.currency,
        primary_color: form.primary_color,
      }
      if (form.legal_name.trim()) payload.legal_name = form.legal_name.trim()
      if (form.display_name.trim()) payload.display_name = form.display_name.trim()
      if (form.logo_url.trim()) payload.logo_url = form.logo_url.trim()
      const { data } = await api.post("/onboarding-portal/setup/company", payload)
      if (data?.accent_adjusted_for_AA) {
        setNotice(
          `Saved. The accent did not meet WCAG AA contrast, so it was adjusted to ${data.primary_color} — that is what is stored.`,
        )
      }
      await load()
      setStep(2)
    } catch (e) {
      setError(errorMessage(e, "The company could not be saved."))
    } finally {
      setBusy(false)
    }
  }

  const verifyAdmin = async () => {
    setBusy(true)
    setError(null)
    setNotice("")
    try {
      await api.post("/onboarding-portal/setup/admin/verify")
      await load()
      setStep(3)
    } catch (e: any) {
      const detail = e?.response?.data?.detail
      setError(
        typeof detail === "string" && detail
          ? detail
          : "No active SuperAdmin yet. Create one on the server, then check again.",
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-h-screen bg-page flex flex-col">
      <header className="bg-surface border-b border-border">
        <div className="max-w-container mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex h-16 items-center">
            <span className="flex items-center gap-2.5">
              <span className="brand-mark" aria-hidden="true">K</span>
              <span className="text-[var(--font-size-lg)] font-bold text-[var(--semantic-brand-text)] tracking-tight">LibrePeople setup</span>
            </span>
          </div>
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="flex-1 mx-auto w-full max-w-2xl px-4 py-10">
        <PageHeader
          title="Set up your organisation"
          description={`Step ${Math.min(step, 3)} of 3 — ${step === 1 ? "company" : step === 2 ? "administrator" : "verify"}`}
        />
        {loading ? (
          <LoadingRegion label="Setup state"><p className="text-sm text-text-secondary">Checking setup state…</p></LoadingRegion>
        ) : loadError ? (
          <RetryableAlert
            err={loadError}
            title="Setup state is unreachable"
            fallback="The server could not be reached. Start it and retry."
            onRetry={() => load()}
          />
        ) : status && !status.needs_setup ? (
          <SectionCard title="Already set up" description="This install has a company and an administrator.">
            <p className="text-sm text-text-secondary mb-4">
              The setup wizard runs once, on a fresh install. To change company details now, a SuperAdmin uses Settings → Company.
            </p>
            <Button onClick={() => navigate("/login")}>Go to sign in</Button>
          </SectionCard>
        ) : (
          <div className="space-y-5">
            {error && <Alert tone="error" title="Something needs attention">{error}</Alert>}
            {notice && <Alert tone="success" title="Saved">{notice}</Alert>}

            {step === 1 && (
              <SectionCard title="1 · Company" description="Legal identity, locale and branding. Currency, timezone and locale default to India (INR, Asia/Kolkata, en-IN).">
                <div className="grid gap-4">
                  <div>
                    <label htmlFor="setup-name" className="block text-sm font-medium mb-1.5">Company name *</label>
                    <Input id="setup-name" value={form.name} onChange={set("name")} placeholder="Acme Pvt Ltd" />
                  </div>
                  <div className="grid sm:grid-cols-2 gap-4">
                    <div>
                      <label htmlFor="setup-legal" className="block text-sm font-medium mb-1.5">Legal name</label>
                      <Input id="setup-legal" value={form.legal_name} onChange={set("legal_name")} placeholder="Registered entity name" />
                    </div>
                    <div>
                      <label htmlFor="setup-display" className="block text-sm font-medium mb-1.5">Display name</label>
                      <Input id="setup-display" value={form.display_name} onChange={set("display_name")} placeholder="Shown in the product" />
                    </div>
                  </div>
                  <div className="grid sm:grid-cols-3 gap-4">
                    <div>
                      <label htmlFor="setup-tz" className="block text-sm font-medium mb-1.5">Timezone</label>
                      <select id="setup-tz" className="input" value={form.timezone} onChange={set("timezone")}>
                        {TIMEZONES.map((z) => <option key={z} value={z}>{z}</option>)}
                      </select>
                    </div>
                    <div>
                      <label htmlFor="setup-locale" className="block text-sm font-medium mb-1.5">Locale</label>
                      <Input id="setup-locale" value={form.locale} onChange={set("locale")} placeholder="en-IN" />
                    </div>
                    <div>
                      <label htmlFor="setup-currency" className="block text-sm font-medium mb-1.5">Currency</label>
                      <Input id="setup-currency" value={form.currency} onChange={set("currency")} placeholder="INR" maxLength={3} />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="setup-logo" className="block text-sm font-medium mb-1.5">Logo URL</label>
                    <Input id="setup-logo" value={form.logo_url} onChange={set("logo_url")} placeholder="https://…/logo.svg" />
                  </div>
                  <div>
                    <label htmlFor="setup-accent" className="block text-sm font-medium mb-1.5">Accent colour</label>
                    <Input id="setup-accent" value={form.primary_color} onChange={set("primary_color")} placeholder="#2563EB" className="font-mono" />
                    <p className="text-xs text-text-secondary mt-1">
                      Must meet WCAG AA contrast. A failing colour is adjusted automatically and the stored value is reported — never kept as submitted.
                    </p>
                  </div>
                  <Button onClick={saveCompany} disabled={busy}>{busy ? "Saving…" : "Save company & continue"}</Button>
                </div>
              </SectionCard>
            )}

            {step === 2 && (
              <SectionCard title="2 · Administrator" description="The first SuperAdmin is created on the server — never in this browser.">
                <p className="text-sm text-text-secondary mb-3">
                  On the server, with the database configured, run:
                </p>
                <code className="block text-xs font-mono bg-surface-inset border border-border rounded p-3 mb-3 break-all">
                  ADMIN_INITIAL_PASSWORD='&lt;a strong password&gt;' python -m scripts.seed_admin
                </code>
                <p className="text-xs text-text-secondary mb-4">
                  The password travels only through the server environment. It is never typed here, sent to any API, or written to any log.
                </p>
                <div className="flex gap-3">
                  <Button onClick={verifyAdmin} disabled={busy}>{busy ? "Checking…" : "I ran it — check again"}</Button>
                  <Button variant="secondary" onClick={() => setStep(1)}>Back to company</Button>
                </div>
              </SectionCard>
            )}

            {step === 3 && (
              <SectionCard title="3 · Verify" description="Confirm what the install holds, then sign in.">
                <ul className="text-sm space-y-2 mb-4">
                  <li>Company: <strong>{status?.company?.display_name || status?.company?.name || "—"}</strong>
                    {status?.company && ` · ${status.company.timezone} · ${status.company.locale} · ${status.company.currency}`}
                  </li>
                  <li>Administrator: <strong>{status?.has_admin ? "present" : "missing"}</strong></li>
                </ul>
                <div className="flex gap-3">
                  <Button onClick={() => load()} disabled={busy}>Refresh</Button>
                  <Button variant="secondary" onClick={() => navigate("/login")}>Go to sign in</Button>
                </div>
                <p className="text-xs text-text-secondary mt-4">
                  <Link className="underline" to="/login">Sign in</Link> with the administrator account to continue. The audit trail records the setup entries above.
                </p>
              </SectionCard>
            )}
          </div>
        )}
      </main>
    </div>
  )
}
