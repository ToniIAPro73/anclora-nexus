import { NextResponse } from 'next/server'
import { getAncloraIdentityConfig } from '@/lib/anclora-identity/env'
import { buildIdentityLogoutUrl } from '@/lib/anclora-identity/logoutUrl'
import { clearNexusIdentitySession, getNexusIdentitySession } from '@/lib/anclora-identity/session'

export async function POST() {
  // Only people who signed in through Identity have a central session to end.
  const hadSession = Boolean(await getNexusIdentitySession())
  await clearNexusIdentitySession()
  let identityLogoutUrl: string | null = null
  if (hadSession) {
    try {
      identityLogoutUrl = buildIdentityLogoutUrl(getAncloraIdentityConfig())
    } catch {
      identityLogoutUrl = null
    }
  }
  return NextResponse.json({ ok: true, identityLogoutUrl }, { headers: { 'Cache-Control': 'no-store' } })
}
