// The shapes `shared/ui/nav` exchanges with the shell.
//
// They are declared once, in a plain module: the two navigations (rail and
// strip) import the same types, and the shell imports them from this segment's
// `index.ts` rather than from either component. Neither type mentions
// `PageRoute` - the navigation is handed a list, never a router.

/** One navigation item, as `collectTabs` produces it. */
export interface NavEntry {
  /** The page's name; the item's identity. */
  name: string;
  /** The link target: the tab's path, params dropped. */
  path: string;
  /** The i18n key of the item's caption. */
  labelKey: string;
  /** The group the page declared, when it declared one. */
  group?: string;
}

/** One group: its key and the i18n key of its caption (`NAV_GROUPS`). */
export interface NavGroupSpec {
  key: string;
  labelKey: string;
}
