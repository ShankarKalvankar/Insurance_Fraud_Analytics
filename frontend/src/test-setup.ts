import '@testing-library/jest-dom/vitest'

// Tests check final values, not animation frames: report "reduce motion" (the app then skips its count-up and other
// script-driven motion). Every other media query keeps jsdom's own answer.
const realMatchMedia = window.matchMedia.bind(window)
window.matchMedia = (query: string) =>
  query.includes('prefers-reduced-motion: reduce')
    ? ({ matches: true, media: query, onchange: null, addListener: () => {}, removeListener: () => {}, addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false } as MediaQueryList)
    : realMatchMedia(query)
