import { useEffect, useState } from 'react'
import { Search } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { LoadError, Loading } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { CandleChart } from './candle-chart'
import {
  formatDateTime, formatPrice, formatTime, formatVolume, TIMEFRAMES, useCandles, useInstruments,
  type Candle, type Gap, type History, type Instrument, type Timeframe,
} from './candles'

const SOURCES: Record<string, string> = {
  synthetic: 'Synthetic data, not real prices',
  angel_one: 'Angel One data, private use only',
}
const REASONS: Record<Gap['reason'], string> = {
  not_imported: 'Not imported yet',
  no_data: 'Nothing received from the source',
  conflict: 'The source gave two different values',
}
const count = (n: number, word: string) => `${n.toLocaleString('en-IN')} ${word}${n === 1 ? '' : 's'}`

function InstrumentList({ items, selected, onSelect }: { items: Instrument[]; selected: string; onSelect: (id: string) => void }) {
  const [search, setSearch] = useState('')
  const wanted = search.trim().toLowerCase()
  const found = items.filter((item) => `${item.symbol} ${item.name}`.toLowerCase().includes(wanted))
  return (
    <section aria-label="Shares" className="rounded-lg border bg-card">
      <div className="relative border-b p-3">
        <Search aria-hidden className="absolute top-1/2 left-6 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          type="search"
          aria-label="Search shares"
          placeholder="Search"
          className="pl-9"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      <ul className="max-h-32 overflow-y-auto p-2 lg:max-h-[34rem]">
        {found.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              aria-current={item.id === selected || undefined}
              onClick={() => onSelect(item.id)}
              className="w-full rounded-md px-3 py-2 text-left text-sm outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring aria-[current]:bg-accent"
            >
              <span className="block truncate font-medium">{item.symbol}</span>
              <span className="block truncate text-xs text-muted-foreground">{item.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {found.length === 0 && <p className="px-5 pb-4 text-sm text-muted-foreground">No share matches “{search}”.</p>}
    </section>
  )
}

function Readout({ candle, tickSize }: { candle: Candle; tickSize: string }) {
  const values = [
    ['Open', formatPrice(candle.open, tickSize)],
    ['High', formatPrice(candle.high, tickSize)],
    ['Low', formatPrice(candle.low, tickSize)],
    ['Close', formatPrice(candle.close, tickSize)],
    ['Volume', formatVolume(candle.volume)],
  ]
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 px-4 pb-3 text-sm">
      <span>{formatDateTime(candle.open_time)}</span>
      {values.map(([name, value]) => (
        <span key={name}>
          <span className="text-muted-foreground">{name}</span> <span className="font-mono tabular-nums">{value}</span>
        </span>
      ))}
      {!candle.complete && (
        <span className="font-medium">
          Built from {candle.minutes} of {count(candle.expected_minutes, 'minute')}
        </span>
      )}
    </div>
  )
}

function Quality({ history }: { history: History }) {
  const { gaps, disputed } = history
  if (!gaps.length && !disputed.length) {
    return <p className="text-sm text-muted-foreground">No minutes are missing from the loaded candles.</p>
  }
  const missing = gaps.reduce((sum, gap) => sum + gap.minutes, 0)
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">
        {[missing && `${count(missing, 'minute')} missing`, disputed.length && `${count(disputed.length, 'minute')} in doubt`]
          .filter(Boolean)
          .join(', ')}
      </summary>
      <p className="mt-2 text-muted-foreground">
        Candles with a dot are built from incomplete minutes. A candle with no data at all is left out.
      </p>
      <ul className="mt-2 max-h-48 overflow-y-auto">
        {gaps.toReversed().slice(0, 100).map((gap) => (
          <li key={gap.start} className="py-1">
            <span className="font-mono">
              {formatDateTime(gap.start)} to {formatTime(gap.end)}
            </span>{' '}
            {REASONS[gap.reason]}
          </li>
        ))}
        {gaps.length > 100 && <li className="py-1 text-muted-foreground">Only the latest 100 of {gaps.length} are listed.</li>}
      </ul>
    </details>
  )
}

function LatestTable({ candles, tickSize }: { candles: Candle[]; tickSize: string }) {
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Latest candles as a table</summary>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-right whitespace-nowrap">
          <thead className="text-muted-foreground">
            <tr className="border-b">
              {['Opens at', 'Open', 'High', 'Low', 'Close', 'Volume'].map((name) => (
                <th key={name} scope="col" className="px-2 py-1.5 font-normal first:pl-0 first:text-left">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="font-mono tabular-nums">
            {candles.slice(-20).toReversed().map((item) => (
              <tr key={item.open_time} className="border-b last:border-0">
                <th scope="row" className="py-1.5 pr-2 text-left font-normal">
                  {formatDateTime(item.open_time)}
                </th>
                {[item.open, item.high, item.low, item.close].map((price, index) => (
                  <td key={index} className="px-2">
                    {formatPrice(price, tickSize)}
                  </td>
                ))}
                <td className="px-2">{formatVolume(item.volume)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function Chart({ instrument, timeframe }: { instrument: Instrument; timeframe: Timeframe }) {
  const query = useCandles(instrument, timeframe)
  const [hovered, setHovered] = useState<Candle>()
  const { data, hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } = query
  const canLoadOlder = hasNextPage && !isFetching && !isFetchNextPageError
  const empty = data?.candles.length === 0

  // Skip back over days without candles, such as a weekend.
  useEffect(() => {
    if (empty && canLoadOlder) void fetchNextPage()
  }, [empty, canLoadOlder, fetchNextPage])

  if (query.isPending || (empty && query.isFetching)) {
    return <div className="grid h-[24rem] place-items-center sm:h-[30rem]"><Loading label="Loading candles" /></div>
  }
  if (!data) return <div className="p-5"><LoadError error={query.error!} onRetry={() => void query.refetch()} /></div>
  const last = data.candles.at(-1)
  if (!last) return <p className="p-5 text-sm">There are no candles for this share yet.</p>
  return (
    <>
      <Readout candle={hovered ?? last} tickSize={instrument.tick_size} />
      <CandleChart
        candles={data.candles}
        tickSize={instrument.tick_size}
        label={`${instrument.symbol}, ${timeframe} candles up to ${formatDateTime(last.open_time)}. A table follows.`}
        onHover={setHovered}
        onNeedOlder={() => {
          if (canLoadOlder) void fetchNextPage()
        }}
      />
      <div className="grid gap-4 border-t p-4">
        {isFetchNextPageError && <LoadError error={query.error!} onRetry={() => void fetchNextPage()} />}
        <Quality history={data} />
        <LatestTable candles={data.candles} tickSize={instrument.tick_size} />
      </div>
    </>
  )
}

export function MarketsPage() {
  const instruments = useInstruments()
  const [params, setParams] = useSearchParams()
  const items = instruments.data ?? []
  const selected = items.find((item) => item.id === params.get('share')) ?? items.find((item) => item.imported_to) ?? items[0]
  const requested = params.get('timeframe') ?? ''
  const timeframe = (Object.hasOwn(TIMEFRAMES, requested) ? requested : '5m') as Timeframe
  const choose = (name: string, value: string) =>
    setParams((current) => {
      current.set(name, value)
      return current
    }, { replace: true })

  return (
    <div className="grid gap-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Markets</h1>
        <p className="mt-1 text-muted-foreground">Stored candles, shown in India time. Prices are not live.</p>
      </div>
      {instruments.isPending && <Loading label="Loading shares" />}
      {instruments.error && <LoadError error={instruments.error} onRetry={() => void instruments.refetch()} />}
      {instruments.data && !selected && <p className="text-sm">No shares have been imported yet.</p>}
      {selected && (
        <div className="grid items-start gap-5 lg:grid-cols-[14rem_minmax(0,1fr)]">
          <InstrumentList items={items} selected={selected.id} onSelect={(id) => choose('share', id)} />
          <section aria-label="Chart" className="min-w-0 overflow-hidden rounded-lg border bg-card">
            <div className="flex flex-wrap items-start justify-between gap-3 p-4">
              <div className="min-w-0">
                <h2 className="text-lg font-semibold">{selected.symbol}</h2>
                <p className="text-sm text-muted-foreground">{SOURCES[selected.source] ?? `Source: ${selected.source}`}</p>
              </div>
              <div role="group" aria-label="Candle length" className="flex flex-wrap gap-1">
                {(Object.keys(TIMEFRAMES) as Timeframe[]).map((value) => (
                  <Button
                    key={value}
                    size="sm"
                    className="px-2 sm:px-3"
                    variant={value === timeframe ? 'default' : 'ghost'}
                    aria-pressed={value === timeframe}
                    onClick={() => choose('timeframe', value)}
                  >
                    {value}
                  </Button>
                ))}
              </div>
            </div>
            {selected.imported_to ? (
              <Chart key={`${selected.id} ${timeframe}`} instrument={selected} timeframe={timeframe} />
            ) : (
              <p className="px-4 pb-5 text-sm">There are no candles for this share yet.</p>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
