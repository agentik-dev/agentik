// The observer plugin's state contract (band-r1 §3): the one `$.state` value the band
// keeps, `observer.band`, which its timer writes and its ui.render hook reads.
export type ObserverBand = { text: string; waits: boolean }

declare module 'claude-code' {
  interface PluginState {
    observer: { band: ObserverBand }
  }
}
