# Implementation Plan: spec-budget

Mode: stabilize

_Tests: mvp_

## Overview

Три волны: метка в `orca-orch.ps1` (вне git, патч-артефакт), серверный расчёт `summary.specBudget` с фикстурой, затем UI с полной ценой и подсказкой. Порядок обязателен: сервер читает файл, который пишет первая волна, UI читает поля сервера.

## Tasks

- [x] 1. `spec-run` в `orca-orch.ps1`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git) + `.orca/spec-run/harness-before.ps1`, `harness-after.ps1`, `.opencode/specs/spec-budget/producer.patch`.
  - `-Start` берёт id сессии из `$env:OPENCODE_SESSION_ID`; `-Done` читает `/api/session/<id>` напрямую, окно — только фолбэк; файл `harness-spec-runs.jsonl` рядом с ledger; запись атомарная; пересечения окон — более раннему прогону.
  - Приёмка: `spec-run -Spec E:\my-projects\harness-dashboard\.opencode\specs\spec-budget\tasks.md -Start` создаёт строку `running` с `sessionId` из среды; повторный `-Start` даёт `already-running` и не создаёт вторую; `-Done` ставит `finishedAt`, находит сессии кондуктора в корне репозитория за окно и пишет `conductorRub`; `-Done` без старта — `not-running`; второй `-Done` файл не меняет.
  - _Requirements: 1.1-1.6, 2.1-2.6_

- [x] 2. Сервер: `summary.specBudget`
  - Файлы: `serve.py`, `tests/fixtures/spec-runs/spec-runs.sample.jsonl`.
  - `load_spec_runs` + `build_spec_budget` по контракту `design.md`; `totalRub` = задачи + кредиты + кондуктор; `perMergeRub` с «≈»; `null` вместо нуля при отсутствии метки или сессий.
  - Приёмка: `py -3 serve.py --selftest` зелёный плюс свойство «части не пересекаются» (`totalRub` равен сумме трёх и ни одна не входит дважды); на живых данных после метки спеки `spec-budget` строка содержит ненулевого кондуктора; без метки — `conductorStatus="unmarked"` и `conductorRub=null`; `summary.cost` и `summary.overhead` не изменились.
  - _Requirements: 3.1, 3.3, 3.5, 3.6, 4.1, 4.3_

- [x] 3. UI: полная цена в Projects и «за слитую задачу»
  - Файлы: `app.js`, `styles.css`, `README.md`.
  - Projects: колонки «полная цена ≈», «кондуктор», «кредиты», подсказка-разбивка с провенансом; «кондуктор не помечен» вместо нуля; метка «дорогая петля» при >3 гейтах; «в работе с …» для незакрытой метки.
  - KPI «за слитую задачу» — с «≈» и разбивкой в подсказке.
  - Приёмка: `node --check app.js`; на живом `/api/state` строка `spec-budget` показывает разбивку, спека без метки — «не помечен».
  - _Requirements: 3.2, 3.4, 4.1, 4.2, 4.3_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] }
  ]
}
```

## Notes

- Метку ставит сам кондуктор в начале и в конце работы над спекой — это правило дисциплины, а без метки сессии честно остаются в бакете «не привязано к задачам».
- Сессии кондуктора — direct-провайдер, поэтому рубли измерены; кредиты, если кондуктор работал на Kiro, идут отдельной единицей.
- Порядок волн: без файла меток серверная задача проверяется на фикстуре, но живая приёмка требует волны 1.
