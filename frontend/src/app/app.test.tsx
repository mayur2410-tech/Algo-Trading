import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import type { Me } from '@/lib/api'
import { App } from './app'

const ME: Me = {
  user: { id: 'u1', email: 'asha@example.com', display_name: 'Asha' },
  tenant: { id: 't1', name: 'Research desk' },
  role: 'owner',
  session_expires_at: new Date(Date.now() + 3_600_000).toISOString(),
  csrf_token: 'csrf-1',
}
const error = (status: number, code: string, message: string) => ({ status, body: { error: { code, message, details: [] } } })
type Reply = { status: number; body?: unknown }

/** Stand-in for the backend: "METHOD /path" to a reply. */
function serve(overrides: Record<string, Reply | (() => Reply)>) {
  const routes: typeof overrides = {
    'GET /api/v1/me': { status: 200, body: ME },
    'GET /api/v1/auth/config': { status: 200, body: { app_name: 'Algo Platform', registration_enabled: true } },
    'GET /api/v1/preferences': { status: 200, body: [{ id: 'p1', key: 'theme', value: 'dark' }] },
    'GET /health/ready': { status: 200, body: { status: 'ok', checks: { database: 'ok', redis: 'ok' } } },
    ...overrides,
  }
  const mock = vi.fn(async (path: string, init?: RequestInit) => {
    const route = routes[`${init?.method ?? 'GET'} ${path}`]
    if (!route) throw new Error(`unexpected request ${init?.method} ${path}`)
    const reply = typeof route === 'function' ? route() : route
    return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), { status: reply.status })
  })
  vi.stubGlobal('fetch', mock)
  return mock
}

const open = (path = '/') =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('signed-out visitors reach login, then return to the page they wanted', async () => {
  const fetch = serve({
    'GET /api/v1/me': error(401, 'not_authenticated', 'Sign in'),
    'POST /api/v1/auth/login': { status: 200, body: ME },
  })
  open('/settings')
  await userEvent.type(await screen.findByLabelText('Email'), 'asha@example.com')
  await userEvent.type(screen.getByLabelText('Password'), 'a-long-password')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument()
  const login = fetch.mock.calls.find(([path]) => path === '/api/v1/auth/login')!
  expect(JSON.parse(login[1]!.body as string)).toEqual({ email: 'asha@example.com', password: 'a-long-password' })
})

test('shows the backend reason when login fails', async () => {
  serve({
    'GET /api/v1/me': error(401, 'not_authenticated', 'Sign in'),
    'POST /api/v1/auth/login': error(401, 'invalid_credentials', 'Email or password is incorrect.'),
  })
  open('/login')
  await userEvent.type(await screen.findByLabelText('Email'), 'asha@example.com')
  await userEvent.type(screen.getByLabelText('Password'), 'wrong')
  await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Email or password is incorrect.')
})

test('an expired session returns the user to login with an explanation', async () => {
  serve({ 'GET /api/v1/preferences': error(401, 'session_expired', 'Expired') })
  open('/')
  expect(await screen.findByText(/Your session ended/)).toBeInTheDocument()
})

test('a server outage is not mistaken for being signed out', async () => {
  serve({ 'GET /api/v1/me': { status: 400 } })
  open('/')
  expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
  expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
})

test('future modules are disabled and health is shown as reported', async () => {
  serve({ 'GET /health/ready': { status: 503, body: { status: 'unavailable', checks: { database: 'ok', redis: 'unavailable' } } } })
  open('/')
  const nav = await screen.findByRole('navigation', { name: 'Main' })
  const active = within(nav).getAllByRole('link').filter((link) => link.getAttribute('aria-disabled') !== 'true')
  expect(active.map((link) => link.textContent)).toEqual(['Dashboard', 'Markets', 'Settings'])
  expect(await screen.findByText('Unavailable')).toBeInTheDocument()
  await waitFor(() => expect(document.documentElement).toHaveClass('dark'))
})

test('sign out sends the CSRF token, and failure keeps the user signed in', async () => {
  let attempts = 0
  const fetch = serve({
    'POST /api/v1/auth/logout': () => (++attempts === 1 ? error(503, 'service_unavailable', 'Try again shortly.') : { status: 204 }),
  })
  open('/')
  await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
  expect(await screen.findByText(/You are still signed in/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Sign out' }))
  expect(await screen.findByLabelText('Password')).toBeInTheDocument()
  const logout = fetch.mock.calls.find(([path]) => path === '/api/v1/auth/logout')!
  expect(logout[1]!.headers).toMatchObject({ 'X-CSRF-Token': 'csrf-1' })
})
