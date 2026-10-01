import "@testing-library/jest-dom/vitest";

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}

Object.defineProperty(globalThis, "ResizeObserver", {
  value: ResizeObserverMock,
  writable: true,
});

Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }),
});

Object.assign(navigator, {
  clipboard: { writeText: async () => undefined },
});

// CodeMirror measures DOM ranges; jsdom intentionally omits these layout APIs.
Object.defineProperties(Range.prototype, {
  getBoundingClientRect: {
    value: () => ({ x: 0, y: 0, width: 0, height: 0, top: 0, right: 0, bottom: 0, left: 0, toJSON: () => ({}) }),
  },
  getClientRects: {
    value: () => ({ length: 0, item: () => null, [Symbol.iterator]: function* () { /* empty */ } }),
  },
});
