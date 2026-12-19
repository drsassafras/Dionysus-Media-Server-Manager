// The web app's scripts as TypeScript's check reads them (dev/jsconfig.json): the page's own globals, and the types their
// JSDoc names. Nothing here ships: it's what the scripts already are, written down for the check.

// i18n.js, bubble.js, decor.js and prove.js, each what it hands the page (window.PC…, as it sets it there: checked against
// these), and what the server puts in the page (the theme script, dionysus/themes.py script())
interface I18n {
  T(s: string, vars?: Row | null): string; H(s: string, vars?: Row | null): string;
  P(n: number, one: string, other: string, vars?: Row | null): string; PH(n: number, one: string, other: string, vars?: Row | null): string;
  N(s: string): string; msg(v: unknown): string; standing: Record<string, () => string>; esc(v: unknown): string;
  lang: string; locale: string; choice: string; ready: Promise<void>; picker(): HTMLDivElement;
  match(tag: string | null | undefined): string | null; LANGUAGES: [string, string][]; PREVIEW: string[]; html(html: unknown): string;
  howto(id: string, vars?: Row | null): string; howtoH(id: string, vars?: Row | null): string; howtoData: Row;
  howtoVersion(software: string): string; howtoPick(software: string, version: string): void; versionCmp(a: string, b: string): number;
  system(): { os: string; firefox: boolean }; save(blob: Blob, name: string): void;
}
interface Bubble {
  INFO: Record<string, unknown>; paras(html: unknown): string; click(e: On<MouseEvent>): boolean; listen(): void; reattach(): void;
  use(how: { words?: (v: unknown) => string; set?: (el: HTMLElement, html: string) => void }): void;
}
interface Decor { paint(given?: Element): void; themed(): void; tab(px: number): string; }
interface Prove {
  or(): string; fields(o: Row): string; given(ids: Row): { way: string; value: string } | null; keyHtml(key: unknown): string;
  mount(slot: Element, o: Row): boolean; setup(o: Row): string; passkeyButton(o: Row): string;
  passkey(o: Row): Promise<{ id: string; client: string; auth: string; signature: string; user: string }>;
  create(o: Row): Promise<{ client: string; attestation: string; name: string }>; passkeyName(): string;
  digits(text: unknown): string; b64url(buf: ArrayBuffer): string; unb64url(text: unknown): Uint8Array; LEN: number;
}
// A theme and mode as chosen ({"theme", "mode"}: this device's own, or the settings')
type ThemeChoice = Record<string, string>;
interface Theme { apply(): void; use(sel: { theme: string; mode: string }, info?: Record<string, { spots: number; vines: boolean; film: boolean; grapes: boolean }>): void; own(): ThemeChoice | null; setOwn(o: ThemeChoice | null): void; }
declare const PCI18N: I18n;
declare const PCDECOR: Decor | undefined;
declare const PCBubble: Bubble;
declare const PCPROVE: Prove;
interface Window { PCI18N: I18n; PCDECOR?: Decor; PCBubble: Bubble; PCPROVE: Prove; PCTHEME?: Theme; PCINFO: Record<string, unknown>; PCBLOCKS: Row; }
// The settings' drawer (/static/settings.js: MyStandards' settingslib, served from dionysus/settingslib): make() gives the
// page its rows, each drawn by a setting's id (and its member, for one in a set)
type SettingDef = { id: string; label: string; kind: string; group?: string; under?: string; saved_says?: { file?: string; key: string } } & Record<string, any>;
type SettingsCatalog = { groups: Record<string, any>; sets: Record<string, any>; settings: Record<string, SettingDef>; states?: Record<string, any> };
interface SettingsDrawer { draw(id: string, member?: string): HTMLElement | null; group(gid: string, member?: string): HTMLElement[]; refresh(next?: SettingsCatalog): void; hide(): void; readonly catalog: SettingsCatalog; }
interface Window { SettingsLib: { make(opts: {
  catalog: SettingsCatalog; t?(text: string): string; save?(id: string, member: any, value: any): Promise<any>; change?(id: string, member: any, value: any): void;
  value?(id: string, member?: any): any; state?(id: string, member?: any): any; classes?: Record<string, string | ((s: SettingDef) => string)>; readOnly?: any;
  tag?(setting: SettingDef, member?: any): Node | null; extra?(setting: SettingDef, member?: any): any[][]; savedSays?(setting: SettingDef, member?: any): Node | string | null;
}): SettingsDrawer; CLASSES: Record<string, string>; SHARED: string }; }
// Trusted Types, where the browser has them (the scripts ask first): a policy's own name, and what it hands the page
interface Window { trustedTypes?: { createPolicy(name: string, rules: { createHTML?(s: string): string; createScriptURL?(s: string): string }): { createHTML(s: string): string; createScriptURL(s: string): string } }; }

// The element an event came from or a lookup found, as the scripts read it: a form field, a <details>, a link, or anything
// with data-*. The pages are HTML (the SVG they draw isn't looked up), so a lookup's Element is one of these.
type Field = Listens & { closest(selectors: string): Field | null } & HTMLInputElement & HTMLDetailsElement & Pick<HTMLAnchorElement, "href">;
// A handler's event (/** @param {On<MouseEvent>} e */): its target a Field
type On<E extends Event = Event> = E & { target: Field; currentTarget: Field; relatedTarget: Field | null };
// A handler reads its event as On<…>: the event's own type is still checked against the event's name. A Field's own
// (Listens) come first, as <details> and the rest name theirs; the page's own (addEventListener, as window's) likewise
interface Listens { addEventListener<K extends keyof HTMLElementEventMap>(type: K, listener: (this: Field, ev: On<HTMLElementEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
declare function addEventListener<K extends keyof WindowEventMap>(type: K, listener: (this: Window, ev: On<WindowEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void;
interface HTMLElement { addEventListener<K extends keyof HTMLElementEventMap>(type: K, listener: (this: HTMLElement, ev: On<HTMLElementEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface Document { addEventListener<K extends keyof DocumentEventMap>(type: K, listener: (this: Document, ev: On<DocumentEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface Window { addEventListener<K extends keyof WindowEventMap>(type: K, listener: (this: Window, ev: On<WindowEventMap[K]>) => any, options?: boolean | AddEventListenerOptions): void; }
interface ParentNode { querySelector(selectors: string): Field | null; querySelectorAll(selectors: string): NodeListOf<Field>; readonly children: HTMLCollectionOf<Field>; }
interface Element { closest(selectors: string): Field | null; }
interface Document { getElementById(elementId: string): Field | null; }

// A row of a card or a table: its fields as each caller fills them
type Row = Record<string, any>;
// What /api/state answers, and the settings it carries (dionysus/server.py): read field by field as each page needs them
type State = Record<string, any>;
type Settings = Record<string, any>;
