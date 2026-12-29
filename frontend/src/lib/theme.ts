import { useEffect } from 'react'

export type Theme = 'system' | 'light' | 'dark'

export function useTheme(theme: Theme | undefined) {
  useEffect(() => {
    if (!theme) return
    try {
      localStorage.setItem('theme', theme)
    } catch {
      // Storage can be blocked; the theme still applies to this page.
    }
    const media = matchMedia('(prefers-color-scheme: dark)')
    const apply = () =>
      document.documentElement.classList.toggle('dark', theme === 'dark' || (theme === 'system' && media.matches))
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [theme])
}
