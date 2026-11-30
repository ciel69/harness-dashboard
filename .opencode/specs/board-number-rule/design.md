# Design: board-number-rule

## Overview

Числа на борде печатаются двумя способами одновременно: часть точек проходит через `web/src/shared/lib/format.ts`, часть подставляется сырой. Владелец сформулировал требование 30.11.2026 как приказ: `52 543`, не `52543`. Эта спека делает правило проверяемым на всём слое отображения и записывает его так, чтобы следующая страница его унаследовала.

| Что | Где | Почему так |
|---|---|---|
| одно правило чисел | `web/src/pages/**`, `web/src/widgets/**` | восемь функций уже есть, но какая для чего — нигде не сказано |
| таблица восьми функций | `docs/frontend.md` §4 | автор новой панели читает закон о числах именно там |
| закрытый перечень точек | `design.md` + файлы задачи | критерий «каждое число» иначе противоречит честному «не всё успели» |

Требования: `.opencode/specs/board-number-rule/requirements.md` (R1–R4).

## Решения

**D-1. Функция выбирается по роду величины, и на каждый род — одна.** Файл держит восемь функций с разной семантикой, и «форматтер» без уточнения — это не правило, а пожелание. Распределение:

| Род величины | Функция | Что печатает | Разделитель |
|---|---|---|---|
| счётчик (сессии, вызовы, задачи, клетки) | `int` | целое, `Math.round`, группировка | `U+00A0` |
| крупная величина с единицей (токены, миллионы) | `compactNum` | тыс./млн/млрд, единица через NBSP | `U+00A0` |
| рубли, с единицей | `money` | 2 знака, ниже 1 — 3, единица через NBSP | `U+00A0` |
| рубли в ячейке таблицы, без единицы | `moneyCell` | те же цифры | `U+00A0` |
| рубли детальной панели, 4 знака | `moneyExact` | 4 знака, единица | `U+00A0` |
| дробное измерение (минуты, проценты, латентность) | `num(v, digits)` | фиксированные знаки, запятая | `U+00A0` |
| замороженный побайтный вывод — **одно** место: `MoneyPage.vue:1061` | `exactNum` | целое, группировка | `U+2009` |
| отсутствующее значение | `DASH` | `—` | — |

`exactNum` вынесен в отдельную строку намеренно: он единственный из семи с другим разделителем (`U+2009`, `SEPARATOR` на `format.ts:63`), потому что его вывод заморожен, и **место у него одно** — `tokensTitle` денежной страницы, который `.opencode/specs/redesign-money/tasks.md:78` запрещает менять. Новых вызовов `exactNum` спека не заводит; остальные его вхождения — определение (`format.ts:206`), реэкспорт (`shared/lib/index.ts:15`) и два теста (`format.test.ts:107,194`).

**D-2. «Уже отформатировано» — это про строку, собранную во фронтенде.** Правило из прежней редакции («строка, пришедшая из блока, уже отформатирована её строителем `harness/views/**`») было ложным: в `harness/views/**` форматтера чисел нет ни одного, а `_number` (`views/agents.py:373-377`) отдаёт `float` как есть. Уже отформатированные строки рождаются во фронтенде — `OtelSessions.vue:193-196`, `RulesPage.vue:237` — и опознаются по имени (`*Text`, `*Label`, `*Line`, `*Unit`, `*Title`, `*Caption`). Правило в старой редакции разрешило бы не форматировать любую строку, пришедшую с сервера, то есть ровно тот дефект, ради которого спека написана.

**D-3. Область — перечень, а не «все страницы».** Критерий «каждое число на каждой странице» невыполним и непроверяем, а `Non-Goal`, разрешающий оставить всё, чего нет в таблице, противоречил ему прямо. Поэтому область задаёт перечень точек (ниже), точка вне перечня — вопрос кондуктору, а не тихая правка, и всё не вошедшее называется в отчёте. Это та же дисциплина, что в задачах: точный перечень, а не «около».

**D-4. Поиск — наводка, и шаблон не может быть критерием.** Шаблон `\{\{\s*[A-Za-z_.]*(value|count|total|minutes|rub|credits|p50|p90)[A-Za-z_.]*\s*\}\}` находит и корректные строки (`{{ totalText }}` в `OtelRetries.vue:38`, `{{ valueLabel }}` в `OtelToolLatency.vue:88`, `{{ countLine }}` в `RulesPage.vue:36`, `{{ rubUnit }}` в `MoneyPage.vue:71`), поэтому «ноль совпадений» недостижим, а «догнать до нуля» означало бы переименовать правильно работающий код. Поиск используется, чтобы **построить** таблицу, а приёмка — таблица и тесты.

**D-5. Подсказка и ось форматируются там, где рождается опция.** `echarts`-опция принимает готовые строки, поэтому точка — это место сборки опции: `model/*.ts`, если каталог есть (`otel-tool-latency/model/to-option.ts:178` — образец), и сам `.vue`, если опция собирается в нём (`otel-ttft/OtelTtft.vue:175-213`; каталога `model/` там нет, и создавать его не нужно). Денежная ось `otel-cost/model/to-option.ts:221-225` сегодня без `formatter` — она в перечне как отдельная точка.

**D-6. Режим и тесты.** `Mode: stabilize`, `_Tests: mvp`: тест на каждую затронутую страницу и виджет утверждает строку форматтера с его разделителем, поэтому фикстура не может заморозить негруппированное число.

**D-7. Позиция в графе спек.** Три входящих ребра, все по файлам, а не «по духу»: `coverage-panel-surface` (правит `docs/frontend.md` там, где описывает панель, и берётся образцом), `agents-live` (её задача 3 пишет в `docs/frontend.md` страницу агентов и правило чисел), `sif-cards` (правит `web/src/pages/tasks/TasksPage.vue` и его тест). Параллельно ни с одной из трёх идти не может. Порядок ревью: `coverage-panel-surface` → `agents-live` → `sif-cards` → эта спека.

## Architecture

### Перечень точек (R1.3)

Страницы (`.vue` + `.test.ts` каждой):

```
web/src/pages/overview/OverviewPage.{vue,test.ts}
web/src/pages/money/MoneyPage.{vue,test.ts}
web/src/pages/projects/ProjectsPage.{vue,test.ts}
web/src/pages/tasks/TasksPage.{vue,test.ts}
web/src/pages/evals/EvalsPage.{vue,test.ts}
web/src/pages/review/ReviewPage.{vue,test.ts}
web/src/pages/rules/RulesPage.{vue,test.ts}
web/src/pages/session/SessionPage.{vue,test.ts}
```

Виджеты (`.vue` + `.test.ts`, плюс каждая модель опций и её тест — там живут оси и подсказки):

```
web/src/widgets/overview-charts/{SpendChart,EfficiencyTrend,MergedFixChart,ViolationsChart,ActivityHeatmap}.vue
web/src/widgets/overview-charts/model/{spend,efficiency-trend,merged-fix,violations,activity}.ts
web/src/widgets/overview-charts/model/{spend,efficiency-trend,merged-fix,violations,activity}.test.ts
web/src/widgets/money-charts/{CostChart,ProjectChart}.vue
web/src/widgets/money-charts/model/{cost,project}.ts
web/src/widgets/money-charts/model/{cost,project}.test.ts
web/src/widgets/otel-sessions/OtelSessions.{vue,test.ts}
web/src/widgets/otel-sessions/model/totals.ts
web/src/widgets/otel-tokens/OtelTokens.{vue,test.ts}
web/src/widgets/otel-tokens/model/rows.ts
web/src/widgets/otel-tool-latency/OtelToolLatency.{vue,test.ts}
web/src/widgets/otel-tool-latency/model/{to-option,to-ranking,window-value}.ts
web/src/widgets/otel-ttft/OtelTtft.{vue,test.ts}
web/src/widgets/otel-retries/OtelRetries.{vue,test.ts}
web/src/widgets/otel-cost/OtelCost.{vue,test.ts}
web/src/widgets/otel-cost/model/to-option.ts
web/src/widgets/otel-session-list/OtelSessionList.{vue,test.ts}
web/src/widgets/otel-session-list/model/rows.ts
web/src/widgets/task-panel/TaskPanel.{vue,test.ts}
web/src/widgets/task-panel/model/scroll-lock.ts
```

Про `otel-cost/model/to-option.ts` отдельно: это и есть сегодняшняя сырая денежная ось — `yAxis` типа `value` без `formatter` (`:221-225`), то есть `0.0045` с точкой и без группировки. Образец, как надо, уже рядом: `otel-tool-latency/model/to-option.ts:178` (`int(value)` + единица). Про `otel-ttft`: каталога `model/` там нет, опция собирается внутри `OtelTtft.vue:175-213`, поэтому её ось форматируется в компоненте.

Документация: `docs/frontend.md` (раздел 4).

Вне перечня и не трогаются этой спекой: `web/src/widgets/otel-coverage/**` (её числа и поверхность закрывает `coverage-panel-surface`), `web/src/pages/observability/**` (там числа печатает панель «Покрытие»), новые страницы агентов и задач — если обход найдёт в них точку, это вопрос кондуктору (R1.3).

### Таблица точек (предмет приёмки задачи)

Таблица строится обходом перечня и живёт в отчёте задачи и в этом разделе:

```
| файл | место (маркер / селектор / ключ) | род величины | функция |
|---|---|---|---|
| web/src/pages/evals/EvalsPage.vue | `<td class="num">{{ item.minutes }}` (:143) | дробное | num(v, 1) |
| web/src/pages/evals/EvalsPage.vue | `{{ item.credits }}` (:144) | рубли | moneyCell |
| web/src/pages/review/ReviewPage.vue | `{{ stat.value }}` (:65) | зависит от `stat.label` | по роду метки: `int` / `num` / `money` |
| …(по строке на каждую найденную точку)… | | | |
```

Строка «зависит от метки» — законная: `stats` собираются в модели страницы, и род величины там известен по `label`; если он не выводится, точка печатает `int` и это записывается в отчёт.

### Как читается правило

```
число из блока/стора ──► форматтер по роду (D-1) ──► строка ──► разметка | ось | tooltip
строка-строитель (*Text, *Label, *Line, *Unit, *Title, *Caption) ──► как есть
отсутствующее значение ──► DASH форматтера, не 0 и не пустая строка
```

## Error handling

| Ситуация | Поведение |
|---|---|
| значение `null`/`undefined` | `DASH`, не `0`, не `undefined`, не пустая строка |
| **измеренный** `0` | печатается `0`: отсутствие данных и ноль — разные утверждения (`docs/frontend.md:97-98`) |
| значение пришло строкой-строителем (`*Text` и т.п.) | печатается как есть; повторное форматирование запрещено (D-2) |
| значение пришло строкой без признака строителя и не разбирается в число | печатается **как есть** и называется в отчёте: реальное значение не подменяется прочерком. `DASH` остаётся для `null`/`undefined`/`NaN` |
| род величины не выводится из метки | `int` как безопасный счётчик, решение записывается в отчёт и в таблицу |
| обход нашёл точку в файле вне перечня | вопрос кондуктору; файл не правится (R1.3) |
| `moneyCell` заменён на `compactNum` при правке | REQUEST CHANGES: это другое число на экране (R2.3) |

## Testing strategy

| Поведение | Владеющее свидетельство |
|---|---|
| каждая затронутая страница печатает строки форматтера своей величины | тест этой страницы (по одному на страницу) |
| каждый затронутый виджет — то же, включая подсказку и ось | тест этого виджета и его модели опций |
| рубли печатаются денежной тройкой, а не `compactNum` | тест денежной страницы и `money-charts` |
| прочерк вместо отсутствующего значения и `0` как `0` | тест страницы, где есть и пропуск, и измеренный ноль |
| неразбираемая строка печатается как есть | тест точки, где значение приходит строкой без признака строителя |
| таблица точек сходится с кодом | отчёт задачи + этот раздел |
| сборка | `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` |

Команды приёмки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build`.
