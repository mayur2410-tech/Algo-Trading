import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { LoadError, Loading, Panel } from '@/components/feedback'
import { TradePath } from '@/components/trade-path'
import { useCurrentUser } from '@/features/auth/session'
import { usePreferenceValue } from '@/features/settings/preferences'
import { fetchHealth } from '@/lib/api'

const CHECK_NAMES: Record<string, string> = { database: 'Database', redis: 'Redis' }

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b py-2.5 text-sm last:border-0 last:pb-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right font-medium break-words">{children}</dd>
    </div>
  )
}

function Status({ ok }: { ok: boolean }) {
  return <span className={ok ? 'text-positive' : 'text-destructive'}>{ok ? 'Running' : 'Unavailable'}</span>
}

function SystemHealth() {
  const health = useQuery({ queryKey: ['health'], queryFn: fetchHealth, refetchInterval: 30_000, retry: false })
  if (health.isPending) return <Loading label="Checking services" />
  if (health.error) return <LoadError error={health.error} onRetry={() => void health.refetch()} />
  return (
    <dl>
      <Row label="API">
        <Status ok />
      </Row>
      {Object.entries(health.data.checks).map(([name, result]) => (
        <Row key={name} label={CHECK_NAMES[name] ?? name}>
          <Status ok={result === 'ok'} />
        </Row>
      ))}
    </dl>
  )
}

export function DashboardPage() {
  const me = useCurrentUser()
  const timeZone = usePreferenceValue('timezone') ?? 'Asia/Kolkata'
  const expires = new Date(me.session_expires_at).toLocaleString('en-IN', {
    timeZone,
    dateStyle: 'medium',
    timeStyle: 'short',
  })
  return (
    <div className="grid gap-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
        <p className="mt-1 text-muted-foreground">
          The foundation is running. Balances and positions will appear here once paper trading is built.
        </p>
      </div>
      <div className="grid items-start gap-5 md:grid-cols-2">
        <Panel title="System health" description="Checked every 30 seconds">
          <SystemHealth />
        </Panel>
        <Panel title="Your access" description="What this session can reach">
          <dl>
            <Row label="Workspace">{me.tenant.name}</Row>
            <Row label="Role">{me.role === 'owner' ? 'Owner' : 'Member'}</Row>
            <Row label="Session ends">{expires}</Row>
          </dl>
        </Panel>
      </div>
      <Panel
        title="Trade path"
        description="The order every simulated trade will follow. None of these steps is built yet."
      >
        <TradePath />
      </Panel>
    </div>
  )
}
