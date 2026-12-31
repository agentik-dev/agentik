// Offline subset of the hook host. The engine supplies the runtime in modtest.
declare module 'claude-code' {
  type Key = { plugin: 'observer', key: 'band' }
  type Value = PluginState['observer']['band']
  type Timer = (ms: number, callback: () => void) => { cancel(): void }
  type Element = { type: string }
  type Draw = { props: { hasSurvey?: boolean, bodyColumns?: number } }
  interface Engine {
    env: { get(name: string): Promise<string | undefined> }
    fs: { read(path: string): Promise<string> }
    clock: { now(): Promise<number>, after: Timer, every: Timer }
    state: {
      get(key: Key): Promise<{ value: Value } | undefined>
      set(key: Key, value: Value): Promise<void>
    }
    ui: { resolve(event: Draw): {
      Box(props: { flexDirection: 'column' }): Element
      Text(props: { dimColor: boolean }): Element
    } }
  }
  type Handler<E> = (engine: Engine, event: E, next: (e: E) => Promise<Element | null>) => Promise<Element | null>
  interface Subscription<E> { catch(handler: Handler<E>): void }
  type Start = { isInteractive: boolean }
  interface On {
    (event: 'session.start', handler: Handler<Start>): Subscription<Start>
    (event: 'session.end', handler: Handler<unknown>): Subscription<unknown>
    (event: 'ui.render', filter: { component: 'AbovePrompt' }, handler: Handler<Draw>): Subscription<Draw>
  }
  export type Register = (on: On) => void
}

// JSX factory used only by the offline Node driver.
declare function h(type: unknown, props: unknown, ...children: unknown[]): { type: string }
