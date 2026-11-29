# Design: redesign-harness

## Overview

Три маршрута одной темы — контура самоулучшения: `#/rules` (реестр правил), `#/review` (последний отчёт), `#/evals` (прогоны). Сегодня это три несмежные вкладки, дубли таблиц (решения по правилам — на «Правилах» и на «Отчёте», регрессии — на «Прогонах» и на «Отчёте»), три пустые корзины в полный рост и смешение действия с данными на «Прогонах» (W-33, W-34, W-35, W-36).

Источник требований: `.opencode/specs/redesign-harness/requirements.md` (R13.1–R13.4, R14.1–R14.3). Токены, `Panel`, `KpiCard`, `Chip`, `EmptyState`, `BlockError`, `TableShell`, `Segmented`, `Button` — из `.opencode/specs/redesign-foundation/design.md`.

Общий скелет трёх страниц — один: `h2[data-view-title]` из оболочки, затем «Данные» (панели с фактами), затем «Действия» (то, что меняет состояние), когда на странице есть и то и другое. Действие всегда ниже данных и всегда отделено заголовком-разделителем.

## Architecture

### Общий скелет `Данные` / `Действия`

| Часть | Вид | Где применяется | Реализует |
|---|---|---|---|
| `.harness__data` | панели `Panel` с фактами, без кнопок, меняющих состояние | все три страницы | R14.1 |
| `.harness__divider` | `h3.harness__divider-label` 13 px uppercase `--muted`, высота 40 px, граница сверху 1 px `--line` на `margin-top: 24px` | только `#/evals` — единственная страница с действиями | R14.1 |
| `.harness__actions` | панели с кнопками, каждая панель — один шаг действия | только `#/evals` | R14.1, R14.2 |

Правило: кнопка, которая тратит деньги, никогда не стоит в `.harness__data`. На `#/rules` единственная кнопка — «копировать команду отката», и она копирует текст, а не меняет состояние, поэтому остаётся в панели данных (R13 не требует её переноса).

### Раскладка по маршрутам

| Маршрут | Секции | Колонки | Высоты | Реализует |
|---|---|---|---|---|
| `#/rules` | «Реестр правил» | 12 | таблица, шапка 56 + строки | R13.1 |
| `#/review` | «Последний отчёт» → корзины 2 × 2 → «Что делать» | 12; корзины 6 + 6 | 168 / 2 × 220 / 160 | R13.2–R13.4 |
| `#/evals` | «Данные»: матрица + регрессии → разделитель → «Действия»: запуск + пространства Orca | 12; матрица 12, регрессии 12 | 420 / 260 / 40 / 240 / 200 | R14.1–R14.3 |

Разрыв по ширине общий: ≥ 1280 px — как выше; 640–1279 px корзины идут по одной (6 → 12); < 640 px всё в одну колонку, таблицы прокручиваются горизонтально внутри `TableShell`.

### Радиусы на трёх маршрутах

Шкала и запрет литерала — foundation, «Радиусы: ни одного острого угла» (поправка владельца №4). Ни одного своего числа: у этой темы нет канвы ECharts, поэтому `cornerRadius` здесь не встречается — зато есть три места, где прямым углом читается дефект (матрица прогонов, `code-block`, корзины).

| Элемент | Токен |
|---|---|
| `Panel` всех панелей (реестр, отчёт, матрица, регрессии, действия) | `--r-md` |
| карточки `.kpi` «Последнего отчёта» | `--r-md`; внутренний блик — `calc(var(--r-md) - 1px)` |
| `div.bucket` корзины отчёта | `--r-md` |
| `div.bucket--empty` — корзина в пустом состоянии (строка 44 px) | `--r-sm`: это строка, а не панель, и `--r-md` на 44 px вернул бы ей вес панели, который R13.3 как раз снимает |
| `div.table-shell` — реестр правил, решения, регрессии, пространства Orca | `--r-md`; `thead` и разделители строк острые |
| `div.code-block` (команда отката) | `--r-sm` |
| `button.copy-btn`, кнопка регрессии, `select` выбора теста | `--r-sm` |
| `span.chip[data-tone]` — статус и вердикт правила | `--r-pill` |
| `pre.run-result[data-state]`, `p.run-confirm`, `p.run-cost-hint` | `--r-sm` |
| ячейка `table.matrix` прогонов (24 px) | `var(--r-xs)` на плашке-ячейке |
| `span.legend-item` — `swatch-pass` / `swatch-fail` / `swatch-regression` | `var(--r-xs)` (плашки 10–12 px; круг на 10 px читался бы точкой, а не плашкой) |
| `h3.harness__divider-label` и его граница сверху | острые: это разделитель, а не поверхность |

## Components and Interfaces

### `#/rules` — реестр правил

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `h2.panel__title` | `rules.title` («Реестр правил») | `--type-panel` | R13.1 |
| `span.panel__meta` | `rules.count` («правил 7 · 3 active · 2 legacy») + `rules.tailDecisions` / `rules.tailNone` | `--type-small`, `--muted` | R13.1 |
| `p.panel__caption` | `rules.caption` | `--type-small` | R13.1 |
| `table.rules-table` | 8 колонок: `rules.colRule` 320 · `rules.colStatus` 110 · `rules.colMetric` 180 · `rules.colBeforeAfter` 150 · `rules.colVerdict` 150 · `rules.colCost` 120 · `rules.colWhere` 220 · `rules.colRevert` 200 | `--type-small`; числовые — mono | R13 |
| `span.chip[data-tone]` | статус: `active` → `green`, `legacy` → `gray`, `reverted` → `red`, `proposed` → `yellow` | `Chip` высотой 20 px | R13 |
| `span.chip[data-tone]` вердикт | `keep` → `green`, `revert` → `red`, `gathering` → `gray`, `unmeasured` → `gray`, `awaiting-probe` → `yellow`, `unknown` → `gray` | — | R13 |
| `div.code-block` + `button.copy-btn` | команда отката `harness-review.ps1 -Revoke <id> -Apply`, копирование с подтверждением 1100 мс | `.btn` 28 px | R13 |
| `p.panel__foot` | `rules.foot` | `--type-small` | R13 |

Строка таблицы 44 px (правило переносится в две строки: id + текст). Пустое состояние — `rules.empty` («Реестр правил пуст.») в `.empty-cell`, таблица не рисуется; до прихода `rules.list` страница не рисует ничего (сегодняшнее поведение под `v-if="hasRules"`, сохраняется). Столбец «счётчик в ledger» при отсутствии `overview.violations` печатает `DASH`, а не `0`.

Набор цветовых тонов сокращается до четырёх из foundation (`red`, `yellow`, `green`, `gray`): `chip-blue` сегодняшнего `gathering` не входит в шесть значений `data-status` и заменяется на `gray` («без оценки»), потому что «собираем данные» — это отсутствие вердикта, а не отдельный статус.

### `#/review` — отчёт

| Секция | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|
| «Последний отчёт» | 12 | 168 px | `h2` `review.latest` + возраст, четыре `KpiCard` в строку | R13.4 |
| Корзина «Предложить» | 6 | 220 px | список `li`, при пустоте — `review.nothingUncovered` **одной строкой** | R13.3 |
| Корзина «Решить» | 6 | 220 px | таблица 6 колонок: `review.colRule` 160 · `colStatus` 90 · `colBeforeAfter` 120 · `colVerdict` 100 · `colNAfter` 80 · `colReason` 1fr | R13 |
| Корзина «Откатить» | 6 | 220 px | `li` с `code` + `copy-btn`; пусто — `review.nothingToRevert` одной строкой | R13.3 |
| Корзина «Регрессии» → ссылка | 6 | 220 px | **не таблица**: одна строка `review.noRegressions` или ссылка `review.regressions` на `#/evals` | R13.2 |
| «Что делать» | 12 | 160 px | `ul` из `derivedActions()`, `action.*` | R13 |

Корзина в пустом состоянии — **строка, не панель** (R13.3): `div.bucket.bucket--empty` высотой 44 px с одной строкой текста и тем же заголовком `h3` с чипом `0`. Так три нулевые корзины занимают 3 × 44 px вместо 3 × 220 px и не раздувают страницу. Четыре карточки в «Последнем отчёте» — `review.statMerged`, `review.statWorkP90`, `review.statFix`, `review.statViol`; их значения приходят из `overview.kpi` и `review.list`, а при отсутствии блока — `DASH` + `data-status="unknown"`.

**Возраст отчёта** (R13.4): дата — `reviews[].date` в форме `YYYY-MM-DD`, «сегодня» — `new Date().toISOString().slice(0, 10)`, обе в UTC. При `days > 7` рядом с `review.latest` печатается `span.review-age.mono` с новым ключом `review.age` (ru «{days} дн. назад», en «{days} d ago»), 11 px, `--dim`, `margin-left: 8px`. Отчёт без даты (`review.undated`) возраста не получает.

Пять корзин: «Предложить», «Решить», «Откатить», «Регрессии», «Что делать». Четыре из пяти — в сетке 2 × 2, пятая («Что делать») на всю ширину под ними.

**Известное ограничение: таблица «Решить» не влезает в свою половину.** Колонки объявлены жёстко — 160 + 90 + 120 + 100 + 80 = 550 px до «Причины», а «Причине» нужно ещё около 244 px, чтобы фраза читалась без посимвольного переноса; итого ≈ 794 px. Половина ширины этого не даёт: при окне 1440 содержимое оболочки 1158 px, дорожка 12-колоночной сетки `harness__data` — (1158 − 11 × 16) / 12 = 81,8 px, корзина на 6 колонок — 6 × 81,8 + 5 × 16 = 571 px, минус поля панели 2 × 16 = **539 px** внутри. То есть уже одни жёсткие 550 px шире обёртки. Таблица стоит в `.table-wrap` (`overflow: auto`), поэтому вёрстка не рвётся, но «n после» и «Причина» достижимы только горизонтальной прокруткой **внутри** обёртки: на первом экране читатель видит четыре колонки из шести и не догадывается, что справа есть ещё две. Это записано как известный дефект, а не как норма: два выхода, между которыми выбирает следующий юнит по этой странице — (1) отдать корзине всю ширину (`span 12` вместо `span 6`, пара 2 × 2 превращается в строку), тогда 539 px становятся 1126 px и все шесть колонок влезают с запасом; (2) оставить половину, но снять две колонки — «Статус» (значение уже стоит чипом в `h3` правила) и «n после» (его место — в «Было → стало»), остаются четыре: 160 + 120 + 100 + 160 = 540 px, ровно по обёртке. Ни один из выходов не выбран в этой спеке: оба меняют либо раскладку секции, либо набор данных строки, и это отдельное решение.

### `#/evals` — прогоны

**Данные.**

| Панель | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|
| «Матрица прогонов» | 12 | 420 px | `h2` `evals.title`, `span.panel__meta` `evals.meta`, `table.matrix` (задачи × прогоны) | R14.1 |
| «Регрессии» | 12 | 260 px | `h2` `evals.regressionsHead` + таблица 4 колонки: `evals.colTask` 260 · `evals.colRun` 220 · `evals.colMinutes` 100 · `evals.colCredits` 100 | R13.2 |

Матрица: ячейка 24 px, заголовок колонки — `column.id` + `shortTime(column.at)` + `evals.passRate`; легенда из трёх `span.legend-item` с `swatch-pass|fail|regression` под таблицей. Пусто — `evals.emptyTitle` + `evals.emptyBody` + `evals.emptyStep` и команда `evals.emptyFoot`, таблицы нет.

Регрессии рисуются **только здесь** (R13.2): на `#/review` их таблица удаляется и заменяется ссылкой.

**Разделитель.** `h3.harness__divider-label` с новым ключом `evals.sectionActions` (ru «Действия», en «Actions»), и симметричный `evals.sectionData` (ru «Данные», en «Data») над матрицей. Оба ключа новые, оба в двух каталогах.

**Действия.**

| Панель | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|
| «Проверка регрессии» | 6 | 240 px | выбор теста (`evals.pickTest`), двухступенчатый запуск, прогресс, остановка | R14.2 |
| «Пространства Orca» | 6 | 200 px | таблица 3 колонки, `evals.spacesHead` + `evals.spacesHint` | R14.3 |

**Двухступенчатый запуск** (R14.2):

| Шаг | Элемент | Ключ | Размер | Что видно |
|---|---|---|---|---|
| 1 | `button.run-main` (`evals.runOne` «Запустить») | `evals.runOne` | `.btn` 28 px, акцентный фон `rgba(77,179,255,.16)` | только кнопка и выбор теста |
| 2 | та же кнопка в состоянии подтверждения + `button.run-cancel` | `evals.runStart` («Запустить») и `evals.runStop` («Остановить») | те же | рядом `p.run-confirm` с `evals.runConfirm` («Подтвердите: это спишет деньги») + `p.run-cost-hint` с `evals.runCostAfter` (новый) |
| 3 | после `POST /api/eval-run` | — | `pre.run-result[data-state]` | `evals.runOutcome`; при `jobId` — фактическая сумма `evals[].credits` того прогона |

Кнопки шага 2 раскрашены: подтверждение — фон `--neg` при альфе 0.14 и текст `#FFD2D2` (10.6 : 1, foundation «Серьёзность»), отмена — `.btn`. `window.confirm()` не используется.

**Фактическая сумма** печатается **той же формой, что колонка матрицы** (R14.2): `moneyCell(cell.credits)` и отдельный `span.unit` с `t("unit.rub")` — как в `EvalsPage.vue:430`; голое число из `:207` больше не используется. При `credits === null` — `DASH` + `evals.runCostAfter`, без угадывания «последнего прогона задачи»: у прогона нет связи со строкой по `task`, только по `jobId`.

**Пространства Orca.** Три колонки: `evals.spaceTask` (200) · `evals.spaceStatus` (120) · `evals.spacePath` (`1fr`), строка 36 px, кнопка «Закрыть пространство» (`evals.spaceClose`) в конце строки. Ноль строк — `evals.spacesEmpty` («Пространств Orca для заготовки нет — убирать нечего.») одной строкой, таблица не рисуется. Одна строка — обычная строка; сегодняшний дефект «0 `<th>`» закрыт требованием R14.3. При `orcaSpaces` не массиве и не `<volatile>` — `evals.spacesStale` («Страница новее запущенного сервера…»), сегодняшнее поведение сохраняется.

## Data Models

| Маршрут | Блоки | Реализует |
|---|---|---|
| `#/rules` | `rules.list`, `overview.violations`, `review.list` | R13 |
| `#/review` | `review.list`, `rules.list`, `evals.runs`, `overview.kpi` | R13.2–R13.4 |
| `#/evals` | `evals.runs`, `evals.setup` + `meta.shell` (`allowRun`) | R14 |

Новых id нет.

### Ноль строк, одна строка, отсутствующий блок

| Место | Блок не пришёл | Кадр `error` | Ноль строк | Одна строка |
|---|---|---|---|---|
| `#/rules` реестр | страница не рисует ничего (`v-if="hasRules"`) | ошибка не рисуется — элемента нет; `data-block-error` вешается на `[data-rules-root]` только вместе с пришедшим `rules.list` | `rules.empty` в `.empty-cell` | строка таблицы |
| `#/rules` столбец ledger | `DASH` в ячейке | `DASH` + `BlockError` | «в ledger 0» — настоящий счётчик | обычная ячейка |
| `#/review` отчёт | `review.emptyTitle` + `review.emptyBody` + `review.emptyFoot` | то же + `BlockError` | не применимо — один отчёт | обычная панель, четыре карточки |
| `#/review` корзина | своя фраза `review.nothing*` | та же фраза + `BlockError` | одна строка 44 px (R13.3) | одна `li` или строка таблицы |
| `#/review` «Что делать» | `BlockError`, список пуст | то же | `review.derived` — счётчик источника честно говорит, откуда вывод | один пункт |
| `#/evals` матрица | `evals.emptyTitle` + инструкция (R14.1) | то же + `BlockError` | `evals.emptyTitle`, `0 run(s) recorded` — настоящий счётчик | одна колонка прогона |
| `#/evals` регрессии | панели нет | ошибка на матрице | `evals.noRegressions` одной строкой | одна строка таблицы |
| `#/evals` запуск | `.run-main` нет, `select` без опций, причина `evals.runOff` | то же + `BlockError` | кнопки нет, причина `evals.runOff` | одна опция, кнопка есть |
| `#/evals` пространства | `evals.spacesEmpty` | то же + `BlockError` | `evals.spacesEmpty` одной строкой | строка с кнопкой закрытия |

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| `allowRun === false` | `.run-main` отсутствует, причина `evals.runOff` | R14.2 |
| запуск не стартовал | `p.run-result[data-state="fail"]` с `evals.runFailed` (`{msg}` — код сервера) | R14.2 |
| прогон идёт | `p.run-progress` (`evals.runRunning` + секунды), кнопка «Остановить» | R14.2 |
| прогон потерян (рестарт) | `evals.runLost` | R14.2 |
| `credits === null` | `DASH` + `evals.runCostAfter` | R14.2 |
| копирование команды отката | `flash` 1100 мс на кнопке (`app.copied`), падение буфера — выделение `code` | R13 |
| `rules.list` пришёл с ошибкой | `[data-rules-root]` + `BlockError` с кодом | R17.3 foundation |
| отчёт старше 7 дней | пометка `review.age` рядом с датой | R13.4 |
| ссылка на регрессии без блока `evals.runs` | строка `review.noRegressions`, ссылка остаётся | R13.2 |

## Testing Strategy

Режим `mvp`. Овнеры — три файла: `pages/rules/RulesPage.test.ts`, `pages/review/ReviewPage.test.ts`, `pages/evals/EvalsPage.test.ts`.

| Проверка | Точка | Реализует |
|---|---|---|
| три маршрута в одной группе | `collectTabs` — `group` у rules/review/evals одинаковый (foundation) | R13.1 |
| таблица регрессий только на «Прогонах» | `[data-panel="evals-matrix"]` содержит таблицу регрессий; `#/review` её не содержит, есть ссылка на `/evals` | R13.2 |
| пустая корзина — строка | `.bucket--empty` высотой-строкой, текст `review.nothing*` | R13.3 |
| возраст отчёта | `review.age` при дате старше 7 дней, нет при `review.undated` | R13.4 |
| двухступенчатое подтверждение | `EvalsPage.test.ts:287-322` получает второй клик; `POST /api/eval-run` ушёл **после** него | R14.2 |
| `allowRun` — единственный выключатель | `.run-main` отсутствует без `meta.shell` | R14.2 |
| сумма после прогона — `moneyCell` + «₽» | `p.run-result` содержит ту же форму, что ячейка матрицы | R14.2 |
| Orca: три заголовка, ноль и одна строка | `thead th` длиной 3; `evals.spacesEmpty` при нуле | R14.3 |
| «Данные» / «Действия» разделены | `[data-section="data"]` и `[data-section="actions"]` — разделитель между ними по `compareDocumentPosition` | R14.1 |
| столбец ledger без блока | `DASH`, не `0` | R13 |

Не тестируется: пиксельные высоты, ширина кнопок, анимация подтверждения (её нет — смена подписи мгновенная).

### Ключи

Новые ключи этой спеки — пять: `review.age`, `evals.sectionData`, `evals.sectionActions`, `evals.runCostAfter`, `evals.runConfirm` (последний существует в каталоге, но в разметке не используется — вводится в интерфейс здесь).

Существующие ключи: `rules.title`, `rules.count`, `rules.caption`, `rules.foot`, `rules.empty`, `rules.inLedger`, `rules.fromLedgerNa`, `rules.col*`, `review.latest`, `review.undated`, `review.emptyTitle`, `review.emptyBody`, `review.emptyFoot`, `review.historyCaption`, `review.evalsAtReview`, `review.propose`, `review.decide`, `review.revert`, `review.regressions`, `review.actions`, `review.nothingUncovered`, `review.noDecisions`, `review.nothingToRevert`, `review.noRegressions`, `review.stat*`, `review.col*`, `review.fromMarkdown`, `review.derived`, `evals.title`, `evals.meta`, `evals.caption`, `evals.empty*`, `evals.regressionsHead`, `evals.noRegressions`, `evals.col*`, `evals.passRate`, `evals.legend*`, `evals.run*`, `evals.space*`, `evals.pickTest`, `action.*`, `unit.rub`, `unit.min`, `unit.credits`, `app.copy`, `app.copied`.
