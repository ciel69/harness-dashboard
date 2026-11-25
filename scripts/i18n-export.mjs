// One-shot export of the legacy translation table (frontend-vue task 6).
//
// `src/i18n.js` is the dictionary the shipped page reads, and the Vue client
// must speak exactly the same words. Hand-copying 600+ strings is how a typo
// enters a translation nobody re-reads, so the table is lifted mechanically:
// the module is imported as JavaScript and what it exports is serialised as
// JSON. Nothing here decides what a string says.
//
// Two rules make "mechanical" checkable:
//
//   1. No editing. `JSON.stringify` is the only writer; the file holds what the
//      legacy module computes, or the whole export fails.
//   2. No silent repair. A value that cannot be represented faithfully - not a
//      string, or a character `JSON` would have to escape a different way than
//      the source spells it - is not "fixed" here. It is named in a warning on
//      stderr and left out, so a human decides. Likewise a key present in one
//      language and missing in the other: carried over as it is, then reported,
//      because the legacy runtime has the same asymmetry.
//
// The script is one-shot by design: task 23 (the legacy cut-over) deletes it
// together with `src/`, and the JSON files become the source.
//
// Exit codes:
//   0  both files written
//   1  the legacy module could not be imported, or a value was left out
//   2  bad arguments

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const LEGACY = path.join(ROOT, "src", "i18n.js");
const OUT_DIR = path.join(ROOT, "web", "src", "shared", "i18n");
const LOCALES = ["en", "ru"];
const SEVERITY = { warn: 0, error: 0 };

/** A JSON string's escapes, so "the value survived" can be checked. */
function escapes(text) {
  return (text.match(/\\u[0-9a-fA-F]{4}|\\n|\\t|\\r|\\"|\\\\/g) || []).sort().join("");
}

function warn(message) {
  SEVERITY.warn += 1;
  process.stderr.write(`i18n-export: ${message}\n`);
}

function fail(message) {
  SEVERITY.error += 1;
  process.stderr.write(`i18n-export: ${message}\n`);
}

/**
 * The legacy table, as the module itself exports it.
 *
 * `src/i18n.js` imports `./state.js`, which touches `localStorage` only inside
 * functions, so a plain import works under Node. A browser-shaped global is
 * not provided: if the module ever starts needing the DOM at import time, this
 * has to fail loudly rather than guess.
 */
async function loadLegacy() {
  if (!fs.existsSync(LEGACY)) {
    throw new Error(`${path.relative(ROOT, LEGACY)} not found: nothing to export`);
  }
  const module = await import(pathToFileURL(LEGACY).href);
  if (!module.I18N || typeof module.I18N !== "object") {
    throw new Error(`${path.relative(ROOT, LEGACY)} exports no I18N table`);
  }
  return module.I18N;
}

/** One locale's table: every value kept as is, or reported and left out. */
function cleanTable(locale, table) {
  const out = {};
  for (const [key, value] of Object.entries(table)) {
    if (typeof value !== "string") {
      fail(`[${locale}] ${key}: value is ${typeof value}, not a string - left out`);
      continue;
    }
    const round = JSON.parse(JSON.stringify(value));
    if (round !== value || escapes(round) !== escapes(value)) {
      fail(`[${locale}] ${key}: JSON cannot round-trip this value unchanged - left out`);
      continue;
    }
    out[key] = value;
  }
  return out;
}

/** Keys that exist in one language only: the same asymmetry the legacy has. */
function reportAsymmetry(tables) {
  const en = new Set(Object.keys(tables.en));
  const ru = new Set(Object.keys(tables.ru));
  for (const key of en) if (!ru.has(key)) warn(`key "${key}" exists in en but not in ru`);
  for (const key of ru) if (!en.has(key)) warn(`key "${key}" exists in ru but not in en`);
}

function write(locale, table) {
  const file = path.join(OUT_DIR, `legacy.${locale}.json`);
  // Sorted, so two runs on the same source give the same bytes and a diff of
  // the export shows only what the dictionary changed.
  const sorted = Object.fromEntries(Object.keys(table).sort().map((key) => [key, table[key]]));
  fs.writeFileSync(file, `${JSON.stringify(sorted, null, 2)}\n`, "utf8");
  return { file, count: Object.keys(sorted).length };
}

async function main() {
  if (process.argv.length > 2) {
    process.stderr.write("i18n-export: takes no arguments\n");
    process.exit(2);
  }

  let legacy;
  try {
    legacy = await loadLegacy();
  } catch (error) {
    fail((error && error.message) || String(error));
    process.exit(1);
  }

  const tables = {};
  for (const locale of LOCALES) {
    if (!legacy[locale] || typeof legacy[locale] !== "object") {
      fail(`the legacy table has no "${locale}" locale`);
      continue;
    }
    tables[locale] = cleanTable(locale, legacy[locale]);
  }
  reportAsymmetry(tables);

  fs.mkdirSync(OUT_DIR, { recursive: true });
  for (const locale of LOCALES) {
    const { file, count } = write(locale, tables[locale]);
    process.stdout.write(`wrote ${path.relative(ROOT, file).replace(/\\/g, "/")} (${count} keys)\n`);
  }

  if (SEVERITY.error > 0) {
    process.stderr.write(`i18n-export: ${SEVERITY.error} value(s) could not be carried over; see above\n`);
    process.exit(1);
  }
  if (SEVERITY.warn > 0) {
    process.stderr.write(`i18n-export: ${SEVERITY.warn} warning(s); both files were written\n`);
  }
}

await main();
