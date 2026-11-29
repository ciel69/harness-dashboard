# Implementation Plan: redesign-tasks

Mode: строгая последовательность · Tests: mvp у каждой задачи · Tier T2

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2"], "dependsOn": []},
  {"id": 1, "tasks": ["3", "4"], "dependsOn": [0]},
  {"id": 2, "tasks": ["5"], "dependsOn": [1]},
  {"id": 3, "tasks": ["6"], "dependsOn": [2]}
 ],
 "after": {"4": ["3"]}
}

План перестраивает `web/src/pages/tasks/TasksPage.vue` и `web/src/widgets/task-panel/TaskPanel.vue` по `requirements.md` (R6.1–R6.7) и `design.md`: одна прокрутка, фильтры за кнопкой, текстовый маркер нарушения, деталь с якорями `data-field`, пустота по таблице секций. `tasks.rows`, `ledger`, `entities/task` и сервер не меняются (Non-Goal 2).

Зависимости внешние: `redesign-foundation` (`Chip`, `EmptyState`, `BlockError`, `store.blockError`, токены) и `redesign-format` (`int`, `compactNum`, `DASH`). Обе спеки влиты (`5de45c9`, `dbb030a`). От `redesign-money` эта спека не зависит.

**Факт по базе `8c6207d` (`fact`: `Get-ChildItem web/src/shared/ui -Recurse -File`).** Из оболочки foundation в коде есть `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart`, навигация. Компонентов `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` нет. Эта спека **не заводит новых shared-компонентов**: страница остаётся на классах, которые у неё уже есть, — `panel`, `panel-head`, `head-right`, `muted`, `seg`, `filters`, `field`, `reset`, `table-wrap`, `empty-cell`, `caption`, `btn`. Именно на них стоят селекторы существующих тестов (`.head-right .muted`, `.seg button`, `.filters .reset`, `#f-q`, `#f-outcome`, `.empty-cell`, `.panel-head h2`). Из компонентов оболочки используются `Chip` (маркер нарушения), `EmptyState` и `BlockError` (пустота и отказ). Классы `.tasks__header`, `.tasks__count`, `.tasks__density`, `.tasks__filters*`, `.tasks__table`, `Segmented`, `TableShell` из `design.md` не создаются: они были бы вторым именем для того, что уже есть.

**Волна 0 — две независимые правки.** Задача 1 — `TaskPanel` (корень `data-task-panel`, пара `data-field`, перенос `exactNum → int`); файлы `widgets/task-panel/*`. Задача 2 — одна прокрутка таблицы реестра; файл `TasksPage.vue`. Файлы разные, поэтому задачи параллельны.

**Волна 1 — фильтры и маркер.** Задача 3 — фильтры за кнопкой, `data-tasks-filters`, `aria-disabled`. Задача 4 — маркер нарушения чипом. Оба в `TasksPage.vue`, поэтому `after`: 4 после 3.

**Волна 2 — пустота и неизвестный ключ.** Задача 5 — «Реестр» и «Деталь» по таблице состояний, счётчик `DASH`, `tasks.unknownKey`.

**Волна 3 — приёмка.** Задача 6 — сплошной прогон, снимки на 1440 и 390 px, чек-лист по таблице состояний.

### Как таблица состояний ложится на задачи

Таблица «Пустота и отказ по секциям» из `requirements.md` — четыре клетки на секцию (блок не пришёл · кадр `error` · ноль строк · ровно одна строка). Каждая клетка принадлежит ровно одной задаче; задача называет свои клетки в строке «Состояния».

| Секция | Задача | Клетки |
|---|---|---|
| «Реестр» | 5 | не пришёл, `error`; ноль строк и одна строка — существующее поведение, его держат `TasksPage.test.ts:251-266` и `:163-187`, задача 5 их не меняет |
| «Фильтры» | 3 | не пришёл, `error` (две других клетки — «не применимо») |
| Строка «специфика нарушений» (маркер) | 4 | все четыре |
| Деталь `#/tasks/:key` | 1 · 5 | задача 1 — «одна строка» (панель открыта, `[data-task-panel]`); задача 5 — не пришёл, `error`, неизвестный ключ (ноль строк — «не применимо») |

### Решения, которые план фиксирует, чтобы исполнитель их не придумывал

- **R6.1 уже выполнен в CSS, остаётся доказать и довести.** `fact`: `rg "max-height|66vh" web/src/app web/src/pages/tasks` находит `max-height` только в комментарии `tables.css:6`; правила `.table-wrap` (`tables.css:10`) без `max-height`. Ссылка требования «`tables.css:3`» устарела: foundation (`5de45c9`) правило уже убрала. Но `fact`: `tables.css:10` держит `overflow: auto`, а `tables.css:13-16` — `thead th { position: sticky; top: var(--top-bar-h) }`. `inference`: обёртка с `overflow: auto` становится контейнером прокрутки для `sticky`, а по вертикали она не прокручивается, поэтому шапка прилипает к ней, а не к окну, и на странице не залипает. Решение (метка `assumption`, проверяется снимком в задаче 6, в jsdom раскладки нет): на странице задач обёртка получает класс `tasks-table-wrap` с `overflow: visible` в режиме «Кратко» (6 колонок помещаются), а в режиме «Все поля» (23 колонки) — `overflow-x: auto`, и шапка в нём не залипает (горизонтальная прокрутка нужна, D-13 требует одну **вертикальную**). Файл `tables.css` **не правится**: он общий для всех страниц. `top` остаётся `var(--top-bar-h)`: строка `design.md` «`thead` получает `top: 0`» расходится с кодом (шапка приложения `sticky`, 64 px, `tokens.css:110`), побеждает код. Значение `top: 64px` «только в режиме без шапки» из `design.md` не вводится.
- **Хуки.** `data-task-panel` свободен (`rg -F "data-task-panel" web/src` — 0). `data-field` уже стоит на ячейках матрицы `OtelCoverage.vue:58` (рядом `data-runtime`) — это страница наблюдаемости, она не монтируется вместе с `TaskPanel`; хук остаётся с тем именем, которое назвало требование (R6.6), а тесты задачи ищут его только внутри `[data-task-panel]`. `data-key` на строке таблицы: в коде он есть только в селекторе `tbody tr[data-key] { cursor: pointer }` (`tables.css:44`) и ни одним компонентом не выставляется — свободен, задача 4 его выставляет, правило курсора начинает работать. `data-tasks-filters`, `data-tasks-empty`, `data-unknown-key`, `data-density`, `tasks-table-wrap`, `filters-more`, `warn-badge`, `kv-row` — `rg -F` по `web/src` даёт 0.
- **Класс пары в детали — `kv-row`, а не `task-panel__kv`.** Метка и значение остаются `div.k` и `div.v` (правила `.task-panel .kv .v.viol` / `.missing` и тест `TaskPanel.test.ts:97` с `classes()` на `.v` живут на них); пара получает обёртку `div.kv-row[data-field="<key>"]`. Классы `task-panel__kv` / `task-panel__k` / `task-panel__v` из `design.md` не вводятся.
- **Каталог.** Новые ключи пишутся в каталог слайса страницы — `web/src/pages/tasks/i18n/ru.json` и `en.json`, не в `legacy.*.json`. `fact`: `app/i18n-register.ts` регистрирует файлы в порядке пути (`../pages/…` < `../shared/…` < `../widgets/…`), позднее значение побеждает — ключ, объявленный и в `legacy`, и в слайсе, молча выигрывает у `legacy`; поэтому ни один ключ не объявляется дважды. Паритет ru/en держит `web/tests/i18n-parity.test.ts`.
- **Четыре новых ключа, а не три.** `requirements.md` называет три (`tasks.blockMissing`, `tasks.blockError`, `tasks.unknownKey`). Кнопке «Фильтры» (`design.md`, «Область 2») нужна подпись, а такого ключа в каталогах нет (`rg '"filter\.' web/src/shared/i18n/legacy.ru.json` — только `all/mode/outcome/repo/reset/runtime/search/searchHint/spec/workMax/workMin`). Четвёртый ключ — `tasks.filters` (ru «Фильтры», en «Filters»). Строка «Новые ключи — три» в `requirements.md` приводится в соответствие `architect`, не исполнителем.
- **`tasks.blockError`: одно место печати.** Предложение `tasks.blockError` («Задачи не отдали данные: {code}») печатается внутри `BlockError` под пустотой реестра; на фильтрах и на панели код идёт только атрибутом `data-block-error`.
- **Устаревшие цветовые классы вне объёма.** `fact`: в `app/styles/*.css` нет правил `.chip-red`, `.chip-green`, `.chip-blue`, `.chip-neutral`, `.chip-yellow` (оттенки заданы только `.chip[data-tone]`, `status.css:19-48`), а `TasksPage.vue` и `TaskPanel.vue` по-прежнему печатают `class="chip chip-<status>"` для итога, вердикта, `claim`-флагов и чипов панели. Эта спека их не переписывает (тесты `TasksPage.test.ts:268-280`, `TaskPanel.test.ts:157` держат `.chip-green` / `.chip-red`); только маркер нарушения (R6.3) строится на `Chip`. Остальное — отдельная находка для `architect`.
- **Пагинации, группировки и виртуализации нет** (D-13, Non-Goal 1). `moneyExact` на `TaskPanel.vue:181` остаётся: это видимый текст рублёвых полей, а не `title`, и R6.7 называет только `exactNum` (`:186`); строка требования «`title`-вызовы `moneyExact`» неточна, `architect` приводит её в соответствие.

Правила для исполнителей: Docker, `orca-orch`, самопроверка и самогейт запрещены; числа и формат ячеек (`tasks.count`, `priceCell`, `compactNum`) не меняются — форматтерами владеет `redesign-format`.

## Tasks

- [ ] 1. `TaskPanel`: корень `data-task-panel`, пара `data-field`, `exactNum → int`
  - Файлы: `web/src/widgets/task-panel/TaskPanel.vue` (корень `:19`, разметка пар `:54-64`, импорт `:75`, токены `:186`, блок `<style scoped>` — правила `.task-panel .kv`, `.kv div`, `.kv .k`, `.kv .v`), `web/src/widgets/task-panel/TaskPanel.test.ts` (`:61-66` помощник `valueOf`, `:91`).
  - Что сделать: (а) `<aside class="task-panel" …>` получает `data-task-panel`. (б) Внутри `div.kv` каждая пара `div.k` + `div.v` оборачивается в `div.kv-row` с `:data-field="field.key"`; `div.k` (`title` = ключ поля) и `div.v` (`.missing`, `.viol`, `title`) остаются как есть. Сетка 132 px / 1fr переезжает с `.kv` на `.kv-row`; правило `.task-panel .kv div { padding; border-bottom; font-size }` переписывается на `.kv-row > div`, остальные правила `.k` / `.v` не меняются. (в) `exactNum(value)` на `:186` заменяется на `int(value)`; `exactNum` убирается из импорта `:75` (`rg exactNum web/src/widgets/task-panel` до правки). `moneyExact` на `:181` **не меняется** (см. «Решения»). Новых ключей нет.
  - Контракт: `[data-field="<key>"]` на паре, ключи — те, что читает `valueOf`: `minutesTotal`, `costCoverage`, `tokensIn`, `costRub`; весь список ключей `PANEL_GROUPS` (`:112-120`) получает свой `data-field`; видимый текст токенов — `int(...)` (разряды U+00A0); `title`-подсказки полей не меняются; `exactNum` остаётся в `shared/lib` и не правится.
  - Не трогать: `shared/lib/*`, `pages/tasks/*`, `entities/task/*`.
  - Состояния (деталь): «одна строка» — панель открыта по строке, корень `[data-task-panel]`; пустые клетки таблицы принадлежат задаче 5.
  - Владеющие тесты: `TaskPanel.test.ts:61-66` — `valueOf` переписывается на `wrapper.find('[data-field="' + field + '"] .v')` (порядок меток больше не участвует); `:73-77` (`null`-строка) получает утверждение `[data-task-panel]` отсутствует; **`:91` — эта спека (R6.7)**: ожидание `"1\u2009000"` (U+2009) становится `"1\u00a0000"` (U+00A0), тот же кейс. Негативная проверка: кейс падает, если вернуть `exactNum` (разделитель U+2009 вместо U+00A0). Строки `:89-90`, `:94-98` (`costRub` с `missing` и `title`), `:109` (кредиты) остаются байт-в-байт.
  - Приёмка: `npx vitest run src/widgets/task-panel src/pages/tasks` зелёный (страница монтирует панель — её кейсы `:295-376` проходят без правок); `rg "exactNum" web/src/widgets/task-panel/TaskPanel.vue` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 6.6, 6.7_
  - _Tests: mvp_

- [ ] 2. Одна прокрутка: обёртка таблицы реестра и атрибут плотности
  - Файлы: `web/src/pages/tasks/TasksPage.vue` (обёртка `:105`, `<table>` `:106`, блок `<style scoped>` `:720+`), `web/src/pages/tasks/TasksPage.test.ts`.
  - Что сделать: `<div class="table-wrap">` получает второй класс `tasks-table-wrap`; в `<style scoped>` — `.tasks-table-wrap { overflow: visible; }` и для режима «Все поля» `.tasks-table-wrap[data-density="full"] { overflow-x: auto; }` (атрибут ставится на обёртку и на `<table>` — `:data-density="density"`). Правила `tables.css` не меняются, `top` у `thead th` остаётся `var(--top-bar-h)`. Переключатель плотности остаётся как есть: `div.seg` с двумя `button` (`aria-pressed`), `setDensity` и ключ хранилища `harness.density` не меняются.
  - Контракт: `tables.css` не содержит объявления `max-height`; на `/tasks` обёртка таблицы не имеет inline-`style` с `max-height` и вложенной вертикальной прокрутки; пагинации, группировки и виртуализации нет; число колонок — 6 в «Кратко», 23 в «Все поля» (`TASK_COLUMNS` не меняется).
  - Не трогать: `web/src/app/styles/tables.css` (общий), колонки и ячейки, сортировку.
  - Состояния: не применимо (секция «Реестр» получает свои клетки в задаче 5).
  - Владеющие тесты: `TasksPage.test.ts:204-226` (6 vs 23 `<th>` при переключении колонок) проходит без правок и получает утверждение `table[data-density="full"]` после переключения; новый кейс «одна прокрутка»: обёртка имеет класс `tasks-table-wrap`, `attributes("style")` не содержит `max-height`, а текст `tables.css` (читается как `app/tokens.test.ts:21`) не содержит объявления `/max-height\s*:/`.
  - Приёмка: `npx vitest run src/pages/tasks` зелёный; `rg "max-height\s*:" web/src/app/styles web/src/pages/tasks` — 0 совпадений. Залипание шапки в jsdom не проверяется — снимок в задаче 6.
  - _Type: ui_
  - _Requirements: 6.1_
  - _Tests: mvp_

- [ ] 3. Фильтры за кнопкой: поиск всегда виден, `data-tasks-filters`, `aria-disabled`
  - Файлы: `web/src/pages/tasks/TasksPage.vue` (блок фильтров `:53-103`, `<style scoped>`), `web/src/pages/tasks/i18n/ru.json`, `en.json` (два новых ключа), `web/src/pages/tasks/TasksPage.test.ts`.
  - Что сделать: блок `div.filters` выносится из `<template v-if="hasBoard">` (`:53`) и рисуется всегда; получает `data-tasks-filters`. В нём всегда: поле поиска `#f-q`, кнопка `button.btn.filters-toggle[aria-expanded]` с текстом `tasks.filters` и `Chip` (`status="neutral"`, число в слоте) — число активных полей, кнопка сброса `button.btn.reset` (рисуется, только когда не пусто хоть одно поле, включая поиск). Остальные семь полей (`#f-repo`, `#f-spec`, `#f-outcome`, `#f-mode`, `#f-runtime`, `#f-minMax`, `#f-maxMax`, с прежними `v-if` по значениям `repoValues` и др.) собираются в `div.filters-more` и рисуются **только** при раскрытии (`v-if`); состояние `open` — локальный `ref(false)`. «Активные» — непустые среди этих семи (поиск не считается: он виден всегда). Ключи: `tasks.filters` (ru «Фильтры», en «Filters») и `tasks.blockMissing` (ru «Данные задач ещё не пришли», en «The task ledger has not arrived yet») — оба **в обоих** каталогах слайса, `tasks.blockMissing` здесь печатается в `title`. Класс `filters` и `field` остаются.
  - Контракт: по умолчанию свёрнуто: `#f-q` существует, `.filters-more` отсутствует, `aria-expanded="false"`; фильтры продолжают действовать, пока свёрнуты (значения живут в `filters`); сброс очищает все восемь значений.
  - Состояния (фильтры): блок `tasks.rows` не пришёл → `[data-tasks-filters]` с `aria-disabled="true"`, поиск, кнопка раскрытия и сброса `disabled`, `title` = `tasks.blockMissing`; кадр `error` → то же + `data-block-error="<code>"` на том же контейнере; ноль строк и одна строка — не применимо (фильтры не список).
  - Владеющие тесты: `TasksPage.test.ts:251-266` (`#f-q`, `.filters .reset`, счётчик «0 of 6 rows · 0 with a violation») проходит без правок; `:268-280` (`#f-outcome`) получает клик по `.filters-toggle` перед `setValue`; `:282-293` (blank state: `.panel-head h2`, две `.seg button`, нет `table`) проходит; новые кейсы: свёрнуто по умолчанию и раскрытие; чип активных = числу непустых полей; блок не пришёл → `[data-tasks-filters][aria-disabled="true"]` и `#f-q` с `disabled`; кадр `error` (`store.applyError({type:"error", block:"tasks.rows", code:"…", message:"…"})`) → `data-block-error` с кодом.
  - Приёмка: `npx vitest run src/pages/tasks` зелёный; `rg "\"tasks\.(filters|blockMissing)\"" web/src/pages/tasks/i18n` — ровно 4 совпадения (2 ключа × ru/en); `npx vitest run tests/i18n-parity.test.ts` зелёный.
  - _Type: ui_
  - _Requirements: 6.2_
  - _Tests: mvp_

- [ ] 4. Маркер нарушения: чип с текстом вместо `svg`
  - Файлы: `web/src/pages/tasks/TasksPage.vue` (ячейка «Задача» `:139-153`, строка `<tr>` `:124-132`, правило `.warn-mark` `:798-803`), `web/src/pages/tasks/TasksPage.test.ts` (`:163-187`).
  - Что сделать: `svg.warn-mark` (155 узлов на странице) заменяется на `<Chip status="red" class="warn-badge" role="img" :title="kindsText(row)" :aria-label="kindsText(row)">` из `@/shared/ui/status`; текст в слоте: при одном или двух видах — `kindsText(row)` целиком (через «, », R6.3), при трёх и более — первый вид (`t("kind.<kind>")`) и « +N», где N — число остальных; полный перечень остаётся в `title` и `aria-label`. Неизвестный вид печатается сырым id (`t()` возвращает ключ) — фиксируется R6.3, отдельного теста нет (`shared/i18n/t.test.ts`). Каждому `<tr>` ставится `:data-key="keyOf(row)"`. Правило `.warn-mark` заменяется на `.warn-badge { margin-left: 6px; vertical-align: middle; cursor: help; }`. Фокуса чип не получает.
  - Контракт: у строки без нарушения нет `.warn-badge` и нет `aria-label`; `svg.warn-mark` на странице нет; текст чипа берётся из `kind.<kind>` (ru «работали дольше 30 мин», «продолжили без разбора», «ждали ревью дольше 90 мин», «тесты в эксперименте»); `kindsOf`/`kindsText` (`:470-479`) не меняются.
  - Состояния (маркер): блок не пришёл и `error` → таблицы нет, значит нет и маркеров; ноль строк → счётчик «0 with a violation» остаётся настоящим (`TasksPage.test.ts:260`); одна строка → один чип с подписью. Границы по числу видов: 0, 1, 2, 3.
  - Владеющие тесты: `TasksPage.test.ts:163-187` — селектор `.warn-mark` меняется на `.warn-badge`, утверждение `aria-label` («worked over 30 min, continued without a review») сохраняется, добавляются `title` и текст чипа; новые кейсы: три вида на синтетической строке (копия строки golden с тремя `violationKinds`) — чип печатает первый вид и «+2», `title` и `aria-label` — полный перечень; строка без нарушения — `.warn-badge` отсутствует; `svg.warn-mark` отсутствует; у `tbody tr` есть `data-key`.
  - Приёмка: `npx vitest run src/pages/tasks` зелёный; `rg "warn-mark" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 6.3_
  - _Tests: mvp_

- [ ] 5. «Реестр» и «Деталь»: блок не пришёл, `error`, неизвестный ключ, счётчик
  - Файлы: `web/src/pages/tasks/TasksPage.vue` (шапка `:30-51`, ветка `v-if="hasBoard"` `:53-188`, `selectedRow`/`watch` `:682-709`), `web/src/pages/tasks/i18n/ru.json`, `en.json` (два новых ключа), `web/src/pages/tasks/TasksPage.test.ts`.
  - Что сделать: (а) пока `tasks.rows` не пришёл, на месте таблицы — `<EmptyState kind="loading" for="tasks.rows" data-tasks-empty>` с заголовком `tasks.blockMissing`; при кадре `error` (`store.blockError("tasks.rows")` — тот же источник, что `OverviewPage.vue:249-251`) — `kind="unavailable"` и под ним `BlockError :code` с `tasks.blockError` (ru «Задачи не отдали данные: {code}», en «The ledger did not answer: {code}»); таблица и подпись `tasks.caption` не рисуются. Заголовок панели остаётся, счётчик `.head-right .muted` печатает `DASH` вместо «N of M» (`design.md`, «Ноль строк, одна строка и счётчик»). (б) Неизвестный ключ: когда блок пришёл, `selectedKey !== null` и ни одна строка `ledger` с таким ключом не найдена, под шапкой рисуется `p.tasks-unknown-key[data-unknown-key]` с `tasks.unknownKey` (ru «Задачи {key} нет в ledger», en «No task {key} in the ledger») и кнопка `button.btn` `filter.reset`, которая вызывает существующий `clearSelection()`; панель не открывается (`selectedRow` остаётся `null`), реестр на месте. Ключ, который есть в `ledger`, но скрыт фильтром, — по-прежнему сегодняшнее правило (панель закрывается, адрес очищается, `watch` на `:700-709` не меняется) и сообщения не получает. (в) Ключи `tasks.unknownKey` и `tasks.blockError` — в оба каталога слайса.
  - Контракт: «ноль строк» не меняется: `.empty-cell` с `tasks.empty` и настоящий счётчик «0 of N» (R17.1, исключение); `tasks.blockMissing` печатается один раз — как заголовок `[data-tasks-empty]`; пустого состояния «детали» отдельным элементом нет, оно совпадает с пустотой реестра (панели без строк не бывает).
  - Состояния («Реестр»): блок не пришёл → `[data-tasks-empty]` + `tasks.blockMissing`, счётчик `DASH`; кадр `error` → то же + `BlockError[data-block-error="<code>"]` с `tasks.blockError`; ноль строк → `.empty-cell` `tasks.empty`, «0 of N» остаётся; одна строка → одна обычная строка («1 of 1 rows · K with a violation»). («Деталь»): не пришёл / `error` → панели нет, видно то же `[data-tasks-empty]`; неизвестный ключ → `[data-unknown-key]`, `[data-task-panel]` нет; ноль строк — не применимо; одна строка — панель открыта (задача 1).
  - Владеющие тесты: `TasksPage.test.ts:282-293` (blank state) получает `[data-tasks-empty]` и счётчик `DASH`; `:295-343` (выбор строки, глубокая ссылка, скрытая фильтром строка) без правок; `:377-386` (ru) без правок — блок пришёл; новые кейсы: кадр `error` на `tasks.rows` → `[data-tasks-empty]` и `[data-block-error]` с кодом, таблицы нет; адрес `/tasks/nope` на пришедшем блоке → `[data-unknown-key]` с текстом `tasks.unknownKey` (ключ подставлен), `[data-task-panel]` отсутствует, `tbody tr` на месте; клик по кнопке сброса убирает ключ из адреса.
  - Приёмка: `npx vitest run src/pages/tasks` зелёный; `rg "\"tasks\.(blockError|unknownKey)\"" web/src/pages/tasks/i18n` — ровно 4 совпадения; `npx vitest run tests/i18n-parity.test.ts` зелёный.
  - _Type: ui_
  - _Requirements: 6.4, 6.5, 6.6_
  - _Tests: mvp_

- [ ] 6. Приёмка страницы: сплошной прогон, снимки, чек-лист состояний
  - Файлы: отчёт задачи; правки — только найденные расхождения в `TasksPage.vue`, `TaskPanel.vue` и их тестах.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (форматтеры меняет `redesign-format`, поэтому красный тест сначала проверяется в worktree и на базе); пройти по таблице «Пустота и отказ по секциям» строкой на клетку и отметить, что видно; снять страницу `/tasks` на 1440 и 390 px после загрузки: проверить одну вертикальную прокрутку, залипание шапки в режиме «Кратко» и отсутствие залипания в «Все поля» (решение из раздела «Решения»; если шапка в «Кратко» не залипает — зафиксировать в отчёте, исправлять в `<style scoped>` страницы, `tables.css` не трогать); проверить, что у активной строки панель открывается поверх реестра, не отнимая у него ширину.
  - Контракт: новых id блоков нет (страница читает `tasks.rows`); ключи этой спеки — `tasks.filters`, `tasks.blockMissing`, `tasks.blockError`, `tasks.unknownKey` — есть в обоих каталогах слайса и больше нигде; `exactNum` не встречается в `TaskPanel.vue`; `svg.warn-mark` и `max-height` нет.
  - Владеющие тесты: весь набор `web/`; `TaskPanel.test.ts:91` (U+00A0) и `TasksPage.test.ts:251-266` (счётчик «0 of 6 rows · 0 with a violation») остаются зелёными.
  - Приёмка: `npx vitest run` зелёный; `rg "tasks\.(filters|blockMissing|blockError|unknownKey)" web/src/pages/tasks/i18n` — по 2 совпадения на ключ; чек-лист по клеткам приложен к отчёту построчно (все клетки таблицы); расхождений не осталось.
  - _Type: ui_
  - _Requirements: 6.1, 6.5, 6.6, 6.7_
  - _Tests: mvp_
