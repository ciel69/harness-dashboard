# Implementation Plan: frontend-build

Mode: stabilize

_Tests: mvp_

## Overview

Чистая перекладка: `app.js` на 4500 строк разбирается на модули в `src/`, esbuild
собирает их в `dist/app.js`, сервер отдаёт бандл по прежнему маршруту `/app.js`.
Поведение не меняется — приёмка считается сравнением рендера старой и новой сборки.
Волны идут по убыванию размера блока, и каждая оставляет рабочий бандл.

## Tasks

- [ ] 1. Пайплайн сборки: esbuild, `dist/`, статус сборки, баннер
  - Файлы: `package.json` (новый), `scripts/build.mjs` (новый), `.gitignore`,
    `serve.py`, `index.html`, `README.md`.
  - `npm install` ставит только `esbuild`; `npm run build` собирает **текущий** `app.js`
    в `dist/app.js` (+ `.map`) и пишет `dist/build.json` по `design.md`.
  - `serve.py`: `/app.js` → `dist/app.js`, `/app.js.map` → `dist/app.js.map`,
    503 с текстом `app.js is not built: run npm run build` при отсутствии бандла;
    `build_status()` и `summary.build` со статусами `ok|stale|missing`.
  - `index.html`: строка-баннер рядом с шапкой (`#build-status`), скрытая при `ok`;
    `app.js` заполняет её из `summary.build` (в волне 1 — прямо в `app.js`, до перекладки).
  - i18n RU/EN для двух текстов баннера.
  - Приёмка: `npm run build` даёт `dist/app.js`; `py -3 serve.py --selftest` зелёный,
    включая кейс `build-status`; страница открывается на 8787 без ошибок консоли;
    после `touch` любого исходника `/api/state` даёт `status: "stale"` и баннер виден;
    удаление `dist/app.js` даёт 503 с командой; `git status` не показывает `dist/`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 5.1, 5.2_

- [ ] 2. Каркас `src/` и модули поддержки
  - Файлы: `src/main.js`, `src/app.js`, `src/state.js`, `src/i18n.js`,
    `src/format.js`, `src/dom.js`, `src/tips.js`, `src/charts/svg.js`, `scripts/build.mjs`.
  - `src/main.js` = оставшийся код целиком + импорт вынесенных модулей; точка входа
    переключается на `src/main.js`, корневой `app.js` удаляется.
  - Выносятся ровно модули из карты `design.md`, импорты явные, циклов нет;
    `renderAll`/`setView`/`setLang` живут в `src/app.js` только в волне 5, пока — в `main.js`.
  - Приёмка: `npm run build` зелёный; страница открывается; все семь видов
    рендерятся; ошибок консоли нет; `grep -c "^import" src/main.js` > 0.
  - _Requirements: 3.1, 3.2, 3.4, 5.3_

- [ ] 3. Графики и Overview + Money
  - Файлы: `src/charts/tasks.js`, `src/charts/efficiency.js`, `src/views/overview.js`,
    `src/views/money.js`, `src/main.js`.
  - Выносятся по карте: `renderChart`, `renderViolationChart`, `renderCostChart`,
    `efficiencyDays`, `renderEfficiency`, `renderEfficiencyTrend`, `renderOverview`,
    `renderMoney`, `renderOverhead`, `totalSpentCard`, `valuationView` и их константы.
  - Приёмка: `npm run build` зелёный; Overview и Money рисуют те же числа
    (герой, панель цены, график эффективности, таблица верхних сессий); консоль чистая.
  - _Requirements: 3.1, 3.3, 3.5_

- [ ] 4. Проекты и спеки
  - Файлы: `src/views/projects.js`, `src/views/specs.js`, `src/main.js`.
  - Выносятся: `renderProjects`, `projectSpecs`, `projectRows`, `projectTotals`,
    `projectOverheadLine`, `renderProjectSpecsOnDisk`, `renderProjectChart`,
    `renderSpecs`, `specName`, `decorateRows`.
  - Приёмка: индекс проектов, страница проекта (`#projects/cinderhold`), глубокие
    ссылки на спеку и таблица спек рисуются; ошибок консоли нет.
  - _Requirements: 3.1, 3.3, 3.5_

- [ ] 5. Задачи, правила, отзыв, прогоны; финальный `main.js`
  - Файлы: `src/views/tasks.js`, `src/views/rules.js`, `src/views/review.js`,
    `src/views/evals.js`, `src/app.js`, `src/main.js`.
  - Выносятся четыре вьюхи со своими константами; проводка (`init`, `setView`,
    `setLang`, `setDensity`, `syncDensityButtons`, `syncCostGrain`, `renderAll`,
    `renderFreshnessLine`) уезжает в `src/app.js`; `src/main.js` остаётся только
    входом и вызовом `init()`.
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
    { "id": 4, "tasks": ["5"] }
  ]
}
```

## Notes

- Волны 2–5 идут строго последовательно: каждая удаляет свой блок из `src/main.js`,
  поэтому ветки пересекаются по одному файлу и параллельность даст конфликт.
- Сравнение рендера старой и новой сборки делает оркестратор после каждой волны,
  воркер его не выполняет и вердикт не выносит.
- `dist/` в git не коммитится: гейт смотрит только исходники.
- Никаких новых экранов, полей `/api/state` или графиков в этой спеке — только
  перекладка и инфраструктура сборки.
