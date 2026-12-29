import '@testing-library/jest-dom/vitest'
import { configure } from '@testing-library/react'

// The 1s default is too tight when builds share the machine.
configure({ asyncUtilTimeout: 5_000 })

window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList
