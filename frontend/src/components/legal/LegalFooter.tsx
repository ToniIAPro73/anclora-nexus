'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useI18n } from '@/lib/i18n'

const labels = {
  es: { terms: 'Términos del servicio', privacy: 'Política de privacidad', legal: 'Aviso legal', rights: 'Todos los derechos reservados.', brand: 'Anclora Nexus forma parte del ecosistema operativo de Anclora Group.' },
  en: { terms: 'Terms of service', privacy: 'Privacy policy', legal: 'Legal notice', rights: 'All rights reserved.', brand: 'Anclora Nexus is part of the Anclora Group operational ecosystem.' },
  de: { terms: 'Nutzungsbedingungen', privacy: 'Datenschutzerklärung', legal: 'Impressum', rights: 'Alle Rechte vorbehalten.', brand: 'Anclora Nexus ist Teil des operativen Ökosystems von Anclora Group.' },
  ca: { terms: 'Termes del servei', privacy: 'Política de privacitat', legal: 'Avís legal', rights: 'Tots els drets reservats.', brand: "Anclora Nexus forma part de l'ecosistema operatiu d'Anclora Group." },
}

export function LegalFooter() {
  const pathname = usePathname()
  const { language } = useI18n()
  if (pathname === '/login' || pathname === '/auth/login') return null
  const copy = labels[language] ?? labels.es
  const year = new Date().getFullYear()
  return (
    <footer className="border-t border-white/10 bg-navy-surface/80 px-5 py-4 text-xs text-soft-muted">
      <div className="mx-auto flex max-w-7xl flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <div className="space-y-1">
          <p>© {year} Anclora Group — {copy.rights}</p>
          <p>{copy.brand}</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Link href="/terms" className="hover:text-soft-white">{copy.terms}</Link>
          <Link href="/privacy" className="hover:text-soft-white">{copy.privacy}</Link>
          <Link href="/legal" className="hover:text-soft-white">{copy.legal}</Link>
          <a href="mailto:hola@anclora.com" className="hover:text-soft-white">hola@anclora.com</a>
          <button type="button" onClick={() => window.dispatchEvent(new Event('anclora:open-cookie-preferences'))} className="hover:text-soft-white">Cookies</button>
        </div>
      </div>
    </footer>
  )
}
