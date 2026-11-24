// The one address the client is allowed to carry: `harness/config.py`'s
// `GRAFANA_BASE`, asked of the interpreter that owns it.
//
// R11.2 (otel-metrics) says the base URL is written once, in Python, and
// reaches the client from there. The bundler is an implementation detail and
// has changed once already (esbuild -> Vite), which is exactly why the lookup
// lives here and not inside either bundler's config: `web/vite.config.ts` calls
// `readGrafanaBase()` for its `define`, and `scripts/build.mjs` calls it for the
// manifest it writes. One function, one answer, both consumers.
//
// It asks Python rather than regexing the source file. A regex can agree with
// the bytes of `config.py` while disagreeing with the value Python actually
// computes - `os.environ.get("GRAFANA_BASE", ...)` is the whole point of that
// line - and the test would then pass over a bundle carrying the wrong address.
// So: `py -3 -c 'import harness.config; print(harness.config.GRAFANA_BASE)'`.
//
// There is no fallback. A build that cannot learn the address must fail loudly
// and name the file and the constant, because the alternative is a bundle with
// an invented address - a link into whatever happens to own that port.

import { execFileSync } from "node:child_process";

/** The process-wide identifier the client reads; `define` substitutes it. */
export const GRAFANA_DEFINE = "__GRAFANA_BASE__";

/** The module and constant a failure must name. */
const SOURCE_MODULE = "harness.config";
const SOURCE = "harness/config.py";
const CONSTANT = "GRAFANA_BASE";

/**
 * `GRAFANA_BASE` as `harness/config.py` computes it, or a throw naming the file.
 *
 * `root` is the repository root: `import harness.config` only resolves from
 * there, and both callers already know it. The interpreter is `py -3` on
 * Windows, matching how every Python command in this repository is spelled; a
 * `PYTHON` environment variable overrides it for a machine without the
 * launcher.
 */
export function readGrafanaBase(root) {
  const python = process.env.PYTHON || "py";
  const script = `import ${SOURCE_MODULE} as c; print(c.${CONSTANT})`;
  const argv = python === "py" ? ["-3", "-c", script] : ["-c", script];

  let stdout;
  try {
    stdout = execFileSync(python, argv, { cwd: root, encoding: "utf8" }).trim();
  } catch (error) {
    const detail = (error && (error.stderr || error.message)) || String(error);
    throw new Error(
      `cannot read ${CONSTANT} from ${SOURCE}: ${python} ${argv.join(" ")} failed\n` +
        `  (a build has no fallback address - fix ${SOURCE} or the interpreter)\n` +
        detail.trim(),
    );
  }

  if (!stdout) {
    throw new Error(`${CONSTANT} in ${SOURCE} is empty: the build inlines it, so it must hold a URL`);
  }
  return stdout;
}
