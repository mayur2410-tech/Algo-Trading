/** The fixed order every simulated trade will follow, and the phase that builds each step. */
const STEPS = [
  { name: 'Final candle', phase: 1 },
  { name: 'Indicators', phase: 3 },
  { name: 'Rules', phase: 4 },
  { name: 'Signal', phase: 5 },
  { name: 'Risk check', phase: 6 },
  { name: 'Paper fill', phase: 6 },
]

export function TradePath() {
  return (
    <ol className="grid gap-x-3 gap-y-5 sm:grid-cols-3 xl:grid-cols-6">
      {STEPS.map((step) => (
        <li key={step.name} className="border-t-2 border-dashed border-current/30 pt-3">
          <span className="block text-sm font-medium">{step.name}</span>
          <span className="mt-0.5 block text-sm opacity-75">Phase {step.phase}</span>
        </li>
      ))}
    </ol>
  )
}
