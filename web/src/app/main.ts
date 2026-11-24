// Entry point of the Vue client.
//
// Task 1 needed a real, typed entry that Vite can bundle: the build, the
// manifest and the server routes are what that task proved. The shell, router,
// store and pages arrive in later tasks; what this entry mounts today is the
// one panel the page promises now - the way into Grafana.
//
// The links are the shipped proof of R11.2 (otel-metrics): the base URL is not
// written here, `harness/config.py` declares it, the build asks Python for it
// and Vite's `define` substitutes it into the bundle. If that inline is ever
// dropped again, `dist/app.js` links nowhere and
// `tests/telemetry-links.test.mjs` goes red.

import { createApp, h } from "vue";

// The client's stylesheet rides with the entry: Vite pulls it out into
// `dist/app.css` (the name is pinned by `build.lib.cssFileName`), which is the
// third artefact the server contract names next to `app.js` and its map.
import "./app.css";

import { grafanaBase, grafanaLinks, type GrafanaLink } from "./grafana-links";

/* The ids the panel binds. Until the store exists (task 12) they come from the
 * mount element, where the server or a test can put them:
 * `<div id="app" data-session-id="ses_abc" data-dispatch-id="d-1">`. An absent
 * attribute is an absent id, and the row then says so instead of linking to an
 * unbound dashboard - a link Grafana would answer with a 404. */
function idFromHost(host: Element | null, name: string): string | null {
  const value = host && host.getAttribute("data-" + name);
  return value || null;
}

const app = {
  name: "HarnessTelemetry",
  props: { links: { type: Array as () => GrafanaLink[], required: true } },
  // `render` returns a VNode tree; the entry is `.ts`, so the JSX-free spelling
  // keeps the build from needing a JSX transform for one element tree.
  render(this: { links: GrafanaLink[] }) {
    return h("section", { class: "tele-panel" }, [
      h("p", { class: "caption" }, grafanaBase
        ? `Grafana: ${grafanaBase}`
        : "Grafana unreachable: the client was built without a GRAFANA_BASE"),
      h("ul", { class: "tele-links" }, this.links.map((link) => h("li", { key: link.label },
        link.href
          ? h("a", { class: "tele-link", href: link.href, target: "_blank", rel: "noopener" }, link.href)
          : h("span", { class: "tele-off" }, link.label)))),
    ]);
  },
};

const host = document.getElementById("app");
createApp(app, {
  links: grafanaLinks(idFromHost(host, "session-id"), idFromHost(host, "dispatch-id")),
}).mount("#app");
