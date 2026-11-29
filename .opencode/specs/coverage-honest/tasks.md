# Implementation Plan: coverage-honest

Mode: stabilize

_Tests: mvp

## Overview

Две волны. Волна 0 — сама панель: запрос разреза становится величиной поля, блок ответа считается из каталога, разрез строится из ответа, матрица уезжает в `<details>`. Волна 1 — документация: `docs/frontend.md`, `README.md` и `docs/otel-stack.md` описывают новую панель и записывают измеренное расхождение словаря каталога с данными.

Порядок обязателен: документация описывает то, что уже влито. Остальные семь панелей страницы, `ops/otel/*`, `harness/**` и `shared/**` не трогаются (Non-Goals 1–5 спеки).

Источник требований: `.opencode/specs/coverage-honest/requirements.md` (R1–R7), контракты — `design.md` (сигнатуры в «Data Models», ключи в «Ключи», правила строк в «Architecture»).

Правила для исполнителя: Docker, `orca-orch`, самопроверка и самогейт запрещены; запросов к живому Prometheus тесты не делают (`otelQuery` подменяется, как в базе); `dist/` не коммитится.

## Tasks

- [ ] 1. Панель «Покрытие данных»: блок ответа из каталога, разрез из ответа, матрица в `<details>`
  - Файлы: `web/src/entities/otel/model/types.ts`, `web/src/entities/otel/model/queries.ts`, `web/src/entities/otel/model/coverage.ts`, `web/src/entities/otel/index.ts`, `web/src/widgets/otel-coverage/model/answer.ts` (новый), `web/src/widgets/otel-coverage/model/grid.ts`, `web/src/widgets/otel-coverage/OtelCoverage.vue`, `web/src/widgets/otel-coverage/i18n/ru.json`, `web/src/widgets/otel-coverage/i18n/en.json`.
  - Владеющие тесты (правятся этой же задачей): `web/src/entities/otel/model/coverage.test.ts`, `web/src/entities/otel/model/queries.test.ts`, `web/src/widgets/otel-coverage/OtelCoverage.test.ts`, `web/src/pages/observability/ObservabilityPage.test.ts`.
  - Что сделать: (а) `coverageQueries` строит `sum by (${runtimeLabel}) (${entry.name})` вместо `count by (…)` — при измеренном каталоге ровно `sum by (harness_runtime) (traces_span_metrics_calls_total)`; `null` для полей без метки и для `name: null` сохраняется, новых запросов нет. (б) `CoverageCell.series` переименовывается в `CoverageCell.value` — величина группы, а не число серий; `cellText` при `value === 0` печатает `obs.coverage.dataNoCount` («данные»), чтобы «данные (0)» не напечатало ноль; `cellState` при `runtime === ""` отвечает `data`, когда в ответе есть серия с пустой меткой, и `value` — сумма таких серий. (в) Новый `cutRows(field, answer, declared): CoverageCutRow[]` в `model/coverage.ts` по таблице «Разрез: правила строк» из `design.md`: только группы ответа, сумма значений, порядок по убыванию, группа `""` последней, `outsideCatalog` для значения вне `seriesMap.runtimes`, `0` печатается; отказ единственного поля — не `cutEmpty`, а фраза `obs.coverage.unavailable` внутри `[data-coverage-cut]` (R6.3). (г) Новый `widgets/otel-coverage/model/answer.ts` — `coverageAnswerOf(map)`: первым проверяется `name === null` (группа `absent`), затем `runtimeLabel !== null` (`attributable`), остальное — `notAttributable`; `runtimeLabels` — уникальные непустые значения. (д) `model/grid.ts`: `rowsOf(map, answers: CoverageAnswers)` — `map.runtimes` ∪ значения метки из ответов ∪ `""`; `buildCoverageGrid` берёт строки оттуда; `strengthOf` принимает величину группы. (е) `OtelCoverage.vue`: блок ответа (`[data-coverage-answer]`, пять строк, имя метки внутри `code.otel-coverage__mono`), разрез (`[data-coverage-cut]`, колонки `obs.coverage.cutRuntime` / `obs.coverage.cutCalls`, строка-группа `[data-cut-row][data-cut-runtime]`, `[data-cut-unlabeled]`, `[data-cut-outside]`), `title` через `obs.coverage.labelsTitle` и `obs.coverage.outsideCatalogTitle`, матрица в `<details data-coverage-matrix>` без атрибута `open`, подпись `obs.coverage.caption` с `localClock`; при `unavailable`/`loading` блок ответа остаётся, разрез и `details` заменяются одним `EmptyState`. (ж) Шестнадцать ключей R7.1 в оба каталога слайса; существующие значения `obs.coverage.*` не меняются.
  - Контракт: запрос покрытия — `sum by (harness_runtime) (traces_span_metrics_calls_total)`; на живом стеке 29.11.2026 он отвечает `opencode 781`, `hermes 41 535`, `kiro 2`, без метки `34 802`, а `count by (…)` отвечал `163 / 2 / 2 / 38` — второе число и есть дефект «серий под именем вызовов». Число мгновенных запросов страницы остаётся **4**. `data-runtime` у группы без метки — пустая строка. Хуки матрицы (`td[data-field][data-runtime][data-mark]`, `span.otel-coverage__mark--<state>`, `--strength`, `span.otel-coverage__sr`, `ul.otel-coverage__legend li[data-mark]`) сохраняются.
  - Состояния: `loading` → `obs.coverage.loading` под блоком ответа и только до первого ответа; повторный запрос (таймер 30 с, смена периода) оставляет строки предыдущего ответа на экране; `unavailable` (любой `5xx` или сеть) → один `.empty-state` с `obs.coverage.unavailable`, `data-coverage-state="unavailable"`; отказ одного поля → пунктирный столбец при живых остальных, а отказ единственного раскладываемого поля → `[data-coverage-cut]` с фразой `obs.coverage.unavailable` (не `cutEmpty`); успешный ответ без групп → `obs.coverage.cutEmpty`; группа `0` → строка с `0`, клетка `data` без числа и с текстом `obs.coverage.dataNoCount`; ни одного поля с меткой → `obs.coverage.none` и нет строки `missingLabel`.
  - Приёмка: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0. На живом стеке панель печатает `7 · 1 · 5 · 1`; в разрезе четыре строки (`hermes`, `opencode`, `kiro` с пометкой «вне каталога», последняя «без метки» 34 802); матрица закрыта, а раскрытая содержит строку `kiro` и строку «без метки». Проверки отсутствия — по тому, о чём критерий, а не по подстроке: `rg "count by \(harness_runtime\)" web/src` и `rg "series\?: number|series: pointsFor" web/src/entities/otel web/src/widgets/otel-coverage` — 0 совпадений. Законный остаток: `SeriesMap.series` (`entities/otel/model/types.ts:38`), `seriesMap.series` и фикстуры `SeriesMap` в тестах — это поле каталога, а не `CoverageCell.series`, и переименовывать его задача SHALL NOT. Это проверка текста, а не доказательство поведения: шаблонная строка `` `count by (${RUNTIME_LABEL})` `` в `OtelCoverage.test.ts` под первый шаблон не попадает, и её ловит красный тест, а не `rg`. Разрез по `is_subagent` в `sessionsInWindowQuery` — чужая панель (Non-Goal 4) и под эти проверки не попадает: `count by (` в `web/src/entities/otel` остаётся законно.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3, 4.4, 4.5, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 7.1, 7.2, 7.3, 7.4, 7.5_
  - _Type: ui_
  - _Tests: mvp_

- [ ] 2. Документация: панель описана как она отвечает, расхождение словаря записано
  - Файлы: `docs/frontend.md` (раздел «Нет данных» не равно нулю, `:95-113`; раздел «Каталог серий и `otel-series-probe.py`», `:145-173`), `README.md` (абзац **Observability**), `docs/otel-stack.md` (раздел «Матрица: фактическая», `:1108-1131`).
  - Что сделать: (а) `docs/frontend.md` §4 — к предложению о четырёх состояниях клетки добавить контракт панели: блок ответа из каталога (сколько полей раскладывается, сколько нет, чего нет вовсе), единственный разрез по метке рантайма с группой «без метки», матрица — свёрнутая деталь; назвать, что разрез печатает величину поля, а не число серий. (б) `docs/frontend.md` §6 — список полей каталога сегодня говорит «шесть» (`:150`) и не называет `tokens`: исправить на семь и перечислить `cost`, `tokens`, `toolDuration`, `sessionCount`, `retryCount`, `spanCalls`, `ttft`; добавить строку о том, что знание «поле не раскладывается» берётся из `runtimeLabel`, а не из прозы. (в) `README.md` — строка про Coverage в абзаце **Observability** говорит «a runtime × field heatmap with the three cell states»: теплокарты нет с 29.11.2026, состояний четыре; переписать на «the catalogue answer, the one runtime cut and the collapsed runtime × field matrix with the four cell states». (г) `docs/otel-stack.md` — рядом с «Матрица: фактическая» записать, что панель строит строки из ответа, а не из этого документа, и что словарь `runtimes` каталога разошёлся с данными: `fact` 29.11.2026 — стек отдаёт `harness_runtime="kiro"` (2 вызова), каталог объявляет `kiro-cli` и `kiro-ide`, поэтому четыре объявленных рантайма (`claude-code`, `codex`, `kiro-cli`, `kiro-ide`) печатают «нет данных», а `kiro` до правки не был виден вовсе; починка каталога — работа `scripts/otel-series-probe.py`, не панели.
  - Контракт: документация называет ровно те ключи и хуки, что в `design.md` («Ключи»); ни одного нового имени файла, функции или ключа задача не вводит; числа переносятся вместе с датой измерения (29.11.2026) и не выдаются за контракт.
  - Не трогать: любой код, `web/src/**`, `ops/otel/**`, `harness/**`.
  - Владеющие тесты: нет — документ без кода.
  - Приёмка: `rg "heatmap" README.md docs/frontend.md` — 0 совпадений в описании покрытия; `rg "Поля каталога — шесть" docs/frontend.md` — 0; `rg "kiro-cli|kiro-ide" docs/otel-stack.md` находит записанное расхождение; `rg "data-coverage-cut|answerCounts" docs/frontend.md` находит новые имена.
  - _Requirements: 1.2, 2.1, 2.3, 2.4, 5.1, 7.1_
  - _Type: docs_
  - _Tests: no_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": [] },
    { "id": 1, "tasks": ["2"], "dependsOn": [0] }
  ]
}
```

## Notes

- **Волна 0 — один диспатч, и это осознанно.** Правка живёт в одном слайсе: смена строки запроса делает красным `OtelCoverage.test.ts`, который принадлежит тому же worktree, поэтому дробление на «слой сущностей» и «виджет» положило бы один тестовый файл в две рабочие копии и дало красную ветку между волнами. Делить нечего: `entities/otel/model/*` и `widgets/otel-coverage/*` — одна цепочка «запрос → модель → виджет».
- **Пересечение с `redesign-observability`.** Её задача 7 (маркеры открыты, код в базе) правит `web/src/pages/observability/ObservabilityPage.test.ts` — тот же файл. Две спеки не идут одной волной; первым закрывается `coverage-honest`.
- **Порядок величин не «чинится».** `hermes` 41 535 против `opencode` 781 — это ответ стека, а не дефект панели; подпись называет мгновение, и окно к разрезу не применяется (D-9). Окно в разрезе — отдельная единица, если владелец её попросит.
- **Каталог не правится.** Словарь `runtimes` (`kiro-cli`, `kiro-ide` против данных `kiro`) — находка этой спеки, а не её правка (Non-Goal 1); панель показывает расхождение пометкой «вне каталога».
