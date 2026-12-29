import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Candle, Gap } from './candles'
import { MarketsPage } from './markets-page'

type ChartProps = { candles: Candle[]; label: string; onNeedOlder: () => void }
const chart = vi.hoisted(() => ({ props: undefined as unknown }))
// The drawing needs a real browser; everything around it is tested here.
vi.mock('./candle-chart', () => ({
  CandleChart: (props: ChartProps) => {
    chart.props = props
    return <div role="img" aria-label={props.label} />
  },
}))
const drawn = () => chart.props as ChartProps

const share = (id: string, dates = ['2026-12-01', '2026-12-28'] as (string | null)[]) => ({
  id, symbol: id.toUpperCase(), name: `${id} Limited`, source: 'synthetic', tick_size: '0.050',
  imported_from: dates[0], imported_to: dates[1],
})
const candle = (open_time: string, extra = {}): Candle => ({
  open_time, open: '1234.5', high: '1240', low: '1230.05', close: '1236', volume: 123456,
  minutes: 5, expected_minutes: 5, complete: true, ...extra,
})
const page = (candles: Candle[], extra: { gaps?: Gap[]; next_start?: string } = {}) => ({
  candles, quality: { gaps: extra.gaps ?? [], disputed: [] }, next_start: extra.next_start ?? null,
})

let instruments: unknown
let candles: (query: URLSearchParams, id: string) => unknown
const requests: URLSearchParams[] = []

beforeEach(() => {
  instruments = [share('alpha'), share('bravo')]
  candles = () => page([candle('2026-12-28T03:45:00Z')])
  requests.length = 0
  vi.stubGlobal('fetch', async (path: string) => {
    const url = new URL(path, 'http://x')
    const found = url.pathname.match(/instruments\/(\w+)\/candles$/)
    if (found) requests.push(url.searchParams)
    const body = found ? candles(url.searchParams, found[1]) : instruments
    return body instanceof Response ? body : new Response(JSON.stringify(body))
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const open = (path = '/markets') =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <MarketsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )

test('shows the latest days of the first share in India time, with its source', async () => {
  open()
  expect(await screen.findByRole('img')).toHaveAccessibleName(/ALPHA, 5m candles up to 28 Dec 2026,? 09:15/)
  expect(screen.getByText('Synthetic data, not real prices')).toBeInTheDocument()
  expect(Object.fromEntries(requests[0])).toMatchObject({
    start: '2026-12-14T18:30:00.000Z', end: '2026-12-28T18:30:00.000Z', timeframe: '5m',
  })
  const table = screen.getByRole('table', { hidden: true })
  expect(within(table).getByText('1,234.50')).toBeInTheDocument()
  expect(within(table).getByText('1,23,456')).toBeInTheDocument()
  expect(screen.getByText(/No minutes are missing/)).toBeInTheDocument()
})

test('search, share and candle length can be changed', async () => {
  const user = userEvent.setup()
  open('/markets?timeframe=15m')
  await user.type(await screen.findByLabelText('Search shares'), 'brav')
  expect(screen.queryByRole('button', { name: /ALPHA/ })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /BRAVO/ }))
  expect(await screen.findByRole('img')).toHaveAccessibleName(/BRAVO, 15m/)
  await user.click(screen.getByRole('button', { name: '1h' }))
  expect(await screen.findByRole('img')).toHaveAccessibleName(/BRAVO, 1h/)
  await user.type(screen.getByLabelText('Search shares'), 'zzz')
  expect(screen.getByText(/No share matches/)).toBeInTheDocument()
})

test('older candles go in front, and loading stops at the first imported day', async () => {
  candles = (query) => page([candle(query.get('start')!)])
  open()
  await screen.findByRole('img')
  await act(async () => drawn().onNeedOlder())
  await vi.waitFor(() => expect(drawn().candles).toHaveLength(2))
  expect(drawn().candles.map((item) => item.open_time)).toEqual(['2026-11-30T18:30:00.000Z', '2026-12-14T18:30:00.000Z'])
  await act(async () => drawn().onNeedOlder())
  expect(requests).toHaveLength(2)
})

test('follows long answers to their end and skips back over empty days', async () => {
  candles = (query) => {
    const start = query.get('start')!
    if (start === '2026-12-14T18:30:00.000Z') return page([])
    if (start === '2026-11-30T18:30:00.000Z') return page([candle('2026-12-01T03:45:00Z')], { next_start: '2026-12-02T03:45:00Z' })
    return page([candle(start)])
  }
  open()
  await screen.findByRole('img')
  expect(drawn().candles.map((item) => item.open_time)).toEqual(['2026-12-01T03:45:00Z', '2026-12-02T03:45:00Z'])
})

test('missing minutes are counted and explained', async () => {
  candles = () =>
    page([candle('2026-12-28T03:45:00Z', { minutes: 3, complete: false })], {
      gaps: [{ start: '2026-12-28T03:46:00Z', end: '2026-12-28T03:48:00Z', minutes: 2, reason: 'no_data' }],
    })
  open()
  expect(await screen.findByText('2 minutes missing')).toBeInTheDocument()
  expect(screen.getByText('Built from 3 of 5 minutes')).toBeInTheDocument()
  expect(screen.getByText('Nothing received from the source')).toBeInTheDocument()
})

test('a failed request can be repeated', async () => {
  const user = userEvent.setup()
  const working = candles
  candles = () => new Response(JSON.stringify({ error: { code: 'x', message: 'Try again shortly.' } }), { status: 503 })
  open()
  expect(await screen.findByRole('alert')).toHaveTextContent('Try again shortly.')
  candles = working
  await user.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('img')).toBeInTheDocument()
})

test('says so when there is nothing to show', async () => {
  instruments = [share('alpha', [null, null])]
  open()
  expect(await screen.findByText('There are no candles for this share yet.')).toBeInTheDocument()
  cleanup()
  instruments = []
  open()
  expect(await screen.findByText('No shares have been imported yet.')).toBeInTheDocument()
})
