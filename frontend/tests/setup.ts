import "@testing-library/jest-dom/vitest";

/* jsdom has no matchMedia; the shell asks it for the window width and theme. */
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false }) as unknown as MediaQueryList;
