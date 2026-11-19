# Implementation Plan: frontend-build

Mode: stabilize

_Tests: mvp_

## Overview

Чистая перекладка: `app.js` на 4500 строк разбирается на модули в `src/`, esbuild
собирает их в `dist/app.js`, сервер отдаёт бандл по прежнему маршруту `/app.js`.
Поведение не меняется — приёмка считается сравнением рендера старой и новой сборки.
Волны идут по убыванию размера блока, каждая переносит не больше ~1200 строк и
оставляет рабочий бандл.

## Tasks

- [ ] 1. Пайплайн сборки: esbuild, `dist/`, статус сборки, баннер
  - Файлы: `package.json` (новый), `scripts/build.mjs` (новый), `.gitignore`,
    `serve.py`, `index.html`, `app.js`, `README.md`.
  - `npm install` ставит только `esbuild`; `npm run build` собирает **текущий** `app.js`
    в `dist/app.js` (+ `.map`) и пишет `dist/build.json` по `design.md`.
  - `serve.py`: `/app.js` → `dist/app.js`, `/app.js.map` → `dist/app.js.map`,
    503 с текстом `app.js is not built: run npm run build` при отсутствии бандла;
    `build_status()` и `summary.build` со статусами `ok|stale|missing`,
    испорченный `build.json` и незасвеченный новый файл в `src/` — `stale`/`missing`
    по правилам `design.md`.
  - `index.html`: строка-баннер `#build-status` рядом с шапкой, скрытая при `ok`;
    в этой волне её заполняет сам `app.js` из `summary.build`. i18n RU/EN.
  - Приёмка: `npm run build` даёт `dist/app.js`; `py -3 serve.py --selftest` зелёный,
    включая кейс `build-status` (три синтетических каталога); страница открывается
    без ошибок консоли; `touch` исходника даёт `status: "stale"` и видимый баннер;
    удаление `dist/app.js` даёт 503 с командой; `git status` не показывает `dist/`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 5.1, 5.2_

- [ ] 2. Каркас `src/` и три модуля поддержки: `state`, `format`, `i18n`
  - Файлы: `src/main.js`, `src/state.js`, `src/format.js`, `src/i18n.js`, `scripts/build.mjs`.
  - `src/main.js` — весь остальной код плюс импорты вынесенного; точка входа
    переключается на `src/main.js`, корневой `app.js` удаляется.
  - `src/state.js` заводит `state`, `actions` с пустыми заглушками, ключи хранилища,
    `$`, `readStored`, `writeStored`, `initialLang`.
  - Выносятся `format.js` (`esc`…`shortDateTime`, `ESCAPES`, `DASH`) и `i18n.js`
    (`I18N`, `t`, `fieldLabel`, `kindLabel`, `applyStaticLang`); `setLang` остаётся в `main.js`.
  - `main.js` сразу после объявления `setView` заполняет `actions.setView = setView`.
  - Приёмка: `npm run build` зелёный; страница открывается; все семь видов
    рендерятся; ошибок консоли нет; `grep -c "^import" src/main.js` > 0;
    переключение языка и вкладок работает.
  - _Requirements: 3.1, 3.2, 3.4, 5.3_

- [ ] 3. Модули `dom`, `tips`, `charts/svg`
  - Файлы: `src/dom.js`, `src/tips.js`, `src/charts/svg.js`, `src/main.js`.
  - `dom.js`: `chip`, `statusWord`, `statusChip`, `warnMark`, `codeBlock`, `kpiCard`,
    `showBanner`, `hideBanner`, `setStatusDot`, `flash`.
  - `tips.js`: `tipHideTimer`, `tipCard`, `priceTipCard`, `chartBand`,
    `openChartTip`, `placeChartTip`, `closeChartTip`, `scheduleChartTipClose`,
    `dayTipHtml`, `factorValue`, `FACTOR_LABEL`, `medianOf`.
  - `charts/svg.js`: `svgEl`, `niceStep`, `hostWidth`, `visibleBuckets`.
  - Приёмка: `npm run build` зелёный; подсказки на графиках открываются при
    наведении и не залипают; карточки KPI и чипы статусов рисуются; консоль чистая.
  - _Requirements: 3.1, 3.2, 3.4, 3.5_

- [ ] 4. Графики и Overview + Money
  - Файлы: `src/charts/tasks.js`, `src/charts/efficiency.js`, `src/views/overview.js`,
    `src/views/money.js`, `src/main.js`.
  - Выносятся по карте: `renderChart`, `renderViolationChart`, `renderCostChart`,
    `efficiencyDays`, `renderEfficiency`, `renderEfficiencyTrend`, `renderOverview`,
    `renderMoney`, `renderOverhead`, `totalSpentCard`, `valuationView` и их константы
    (`MIN_COST_SAMPLE`, `EMPTY_COST`, `EMPTY_TOKENS`, `heroDetailsOpen`, `PRICING_*`).
  - Приёмка: `npm run build` зелёный; Overview и Money рисуют те же числа
    (герой, панель цены, график эффективности, таблица верхних сессий); консоль чистая.
  - _Requirements: 3.1, 3.3, 3.5_

- [ ] 5. Проекты и спеки
  - Файлы: `src/views/projects.js`, `src/views/specs.js`, `src/main.js`.
  - Выносятся: `renderProjects`, `projectSpecs`, `projectRows`, `projectTotals`,
    `projectOverheadLine`, `renderProjectSpecsOnDisk`, `renderProjectChart`,
    `renderSpecs`, `specName`, `decorateRows`.
  - Приёмка: индекс проектов, страница проекта (`#projects/cinderhold`), глубокие
    ссылки на спеку и таблица спек рисуются; ошибок консоли нет.
  - _Requirements: 3.1, 3.3, 3.5_

- [ ] 6. Задачи, правила, отзыв, прогоны; финальный `main.js`
  - Файлы: `src/views/tasks.js`, `src/views/rules.js`, `src/views/review.js`,
    `src/views/evals.js`, `src/app.js`, `src/main.js`.
  - Выносятся четыре вьюхи со своими константами; проводка (`init`, `setView`,
    `setLang`, `setDensity`, `syncDensityButtons`, `syncCostGrain`, `renderAll`,
    `renderFreshnessLine`) уезжает в `src/app.js`, слоты `actions` заполняются там же;
    `src/main.js` остаётся только входом и вызовом `init()`.
  - Приёмка: `src/main.js` ≤ 20 строк; фильтры и сортировка задач работают;
    панель задачи открывается по клику; правила, отзыв и прогоны рисуются;
    `npm run build` зелёный; консоль чистая.
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] },
    { "id": 5, "tasks": ["6"] }
  ]
}
```

## Notes

- Волны 2–6 идут строго последовательно: каждая удаляет свой блок из `src/main.js`,
  поэтому ветки пересекаются по одному файлу и параллельность даст конфликт.
- Сравнение рендера старой и новой сборки делает оркестратор после каждой волны,
  воркер его не выполняет и вердикт не выносит.
- `dist/` в git не коммитится: гейт смотрит только исходники.
- Никаких новых экранов, полей `/api/state` или графиков в этой спеке — только
  перекладка и инфраструктура сборки.
