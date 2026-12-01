import { Navigate } from "react-router-dom"

/**
 * Wave 2 nav cutover — the single shared alias/hidden redirect.
 *
 * Every short-code path in `ADMIN_ALIASES` and every hidden (flag-only/shim)
 * path in `HIDDEN_REDIRECTS` (lib/nav.ts) renders through this component as a
 * guarded `<Navigate replace>`: one hop to a final rendering canonical route,
 * never alias→alias and never a second redirect implementation.
 */
export function AliasRedirect({ to }: { to: string }) {
  return <Navigate to={to} replace />
}
