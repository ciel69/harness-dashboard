# Implementation Plan: board-number-rule

Mode: stabilize

_Tests: mvp

## Overview

Одна задача, одна волна. Задача проходит по закрытому перечню точек отображения чисел, ставит каждой роду величин свою функцию `format.ts`, сводит таблицу точек с кодом и записывает правило в раздел 4 `docs/frontend.md`. Данные, блоки, запросы и сам `format.ts` не меняются.

## Tasks

- [x] 1. Числа на борде: таблица точек, форматтер по роду величины, правило в документации
  - Файлы: `web/src/pages/overview/OverviewPage.vue`, `web/src/pages/overview/OverviewPage.test.ts`, `web/src/pages/money/MoneyPage.vue`, `web/src/pages/money/MoneyPage.test.ts`, `web/src/pages/projects/ProjectsPage.vue`, `web/src/pages/projects/ProjectsPage.test.ts`, `web/src/pages/tasks/TasksPage.vue`, `web/src/pages/tasks/TasksPage.test.ts`, `web/src/pages/evals/EvalsPage.vue`, `web/src/pages/evals/EvalsPage.test.ts`, `web/src/pages/review/ReviewPage.vue`, `web/src/pages/review/ReviewPage.test.ts`, `web/src/pages/rules/RulesPage.vue`, `web/src/pages/rules/RulesPage.test.ts`, `web/src/pages/session/SessionPage.vue`, `web/src/pages/session/SessionPage.test.ts`, `web/src/widgets/overview-charts/SpendChart.vue`, `web/src/widgets/overview-charts/EfficiencyTrend.vue`, `web/src/widgets/overview-charts/MergedFixChart.vue`, `web/src/widgets/overview-charts/ViolationsChart.vue`, `web/src/widgets/overview-charts/ActivityHeatmap.vue`, `web/src/widgets/overview-charts/model/spend.ts`, `web/src/widgets/overview-charts/model/spend.test.ts`, `web/src/widgets/overview-charts/model/efficiency-trend.ts`, `web/src/widgets/overview-charts/model/efficiency-trend.test.ts`, `web/src/widgets/overview-charts/model/merged-fix.ts`, `web/src/widgets/overview-charts/model/merged-fix.test.ts`, `web/src/widgets/overview-charts/model/violations.ts`, `web/src/widgets/overview-charts/model/violations.test.ts`, `web/src/widgets/overview-charts/model/activity.ts`, `web/src/widgets/overview-charts/model/activity.test.ts`, `web/src/widgets/money-charts/CostChart.vue`, `web/src/widgets/money-charts/ProjectChart.vue`, `web/src/widgets/money-charts/model/cost.ts`, `web/src/widgets/money-charts/model/cost.test.ts`, `web/src/widgets/money-charts/model/project.ts`, `web/src/widgets/money-charts/model/project.test.ts`, `web/src/widgets/otel-sessions/OtelSessions.vue`, `web/src/widgets/otel-sessions/OtelSessions.test.ts`, `web/src/widgets/otel-sessions/model/totals.ts`, `web/src/widgets/otel-tokens/OtelTokens.vue`, `web/src/widgets/otel-tokens/OtelTokens.test.ts`, `web/src/widgets/otel-tokens/model/rows.ts`, `web/src/widgets/otel-tool-latency/OtelToolLatency.vue`, `web/src/widgets/otel-tool-latency/OtelToolLatency.test.ts`, `web/src/widgets/otel-tool-latency/model/to-option.ts`, `web/src/widgets/otel-tool-latency/model/to-ranking.ts`, `web/src/widgets/otel-tool-latency/model/window-value.ts`, `web/src/widgets/otel-ttft/OtelTtft.vue`, `web/src/widgets/otel-ttft/OtelTtft.test.ts`, `web/src/widgets/otel-retries/OtelRetries.vue`, `web/src/widgets/otel-retries/OtelRetries.test.ts`, `web/src/widgets/otel-cost/OtelCost.vue`, `web/src/widgets/otel-cost/OtelCost.test.ts`, `web/src/widgets/otel-cost/model/to-option.ts`, `web/src/widgets/otel-session-list/OtelSessionList.vue`, `web/src/widgets/otel-session-list/OtelSessionList.test.ts`, `web/src/widgets/otel-session-list/model/rows.ts`, `web/src/widgets/task-panel/TaskPanel.vue`, `web/src/widgets/task-panel/TaskPanel.test.ts`, `web/src/widgets/task-panel/model/scroll-lock.ts`, `docs/frontend.md`.
  - Шаг 0. **Не трогать `web/src/pages/money/MoneyPage.vue:1061`** (`tokensTitle: exactNum(tokens)`): `.opencode/specs/redesign-money/tasks.md:78` замораживает эту строку, и это единственный производственный вызов `exactNum` в коде. Прочие вхождения `exactNum` — определение (`format.ts:206`), реэкспорт (`shared/lib/index.ts:15`) и два теста (`format.test.ts:107,194`); новых не заводится (R2.5, R3.3).
  - Шаг 1. **Построить таблицу точек** (R3.1): обход перечня из `design.md` — страницы, виджеты, модели опций. Строка на каждую точку: файл, место (маркер/селектор/ключ), род величины, функция. Поиск — только наводка (D-4): `rg -n "\{\{[^}]*\}\}"` по перечню, каждое совпадение либо попадает в таблицу, либо объясняется как строка-строитель (R1.2). Точка в файле вне перечня — вопрос кондуктору, файл не правится (R1.3).
  - Шаг 2. **Форматтер по роду величины** (R2.1–R2.7, D-1): счётчики → `int`; крупные величины с единицей → `compactNum`; рубли → `money` / `moneyCell` / `moneyExact` (**подмена `moneyCell` на `compactNum` запрещена**); дробные измерения → `num(value, digits)`; прочерк → `DASH`; измеренный ноль печатается нулём. `exactNum` остаётся ровно в одном месте — `MoneyPage.vue:1061`, замороженном `redesign-money`, — и новых вызовов не получает (шаг 0). `web/src/shared/lib/format.ts` не правится.
  - Шаг 2a. **Денежная ось** (R2.7): `web/src/widgets/otel-cost/model/to-option.ts:221-225` — `yAxis` типа `value` без `formatter`, то есть сырой float (`0.0045`, точка вместо запятой). Поставить `formatter` по образцу соседней панели `otel-tool-latency/model/to-option.ts:178` (`int(value)` + единица), выбрав функцию по роду величины оси (деньги — денежная тройка). Ось TTFT (`OtelTtft.vue:207-211`) форматируется там же, где собирается опция, — в самом `.vue`, потому что каталога `model/` у этого виджета нет.
  - Шаг 3. Сырые подстановки заменить по таблице: `{{ item.minutes }}` и `{{ item.credits }}` в `EvalsPage.vue:143-144`, `{{ stat.value }}` и `{{ item.count }}` в `ReviewPage.vue:65,78`, `{{ propose.length }}` там же и прочие точки таблицы. Строки-строители (`totalText`, `valueLabel`, `countLine`, `rubUnit` и подобные) не трогаются — они уже отформатированы (R1.2).
  - Шаг 4. Оси, подписи серий и `tooltip` (R2.7): форматирование ставится там, где рождается строка опции — в `model/*.ts`, если опция собирается в модели, и в `.vue`, если опция собирается в компоненте (`otel-ttft`). `echarts` опция принимает готовые строки и ничего не форматирует сама.
  - Шаг 5. Тесты (R2.4, D-6): на каждую затронутую страницу и виджет — утверждение **строки форматтера** с его разделителем (`U+00A0` у семи функций, `U+2009` только у `exactNum`), включая текст подсказки и подпись оси там, где они затронуты. Число в утверждении не фигурирует. Отдельно утверждаются два случая из таблицы ошибок: измеренный `0` печатается нулём, а неразбираемая строка без признака строителя печатается как есть, а не прочерком.
  - Шаг 6. Свести таблицу с кодом (R3.1): у каждой строки тест или пометка «проверено тестом страницы X»; строк, которых в коде нет, не остаётся; не вошедшее в перечень называется в отчёте как не затронутое.
  - Шаг 7. `docs/frontend.md`, **раздел 4** (R4.1, R4.2): правило одной фразой, таблица восьми функций с родами величин (из `design.md`, D-1), запрет трёх вещей — сырой подстановки, повторного форматирования собранной строки, чужой функции для рода (пример: `compactNum` для рублей); ссылка на `web/src/shared/lib/format.ts`. Другие разделы не трогаются.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0 (R3.3).
  - Не делать: правку `web/src/shared/lib/format.ts`; правку `web/src/widgets/otel-coverage/**` и `web/src/pages/observability/**` (это `coverage-panel-surface`); правку `harness/**`, `ops/**`, `scripts/**`; переименование строк-строителей, чтобы «догнать поиск до нуля» (D-4); новые функции форматтера; страницы и виджеты вне перечня (Non-Goal 5).
  - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4, 4.1, 4.2_
  - _Type: ui_
  - _Tests: mvp_

- [x] 2. Остаточные сырые числа: счётчики строки решений и ставка прохождения
  - Файлы: `web/src/pages/review/ReviewPage.vue`, `web/src/pages/review/ReviewPage.test.ts`, `web/src/pages/rules/RulesPage.vue`, `web/src/pages/rules/RulesPage.test.ts`, `web/src/pages/evals/EvalsPage.vue`, `web/src/pages/evals/EvalsPage.test.ts`
  - Откуда задача: converge по волне 0 (задача 1 влита `edc637d`) нашёл две точки, где число всё ещё доходит до разметки без форматтера; обе — в файлах перечня R1.3, обе проверяются без запуска игры.
  - Шаг 1. **Счётчики строки решений (R1.1, D-1).** `ReviewPage.vue:367-368,372` и `RulesPage.vue:285-292,312-315` печатают `before`, `after`, `tasks_after` через `String(<число>)`; значения выходят в разметку в `ReviewPage.vue:103,105` и `RulesPage.vue:73,74`. Заменить на `int(...)`; `null`/`undefined` — `DASH`; строку без признака строителя, которая не разбирается в число (`"n/a"`), печатать как есть и назвать в отчёте (таблица ошибок `design.md`). Артефакт подтверждает, что это числа: `harness-review-*.json` → `decide[].before|after|tasks_after` — JSON numbers. Проверяемый случай: счётчик из четырёх знаков печатается с группировкой (`10 154`, не `10154`).
  - Шаг 2. **Ставка прохождения (R1.1, R2.4).** `EvalsPage.vue:75` передаёт `rate: number` (объявление `:433`, сборка `:530`) прямо в `t("evals.passRate", { n: column.rate })`. Род величины — проценты, брать `num(column.rate, 0)`.
  - Шаг 3. Тесты (R2.4, D-6): на каждую из трёх страниц утвердить строку форматтера с разделителем `U+00A0` — четырёхзначный счётчик с группировкой, `DASH` для отсутствующего значения, ставка через `num`.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0.
  - Не делать: правку `web/src/shared/lib/format.ts`; правку страниц и виджетов вне списка «Файлы»; переименование строк-строителей (`*Text`, `*Label`, …), чтобы «догнать поиск до нуля» (D-4); правку `exactNum` и `MoneyPage.vue:1061`.
  - _Requirements: 1.1, 1.2, 2.1, 2.4, 3.2_
  - _Type: ui_
  - _Tests: mvp_

- [x] 3. Хвост волны 2: счётчики внутри предложений, деньги строки «Стоимость» и два недостающих теста
  - Файлы: `web/src/pages/rules/RulesPage.vue`, `web/src/pages/rules/RulesPage.test.ts`, `web/src/pages/evals/EvalsPage.vue`, `web/src/pages/evals/EvalsPage.test.ts`, `web/src/widgets/otel-session-list/OtelSessionList.vue`, `web/src/widgets/otel-session-list/OtelSessionList.test.ts`, `web/src/widgets/otel-ttft/OtelTtft.vue`, `web/src/widgets/otel-ttft/OtelTtft.test.ts`
  - Откуда задача: converge по волне 1 (ручной прогон, 01.12.2026) нашёл пять чисел, которые доходят до разметки без форматтера, одну подмену рода величины и два теста, которых требует шаг 3 задачи 2, но которых в базе нет. Все файлы — из перечня R1.3.
  - Шаг 1. **Счётчик внутри предложения (R1.1, D-2).** `RulesPage.vue:259` — `t("rules.count", { n: rules.value.length, by })`, где `by` собран как `${byStatus[key]}` (`:254-256`), и `EvalsPage.vue:159` — `t("evals.runMeta", { runs: runCount })` (`runCount` — число, `:390`). Образец правильного вызова — `web/src/widgets/specs-in-flight/model/cards.ts:553,566`: аргумент форматируется **до** `t(...)`. Заменить на `int(...)`; сами каталоги (`legacy.*.json`) не трогаются.
  - Шаг 2. **Счётчики в подписях виджетов (R1.1).** `OtelSessionList.vue:96` — `t("obs.sessions.listCaption", { rows: rows.length, total })` (`total` — число, `:173`); `OtelTtft.vue:52` — `n: ttftMeasured.sample.kept`. Оба — `int(...)` на месте вызова, тексты каталогов не меняются.
  - Шаг 3. **Деньги строки «Стоимость» (R2.3).** `RulesPage.vue:325` печатает рубли как `${num(rule.costPerTaskMin, 2)} ${t("unit.rub")}` — это не денежная тройка: при 0,43 ₽ выходит «0,43 ₽» вместо «0,430 ₽». Заменить на `money(rule.costPerTaskMin)`; `DASH` для `null` остаётся.
  - Шаг 4. **Два недостающих теста (R2.4, D-6, шаг 3 задачи 2).** В `RulesPage.test.ts` нет утверждения четырёхзначного счётчика с группировкой (`10 154`, не `10154`), в `EvalsPage.test.ts` ставка утверждена только как `100% pass` (`:170`). Добавить по одному утверждению строки форматтера на страницу. Готовая реализация обоих тестов уже лежит на ветке `architect/bnr-3` (`f04001f`) — читать как образец, **не** мержить и не черри-пикать.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0.
  - Не делать: правку `web/src/shared/lib/format.ts`; правку `MoneyPage.vue:1061` и `exactNum`; правку страниц и виджетов вне списка «Файлы»; правку каталогов i18n; переименование строк-строителей.
  - _Requirements: 1.1, 1.2, 2.1, 2.3, 2.4_
  - _Type: ui_
  - _Tests: mvp_

- [x] 4. Дозакрыть остаток волны 2: тесты `ReviewPage` на регрессии, подсказка денежной оси `otel-cost`, сумма матрицы `EvalsPage` и строка `RulesPage` без признака строителя
  - Файлы: `web/src/pages/review/ReviewPage.vue`, `web/src/pages/review/ReviewPage.test.ts`, `web/src/pages/evals/EvalsPage.vue`, `web/src/pages/evals/EvalsPage.test.ts`, `web/src/pages/rules/RulesPage.vue`, `web/src/pages/rules/RulesPage.test.ts`, `web/src/widgets/otel-cost/model/to-option.ts`, `web/src/widgets/otel-cost/OtelCost.test.ts`
  - Откуда задача: `converge` по этой спеке вернул `GAPS 5` (2026-12-02) — четыре расхождения и заведомо неверные пометки `[x]`/`[~]` в задачах 1–3 по тем же файлам.
  - Шаг 1. **Регрессии `ReviewPage` (R3.1, таблица точек).** Утвердить `num(item.minutes, 1)` и `moneyCell(item.credits)` из `ReviewPage.vue:419-420` владельческим утверждением формата (`"30\u00a0мин"`-форма и `"0\u00a0500"` без единицы) — либо через тест страницы, если строки связаны с DOM после `:655-662`, либо, если строки мертвы, вынести их из таблицы и назвать в отчёте. Число в утверждении не фигурирует.
  - Шаг 2. **Подсказка денежной оси `otel-cost` (R2.7).** `OtelCost.test.ts:319-326` дополнить утверждением строки подсказки/серии — `moneyCell`, `U+00A0`; при отсутствии `formatter` у серии поставить его рядом с `axisLabel.formatter` (`to-option.ts:226`).
  - Шаг 3. **Сумма матрицы `EvalsPage` (R2.3).** Устранить дубль единицы `₽`: либо `moneyCell` в `:520` и единственная единица в разметке `:144`, либо `money` без `<small>`; тест на ожидаемую сумму (`1\u00a0234,56 ₽`, а не `… ₽ ₽`); обновить строку таблицы `design.md:100`.
  - Шаг 4. **Строка `RulesPage` (таблица ошибок `design.md:122`).** `RulesPage.vue:263` (`by` из `:254-256`) — либо `int(...)`, если значение — число, либо тест «неразбираемая строка печатается как есть, а не `DASH`»; `EvalsPage.vue:75` (`column.rate`) — `num(column.rate, 0)` и тест формата, если он ещё не введён в базе.
  - Проверки: `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — код 0.
  - Не делать: правку `web/src/shared/lib/format.ts`; правку `MoneyPage.vue:1061` и `exactNum`; правку `web/src/widgets/specs-in-flight/**` (вопрос архитектору в Notes); правку страниц и виджетов вне списка «Файлы».
  - _Requirements: 1.1, 2.3, 2.7, 3.1_
  - _Type: ui_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["coverage-panel-surface", "agents-live", "sif-cards"] },
    { "id": 1, "tasks": ["2"], "dependsOn": [] },
    { "id": 2, "tasks": ["3"], "dependsOn": [] },
    { "id": 3, "tasks": ["4"], "dependsOn": [] }
  ]
}
```

`dependsOn` называет спеки, а не волны этого файла, и все три ребра — по файлам: `coverage-panel-surface` правит `docs/frontend.md` там, где описывает панель «Покрытие», и её результат берётся образцом; `agents-live` (её задача 3) пишет в тот же `docs/frontend.md` страницу агентов и правило чисел; `sif-cards` правит `web/src/pages/tasks/TasksPage.vue` и его тест, которые входят в перечень этой спеки. Параллельно ни с одной из трёх эта задача идти не может.

## Notes

- **Опубликовано на домашней ветке `work/specs`.** Текст влит туда 30.11.2026, отдельного PR у текста нет.
- **База задач — `work/specs`.** Ворктри режется от головы `work/specs`; `feature/`-ветка не заводится. Задача стартует только после мержа всех трёх спек из `dependsOn`.
- **Порядок ревью: `coverage-panel-surface` → `agents-live` → `sif-cards` → `board-number-rule`.** Эта спека последняя в цепочке `board-readability`: она применяет правило ко всей борде, когда панель и страницы уже устоялись.
- **Один PR на всю пачку.** Две спеки вырезаны из `board-readability` (владелец остановил её текст после первого раунда гейта), ревью и мерж идут одной пачкой.
- **Перечень закрыт, и это условие, а не пожелание.** Точка в файле вне перечня — вопрос кондуктору; тихая правка «по пути» делает граф перекрытий ложью (R1.3, Non-Goal 5).
- **Вопрос архитектору (открыт, 01.12.2026).** `docs/frontend.md:194,209` утверждает, что `exactNum` живёт в одном месте (`MoneyPage.vue:1061`), но `web/src/widgets/specs-in-flight/model/cards.ts:183,420-424,543,553,566` печатает им счётчики (разделитель `U+2009`). Это файл спеки `sif-cards`, а не этой; правка чужого перечня — Non-Goal 5, ослабление правила в документе — противоречило бы R2.5. Решение за архитектором: либо `sif-cards` переводит счётчики на `int`, либо документ называет `specs-in-flight` вторым законным местом. Задача 3 этого не касается.
- **`exactNum` не становится нормой.** Пять его существующих мест остаются; новый код берёт `int`, потому что разделитель `exactNum` (`U+2009`) заморожен под побайтное сравнение и отличается от разделителя остальных функций (D-1).
