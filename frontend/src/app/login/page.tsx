'use client'

import { useState } from 'react'
import { useEffect } from 'react'
import { ShieldCheck } from 'lucide-react'
import { BrandLogo } from '@/components/brand/BrandLogo'
import { LanguageSelector } from '@/components/layout/LanguageSelector'
import { ThemeToggle } from '@/components/layout/ThemeToggle'
import { StatusFlag } from '@/components/auth/StatusFlag'
import { useI18n } from '@/lib/i18n'
import { normalizeNextPath } from '@/lib/private-area-access'

export default function LoginPage() {
  const [loginHref, setLoginHref] = useState('/api/auth/anclora-identity/login')
  const { language } = useI18n()
  const [identityError, setIdentityError] = useState<string | null>(null)
  const noticeTitle = language === 'en' ? 'Anclora Identity notice' : language === 'de' ? 'Hinweis von Anclora Identity' : 'Aviso de Anclora Identity'
  const noticeMessage = identityError === 'access_denied'
    ? (language === 'en' ? 'This account has no access to Anclora Nexus. Contact the Anclora team.' : language === 'de' ? 'Dieses Konto hat keinen Zugriff auf Anclora Nexus. Kontaktieren Sie das Anclora-Team.' : 'Esta cuenta no tiene acceso a Anclora Nexus. Contacta con el equipo de Anclora.')
    : identityError === 'unavailable'
      ? (language === 'en' ? 'Anclora Identity is temporarily unavailable. Please try again shortly.' : language === 'de' ? 'Anclora Identity ist vorübergehend nicht erreichbar. Bitte versuchen Sie es gleich erneut.' : 'Anclora Identity no está disponible temporalmente. Vuelve a intentarlo en unos minutos.')
      : identityError
        ? (language === 'en' ? 'Sign in with Anclora Identity could not be completed. Please try again.' : language === 'de' ? 'Die Anmeldung mit Anclora Identity konnte nicht abgeschlossen werden. Bitte erneut versuchen.' : 'No se pudo completar el acceso con Anclora Identity. Vuelve a intentarlo.')
        : null
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const invite = params.get('invite')
    setIdentityError(params.get('identity_error'))
    const next = normalizeNextPath(params.get('next') || (invite ? `/invite/${encodeURIComponent(invite)}` : '/dashboard'), '/dashboard')
    setLoginHref(`/api/auth/anclora-identity/login?next=${encodeURIComponent(next)}`)
  }, [])

  return (
    <main className="identity-login-screen auth-screen relative flex min-h-[100dvh] items-center justify-center overflow-hidden px-4 pb-4 pt-16 min-[1024px]:pt-4">
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="identity-login-glow identity-login-glow-one" />
        <div className="identity-login-glow identity-login-glow-two" />
        <div className="identity-login-glow identity-login-glow-three" />
      </div>
      <div className="fixed right-4 top-4 z-50 flex items-center gap-2">
        <ThemeToggle compactCycle />
        <LanguageSelector compactCycle />
      </div>
      <div className="relative w-full max-w-[460px]">
        <section className="auth-card identity-login-card flex min-h-[560px] flex-col justify-center gap-0 rounded-3xl py-0 backdrop-blur-xl transition-[transform,box-shadow] duration-300 ease-out hover:scale-[1.018]">
          <header className="block px-6 pb-3 pt-5 text-center">
            <BrandLogo size={50} className="mx-auto mb-2" />
            <div className="identity-login-divider mx-auto mb-1.5 h-px w-[50px] bg-gradient-to-r from-transparent to-transparent" aria-hidden="true" />
            <h1 className="text-sm font-bold leading-5 text-gray-900 dark:text-white">Anclora Nexus</h1>
          </header>
          <div className="px-6 pb-6 pt-0">
            <div className="space-y-4 pt-3">
              <div className="ac-status-flag-anchor">
              <a href={loginHref} className="identity-login-action flex h-12 w-full items-center justify-center rounded-2xl px-10 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">
                <ShieldCheck className="mr-2 h-5 w-5" aria-hidden="true" />
                {language === 'en' ? 'Continue with Anclora Identity' : language === 'de' ? 'Mit Anclora Identity fortfahren' : 'Continuar con Anclora Identity'}
              </a>
                {noticeMessage && <StatusFlag testId="identity-flag" title={noticeTitle} message={noticeMessage} />}
              </div>
              <nav aria-label={language === 'en' ? 'Access help' : language === 'de' ? 'Zugangshilfe' : 'Ayuda de acceso'} className="space-y-1 text-center text-xs text-gray-600 dark:text-gray-300">
                <p>{language === 'en' ? 'Access is granted by your organization administrator. Ask them to invite you.' : language === 'de' ? 'Den Zugang erteilt die Administration Ihrer Organisation. Bitten Sie dort um eine Einladung.' : 'El acceso lo concede el administrador de tu organización. Pídele que te invite.'}</p>
                <p>
                  <a className="font-semibold underline underline-offset-2" href={`https://anclora-identity.anclora.com/password/recover?client_id=anclora-nexus&ui_locales=${language}`}>{language === 'en' ? 'Forgot your password?' : language === 'de' ? 'Passwort vergessen?' : '¿Olvidaste tu contraseña?'}</a>
                </p>
              </nav>
            </div>
          </div>
        </section>
      </div>
    </main>
  )
}
