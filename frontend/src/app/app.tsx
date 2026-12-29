import { lazy, Suspense, useState } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { LoadError, Loading } from '@/components/feedback'
import { AuthPage } from '@/features/auth/auth-page'
import { createQueryClient, CurrentUserContext, useMe } from '@/features/auth/session'
import { DashboardPage } from '@/features/dashboard/dashboard-page'
import { SettingsPage } from '@/features/settings/settings-page'
import { AppLayout } from './layout'

// Loaded on demand: the chart library is large.
const MarketsPage = lazy(() => import('@/features/markets/markets-page').then((page) => ({ default: page.MarketsPage })))

function SessionGate({ allow }: { allow: 'guest' | 'user' }) {
  const me = useMe()
  const location = useLocation()
  if (me.data === undefined) {
    return (
      <main className="grid min-h-dvh place-items-center p-6">
        {me.error ? <LoadError error={me.error} onRetry={() => void me.refetch()} /> : <Loading />}
      </main>
    )
  }
  if (allow === 'user' && !me.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (allow === 'guest' && me.data) return <Navigate to={location.state?.from ?? '/'} replace />
  return (
    <CurrentUserContext value={me.data}>
      <Outlet />
    </CurrentUserContext>
  )
}

function NotFoundPage() {
  return (
    <div className="grid justify-items-start gap-3">
      <h1 className="text-2xl font-semibold tracking-tight">Page not found</h1>
      <Link to="/" className="underline underline-offset-4">
        Go to the dashboard
      </Link>
    </div>
  )
}

export function App() {
  const [client] = useState(createQueryClient)
  return (
    <QueryClientProvider client={client}>
      <Routes>
        <Route element={<SessionGate allow="guest" />}>
          <Route path="/login" element={<AuthPage key="login" mode="login" />} />
          <Route path="/register" element={<AuthPage key="register" mode="register" />} />
        </Route>
        <Route element={<SessionGate allow="user" />}>
          <Route element={<AppLayout />}>
            <Route index element={<DashboardPage />} />
            <Route
              path="/markets"
              element={
                <Suspense fallback={<Loading />}>
                  <MarketsPage />
                </Suspense>
              }
            />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </QueryClientProvider>
  )
}
