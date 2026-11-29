# Design: coverage-honest

## Overview

Панель «Покрытие данных» отвечает на один вопрос: **что из каталога метрик вообще раскладывается по рантаймам**. Сегодня она отвечает на него стеной штриховок и одним закрашенным столбцом, а ещё молча теряет данные, чьё значение метки не совпало со словарём каталога.

Спека переставляет поверхности панели по важности и делает её ответ выводимым из каталога:

| Поверхность | Что отвечает | Источник |
|---|---|---|
| Блок ответа (новый) | сколько полей всего, сколько раскладывается, сколько нет, чего не хватает | `ops/otel/series-map.json` |
| Разрез (новый) | единственный раскладываемый разрез: вызовы спанов по рантаймам, с группой «без метки» | один мгновенный ответ стека |
| Матрица (существующая, свёрнутая) | состояние каждой клетки «рантайм × поле»: столбцов семь (все поля каталога), строк — объединение R5.4, то есть на измеренном каталоге 8 × 7 = 56 клеток и 48 штриховок; фиксированного числа спека не обещает | каталог + тот же ответ |

Требования: `.opencode/specs/coverage-honest/requirements.md` (R1–R7). Правило состояний клетки — `frontend-vue` Requirement 7.5; подпись и отделение панели — `redesign-observability` Requirement 12.4. Токены, `EmptyState`, `Panel`-подобная рамка (`section.panel`) — из базы: новых shared-компонентов спека не заводит.

**Граница владения.** Матрица держит все семь столбцов каталога. Правило «поле с `state: "absent-by-design"` не получает столбца» — это R3 спеки `ttft-measured`, и оно приезжает туда вместе с собственной панелью TTFT; после её слияния та же команда счёта даёт `fields=6 cells=48 hatched=40`. Эта спека такого правила не вводит, столбца не снимает и `fieldsOf` не сужает: у неё одно написание `fieldsOf` — сигнатура неизменна, тело считает пересечение `seriesKeys` с ключами каталога.

## Решения

**D-1. Блок ответа и разрез первыми, матрица — свёрнутой деталью (закрывает вопрос владельца из наработки).** Наработка спрашивала, нужна ли матрица как второстепенная деталь. Ответ: да, но только внутри `<details>`. Так сохраняются все клетки (столбцов семь, строк — сколько даёт объединение R5.4, поэтому число клеток выводится, а не фиксируется), R7.5 и его тесты, и панель перестаёт начинаться стеной штриховок. Отмена — одна правка `<details open>` в компоненте и одна строка здесь.

**D-2. Разрез печатает величину поля, а не число серий.** Запрос меняется с `count by (<label>) (<name>)` на `sum by (<label>) (<name>)`. Причина измерена 29.11.2026: `count by (harness_runtime) (traces_span_metrics_calls_total)` отвечает `opencode 163 / hermes 2 / kiro 2 / без метки 38` — это **серии**, то есть объём данных, а подпись «вызовы спанов» обещает количество вызовов; `sum by (…)` отвечает `781 / 41 535 / 2 / 34 802`. Это тот же класс ошибки, что «Сессии» печатали нулём 29.11.2026: подпись называла одно, запрос отвечал о другом. Число серий панель после правки не печатает нигде.

**D-3. Строки разреза — из ответа; строки матрицы — объединение.** Разрез показывает **факт**: группы, которые ответ нёс, и группу без метки. Матрица показывает **ожидание против факта**: значения `runtimes` каталога, значения из ответа и «без метки». Поэтому объявленный рантайм без данных (`claude-code`, `codex`, `kiro-cli`, `kiro-ide` — `fact` 29.11.2026) стоит в матрице как `no-data` и **не** стоит в разрезе пустой строкой.

**D-4. Значение вне словаря каталога показывается, а не теряется.** `fact`: стек отдаёт `harness_runtime="kiro"` (2 вызова), а каталог объявляет `kiro-cli` и `kiro-ide`. Сегодня эти две серии не видны нигде. После правки `kiro` получает строку и в разрезе, и в матрице, с меткой «вне каталога» (`obs.coverage.outsideCatalog`) и пояснением в `title`. Панель не чинит словарь (Non-Goal 1) — она перестаёт скрывать расхождение.

**D-5. «Без метки» — состояние, а не потеря.** Группа без значения метки печатается последней строкой разреза со своим числом (34 802) и отдельной строкой матрицы (`data-runtime=""`). Слово — «без метки», то же, что в списке сессий (`obs.sessions.unlabeled`), чтобы одно понятие не называлось двумя словами.

**D-6. Блок ответа выводится из каталога, никогда из литералов.** Группы считаются по `runtimeLabel` и `name` записи каталога, в этом порядке: `name === null` → «не объявлено в OTel»; иначе `runtimeLabel !== null` → «раскладывается»; иначе → «не определяется по рантайму». Запись с обоими признаками (`name === null` и `runtimeLabel !== null`) попадает **только** в `absent`, потому что без имени запрос не строится (`coverageQueries` возвращает `null` ровно по тому же правилу), и счёт запросов совпадает со счётом «раскладывается». Имена полей приходят через `obs.coverage.field.<field>`, имя отсутствующей метки — из `runtimeLabel` раскладываемого поля. Литерала «harness_runtime» в компоненте нет. Слово одно на всю спеку — **«не объявлено в OTel»** (Glossary): «не пишется вовсе» из ранних редакций убрано, потому что им же назывался текст ключа, а одно понятие двумя словами — это дефект, который эта спека и чинит.

**D-7. Счётчики в блоке ответа — без согласования по числу.** Русская подпись «1 поле / 5 полей» требует склонения по числу, а реализация этого не стоит. Строка счёта печатает пары «подпись: число» (`полей в каталоге: 7 · по рантайму раскладывается: 1 · не определяется по рантайму: 5 · не объявлено в OTel: 1`) — форма подписи фиксирована ключом `obs.coverage.answerCounts` и совпадает с ним слово в слово, число подставляется.

**D-8. `agent` — роль, а не рантайм.** `fact`: значения `agent` у `cost` — `conductor`, `backend`, `build`, `architect`, `explore`, `reviewer`, `ui-polisher`; у спанов то же в `harness_agent`. Панель не подставляет их в разрез и не считает поле с `agent` раскладываемым (R3.4, R3.5).

**D-9. Мгновенный ответ, окно — повод перезапросить.** Запрос остаётся мгновенным (`otelQuery(expr)` без `time`, как в базе), подпись называет мгновение получения ответа — `receivedAt` = `Date.now()` в обработчике успешного ответа, печать через `localClock(new Date(receivedAt).toISOString())` (на вход `localClock` принимает только ISO-текст: `format.ts:226-238` отбрасывает не-ISO, `:272-277` возвращает неразобранное значение как есть, а `shared/**` не правится) — и говорит, что окно к разрезу не применяется. Арифметика окна (`increase`, `rate`, `offset`, `@`) в разрез не заводится.

**D-10. Стек недоступен — панель отвечает всё равно.** Блок ответа считается из каталога, поэтому остаётся на экране и при `unavailable`, и при `loading`; одной фразой заменяются только разрез и матрица (R6.2).

**D-11. Режим.** `Mode: stabilize`, `_Tests: mvp`: контракт уже выпущенной панели исправляется, по одному владеющему тесту на поведение, без фаззинга и golden-файлов.

**D-12. `note` каталога панель не печатает, и это не правка каталога.** `fact`: запись `ttft` несёт `note` («TTFT отсутствует: продьюсер шлёт только `duration_ms` на весь шаг», `ops/otel/series-map.json:119`), первая половина которого верна, а вторая опровергнута 400 записями стора (`fact` 29.11.2026; измерение — владение `ttft-measured`). Панель покрытия его не цитирует (R3.3), а `state` и `note` записи **не имеют автоматического писателя**: `scripts/otel-series-probe.py --write` проставляет `labels` и `runtimeLabel` и никогда не трогает `state` (`ops/otel/series-map.json:13-15`; `scripts/otel-series-probe.py:320`), то есть обе строки заполнены рукой. Поэтому «её владелец — проба каталога» было бы неверно, а «панель перестаёт её цитировать» — неверно дважды: `note` до панели не доходит ещё и сегодня (`OtelTtft.vue:6-8`, владеющий тест `OtelTtft.test.ts:85`). Правка `note` — работа владельца каталога (Non-Goal 1); рекомендация отдельной единицей: научить пробу владеть `state` и `note`.

## Architecture

### Каркас панели

```
section.panel.obs-page__coverage[data-coverage]            (страница, без правок)
└─ section[data-widget="otel-coverage"][data-coverage-state="loading|ready|unavailable"]
   ├─ h3.otel-coverage__title                              obs.coverage.title         (без правок)
   ├─ p.otel-coverage__subtitle                            obs.coverage.subtitle      (без правок)
   ├─ div.otel-coverage__answer[data-coverage-answer]                                 (новое, R1)
   │  ├─ p.otel-coverage__counts[data-coverage-counts]      obs.coverage.answerCounts
   │  ├─ p.otel-coverage__line[data-coverage-attributable]  obs.coverage.answerAttributable
   │  ├─ p.otel-coverage__line[data-coverage-missing]       obs.coverage.missingLabel  (только если метка есть; имя метки — подстановкой в этой же строке, R1.5)
   │  ├─ p.otel-coverage__line[data-coverage-not-attrib]    obs.coverage.answerNotAttributable
   │  │  └─ span.otel-coverage__field[data-field-title][title]  имя поля; title = obs.coverage.labelsTitle (R3.2)
   │  └─ p.otel-coverage__line[data-coverage-absent]        obs.coverage.answerAbsent
   ├─ div.otel-coverage__cut[data-coverage-cut]                                       (новое, R2)
   │  └─ table.otel-coverage__cut-table
   │     ├─ thead: obs.coverage.cutRuntime | obs.coverage.cutCalls
   │     └─ tbody: tr
   │        │   data-cut-unlabeled — только у строки «без метки», значение ""
   │        │   data-cut-outside   — только у строки вне каталога, значение ""
   │        ├─ th[scope="row"]  значение метки (сырое) | obs.coverage.unlabeled | span.otel-coverage__outside
   │        └─ td.otel-coverage__value  число (или 0)
   ├─ details.otel-coverage__matrix[data-coverage-matrix]                             (свёрнуто, R5)
   │  ├─ summary                                          obs.coverage.matrixSummary
   │  ├─ div.otel-coverage__scroll → table.otel-coverage__grid                        (форма та же; подпись строки получает пометку «вне каталога», R4.6)
   │  └─ ul.otel-coverage__legend                          obs.coverage.legend        (без правок)
   └─ p.otel-coverage__caption[data-coverage-caption]                             obs.coverage.caption       (новое, R6.4)
```

Пустое состояние отказа (`unavailable`) и загрузки заменяет разрез и `details` **одним** `EmptyState`; блок ответа остаётся (D-10).

Столбцы матрицы — `fieldsOf(map)`: пересечение `seriesKeys` с ключами каталога, сегодня все семь полей. Строк на измеренном каталоге восемь (шесть объявленных, `kiro` из ответа и «без метки»), то есть 56 клеток и 48 штриховок. Число клеток — произведение строк (R5.4) и столбцов (R3 спеки `ttft-measured`, пока не влитой), а не константа: оно меняется вместе с ответом стека. `seriesKeys` (`entities/otel/model/series-map.ts:21`) не меняется — это список полей каталога, а не список столбцов, и блок ответа по-прежнему считает семь.

**Комментарии, которые станут ложью.** `widgets/otel-coverage/model/grid.ts:64-65` (объяснение к `strengthOf`: «more series, stronger»), `entities/otel/model/types.ts:49-50` (комментарий поля значения клетки: «Points the answer carried…»), `entities/otel/model/coverage.ts:20-28` (расчёт клетки) и `:33-35` (вектор описан как `count by (runtime)`) описывают **число серий** — после смены семантики это неверное описание кода. Задача 1 переписывает их под величину группы одной строкой каждый; оставлять комментарий, противоречащий коду, нельзя, потому что следующий читатель поверит комментарию, а не `git log`.

### Разрез: правила строк

Источник — единственный ответ раскладываемого поля (сегодня `spanCalls`). Ответ приходит как `OtelQueryResult` с `data.result[]`, у каждой серии `metric[<runtimeLabel>]` и `value[1]`.

| Правило | Значение |
|---|---|
| Группировка | по `metric[<runtimeLabel>]`; значение, для которого `isUnlabeled(raw)` истинно (нет вовсе / `null` / `""`), — группа `""`. Предикат объявлен в `coverage.ts` и экспортирован баррелем (R2.3, «Data Models»); тот же вызов стоит у подписи строки матрицы и у клетки `data`, поэтому проверка в этой спеке одна и у неё есть имя |
| Значение группы | сумма `Number(value[1])` по её сериям; нечисловые значения пропускаются |
| Состав строк | только группы, которые ответ нёс (R2.2); группы `""` — отдельная строка «без метки» |
| Порядок | значение по убыванию, при равенстве — по строке метки (`localeCompare`), группа `""` — последняя |
| Вне каталога | `!declared.includes(value)` у непустой группы → `outsideCatalog: true` |
| Число | печатается всегда, включая `0` (R2.6) |
| Ноль групп | одна фраза `obs.coverage.cutEmpty` с именем метки (R2.7) |
| Атрибуты строки | `data-cut-unlabeled` — только у строки «без метки», значение `""`; `data-cut-outside` — только у строки вне каталога, значение `""`. Безусловных `data-cut-unlabeled`/`data-cut-outside` не бывает: на каждой строке они матчили бы весь `<tbody>` и R2.3/R2.4 стали бы непроверяемыми. Других `data-*` атрибутов у строки нет; значение метки и `title` печатает `th[scope="row"]` (R2.4), а не `tr` и не пометка — хук, которого не требует ни один критерий, не заводится |
| Мгновение подписи | `receivedAt` — epoch-миллисекунды из `Date.now()` в `refresh()` на пути к `phase = "ready"`; печать — `localClock(new Date(receivedAt).toISOString())`, потому что `localClock` принимает только ISO-текст (`format.ts:226-238,272-277`) и голое число вернуло бы `1764…`; `shared/**` не правится (Non-Goal 4). Печатается только там, где нарисован разрез: при успешном ответе поля, включая пустой; при отказе единственного поля (`status: "error"`, R6.3) подписи нет — разрез показывает фразу, а не мгновение. Не `value[0]` и не `range.end` (R6.4). Дату здесь не печатаем намеренно: разрез — ответ, полученный сейчас, а дата нужна там, где число живёт днями (`ttft-measured`, D-5 там) |
| Отказ единственного поля (`status: "error"`) | таблицы нет, `[data-coverage-cut]` остаётся и печатает фразу `obs.coverage.unavailable` (R6.3); `cutEmpty` здесь не печатается |
| Два раскладываемых поля (сегодня невозможно) | у каждого своя таблица; хука на поле не заводится, потому что второго поля в этой сборке нет, а хук, которого не требует ни один критерий и не проверяет ни один тест, — это хук, которого может не быть |

### Матрица: правила строк и клеток

| Правило | Значение |
|---|---|
| Состав строк | `map.runtimes` ∪ значения метки из ответов полей с `runtimeLabel` ∪ `""`, если такая группа есть (R5.4) |
| Порядок строк | данные по убыванию значения → объявленные без данных (в порядке каталога) → `""` последней |
| Порядок при двух раскладываемых полях | значение строки — сумма по всем раскладываемым полям, убывание по этой сумме, при равенстве — по строке метки (`localeCompare`); строка без значения ни в одном поле уходит в «объявленные без данных». Решается один раз в `rowsOf`, а не в шаблоне |
| Подпись строки | сырое значение метки (как в базе); `""` → `obs.coverage.unlabeled`; вне каталога — плюс `span.otel-coverage__outside` с `obs.coverage.outsideCatalog` и `title` строки (R4.6). Признак приходит из `isOutsideCatalog(row, declared)` (R2.3, «Data Models») — той же функции, что вызывает `cutRows`; считается один раз в `rows` computed компонента, шаблон его только рисует |
| Столбцы | `fieldsOf(map)` — порядок `seriesKeys`, пересечённый с ключами каталога: сегодня семь полей, включая `ttft`. Правило «поле с `absent-by-design` не получает столбца» — R3 спеки `ttft-measured` |
| Клетка `not-attributable` | у поля `runtimeLabel === null` (решает каталог, до ответа) |
| Клетка `unavailable` | `runtimeLabel` есть, но ответа нет или `status === "error"` |
| Клетка `data` | у поля `runtimeLabel` есть и в ответе нашлась хотя бы одна серия группы; `value` — сумма группы |
| Клетка `no-data` | `runtimeLabel` есть, ответ успешен, серий группы нет |
| Число в клетке | печатается только у `data` и только при `value > 0` (R4.4); `0` не печатается нигде |
| Текст клетки (`cellText`) | `data` при `value > 0` → `obs.coverage.data` с `{count: value}`; `data` при `value === 0` → `obs.coverage.dataNoCount` («данные» без числа), потому что «данные (0)» напечатало бы ноль; `no-data`/`not-attributable`/`unavailable` — свои ключи без подстановок |
| `title` нераскладываемого поля | живёт на `span.otel-coverage__field[data-field-title]` — имени поля внутри строки `[data-coverage-not-attrib]` (R3.2), а не на `p` строки: `{labels}` — `labels` **этого** поля через запятую, `{label}` — `answer.runtimeLabelsText` (та же готовая склейка, что у `missingLabel`, R1.5). Строка целиком `title` не несёт |
| `title` строки вне каталога | `obs.coverage.outsideCatalogTitle` с `{runtime}` = значением метки |
| Сила заливки | `strengthOf(value)` = `min(0.96, 0.6 + 0.12 * (max(value, 1) - 1))`; слагаемое — значение группы, а не число серий |

### Data Models

Контракты меняются в двух модулях `entities/otel` и одном модели виджета. Всё — клиент, публичного API и сериализации нет. У каждого имени один дом, названный один раз: `CoverageCell`/`CoverageCellState` — `types.ts`, `CoverageCutRow` — `coverage.ts` (вместе с `cutRows`), `CoverageAnswer` — `answer.ts`, `rowsOf`/`fieldsOf`/`cellText`/`strengthOf` — `grid.ts`.

```ts
// web/src/entities/otel/model/types.ts
export type CoverageCellState = "data" | "no-data" | "not-attributable" | "unavailable";

export interface CoverageCell {
  field: SeriesKey;
  runtime: string;            // "" — группа без значения метки
  state: CoverageCellState;
  value?: number | null;      // БЫЛО: series?: number — число серий (types.ts:50); СТАЛО: величина группы
                              // необязательное, потому что существующая ветка coverage.ts:62-63 отдаёт
                              // { field, runtime, state } без поля, а `"strict": true` (web/tsconfig.json:7)
                              // не даст присвоить такой литерал обязательному nullable-полю;
                              // coverageCell у `data` всегда пишет сумму группы, у остальных состояний — null
}

// `CoverageCutRow` этот модуль НЕ объявляет: его дом — `coverage.ts`, рядом с `cutRows` (ниже).
```

```ts
// web/src/entities/otel/model/queries.ts — сигнатура не меняется, меняется строка запроса
export function coverageQueries(map: SeriesMap): { field: string; runtime: string; expr: string | null }[];
// expr = runtimeLabel === null || entry.name === null ? null : `sum by (${runtimeLabel}) (${entry.name})`
// БЫЛО: `count by (${runtimeLabel}) (${entry.name})`

// web/src/entities/otel/model/coverage.ts — сигнатуры cellState/coverageCell не меняются
export function cellState(field: SeriesEntry, runtime: string, answer: OtelQueryResult | null): CoverageCellState;
export function coverageCell(field: SeriesEntry, fieldKey: SeriesKey, runtime: string, answer: OtelQueryResult | null): CoverageCell;

// новое: дом типа — этот модуль, объявлен один раз, рядом с функцией, которая его возвращает
export type CoverageCutRow = {
  runtime: string;            // сырое значение метки, "" для группы без метки
  value: number;              // сумма группы
  unlabeled: boolean;         // runtime === ""
  outsideCatalog: boolean;    // значение есть в ответе, но не в каталоге
};
export function cutRows(field: SeriesEntry, answer: OtelQueryResult | null, declared: readonly string[]): CoverageCutRow[]; // новое

// Два предиката, которые R2.3 требует как «одну проверку, а не три похожие»: имена — часть
// контракта, потому что вызовы живут в трёх файлах — coverage.ts (cutRows, cellState),
// widgets/otel-coverage/model/grid.ts (rowsOf) и OtelCoverage.vue (подпись строки матрицы).
export function isUnlabeled(raw: unknown): boolean;                       // новое
// true для undefined, null и ""; false для любого другого значения, включая "0".
// Вызывают: cutRows (группировка разреза), rowsOf (строка «без метки» в матрице),
// cellState (`runtime === ""`), — три вызова одной функции, а не три похожие проверки.
export function isOutsideCatalog(value: string, declared: readonly string[]): boolean; // новое
// true, когда value !== "" и значения нет в declared. Вызывают: cutRows (`outsideCatalog`
// строки разреза) и сборка подписи строки матрицы (R4.6) — второй проверки в шаблоне нет.

// cellState решает «есть ли у группы серия», а не «сумма > 0»: `data` тогда и только тогда,
// когда в ответе нашлась хотя бы одна серия с `metric[<runtimeLabel>] === runtime`. Группа,
// чья сумма равна 0, — измерение и обязана остаться `data` с текстом `obs.coverage.dataNoCount`
// (R4.4); сегодняшний `pointsFor(...) > 0` (coverage.ts:50-51) после смены семантики вернул бы
// `no-data` и напечатал «нет данных» там, где стек ответил нулём.

// web/src/entities/otel/index.ts — строка экспорта (было: cellState, coverageCell, isUnavailableError):
// export { cellState, coverageCell, cutRows, isOutsideCatalog, isUnlabeled, isUnavailableError } from "./model/coverage";
// export type { CoverageCutRow } from "./model/coverage";
```

```ts
// web/src/widgets/otel-coverage/model/answer.ts — новый модуль, владеющий тест — answer.test.ts (R7.4)
export type CoverageAnswer = {
  fields: SeriesKey[];          // все поля панели в порядке seriesKeys
  attributable: SeriesKey[];    // name !== null && runtimeLabel !== null
  notAttributable: SeriesKey[]; // name !== null && runtimeLabel === null
  absent: SeriesKey[];          // name === null (проверяется первым: запрос по такому полю не строится)
  runtimeLabels: string[];      // уникальные непустые runtimeLabel, в порядке появления
  runtimeLabelsText: string;    // те же значения через ", " — одна склейка на всю панель (R1.5)
};
export function coverageAnswerOf(map: SeriesMap): CoverageAnswer;

// web/src/widgets/otel-coverage/model/grid.ts
export type CoverageAnswers = Partial<Record<SeriesKey, OtelQueryResult | null>>;   // существующий тип, не меняется
export type CoverageGridCell = CoverageCell & {                       // существующий тип, поле `series` → `value`
  rowIndex: number; colIndex: number; mark: CoverageCellState; text: string; strength: number;
};
export type CoverageLegendEntry = { mark: CoverageCellState; text: string };        // существующий тип, не меняется
export function fieldsOf(map: SeriesMap): SeriesKey[];   // сигнатура без изменений; тело — seriesKeys ∩ ключи каталога
                                                         // (grid.ts:87-91: `known`, `ordered`, `ordered.length > 0 ? ordered : known`).
                                                         // Одно написание: исключение `absent-by-design` — R3 спеки `ttft-measured`,
                                                         // и здесь оно не появляется ни строкой, ни комментарием
export function rowsOf(map: SeriesMap, answers: CoverageAnswers): string[];         // новое, R5.4
// строки — map.runtimes ∪ значения метки из ответов полей с runtimeLabel ∪ "", если такая
// группа есть; «такая группа есть» решает `isUnlabeled` из `@/entities/otel` (R2.3), а не
// собственная проверка в этом модуле — grid.ts:28-29 импортирует только из барреля
export function buildCoverageGrid(map: SeriesMap, answers: CoverageAnswers): CoverageGridCell[];
export function coverageLegend(): CoverageLegendEntry[];                            // без изменений
export function cellText(cell: CoverageCell): string;                               // существующая функция
export function strengthOf(value: number): number;                                  // аргумент — величина группы
```

`cellText(cell)` — два случая для состояния `data`: `value > 0` печатает `obs.coverage.data` с `{ count: cell.value }`, `value === 0` печатает `obs.coverage.dataNoCount` («данные», без числа), потому что «данные (0)» напечатало бы ноль. Ключ `obs.coverage.data` и его плейсхолдер `{count}` заморожены (R7.2), меняется только то, что в него подставляется: величина группы вместо числа серий, и только когда она положительна. Для остальных состояний `cellText` возвращает `obs.coverage.noData` / `notAttributable` / `unavailable` без подстановок, как в базе.

### Компонент

`OtelCoverage.vue` получает три изменения и ни одного нового пропа:

1. Блок ответа: `const answer = computed(() => coverageAnswerOf(seriesMap));` — пять строк, поля через `t('obs.coverage.field.' + field)`, имя отсутствующей метки — подстановкой `{ label: answer.runtimeLabelsText }` в **одну** строку `obs.coverage.missingLabel` (R1.5).
2. Разрез: `const cut = computed(() => cutRows(entryOf(seriesMap, F), answers.value?.[F] ?? null, seriesMap.runtimes ?? []))` — `answers` это `ref` (`OtelCoverage.vue:156`), поэтому `.value` и `?.`, как в остальном документе; `F` — единственное поле с меткой (если их когда-нибудь станет несколько, разрез рисуется для каждого отдельной таблицей; хука на поле не заводится, сегодня таблица одна).
3. Матрица: строки приходят из `rowsOf` **внутри** `buildCoverageGrid` (клетки строятся по ним, а не по `map.runtimes`), поэтому вызов в шаблоне не меняется; существующая группировка клеток в `rows` (`OtelCoverage.vue:168-176`) добавляет каждой строке `outside: isOutsideCatalog(row.runtime, seriesMap.runtimes ?? [])` (R4.6) — один вызов на строку, в разметке второго нет. Заголовки колонок уже берутся из `fieldsOf` (`OtelCoverage.vue:159`), поэтому смена тела `fieldsOf` в `ttft-measured` столбцы поправит без правки разметки — это и есть причина, по которой та правка живёт в одном файле с тестом.

`title` собирается двумя ключами этой спеки: имя нераскладываемого поля — элемент `span.otel-coverage__field[data-field-title]` — несёт `obs.coverage.labelsTitle` (`{labels}` — `labels` этого поля через запятую, `{label}` — `answer.runtimeLabelsText`, та же готовая склейка, что у `missingLabel` в R1.5, а не её первый элемент), строка вне каталога — `obs.coverage.outsideCatalogTitle` (`{runtime}` — значение метки, R2.4 и R4.6). `title` на самой строке `[data-coverage-not-attrib]` не ставится: у пяти полей разные `labels`, и один атрибут не может нести пять разных строк. В состоянии, где `runtimeLabels` пуст (R1.6 и R3.2: каталог не объявляет метку ни у одного поля), `title` у имён **не печатается вовсе** — зеркально строке `missingLabel` в R1.6; подстановка пустого `{label}` дала бы «метки  нет». Семнадцатого ключа для этого случая нет и не заводится: набор R7.1 остаётся семнадцатью. Текст не собирается склейкой строк в коде: только `t(key, { … })`, и вложенной разметки внутри перевода не бывает — `t()` возвращает строку (`shared/i18n/t.ts:57-64`), поэтому имя метки в строке `missingLabel` приходит подстановкой, а не элементом (R1.5), и ни один перевод этой спеки не содержит HTML.

Это состояние проверяется на уровне модели, а не виджета, и это записано как решение, а не как обход: `OtelCoverage.vue` читает модульный `seriesMap` и новых пропов не получает (`OtelCoverage.vue:125-146`), поэтому синтетический каталог в виджет подать нечем — каталог подменяется только `vi.mock("@/entities/otel")`, а это подмена целого барреля ради одной строки, и страница (`ObservabilityPage.test.ts`) такого мока не допускает. `coverageAnswerOf` живёт в `widgets/otel-coverage/model/answer.ts` и имеет свой владеющий тест `answer.test.ts` (R7.4), где каталог — обычный аргумент функции; **там и доказывается R1.6** (каталог без единой метки рантайма → `runtimeLabels: []`). Виджет проверяет только то, что выводится из модели на измеренном каталоге: строка `missingLabel` печатается с именем `harness_runtime`. Требовать от виджета «строка отсутствует при пустом `runtimeLabels`» SHALL NOT быть: это ассерт о состоянии, в которое компонент нельзя поставить, — зелёным он не станет никогда, а красным станет всегда.

Запрос, опрос и жизненный цикл не меняются: `coverageQueries` → `otelQuery(expr)` без `time`, `usePolling(refresh, intervalMs ?? 30000)`, `inFlight`-защита, `watch(() => props.range.value, …, { deep: true })`, `polling.stop()` при размонтировании, чтение модульного измеренного `seriesMap`, а не пропа `catalog` (как в базе).

Порядок групп в `coverageAnswerOf` — не стилистика, а инвариант: проверка `name === null` идёт первой, иначе запись с обоими признаками попала бы и в `absent`, и в `attributable`, счёт перестал бы сходиться с R1.2 (`1 + 5 + 1 = 7`), а число запросов разошлось бы с R2.9.

Правило `cellState` для пустой метки: при `runtime === ""` клетка `data` тогда и только тогда, когда в ответе есть серия, для которой `isUnlabeled(metric[<runtimeLabel>])` истинно; её `value` — сумма таких серий. Это правило добавляется явно (сегодня `undefined === ""` ложно, и группа без метки не попала бы ни в одну клетку), и вызов там **тот же названный предикат**, что у `cutRows` и `rowsOf` (R2.3, «Data Models»), а не третье написание условия.

### Ключи

Существующие значения не меняются (R7.2): `obs.coverage.title` («Покрытие данных» / «Data coverage»), `subtitle` («Качество данных: рантайм × поле» / «Data quality: runtime × field»), `data` («данные ({count})» / «data ({count})»), `noData` («нет данных» / «no data»), `notAttributable` («не определяется по рантайму» / «not attributable by runtime»), `unavailable` («метрики недоступны» / «metrics unavailable»), `legend` («Состояние ячейки» / «Cell state»), `loading` («загрузка…» / «loading…»), `field.*` (семь пар, ru: «стоимость», «токены», «задержка инструментов», «сессии», «ретраи», «вызовы спанов», «TTFT»).

Новые ключи — семнадцать, в `widgets/otel-coverage/i18n/ru.json` и `en.json`:

| Ключ | ru | en |
|---|---|---|
| `obs.coverage.answerCounts` | `полей в каталоге: {fields} · по рантайму раскладывается: {attributable} · не определяется по рантайму: {notAttributable} · не объявлено в OTel: {absent}` | `fields in the catalogue: {fields} · attributable by runtime: {attributable} · not attributable by runtime: {notAttributable} · no series in OTel: {absent}` |
| `obs.coverage.answerAttributable` | `по рантайму раскладывается: {fields}` | `attributable by runtime: {fields}` |
| `obs.coverage.answerNotAttributable` | `не определяется по рантайму: {fields}` | `not attributable by runtime: {fields}` |
| `obs.coverage.answerAbsent` | `в OTel не объявлено ни одной серии: {fields}` | `no series in OTel: {fields}` |
| `obs.coverage.absentTitle` | `продьюсер OTel не несёт эти поля; отсутствие серии в OTel не значит, что измерения нет вовсе` | `the OTel producer does not carry these fields; no series in OTel does not mean no measurement exists` |
| `obs.coverage.missingLabel` | `у этих полей нет метки {label}` | `these fields carry no {label} label` |
| `obs.coverage.labelsTitle` | `несёт метки: {labels}; метки {label} нет` | `carries labels: {labels}; no {label} label` |
| `obs.coverage.none` | `нет ни одного` | `none` |
| `obs.coverage.unlabeled` | `без метки` | `unlabeled` |
| `obs.coverage.outsideCatalog` | `вне каталога` | `outside the catalog` |
| `obs.coverage.outsideCatalogTitle` | `{runtime} пришёл из данных; в каталоге этого рантайма нет` | `{runtime} comes from the data; the catalogue does not declare it` |
| `obs.coverage.cutRuntime` | `рантайм` | `runtime` |
| `obs.coverage.cutCalls` | `вызовов` | `calls` |
| `obs.coverage.cutEmpty` | `стек не отдал ни одной серии по {label}` | `the stack returned no series for {label}` |
| `obs.coverage.matrixSummary` | `все клетки: рантайм × поле` | `all cells: runtime × field` |
| `obs.coverage.caption` | `{at} · окно к разрезу не применяется` | `{at} · the window does not apply to the cut` |
| `obs.coverage.dataNoCount` | `данные` | `data` |

Паритет ru/en проверяет `web/tests/i18n-parity.test.ts`, наличие каждого ключа в `en` — `web/tests/i18n-keys.test.ts`. Ключи панели TTFT (шесть) живут в `widgets/otel-ttft/i18n/` и принадлежат спеке `ttft-measured`: этот файл их не перечисляет и не заводит.

## Glossary

Термины этой спеки, чтобы одно понятие не называлось двумя словами:

| Термин | Что это | Где живёт |
|---|---|---|
| **блок ответа** | пятистрочная сводка, посчитанная из каталога: счёт, раскладываемые, имя отсутствующей метки (условная строка), нераскладываемые, не объявленные в OTel | `[data-coverage-answer]`, R1 |
| **строка ответа** | одна из пяти строк блока ответа, в порядке каркаса | `[data-coverage-counts]`, `[data-coverage-attributable]`, `[data-coverage-missing]`, `[data-coverage-not-attrib]`, `[data-coverage-absent]` |
| **фраза** | **одно** предложение пустого состояния или отказа — `obs.coverage.loading`, `obs.coverage.unavailable`, `obs.coverage.cutEmpty`; словом «фраза» блок ответа не называется никогда | `EmptyState`, R2.7, R6.1, R6.2 |
| **разрез** | таблица «значение метки → вызовов» по единственному раскладываемому полю | `[data-coverage-cut]`, R2 |
| **матрица** | сетка «рантайм × поле» внутри `<details>`: столбцов семь (все поля каталога), строк — объединение R5.4, поэтому число клеток выводится из каталога и ответа, а не фиксируется | `[data-coverage-matrix]`, R5 |
| **поле** | запись каталога (`cost`, `tokens`, `toolDuration`, `sessionCount`, `retryCount`, `spanCalls`, `ttft`); рисуется столбцом матрицы и строкой блока ответа | `ops/otel/series-map.json` |
| **группа** | набор серий ответа с одним значением метки рантайма | R2 |
| **без метки** | группа, у которой значение метки отсутствует по правилу R2.3 (нет вовсе, `null` или `""`); в разметке — `runtime === ""`; состояние, а не потеря | R2.3, R4.5 |
| **вне каталога** | значение метки есть в ответе, но отсутствует в `seriesMap.runtimes`; пометка стоит и на строке разреза, и на подписи строки матрицы | R2.4, R4.6 |
| **не определяется по рантайму** | свойство **поля** (у него нет `runtimeLabel`) и состояние его клетки; слова заморожены (R7.2) | R3.1, R4.2 |
| **не объявлено в OTel** | свойство **поля** без имени (`name === null`): запрос по нему не строится, раскладывать нечего; слово одно и на строку блока ответа, и на текст ключа `obs.coverage.answerAbsent` | R1.2, R3.3 |
| **нет данных** | состояние клетки: ответ пришёл, точек группы нет (`no-data`) | R4.2 |
| **мгновение ответа** | `receivedAt` — когда клиент получил последний успешный ответ на разрез (epoch-миллисекунды из `Date.now()` в обработчике); печатается как `localClock(new Date(receivedAt).toISOString())`, а не `value[0]` и не `range.end` | R6.4 |

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| первый ответ не пришёл | блок ответа целиком + `obs.coverage.loading` вместо разреза и матрицы, подписи нет | R6.1 |
| стек ответил `5xx` или сеть мертва | блок ответа остаётся; один `EmptyState` `obs.coverage.unavailable`, `data-coverage-state="unavailable"`, таблицы нет | R6.2 |
| отказ одного поля (`status: "error"` при живом стеке) | столбец пунктирный (`unavailable`), остальные столбцы целы; отказало единственное раскладываемое поле — `[data-coverage-cut]` на месте с фразой `obs.coverage.unavailable`, а `[data-coverage-caption]` **нет** (мгновение отказа — не мгновение измерения, R6.4) | R6.3, R6.4 |
| ответ успешен, групп нет | одна фраза `obs.coverage.cutEmpty` с именем метки | R2.7 |
| группа со значением `0` | строка разреза с `0`; клетка матрицы — `data` без числа | R2.6, R4.4 |
| группа без значения метки | последняя строка «без метки» и строка матрицы `data-runtime=""` | R2.3, R4.5 |
| значение метки вне каталога | строка разреза с пометкой `obs.coverage.outsideCatalog` и `title` (R2.4) и такая же пометка на подписи строки матрицы (R4.6) | R2.4, R4.6 |
| ни одного поля с `runtimeLabel` | строка ответа печатает `obs.coverage.none`, строка `missingLabel` не печатается, запросов нет | R1.4, R1.6 |
| каталог без полей | четыре нуля в строке счёта, пустой разрез — `cutEmpty`, матрица из одних заголовков | R1.2 |
| период страницы изменён | один перезапрос разреза, арифметики окна нет | R6.5 |

## Testing Strategy

Режим `mvp`: один владеющий тест на поведение, границы перечислены поштучно. Запросов к живому Prometheus тесты не делают — `otelQuery` подменяется, как в базе.

| Проверка | Точка | Реализует |
|---|---|---|
| запрос — `sum by`, а не `count by` | `queries.test.ts` `describe("coverageQueries")`: точная строка `sum by (harness_runtime) (fixture_spans_total)`; `null` без метки сохраняется | R2.1 |
| блок ответа считает 7/1/5/1 из измеренного каталога | `OtelCoverage.test.ts`: `[data-coverage-counts]` содержит четыре числа, их сумма по трём группам равна числу полей | R1.2 |
| блок ответа называет поля именами из каталога | `OtelCoverage.test.ts`: строка `[data-coverage-not-attrib]` содержит пять **локализованных** подписей полей (`стоимость`, `токены`, `задержка инструментов`, `сессии`, `ретраи`) и ни одного литерала имени; писать проверку как «содержит пять `obs.coverage.field.*`» нельзя — в разметке печатаются значения ключей, а не их имена | R1.3 |
| нет раскладываемых полей — «нет ни одного»; `runtimeLabels` пуст — строки `missingLabel` нет | модель, и только модель: `answer.test.ts` — каталог без `runtimeLabel` даёт `attributable: []` и `runtimeLabels: []` (это и есть доказательство R1.6), порядок проверок не пускает запись с `name: null` в `attributable`. Виджет в это состояние поставить нельзя (он читает модульный `seriesMap`, `OtelCoverage.vue:125-146`), поэтому: текст `obs.coverage.none` и отсутствие строки `missingLabel` в виджете **не утверждаются** — ветки недостижимы, ключ проверяется наличием в обоих каталогах (R7.1); на измеренном каталоге виджет утверждает непустую ветку — строка `[data-coverage-missing]` содержит имя `harness_runtime` (R1.5) | R1.4, R1.5, R1.6 |
| разрез: три группы + «без метки» последней | `OtelCoverage.test.ts`: фикстура с `opencode`/`hermes`/`kiro`/без метки — четыре строки, последняя `[data-cut-unlabeled]` | R2.2, R2.3 |
| разрез: значение — сумма, а не число серий | `coverage.test.ts` `describe("cutRows")`: две серии одной группы `1` и `2` дают значение `3` | R2.1 |
| предикаты названы и проверены | `coverage.test.ts`, два `describe`: `isUnlabeled` — `undefined`, `null`, `""` → `true`, а `"0"` и `"opencode"` → `false`; `isOutsideCatalog` — `"kiro"` при `declared` без него → `true`, `""` и объявленное значение → `false`. Оба импортируются из `@/entities/otel`, то есть проверяется и строка барреля | R2.3 |
| одна склейка имени метки | `answer.test.ts`: `runtimeLabelsText` равно `runtimeLabels.join(", ")`; виджет: текст `[data-coverage-missing]` содержит эту строку один раз (`[data-coverage-missing]` и `title` `labelsTitle` подставляют одно поле) | R1.5 |
| разрез: вне каталога помечено | `cutRows` + виджет: значение `kiro` при `declared` без `kiro` → `outsideCatalog: true`, `[data-cut-outside]` | R2.4 |
| разрез: порядок и ноль | `cutRows`: `41535 · 781 · 2 · ""`; группа `0` печатается `0` | R2.5, R2.6 |
| разрез: пустой ответ — одна фраза | `OtelCoverage.test.ts`: `data.result` пуст → `obs.coverage.cutEmpty`, `table` нет | R2.7 |
| матрица: строки — объединение | `OtelCoverage.test.ts`: каталог с четырьмя объявленными без данных + ответ с `kiro` + без метки → строки `opencode`, `hermes`, `kiro`, четыре объявленных, «без метки» | R5.4 |
| матрица: строка вне каталога помечена | `OtelCoverage.test.ts`: подпись строки `kiro` содержит `span.otel-coverage__outside` с `obs.coverage.outsideCatalog`, а `title` стоит на `th[scope="row"]` этой строки и равен `obs.coverage.outsideCatalogTitle` с `{runtime}` = `kiro`; у четырёх объявленных строк ни `span.otel-coverage__outside`, ни `title` нет (иначе пометка была бы у всех и не говорила ничего) | R4.6 |
| порядок поверхностей | `OtelCoverage.test.ts`: в DOM `[data-coverage-answer]` идёт раньше `[data-coverage-cut]`, разрез раньше `details[data-coverage-matrix]`, матрица раньше `[data-coverage-caption]` — проверка по позиции узлов, а не по их наличию | R5.1 |
| матрица свёрнута по умолчанию | `OtelCoverage.test.ts`: `details` без атрибута `open`, `summary` печатает `obs.coverage.matrixSummary` | R5.1, R5.2 |
| клетка `data` печатает значение, `0` не печатается | `coverage.test.ts` + `OtelCoverage.test.ts`: `value: 3` → текст `3`; `value: 0` → видимого текста нет, а `cellText` даёт `obs.coverage.dataNoCount` («данные», без нуля в `title` и в доступном имени) | R4.4 |
| `title` нераскладываемого поля называет метки | `OtelCoverage.test.ts`: пара «имя поля → точная строка title» — `span[data-field-title]` поля `sessionCount` несёт `title` == `obs.coverage.labelsTitle` с `{labels}` = `currency, is_subagent, project_id, session_id` и `{label}` = `harness_runtime`; у `p[data-coverage-not-attrib]` атрибута `title` нет | R3.2 |
| `agent` не делает поле раскладываемым | `answer.test.ts`: каталог, где единственная метка — `agent`, даёт `attributable: []`; `cutRows` не принимает `agent` и не строит по нему строк | R3.4, R3.5 |
| колонки разреза подписаны «рантайм» / «вызовов» | `OtelCoverage.test.ts`: текст заголовков равен `obs.coverage.cutRuntime` и `obs.coverage.cutCalls` — этого достаточно, потому что эти два ключа и есть подпись; `rg "серий" web/src/widgets/otel-coverage` как проверка не годится: тексты в коде английские, и русский шаблон был бы зелёным всегда | R2.8 |
| опрос — тот же общий хук | `usePolling(refresh, 30000)` и `onBeforeUnmount(() => polling.stop())` (`OtelCoverage.vue:235`) не переписываются; повтор и пауза на скрытой вкладке утверждены для того же хука в `web/src/shared/lib/useRangeQuery.test.ts:181-250`, `polling.stop()` своего теста не имеет (см. ниже) | R6.6 |
| место секции на странице (владелец уже есть) | **существующий** `web/src/pages/observability/ObservabilityPage.test.ts:454-468`: `compareDocumentPosition` утверждает порядок `sessions → retries → tokens → list → coverage → grafana`; задача 1 его не правит и обязана оставить зелёным | R5.6 |
| смена периода — ровно один перезапрос (владелец уже есть) | **существующий** `OtelCoverage.test.ts:515-540` («re-asks every field exactly once on a period change»): после смены `range` число вызовов растёт ровно на `ATTRIBUTABLE.length`, и новые числа встают в клетки; задача 1 его не правит и обязана оставить зелёным | R6.5 |
| `title` строки вне каталога | `OtelCoverage.test.ts`: `title` на `th[scope="row"]` строки `[data-cut-outside]` содержит `obs.coverage.outsideCatalogTitle` с значением `kiro`; у `tr` атрибута `title` нет | R2.4 |
| отказ единственного поля — фраза, а не `cutEmpty` | `OtelCoverage.test.ts`: ответ `status: "error"` → `[data-coverage-cut]` на месте с `obs.coverage.unavailable`, `obs.coverage.cutEmpty` не встречается | R6.3 |
| группа без метки — клетка `data` | `coverage.test.ts`: `cellState(entry, "", answer)` при серии без метки → `data`, `value` — сумма | R4.5 |
| слова состояния один раз в легенде | `OtelCoverage.test.ts`: внутри клетки видимого текста состояния нет, легенда печатает четыре слова | R4.3 |
| отказ: блок ответа остаётся, таблиц нет | `OtelCoverage.test.ts`: 502 → `[data-coverage-answer]` есть, `[data-coverage-cut]` нет, `.empty-state` один; до первого ответа (`loading`) блок ответа тоже на месте, а вместо разреза и матрицы — `obs.coverage.loading` и ни одного `[data-coverage-cut]`/`details` | R6.1, R6.2, R1.7 |
| подпись называет мгновение получения ответа | `OtelCoverage.test.ts` с закреплёнными часами — `process.env.TZ = "Europe/Moscow"` (как в `OtelSessions.test.ts:54`), `vi.useFakeTimers({ toFake: ["Date"] })`, `vi.setSystemTime(new Date("2026-11-29T12:55:00Z"))` и `vi.useRealTimers()` в `afterEach` (`toFake` только `Date`: панель на монтировании заводит настоящий 30-секундный таймер `usePolling`, и полная подмена таймеров оставила бы его неисполнимым): обработчик берёт `receivedAt = Date.now()`, поэтому текст `p[data-coverage-caption]` **равен** `t("obs.coverage.caption", { at: "15:55" })` — «15:55 · окно к разрезу не применяется» и ничего сверх; сравнение идёт с вызовом `t()`, а не поиском запрещённого слова: «окно» в подписи есть, и эта фраза его отрицает (R6.4). Тот же ответ без групп даёт `cutEmpty` и ту же подпись; при `loading`, при отказе всей панели и при `status: "error"` единственного поля подписи нет | R6.4 |
| комментарии, описывавшие число серий, переписаны | `rg "more series|How many points the answer holds|Points the answer carried|count by \(runtime\)" web/src/entities/otel/model/coverage.ts web/src/entities/otel/model/types.ts web/src/widgets/otel-coverage/model/grid.ts` — 0 совпадений (до правки шаблон попадает в `grid.ts:65`, `types.ts:49`, `coverage.ts:20` и `coverage.ts:34`). Проверка ищет **английские** формулировки, а не слово «серий»: устаревшие комментарии написаны по-английски, и русский шаблон не покраснел бы ни до правки, ни после | R2.1 |
| повтор не возвращает в `loading` | `OtelCoverage.test.ts`, **новое утверждение**: `rg "empty-state--loading" web/src/widgets/otel-coverage/OtelCoverage.test.ts` находит только тест первого ответа (`:485-498`), утверждения о повторе нет; поведение уже в базе (`phase` меняется только на `ready`/`unavailable`), поэтому утверждение пишется здесь, а не выдаётся за заморозку | R6.7 |
| страница: четыре мгновенных запроса | `ObservabilityPage.test.ts`: фикстура отвечает на маркер `sum by (harness_runtime)`, `otelQuery` вызван 4 раза | R7.5 |
| паритет ключей | `web/tests/i18n-keys.test.ts`, `web/tests/i18n-parity.test.ts` | R7.1, R7.3 |
| строка `absent` говорит о OTel, `note` не печатается | `OtelCoverage.test.ts`: текст `[data-coverage-absent]` содержит «в OTel», подстроки «TTFT отсутствует» нет нигде на панели | R3.3 |
| столбцов семь, `ttft` в сетке | `OtelCoverage.test.ts`: в `thead` семь `th.otel-coverage__colhead`, и список их **текстов** равен семи локализованным подписям каталога, включая `TTFT` (`fact`: заголовки печатают значения ключей `obs.coverage.field.*`, а не их имена, `OtelCoverage.test.ts:212-220`) — утверждение вида «в заголовках есть литерал `obs.coverage.field.ttft`» было бы ложно всегда, а «нет литерала» — зелено всегда; ширину вьюпорта и `sticky` держит человек глазами | R5.3, Non-Goal 9 |

Не тестируется, и это проверено **поиском по тестам**, а не по памяти: пиксельная высота панели, ширина колонок разреза, открытое состояние `details` после взаимодействия (проверяется глазами), поведение при 20+ значениях метки; **R5.5** (прокрутка и `position: sticky` при 390 px) владеющего теста не имеет: `rg "sticky" web/src/widgets/otel-coverage` находит только само правило в стилях компонента (`OtelCoverage.vue:282,337`) и ни одного утверждения в `OtelCoverage.test.ts` — её держит человек глазами.

**R6.6** держится общим хуком: повтор каждые 30 000 мс, пауза на скрытой вкладке и возобновление утверждены для того же `usePolling` в `web/src/shared/lib/useRangeQuery.test.ts:181-250`; собственного теста у `polling.stop()` нет: `rg "stop\(\)"` не находит его ни в `web/src/widgets/otel-coverage/OtelCoverage.test.ts`, ни в `web/src/shared/lib/useRangeQuery.test.ts`, а тестового файла `usePolling.test.ts` в `shared/lib` нет. Это объявленный долг, а не покрытие.

**R5.6 и R6.5, наоборот, покрыты существующими тестами** (см. две строки таблицы выше): `ObservabilityPage.test.ts:454-468` держит порядок панелей, `OtelCoverage.test.ts:515-540` — ровно один перезапрос по смене периода. Эта спека их не переписывает: меняется строка запроса и число колонок, а не порядок панелей и не правило перезапроса, поэтому оба обязаны остаться зелёными, и `rg` здесь не нужен — тест уже есть.

**Пустая ветка `title` (R3.2)** и **пустая ветка строки `missingLabel` (R1.6)** отсутствием атрибута/строки в разметке не утверждаются ни одним тестом: каталог в виджете модульный, `runtimeLabels` непуст всегда, и в это состояние компонент не поставить. Модель доказывает только данные (`answer.test.ts`, `runtimeLabels: []`); правило остаётся требованием без владеющего ассерта — это долг, названный здесь, а не покрытие.

## Риски и что их держит

1. **Порядок величин в разрезе читается как «hermes — самый нагруженный».** `fact`: 41 535 вызовов у `hermes` против 781 у `opencode` — так отвечает стек, и подпись называет мгновение, а не окно. Если владелец захочет окно, это отдельная единица (R6.5 Non-Goal).
2. **`sum by` по счётчику складывает разные наборы меток.** `inference`: `traces_span_metrics_calls_total` несёт `status_code`, `span_kind`, `service_name`, `gen_ai_operation_name`; сумма по рантайму — это все вызовы этого рантайма, что и обещает подпись «вызовов». Двойного счёта нет: каждая серия принадлежит одной комбинации меток.
3. **Словарь каталога и данные расходятся (`kiro` против `kiro-cli`/`kiro-ide`).** Панель показывает расхождение, но не чинит; починка — правка `ops/otel/series-map.json` через `scripts/otel-series-probe.py` (Non-Goal 1).
4. **Пересечение с `redesign-observability` задача 7** на файле `ObservabilityPage.test.ts`. Две спеки не идут одной волной; при параллельном запуске первым закрывается эта.
5. **`CoverageCell.series` → `CoverageCell.value`** — переименование поля типа, который экспортируется из `entities/otel`. Внутри клиента это два потребителя (`coverageCell` и `grid.ts`) и два теста; спека называет переименование дословно, чтобы исполнитель не придумывал своё.
6. **Матрица держит семь столбцов, пока не влит `ttft-measured`.** `fact`: 56 клеток и 48 штриховок вместо 42 и 36 — строки выросли по R5.4, а столбец `ttft` уходит только вместе с собственной панелью (R3 там). Держит порядок в графе задач: волна 0 `ttft-measured` зависит от этой спеки, и та правка меняет ровно два файла — `widgets/otel-coverage/model/grid.ts` (тело `fieldsOf`) и `OtelCoverage.test.ts` (заголовки), оба переписанные здесь.
7. **`fieldsOf` правится дважды, но по одному разу в каждой спеке.** Здесь — сигнатура и одно написание тела; там — исключение `absent-by-design`. Двойного написания нет: если бы обе спеки описали тело по-своему, исполнитель второй получил бы две версии одной строки.
