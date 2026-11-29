// The drawer's lock on the page behind it (task-panel, R11.1's "the table
// stops while the panel is open").
//
// It lives outside the component because it is **one** lock, not one per panel:
// a `<script setup>` binding is created per instance, so a counter declared
// there would count per drawer and two panels could each believe they held the
// page alone. This module is the single owner, and it is a plain module - no
// Vue, no DOM beyond `document.documentElement` - so its contract is the two
// functions and nothing else.
//
// The contract, and why each half of it exists:
//
//   * **counted.** The first holder saves what `html`'s inline style already
//     said and stops the page; the last one puts that back. A release by a
//     drawer that was never open is a no-op, so an unmount cannot unlock
//     somebody else's drawer.
//   * **restored, never blanked.** The release writes back the saved values,
//     not `""`: something else on the page may have set `overflow` before the
//     drawer opened, and clearing it would be the lock deleting a style it did
//     not create.
//   * **compensated.** `window.innerWidth - documentElement.clientWidth` is the
//     scrollbar the page is showing (10 px in this product, `base.css`), and it
//     is given back as `padding-right` for as long as the lock is held. Without
//     it the table band went 1158 -> 1168 px the moment the drawer opened, every
//     row shifting 10 px right (measured at 1440 x 900); with it the band is
//     1158 open, 1158 closed. A phone, or a test's bare DOM, has no classic
//     scrollbar: the gutter is `0` or absurd and only the lock is applied.
//
// The component pairs every acquire with exactly one release per instance (its
// own `row !== null` flag), so the counter here only ever counts drawers that
// are really open.

interface SavedRootStyle {
  overflow: string;
  paddingRight: string;
}

/** How many drawers hold the lock; `0` means the page scrolls normally. */
let holders = 0;

/** What `html`'s inline style said before the first holder, or `null`. */
let saved: SavedRootStyle | null = null;

/** Stops the page's scroll if this is the first holder; counts the hold. */
export function acquireScrollLock(): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  if (holders === 0) {
    saved = { overflow: root.style.overflow, paddingRight: root.style.paddingRight };
    const gutter = window.innerWidth - root.clientWidth;
    root.style.overflow = "hidden";
    if (gutter > 0 && gutter < 40) root.style.paddingRight = `${gutter}px`;
  }
  holders += 1;
}

/** Gives one hold back; the last one restores the page's own inline style. */
export function releaseScrollLock(): void {
  if (typeof document === "undefined") return;
  if (holders === 0) return;
  holders -= 1;
  if (holders > 0) return;
  const root = document.documentElement;
  root.style.overflow = saved?.overflow ?? "";
  root.style.paddingRight = saved?.paddingRight ?? "";
  saved = null;
}
