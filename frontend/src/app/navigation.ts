import {
  Activity, Bot, Briefcase, ChartCandlestick, FlaskConical, LayoutDashboard, Link2, Newspaper,
  Rocket, ScanSearch, Settings, ShieldCheck, Workflow, type LucideIcon,
} from 'lucide-react'

export type NavItem = { label: string; icon: LucideIcon } & ({ to: string } | { phase: number })

/** Items with a phase are not built. They are shown disabled and have no route. */
export const NAVIGATION: { heading?: string; items: NavItem[] }[] = [
  { items: [{ label: 'Dashboard', icon: LayoutDashboard, to: '/' }] },
  {
    heading: 'Market',
    items: [
      { label: 'Market watch', icon: ChartCandlestick, phase: 2 },
      { label: 'Market research', icon: Newspaper, phase: 2 },
      { label: 'Scanner', icon: ScanSearch, phase: 4 },
    ],
  },
  {
    heading: 'Strategy',
    items: [
      { label: 'Strategies', icon: Workflow, phase: 5 },
      { label: 'Backtesting', icon: FlaskConical, phase: 7 },
      { label: 'Deployments', icon: Rocket, phase: 8 },
    ],
  },
  {
    heading: 'Simulation',
    items: [
      { label: 'Paper trading', icon: Briefcase, phase: 6 },
      { label: 'Risk management', icon: ShieldCheck, phase: 6 },
      { label: 'Analytics and logs', icon: Activity, phase: 8 },
    ],
  },
  {
    heading: 'Account',
    items: [
      { label: 'AI assistant', icon: Bot, phase: 9 },
      { label: 'Broker connections', icon: Link2, phase: 11 },
      { label: 'Settings', icon: Settings, to: '/settings' },
    ],
  },
]
