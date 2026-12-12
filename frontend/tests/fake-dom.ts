// A small hand-rolled DOM for the page modules' tests (no dev dependency): elements that keep children, text, classes,
// dataset and handlers, a `document` that finds them by id, and just enough selector support for what the pages use.

type Handler = (event: FakeEvent) => unknown;
export interface FakeEvent {
  type: string;
  key?: string;
  shiftKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
  clientX?: number;
  clientY?: number;
  target?: unknown;
  preventDefault(): void;
  defaultPrevented: boolean;
  stopPropagation(): void;
  propagationStopped: boolean;
}

/** An event the page's handlers can be called with. */
export function fakeEvent(type: string, fields: Partial<FakeEvent> = {}): FakeEvent {
  const event: FakeEvent = {
    type,
    defaultPrevented: false,
    propagationStopped: false,
    preventDefault() {
      event.defaultPrevented = true;
    },
    stopPropagation() {
      event.propagationStopped = true;
    },
    ...fields,
  };
  return event;
}

class ClassList {
  private readonly owner: FakeElement;
  constructor(owner: FakeElement) {
    this.owner = owner;
  }
  private names(): string[] {
    return this.owner.className.split(/\s+/).filter(Boolean);
  }
  add(name: string): void {
    if (!this.contains(name)) this.owner.className = [...this.names(), name].join(" ");
  }
  remove(name: string): void {
    this.owner.className = this.names().filter((n) => n !== name).join(" ");
  }
  toggle(name: string, force?: boolean): void {
    if (force ?? !this.contains(name)) this.add(name);
    else this.remove(name);
  }
  contains(name: string): boolean {
    return this.names().includes(name);
  }
}

/** One simple selector part: `tag`, `.class`, `#id`, `[data-x]`, in any combination. */
function matchesSimple(el: FakeElement, simple: string): boolean {
  const parts = simple.match(/^([a-z0-9]+)?((?:[.#][\w-]+|\[[\w-]+\])*)$/i);
  if (!parts) throw new Error(`unsupported selector ${simple}`);
  const [, tag, rest = ""] = parts;
  if (tag && el.tagName.toLowerCase() !== tag.toLowerCase()) return false;
  for (const part of rest.match(/[.#][\w-]+|\[[\w-]+\]/g) ?? []) {
    if (part.startsWith(".") && !el.classList.contains(part.slice(1))) return false;
    if (part.startsWith("#") && el.id !== part.slice(1)) return false;
    if (part.startsWith("[")) {
      const name = part.slice(1, -1).replace(/^data-/, "");
      if (!(name.replace(/-(\w)/g, (_, c: string) => c.toUpperCase()) in el.dataset)) return false;
    }
  }
  return true;
}

export class FakeElement {
  tagName: string;
  id = "";
  className = "";
  classList = new ClassList(this);
  dataset: Record<string, string> = {};
  /** Child elements and text, in order. */
  nodes: (FakeElement | string)[] = [];
  parent: FakeElement | null = null;
  hidden = false;
  disabled = false;
  value = "";
  title = "";
  src = "";
  alt = "";
  href = "";
  loading = "";
  max = "";
  files: unknown[] = [];
  srcObject: unknown = null;
  style: Record<string, string> = {};
  paused = true;
  currentTime = 0;
  /** A media element's length: NaN until its metadata has loaded. */
  duration = Number.NaN;
  clientWidth = 600;
  clientHeight = 240;
  width = 0;
  height = 0;
  innerHTML = "";
  onclick: Handler | null = null;
  onsubmit: Handler | null = null;
  oninput: Handler | null = null;
  onchange: Handler | null = null;
  checked = true;
  download = "";
  playbackRate = 1;
  preservesPitch = false;
  attributes: Record<string, string> = {};
  scrolled: unknown[] = [];
  focused = 0;
  played = 0;
  playResult: () => Promise<void> = () => Promise.resolve();
  private readonly handlers: Record<string, Handler[]> = {};

  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
  }

  get children(): FakeElement[] {
    return this.nodes.filter((n): n is FakeElement => typeof n !== "string");
  }
  get textContent(): string {
    return this.nodes.map((n) => (typeof n === "string" ? n : n.textContent)).join("");
  }
  set textContent(value: string) {
    this.nodes = value ? [value] : [];
  }
  get firstElementChild(): FakeElement | null {
    return this.children[0] ?? null;
  }
  append(...nodes: (FakeElement | string)[]): void {
    for (const node of nodes) {
      if (typeof node !== "string") node.parent = this;
      this.nodes.push(node);
    }
  }
  prepend(...nodes: (FakeElement | string)[]): void {
    for (const node of nodes) if (typeof node !== "string") node.parent = this;
    this.nodes.unshift(...nodes);
  }
  setAttribute(name: string, value: string): void {
    this.attributes[name] = value;
  }
  /** The select's options, as `<option>` children. */
  get options(): FakeElement[] {
    return this.children;
  }
  /** This element or its nearest ancestor that matches the selector. */
  closest(selector: string): FakeElement | null {
    for (let el: FakeElement | null = this; el; el = el.parent) if (matchesSimple(el, selector)) return el;
    return null;
  }
  /** Take this element out of its parent, as the DOM's `remove()` does. */
  remove(): void {
    if (this.parent) this.parent.nodes = this.parent.nodes.filter((n) => n !== this);
    this.parent = null;
  }
  /** The element this one was cloned from, for a test to tell a copy from the original. */
  cloneOf: FakeElement | null = null;
  /** A copy of this element (and, when `deep`, of what is in it), not on the page. */
  cloneNode(deep = false): FakeElement {
    const copy = new FakeElement(this.tagName);
    copy.className = this.className;
    copy.cloneOf = this.cloneOf ?? this; // a copy of a copy is still of the original
    if (deep) copy.nodes = this.nodes.map((n) => (typeof n === "string" ? n : n.cloneNode(true)));
    return copy;
  }
  replaceChildren(...nodes: (FakeElement | string)[]): void {
    this.nodes = [];
    this.append(...nodes);
  }
  addEventListener(type: string, handler: Handler): void {
    (this.handlers[type] ??= []).push(handler);
  }
  /** How many listeners the page has on this element for `type` (`addEventListener` ones). */
  listenerCount(type: string): number {
    return (this.handlers[type] ?? []).length;
  }
  removeEventListener(type: string, handler: Handler): void {
    this.handlers[type] = (this.handlers[type] ?? []).filter((h) => h !== handler);
  }
  /** Run what the page attached for this event (as the browser would). */
  async fire(type: string, fields: Partial<FakeEvent> = {}): Promise<FakeEvent> {
    const event = fakeEvent(type, fields);
    const direct = { click: this.onclick, submit: this.onsubmit, input: this.oninput, change: this.onchange }[type];
    if (direct) await direct.call(this, event);
    for (const handler of this.handlers[type] ?? []) await handler(event);
    return event;
  }
  /** A click from the page's own code (not the user): runs the click handlers. */
  click(): void {
    void this.fire("click");
  }
  scrollIntoView(options: unknown): void {
    this.scrolled.push(options);
  }
  focus(): void {
    this.focused++;
  }
  fullscreenRequests = 0;
  requestFullscreen(): Promise<void> {
    this.fullscreenRequests++;
    return Promise.resolve();
  }
  play(): Promise<void> {
    this.played++;
    this.paused = false;
    return this.playResult();
  }
  pause(): void {
    this.paused = true;
  }
  /** Like a media element: a source taken away and the element reloaded has no length until new metadata loads. */
  removeAttribute(name: string): void {
    delete this.attributes[name];
    if (name === "src") this.src = "";
  }
  load(): void {
    this.duration = Number.NaN;
  }
  getBoundingClientRect(): { left: number; top: number } {
    return { left: 0, top: 0 };
  }
  getContext(): unknown {
    return this.context;
  }
  context: unknown = null;
  descendants(): FakeElement[] {
    return this.children.flatMap((c) => [c, ...c.descendants()]);
  }
  querySelectorAll(selector: string): FakeElement[] {
    const chain = selector.trim().split(/\s+/);
    return this.descendants().filter((el) => {
      if (!matchesSimple(el, chain[chain.length - 1] ?? "")) return false;
      let from: FakeElement | null = el.parent;
      for (let i = chain.length - 2; i >= 0; i--) {
        while (from && !matchesSimple(from, chain[i] ?? "")) from = from.parent;
        if (!from) return false;
        from = from.parent;
      }
      return true;
    });
  }
  querySelector(selector: string): FakeElement | null {
    return this.querySelectorAll(selector)[0] ?? null;
  }
}

export interface FakePage {
  /** The element with this id, which the page was built with. */
  el(id: string): FakeElement;
  document: FakeDocument;
}

/** The part of `document` the pages use: lookups, and the page-visibility events (`show()` / `hide()` fire them). */
export interface FakeDocument {
  body: FakeElement;
  getElementById(id: string): FakeElement | null;
  createElement(tag: string): FakeElement;
  querySelectorAll(selector: string): FakeElement[];
  addEventListener(type: string, handler: Handler): void;
  removeEventListener(type: string, handler: Handler): void;
  visibilityState: "visible" | "hidden";
  /** The page goes to the background (screen off, another tab): browsers release a wake lock then. */
  hide(): Promise<void>;
  /** The page comes back to the foreground. */
  show(): Promise<void>;
}

/** A Screen Wake Lock sentinel: `release()` is what the page calls, `lose()` what the browser does on its own. */
export class FakeWakeLockSentinel {
  released = false;
  private readonly listeners: (() => void)[] = [];
  addEventListener(type: string, handler: () => void): void {
    if (type === "release") this.listeners.push(handler);
  }
  async release(): Promise<void> {
    this.lose();
  }
  lose(): void {
    if (this.released) return;
    this.released = true;
    this.listeners.forEach((l) => l());
  }
}

/** `navigator.wakeLock`: records each request; set `refuse` to make the browser say no. */
export class FakeWakeLock {
  requests: string[] = [];
  sentinels: FakeWakeLockSentinel[] = [];
  refuse: Error | null = null;
  async request(type: string): Promise<FakeWakeLockSentinel> {
    this.requests.push(type);
    if (this.refuse) throw this.refuse;
    const sentinel = new FakeWakeLockSentinel();
    this.sentinels.push(sentinel);
    return sentinel;
  }
  /** Locks the page holds right now. */
  get held(): number {
    return this.sentinels.filter((s) => !s.released).length;
  }
}

/** A page with an element for each id, installed as the globals the modules read (`document`). */
export function installPage(ids: readonly string[], tags: Record<string, string> = {}): FakePage {
  const root = new FakeElement("body");
  const byId = new Map<string, FakeElement>();
  for (const id of ids) {
    const el = new FakeElement(tags[id] ?? "div");
    el.id = id;
    byId.set(id, el);
    root.append(el);
  }
  const listeners: Handler[] = [];
  const fire = async (state: "visible" | "hidden"): Promise<void> => {
    document.visibilityState = state;
    for (const handler of listeners) await handler(fakeEvent("visibilitychange"));
  };
  const document: FakeDocument = {
    body: root,
    getElementById: (id: string) => byId.get(id) ?? null,
    createElement: (tag: string) => new FakeElement(tag),
    querySelectorAll: (selector: string) => root.querySelectorAll(selector),
    addEventListener: (type: string, handler: Handler) => void (type === "visibilitychange" && listeners.push(handler)),
    removeEventListener: (_: string, handler: Handler) => void (listeners.includes(handler) && listeners.splice(listeners.indexOf(handler), 1)),
    visibilityState: "visible",
    hide: () => fire("hidden"),
    show: () => fire("visible"),
  };
  Object.assign(globalThis, { document });
  setGlobal("DOMParser", FakeDOMParser);
  return {
    el(id) {
      const el = byId.get(id);
      if (!el) throw new Error(`no element ${id}`);
      return el;
    },
    document,
  };
}

/** Set a global the way a browser has it (some, like `navigator` and `location`, are read-only in Node). */
export function setGlobal(name: string, value: unknown): void {
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
}

/** Let promises, settle (immune to a test replacing setTimeout). */
export async function settle(times = 10): Promise<void> {
  for (let i = 0; i < times; i++) await new Promise((resolve) => setImmediate(resolve));
}

/** Replace setTimeout/clearTimeout with timers the test runs by hand; `run()` fires the pending ones. */
export function manualTimers(): { pending: { fn: () => void; ms: number }[]; run(): Promise<void> } {
  const timers = new Map<number, { fn: () => void; ms: number }>();
  let next = 1;
  setGlobal("setTimeout", (fn: () => void, ms: number) => {
    timers.set(next, { fn, ms });
    return next++;
  });
  setGlobal("clearTimeout", (id: number) => void timers.delete(id));
  return {
    get pending() {
      return [...timers.values()];
    },
    async run() {
      const due = [...timers.values()];
      timers.clear();
      for (const { fn } of due) fn();
      await new Promise((resolve) => setImmediate(resolve));
    },
  };
}

/** `new Option(text, value)`: an `<option>` element. */
export class FakeOption extends FakeElement {
  constructor(text = "", value = "") {
    super("option");
    this.textContent = text;
    this.value = value;
  }
}

/** An element a parsed SVG document gives: like a `FakeElement`, plus the attribute reads the QR helper uses. */
export class FakeSvgElement extends FakeElement {
  localName: string;
  /** What an XML parser gives: the element's own `xmlns`, else its parent's, else none (so not an SVG element in a page). */
  namespaceURI: string | null = null;
  constructor(name: string) {
    super(name);
    this.localName = name;
    this.tagName = name; // an XML document keeps the name's case
  }
  getAttributeNames(): string[] {
    return Object.keys(this.attributes);
  }
  getAttribute(name: string): string | null {
    return this.attributes[name] ?? null;
  }
}

/** `DOMParser` for `image/svg+xml`, for the simple markup the tests use: tags, attributes in quotes, text. */
export class FakeDOMParser {
  parseFromString(markup: string): { documentElement: FakeSvgElement } {
    const root = new FakeSvgElement("parsererror");
    const open: FakeElement[] = [root];
    for (const [, closing, name = "", attrs = "", selfClosing] of markup.matchAll(/<(\/?)([\w:-]+)([^>]*?)(\/?)>/g)) {
      const top = open[open.length - 1] as FakeElement;
      if (closing) {
        open.pop();
        continue;
      }
      const el = new FakeSvgElement(name);
      for (const [, attr = "", quoted = ""] of attrs.matchAll(/([\w:-]+)\s*=\s*["']([^"']*)["']/g)) el.attributes[attr] = quoted;
      el.namespaceURI = el.attributes["xmlns"] ?? (top as FakeSvgElement).namespaceURI;
      top.append(el);
      if (!selfClosing) open.push(el);
    }
    const broken = open.length > 1 || markup.replace(/<[^>]*>/g, "").includes("<"); // an unclosed tag, as XML sees it
    return { documentElement: (!broken && (root.children[0] as FakeSvgElement | undefined)) || root };
  }
}

/**
 * Install a page with an element for every id the HTML declares, of its tag, starting hidden or disabled as written.
 */
export function installDeclaredPage(html: string): FakePage {
  const tags: Record<string, string> = {};
  const hidden: string[] = [];
  const disabled: string[] = [];
  for (const [open, tag, id] of html.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([^"]+)"[^>]*>/g)) {
    if (!tag || !id) continue;
    tags[id] = tag;
    if (/\shidden[\s>]/.test(open)) hidden.push(id);
    if (/\sdisabled[\s>]/.test(open)) disabled.push(id);
  }
  const page = installPage(Object.keys(tags), tags);
  for (const id of hidden) page.el(id).hidden = true;
  for (const id of disabled) page.el(id).disabled = true;
  return page;
}
