// jsdom lacks matchMedia; the shell's Logo reads it.
const matchMediaMock = (query: string): MediaQueryList =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }) as MediaQueryList;

if (typeof globalThis.matchMedia !== "function") {
  globalThis.matchMedia = matchMediaMock;
}
