import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'

export interface Instrument {
  id: string
  symbol: string
  name: string
  source: string
  tick_size: string
  imported_from: string | null
  imported_to: string | null
}

/** Prices arrive as decimal text. They are only turned into numbers for drawing. */
export interface Candle {
  open_time: string
  open: string
  high: string
  low: string
  close: string
  volume: number
  minutes: number
  expected_minutes: number
  complete: boolean
}

export interface Gap {
  start: string
  end: string
  minutes: number
  reason: 'not_imported' | 'no_data' | 'conflict'
}

interface CandleResponse {
  candles: Candle[]
  quality: { gaps: Gap[]; disputed: string[] }
  next_start: string | null
}

export interface History {
  candles: Candle[]
  gaps: Gap[]
  disputed: string[]
}

/** Calendar days loaded at a time, so that one step stays within a page of the API. */
export const TIMEFRAMES = { '1m': 2, '3m': 7, '5m': 14, '10m': 28, '15m': 35, '30m': 50, '1h': 50 } as const
export type Timeframe = keyof typeof TIMEFRAMES

const DAY = 86_400_000
const startOfDay = (date: string) => Date.parse(`${date}T00:00:00+05:30`)

export function useInstruments() {
  return useQuery({ queryKey: ['instruments'], queryFn: () => api<Instrument[]>('GET', '/market-data/instruments') })
}

async function loadRange(id: string, timeframe: Timeframe, start: number, end: number): Promise<History> {
  const history: History = { candles: [], gaps: [], disputed: [] }
  let from: string | null = new Date(start).toISOString()
  while (from) {
    const query: string = new URLSearchParams({ start: from, end: new Date(end).toISOString(), timeframe, limit: '1000' }).toString()
    const page: CandleResponse = await api('GET', `/market-data/instruments/${encodeURIComponent(id)}/candles?${query}`)
    history.candles.push(...page.candles)
    history.gaps.push(...page.quality.gaps)
    history.disputed.push(...page.quality.disputed)
    from = page.next_start
  }
  return history
}

/** Starts with the latest days. Each further page goes back in time. */
export function useCandles(instrument: Instrument, timeframe: Timeframe) {
  const first = startOfDay(instrument.imported_from!)
  return useInfiniteQuery({
    queryKey: ['candles', instrument.id, timeframe, instrument.imported_from, instrument.imported_to],
    queryFn: ({ pageParam: end }) => loadRange(instrument.id, timeframe, startOf(end), end),
    initialPageParam: startOfDay(instrument.imported_to!) + DAY,
    getNextPageParam: (_, __, end) => (startOf(end) > first ? startOf(end) : undefined),
    select: ({ pages }): History => ({
      candles: pages.toReversed().flatMap((page) => page.candles),
      gaps: pages.toReversed().flatMap((page) => page.gaps),
      disputed: pages.toReversed().flatMap((page) => page.disputed),
    }),
  })

  function startOf(end: number) {
    return Math.max(first, end - TIMEFRAMES[timeframe] * DAY)
  }
}

const formatter = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', hourCycle: 'h23', ...options })
const DATE_TIME = formatter({ day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
const TIME = formatter({ hour: '2-digit', minute: '2-digit' })

/** Market times are always shown in exchange time, whatever clock the user prefers. */
export const formatDateTime = (at: string) => DATE_TIME.format(new Date(at))
export const formatTime = (at: string) => TIME.format(new Date(at))
export const formatVolume = (volume: number) => volume.toLocaleString('en-IN')

export function formatPrice(price: string, tickSize: string) {
  const decimals = Math.max(2, tickSize.split('.')[1]?.replace(/0+$/, '').length ?? 0)
  return Number(price).toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
}
