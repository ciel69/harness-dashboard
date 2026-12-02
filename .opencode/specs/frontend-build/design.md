# Design: frontend-build

## Решение

esbuild как единственный инструмент сборки. Исходники — нативные ES-модули в `src/`,
артефакт — `dist/app.js` + `dist/app.js.map`, сервер отдаёт его по прежнему маршруту
`/app.js`. `dist/` в git не попадает: коммитить сгенерированный бандл значит
показывать гейту весь бандл вместо диффа и ломать `git log` по UI.

Цена решения: перед просмотром страницы нужна сборка (или `npm run watch`).
Сервер обязан громко сказать, если бандл отсутствует или устарел.

## Файлы

| Файл | Роль |
|---|---|
| `package.json` | `devDependencies: {esbuild}`, скрипты `build`, `watch` |
| `package-lock.json` | фиксирует версию esbuild |
| `scripts/build.mjs` | сборка через JS API esbuild, пишет `dist/build.json` |
| `src/main.js` | единственная точка входа |
| `src/**` | модули по карте ниже |
| `dist/app.js`, `dist/app.js.map`, `dist/build.json` | артефакты, в `.gitignore` |
| `serve.py` | маршрут `/app.js` → `dist/app.js`, `/app.js.map`, `summary.build` |
| `index.html` | без изменений (`<script src="/app.js">` остаётся) |
| `README.md` | раздел про сборку |

## Скрипт сборки

`scripts/build.mjs`:

- читает `package.json` → `entry = "src/main.js"`;
- `esbuild.build({ entryPoints: [entry], bundle: true, format: "iife", target: "es2020",
  outfile: "dist/app.js", sourcemap: true, logLevel: "info" })`;
- после успешной сборки обходит граф зависимостей esbuild'а (`result.metafile` с
  `metafile: true`) и для каждого входного файла пишет `{path, size, mtimeMs}`;
- пишет `dist/build.json`: `{builtAt, entry, esbuild: "<version>", files: [...]}`;
- при падении esbuild печатает ошибку и выходит с кодом 1, `build.json` не трогает.

`npm run build` = `node scripts/build.mjs`; `npm run watch` = тот же скрипт с
`--watch` (esbuild watch + перезапись `build.json` после каждой пересборки).

Если `node_modules/esbuild` отсутствует, скрипт печатает
`esbuild is not installed: run npm install` и выходит с кодом 2 — не пустой бандл.

## Сервер

`serve.py`:

- `STATIC`/`ROUTES`: `"/app.js"` → `("dist/app.js", "text/javascript; charset=utf-8")`,
  `"/app.js.map"` → `("dist/app.js.map", "application/json; charset=utf-8")`.
- `build_status(repo_root)` → `{"status": "ok"|"stale"|"missing", "changed": [...],
  "command": "npm run build", "builtAt": ...}`:
  - `dist/build.json` или `dist/app.js` отсутствует → `missing`;
  - иначе читает `files` и сравнивает `size` и `mtimeMs` (допуск по `mtimeMs` — 2 с,
    файловые системы округляют) → расхождения в `changed`;
  - любое расхождение → `stale`;
  - `build.json` считается испорченным, если: JSON не парсится, или `files` не
  является списком, или в записи нет `path`/`size`/`mtimeMs`, или `entry`
  отсутствует. Испорченный → `missing` с `command` (не падать).
- Исходники для сравнения берутся из `build.json.files` **плюс** все `src/**/*.js`,
  которых в списке нет: новый файл, не попавший в сборку, — это тоже `stale`
  (иначе воркер добавит модуль, забудет пересобрать, и статус скажет `ok`).
- `build_state` кладёт результат в `summary.build`.
- `/app.js` при `status == "missing"` отвечает 503 и телом
  `app.js is not built: run npm run build`.
- selftest: кейс `build-status` на трёх синтетических каталогах (свежая сборка,
  изменённый исходник, отсутствующий бандл) без зависимости от реального `dist/`.

## Карта модулей

Точка входа — `src/main.js`: единственное, что он делает, — импортирует `./app.js`
и вызывает `init()` после `DOMContentLoaded` (сейчас это конец файла).

| Модуль | Содержимое |
|---|---|
| `src/state.js` | `SVG_NS`, `LANG_KEY`, `DENSITY_KEY`, `METRIC_KEY`, `VIEWS`, `state`, `$`, `readStored`, `writeStored`, `initialLang` |
| `src/i18n.js` | `I18N`, `t`, `fieldLabel`, `kindLabel`, `applyStaticLang` — импортирует `state` из `./state.js`: `t` и `applyStaticLang` читают `state.lang` |
| `src/format.js` | `ESCAPES`, `DASH`, `esc`, `num`, `int`, `money`, `moneyCell`, `moneyExact`, `compactNum`, `exactNum`, `cellClass`, `dayRange`, `shortTime`, `shortDateTime` — импортирует `t` из `./i18n.js`: `money` и `moneyExact` дописывают рубль через `t('unit.rub')` |
| `src/dom.js` | `chip`, `statusWord`, `statusChip`, `warnMark`, `codeBlock`, `kpiCard`, `showBanner`, `hideBanner`, `setStatusDot`, `flash` |
| `src/tips.js` | `tipHideTimer`, `tipCard`, `priceTipCard`, `chartBand`, `openChartTip`, `placeChartTip`, `closeChartTip`, `scheduleChartTipClose`, `dayTipHtml`, `factorValue`, `FACTOR_LABEL`, `medianOf` |
| `src/charts/svg.js` | `svgEl`, `niceStep`, `hostWidth`, `visibleBuckets` |
| `src/charts/tasks.js` | `renderChart`, `renderViolationChart`, `renderCostChart`, `MIN_COST_SAMPLE` |
| `src/charts/efficiency.js` | `efficiencyDays`, `renderEfficiency`, `renderEfficiencyTrend` |
| `src/views/overview.js` | `renderOverview`, `valuationView`, `totalSpentCard`, `pricingInvalidWarning`, `unpricedReasonLabel`, `unpricedReasonList`, `EMPTY_COST`, `EMPTY_TOKENS`, `heroDetailsOpen`, `summaryCost`, `summaryTokens`, `PRICING_FILE_HINT`, `PRICING_INVALID_PREFIX` |
| `src/views/money.js` | `renderMoney`, `renderOverhead` |
| `src/views/projects.js` | `renderProjects`, `projectSpecs`, `projectRows`, `projectTotals`, `projectOverheadLine`, `renderProjectSpecsOnDisk`, `renderProjectChart` |
| `src/views/specs.js` | `renderSpecs`, `specName`, `decorateRows` |
| `src/views/tasks.js` | `renderTasks`, `renderTaskFilters`, `renderTaskTable`, `filteredRows`, `sortRows`, `uniqueValues`, `selectField`, `onFilterInput`, `openTask`, `hidePanel`, `closeTask`, `fieldViolation`, `coverageText`, `fieldValue`, `outcomeBadge`, `verdictText`, `visibleColumns`, `rubTitle`, `creditsTitle`, `unpricedTitle`, `rubCell`, `tokenCell`, `TASK_COLUMNS`, `PANEL_GROUPS`, `MINUTE_KEYS`, `RUB_KEYS`, `CREDIT_KEYS`, `TOKEN_KEYS` |
| `src/views/rules.js` | `renderRules`, `ruleVerdict`, `decisionFor`, `VERDICT_CLASS`, `derivedActions` |
| `src/views/review.js` | `renderReview`, `reviewCommand` |
| `src/views/evals.js` | `renderEvals`, `renderEvalsRun`, `renderEvalSpaces`, `renderEvalAdvanced`, `onRunClick`, `noteSpaceOutcome`, `evalCommand`, `evalArgv` |
| `src/app.js` | `init`, `setView`, `setLang`, `setDensity`, `syncDensityButtons`, `syncCostGrain`, `renderAll`, `renderFreshnessLine` |

Правила зависимостей: `state` ← `format` ← `i18n` ← `dom`/`tips` ← `charts` ←
`views` ← `app`. `charts/*` не импортирует `views/*`; `views/*` не импортирует
`app.js` и `main.js`; `state.js` не импортирует ничего. Два исключения, оба
вынужденные и оба ведут только вниз по этой же цепочке: `i18n.js` импортирует
`state` (иначе `t` не видит `state.lang`), `format.js` импортирует `t` из
`i18n.js` (иначе `money` и `moneyExact` теряют знак рубля — первая версия карты
этого не учла, и обе функции молча изменились). Цикл допустим только через
`state` (объект мутируется, не пересоздаётся).

## Как доказывается неизменность поведения

Гейт и приёмка считаются по рендеру, а не по глазам:

1. На `master` (старый `app.js`) и в ветке задачи одновременно поднимается
   `serve.py` на двух портах с одним и тем же каталогом состояния.
2. Playwright открывает каждый вид (`#overview`, `#tasks`, `#money`, `#projects`,
   `#rules`, `#evals`, `#review`), ждёт появления данных и снимает
   `innerText` панели вида, число `[id]`, число `button`, число `tr`.
3. `innerText` сравнивается посимвольно. Разрешено единственное расхождение —
   строка про устаревшую сборку (`summary.build`), она в новой сборке есть, в
   старой нет; сравниваются панели видов, а не шапка.
4. Консоль новой сборки не содержит ошибок.

Этот прогон делает оркестратор, не воркер: у воркера один и тот же снимок данных,
но он не должен сам себе выносить вердикт.

## Резка на волны

**Фактически выполнено 1–2** (задачи 1–3 `tasks.md`: пайплайн, каркас и поддержка, `dom`/`tips`/
`charts/svg`); волны 3–5 ниже **сняты 02.12.2026** вместе с деревом `src/` — см. `tasks.md`,
задача 4. Состав волн оставлен как запись о плане, а не как очередь работ.

Перекладка идёт по убыванию размера блока и каждая волна оставляет рабочий бандл:

1. **Пайплайн** — сборка из текущего `app.js`, сервер, `build.json`, баннер, README.
2. **Каркас и поддержка** — `src/` + `state`/`i18n`/`format`/`dom`/`tips`/`charts/svg`;
   `src/main.js` пока содержит остальное.
3. **Графики и две вьюхи** — `charts/tasks`, `charts/efficiency`, `views/overview`,
   `views/money`.
4. **Проекты и спеки** — `views/projects`, `views/specs`.
5. **Задачи, правила, отзыв, прогоны** — `views/tasks`, `views/rules`,
   `views/review`, `views/evals`; `src/main.js` сжимается до входа, а проводка
   переезжает в `src/app.js`.

## Риски

- **Циклы импорта.** Проводник есть: `openTask` (вьюха задач) вызывает `setView`,
  а `setView` вызывает `renderAll`, то есть `views/* → app.js → views/*`.
  Решение фиксировано, а не оставлено воркеру: `src/state.js` экспортирует
  рядом с `state` мутируемый объект слотов

  ```js
  export const actions = { setView: () => {}, setLang: () => {}, refresh: () => {} };
  ```

  `src/app.js` в `init()` заполняет слоты настоящими функциями, а вьюхи вызывают
  только `actions.setView(...)` / `actions.refresh()`. Импорта из `views/*` в
  `app.js` не существует, цикла нет. В волне 2 `state.js` заводит `actions` с
  пустыми заглушками, а `main.js` заполняет `actions.setView = setView` сразу
  после объявления `setView`, до первого рендера.
- **`state` — мутируемый объект.** Экспортируется сам объект, не геттер: иначе
  присваивания в вьюхах перестанут менять состояние.
- **Стейл-детект по `mtime`.** На NTFS `mtimeMs` стабилен; допуск 2 с покрывает
  округление. Ложное «устарело» лечится `npm run build`, ложное «свежо» — нет,
  поэтому при отсутствии `build.json` статус всегда `missing`.
