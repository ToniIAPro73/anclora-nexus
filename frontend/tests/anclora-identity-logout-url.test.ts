import { describe, expect, it } from 'vitest'
import { buildIdentityLogoutUrl } from '@/lib/anclora-identity/logoutUrl'

describe('buildIdentityLogoutUrl', () => {
  it('targets the central end-session endpoint and returns to the Nexus origin', () => {
    const url = new URL(
      buildIdentityLogoutUrl({
        issuerUrl: 'https://anclora-identity.anclora.com',
        clientId: 'anclora-nexus',
        redirectUri: 'https://nexus.anclora.com/api/auth/anclora-identity/callback',
      }),
    )
    expect(url.origin + url.pathname).toBe('https://anclora-identity.anclora.com/session/end')
    expect(url.searchParams.get('client_id')).toBe('anclora-nexus')
    expect(url.searchParams.get('post_logout_redirect_uri')).toBe('https://nexus.anclora.com/')
  })
})
