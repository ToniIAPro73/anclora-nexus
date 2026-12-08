'use client'

import { useState } from 'react'
import { useEffect } from 'react'
import { ShieldCheck } from 'lucide-react'
import { BrandLogo } from '@/components/brand/BrandLogo'
import { LanguageSelector } from '@/components/layout/LanguageSelector'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { useI18n } from '@/lib/i18n'
import { normalizeNextPath } from '@/lib/private-area-access'

export default function LoginPage() {
  const [loginHref, setLoginHref] = useState('/api/auth/anclora-identity/login')
  const { language } = useI18n()
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const invite = params.get('invite')
    const next = normalizeNextPath(params.get('next') || (invite ? `/invite/${encodeURIComponent(invite)}` : '/dashboard'), '/dashboard')
    setLoginHref(`/api/auth/anclora-identity/login?next=${encodeURIComponent(next)}`)
  }, [])

  return (
    <main className="grid min-h-screen place-items-center bg-app px-4 py-12 text-premium">
      <div className="fixed right-4 top-4 z-50 flex items-center gap-2">
        <ThemeToggle compactCycle />
        <LanguageSelector compactCycle />
      </div>
      <section className="flex min-h-[560px] w-full max-w-[460px] flex-col justify-center rounded-3xl border border-app bg-surface-elevated px-6 py-8 shadow-2xl sm:px-8">
        <BrandLogo size={50} className="mx-auto mb-2" />
        <div className="mx-auto mb-1.5 h-px w-[50px] bg-gradient-to-r from-transparent via-amber-400/70 to-transparent" aria-hidden="true" />
        <h1 className="text-center text-sm font-bold leading-5">Anclora Nexus</h1>
        <p className="mt-4 text-center text-sm text-secondary">{language === 'en' ? 'Secure access for the authorized team.' : language === 'de' ? 'Sicherer Zugang für das autorisierte Team.' : 'Acceso seguro para el equipo autorizado.'}</p>
        <a href={loginHref} className="mt-8 flex min-h-12 items-center justify-center gap-2 rounded-2xl bg-amber-400 px-5 py-3 text-sm font-semibold text-slate-950 transition hover:bg-amber-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          {language === 'en' ? 'Continue with Anclora Identity' : language === 'de' ? 'Mit Anclora Identity fortfahren' : 'Continuar con Anclora Identity'}
        </a>
        <p className="mt-4 text-center text-xs text-muted">{language === 'en' ? 'Secure authentication by Anclora Identity' : language === 'de' ? 'Sichere Authentifizierung über Anclora Identity' : 'Autenticación segura por Anclora Identity'}</p>
      </section>
    </main>
  )
}
