import { useEffect, useState } from 'react'
import { LogOut, Menu } from 'lucide-react'
import { Link, NavLink, Outlet } from 'react-router'
import { BrandMark } from '@/components/brand'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { useCurrentUser, useExpireSession, useLogout, usePublicConfig } from '@/features/auth/session'
import { usePreferenceValue } from '@/features/settings/preferences'
import { useTheme, type Theme } from '@/lib/theme'
import { NAVIGATION } from './navigation'

const ROW = 'flex items-center gap-3 rounded-md px-3 py-2 text-sm'

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 pb-6">
      {NAVIGATION.map(({ heading, items }) => (
        <div key={heading ?? 'main'} className="mt-5 first:mt-0">
          {heading && <p className="px-3 pb-1 text-sm text-rail-muted">{heading}</p>}
          <ul>
            {items.map((item) => (
              <li key={item.label}>
                {'to' in item ? (
                  <NavLink
                    to={item.to}
                    end
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      `${ROW} font-medium outline-none hover:bg-rail-accent focus-visible:ring-2 focus-visible:ring-primary ${isActive ? 'bg-rail-accent text-primary' : ''}`
                    }
                  >
                    <item.icon aria-hidden className="size-4" />
                    {item.label}
                  </NavLink>
                ) : (
                  <span role="link" aria-disabled="true" className={`${ROW} cursor-not-allowed text-rail-muted`}>
                    <item.icon aria-hidden className="size-4" />
                    <span className="flex-1">{item.label}</span>
                    <span className="text-xs">Phase {item.phase}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}

function Brand() {
  const { data } = usePublicConfig()
  return (
    <Link to="/" className="flex h-14 shrink-0 items-center gap-2 px-6 font-semibold">
      <BrandMark />
      {data?.app_name ?? 'Algo Platform'}
    </Link>
  )
}

function Clock() {
  const timeZone = usePreferenceValue('timezone') ?? 'Asia/Kolkata'
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <time dateTime={now.toISOString()} className="hidden font-mono text-sm text-muted-foreground tabular-nums sm:block">
      {now.toLocaleTimeString('en-GB', { timeZone })} {timeZone === 'Asia/Kolkata' ? 'IST' : timeZone.split('/').pop()?.replace('_', ' ')}
    </time>
  )
}

export function AppLayout() {
  const me = useCurrentUser()
  const logout = useLogout()
  const expire = useExpireSession()
  const [menuOpen, setMenuOpen] = useState(false)
  useTheme(usePreferenceValue('theme') as Theme | undefined)

  useEffect(() => {
    const timer = setTimeout(expire, Math.max(0, Date.parse(me.session_expires_at) - Date.now()))
    return () => clearTimeout(timer)
  }, [me.session_expires_at, expire])

  return (
    <div className="min-h-dvh lg:pl-64">
      <a href="#content" className="sr-only z-50 rounded-md bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Skip to content
      </a>
      <aside className="fixed inset-y-0 left-0 hidden w-64 flex-col bg-rail text-rail-foreground lg:flex">
        <Brand />
        <Navigation />
      </aside>
      <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b bg-background px-4 sm:px-6">
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger asChild>
            <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu">
              <Menu />
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="gap-0 border-0 bg-rail text-rail-foreground">
            <SheetTitle className="sr-only">Menu</SheetTitle>
            <SheetDescription className="sr-only">Main navigation</SheetDescription>
            <Brand />
            <Navigation onNavigate={() => setMenuOpen(false)} />
          </SheetContent>
        </Sheet>
        <p className="min-w-0 flex-1 truncate text-sm font-medium">{me.tenant.name}</p>
        <Clock />
        <span className="hidden max-w-40 truncate text-sm md:block">{me.user.display_name}</span>
        <Button variant="outline" size="sm" disabled={logout.isPending} onClick={() => logout.mutate()}>
          <LogOut aria-hidden />
          Sign out
        </Button>
      </header>
      {logout.error && (
        <p role="alert" className="border-b bg-card px-6 py-3 text-sm text-destructive">
          You are still signed in. {logout.error.message}
        </p>
      )}
      <main id="content" className="mx-auto max-w-6xl p-4 sm:p-6 lg:p-8">
        <Outlet />
      </main>
    </div>
  )
}
