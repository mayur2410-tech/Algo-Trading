import { useEffect, useRef } from 'react'
import {
  CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, type IChartApi, type ISeriesApi,
  type ISeriesMarkersPluginApi, type Time, type UTCTimestamp,
} from 'lightweight-charts'
import type { Candle } from './candles'

/** The library draws in UTC, so times are moved to read as India time. */
const chartTime = (at: string) => (Date.parse(at) / 1000 + 19_800) as UTCTimestamp

interface Parts {
  chart: IChartApi
  prices: ISeriesApi<'Candlestick'>
  volumes: ISeriesApi<'Histogram'>
  markers: ISeriesMarkersPluginApi<Time>
}

function applyColors({ chart, prices }: Parts) {
  const style = getComputedStyle(document.documentElement)
  const color = (name: string) => style.getPropertyValue(`--${name}`).trim()
  chart.applyOptions({
    layout: { background: { color: color('card') }, textColor: color('muted-foreground'), fontFamily: "'IBM Plex Mono', monospace" },
    grid: { vertLines: { color: color('muted') }, horzLines: { color: color('muted') } },
    rightPriceScale: { borderColor: color('border') },
    timeScale: { borderColor: color('border') },
  })
  // Rising candles are hollow and falling ones filled, so colour is not the only difference.
  prices.applyOptions({
    upColor: color('card'), borderUpColor: color('positive'), wickUpColor: color('positive'),
    downColor: color('destructive'), borderDownColor: color('destructive'), wickDownColor: color('destructive'),
  })
}

export function CandleChart({ candles, tickSize, label, onHover, onNeedOlder }: {
  candles: Candle[]
  tickSize: string
  label: string
  onHover: (candle: Candle | undefined) => void
  onNeedOlder: () => void
}) {
  const container = useRef<HTMLDivElement>(null)
  const parts = useRef<Parts>(null)
  const latest = useRef({ candles, onHover, onNeedOlder })
  useEffect(() => {
    latest.current = { candles, onHover, onNeedOlder }
  })

  useEffect(() => {
    const chart = createChart(container.current!, {
      autoSize: true,
      timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 3, minBarSpacing: 1 },
      localization: { locale: 'en-IN' },
    })
    const prices = chart.addSeries(CandlestickSeries, { priceScaleId: 'right' })
    prices.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.26 } })
    const volumes = chart.addSeries(HistogramSeries, {
      priceScaleId: 'volume', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false,
    })
    volumes.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } })
    const current: Parts = { chart, prices, volumes, markers: createSeriesMarkers(prices, []) }
    parts.current = current
    applyColors(current)
    const theme = new MutationObserver(() => applyColors(current))
    theme.observe(document.documentElement, { attributeFilter: ['class'] })

    chart.subscribeCrosshairMove(({ logical }) =>
      latest.current.onHover(logical === undefined ? undefined : latest.current.candles[logical]),
    )
    chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (range && range.from < 20) latest.current.onNeedOlder()
    })
    return () => {
      theme.disconnect()
      chart.remove()
    }
  }, [])

  useEffect(() => {
    const tick = Number(tickSize)
    const precision = Math.max(2, tickSize.split('.')[1]?.replace(/0+$/, '').length ?? 0)
    parts.current!.prices.applyOptions({ priceFormat: { type: 'price', precision, minMove: tick } })
  }, [tickSize])

  useEffect(() => {
    const { prices, volumes, markers } = parts.current!
    prices.setData(
      candles.map((item) => ({
        time: chartTime(item.open_time),
        open: Number(item.open), high: Number(item.high), low: Number(item.low), close: Number(item.close),
      })),
    )
    volumes.setData(candles.map((item) => ({ time: chartTime(item.open_time), value: item.volume, color: '#7f938d66' })))
    markers.setMarkers(
      candles
        .filter((item) => !item.complete)
        .map((item) => ({ time: chartTime(item.open_time), position: 'aboveBar', shape: 'circle', color: '#c98a00', size: 0.6 })),
    )
  }, [candles])

  return <div ref={container} role="img" aria-label={label} className="h-[22rem] w-full sm:h-[28rem]" />
}
