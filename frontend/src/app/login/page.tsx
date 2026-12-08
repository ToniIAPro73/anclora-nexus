'use client'

import { useState } from 'react'
import { useEffect } from 'react'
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
    <main className="grid min-h-screen place-items-center bg-slate-950 px-6 py-12 text-white">
      <div className="fixed right-4 top-4 z-50 flex items-center gap-2">
        <ThemeToggle compactCycle />
        <LanguageSelector compactCycle />
      </div>
      <section className="w-full max-w-md rounded-3xl border border-white/10 bg-slate-900 p-8 shadow-2xl sm:p-10">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-amber-400">Anclora</p>
        <h1 className="mt-3 text-3xl font-semibold">Nexus</h1>
        <p className="mt-2 text-sm text-slate-300">{language === 'en' ? 'Secure access for the authorized team.' : language === 'de' ? 'Sicherer Zugang für das autorisierte Team.' : 'Acceso seguro para el equipo autorizado.'}</p>
        <a href={loginHref} className="mt-8 flex min-h-12 items-center justify-center rounded-xl bg-amber-400 px-5 py-3 text-sm font-semibold text-slate-950 transition hover:bg-amber-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400">
          {language === 'en' ? 'Continue with Anclora Identity' : language === 'de' ? 'Mit Anclora Identity fortfahren' : 'Continuar con Anclora Identity'}
        </a>
        <p className="mt-5 text-center text-xs text-slate-400">{language === 'en' ? 'Secure authentication by Anclora Identity' : language === 'de' ? 'Sichere Authentifizierung über Anclora Identity' : 'Autenticación segura por Anclora Identity'}</p>
      </section>
    </main>
  )
}
