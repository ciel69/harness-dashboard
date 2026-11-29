# Implementation Plan: redesign-overview

Mode: строгая последовательность · Tests: mvp у каждой задачи · Tier T2

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1"], "dependsOn": []},
  {"id": 1, "tasks": ["2", "3"], "dependsOn": [0]},
  {"id": 2, "tasks": ["4", "5"], "dependsOn": [1]},
  {"id": 3, "tasks": ["6"], "dependsOn": [2]},
  {"id": 4, "tasks": ["7"], "dependsOn": [3]},
  {"id": 5, "tasks": ["8"], "dependsOn": [4]},
  {"id": 6, "tasks": ["9"], "dependsOn": [2]}
 ],
 "after": {"3": ["2"], "5": ["4"], "7": ["6"], "8": ["7"], "9": ["5"]}
}

План перестраивает `web/src/pages/overview/OverviewPage.vue` по композиции из `design.md`: секция «Итог» (hero + «Вердикт»), полоса из четырёх карточек, мета-строка, затем четыре графика и пара «слито/нарушения».

Зависимости внешние: волна 0 требует `redesign-foundation` (токены, `Panel`, `KpiCard`, `Chip`, `EmptyState`, `BlockError`, шесть значений `data-status`) и `redesign-format` (форматтеры `ru-RU`, `chart.unavailable`). Обе спеки влиты до начала.

**Волна 0 — каркас страницы.** Задача 1 задаёт секции, порядок и сетку, оставляя содержимое на месте: страница после неё выглядит иначе, но числа те же.

**Волна 1 — hero и «Вердикт».** Задача 2 — hero с одной цифрой, подписью охвата и «Как считается». Задача 3 — «Вердикт» выше первого графика и без значений замера. Параллельны: разные секции, разные тесты.

**Волна 2 — карточки и мета.** Задача 4 — четыре карточки и ветка `sparse`/`unknown`. Задача 5 — мета-строка с окном, спеками и «за слитую задачу».

**Волна 3 — графики.** Задача 6 — четыре виджета с новыми высотами и тремя состояниями пустоты.

**Волна 4 — единственность значения.** Задача 7 — проверка и правка того, что число печатается в DOM один раз (R5.2).

**Волна 5 — приёмка.** Задача 8 — сплошной прогон и чек-лист по состояниям.

Правила для исполнителей: `overview.*` и `meta.shell` — единственные блоки, новых id нет; левая цветная граница карточки не возвращается; `data-status` берётся из шести значений foundation; `orca-orch`, самопроверка и самогейт запрещены.

## Tasks

- [x] 1. Каркас страницы: секции, порядок, сетка
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (шаблон и `<style scoped>`).
  - Что сделать: разложить страницу на шесть секций из `design.md` («Порядок секций и пролёты»): `.overview__summary` (hero 5 + вердикт 7), `.overview__kpi-row` (4 × 3), `.overview__meta`, `EfficiencyTrend` (12), `.overview__split` (7 + 5), `.overview__pair` (6 + 6). Задать 12-колоночную сетку, gap 16 px, межсекционный отступ 16 px. Содержимое секций на этом шаге не меняется — только обёртки и порядок.
  - Контракт: порядок секций — ровно как в таблице; при 1080–1279 px карточки идут 2 + 2, при < 640 px — по одной; `[data-hero]`, `[data-verdict]`, `[data-kpi]`, `[data-widget]` сохраняются на своих местах.
  - Не трогать: `widgets/overview-charts/*`, `entities/*`, `features/*`.
  - Владеющие тесты: `web/src/pages/overview/OverviewPage.test.ts` — существующие кейсы `:136-161, 163-171` проходят без правок; новый кейс: порядок секций по `compareDocumentPosition` (`[data-verdict]` раньше `[data-widget="efficiency"]`).
  - Приёмка: `npx vitest run src/pages/overview` зелёный.
  - _Type: ui_
  - _Requirements: 5.1_
  - _Tests: mvp_

- [x] 2. Hero: одна цифра, подпись охвата, «Как считается»
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (секция `.overview__summary` и её scoped-стили).
  - Что сделать: собрать `section.panel.money-hero[data-hero]` с четырьмя элементами из `design.md` («Секция 1 — hero + «Вердикт»»): `p.money-hero__caption` с ключом `money.heroLabel` (одна строка, которую меняет ответ по D-7a — сейчас значение «Подтверждено счётчиками»), `div.money-hero__figure` с `moneyCell(confirmedRub)` и `span.unit` «₽» (`--type-display`), `p.money-hero__cohout` с `money.heroTasks` без хвоста «может отличаться…» (≤ 80 знаков), `button.money-hero__detail` с `money.detailSummary` и `aria-expanded`. Раскрытие показывает строки `summary.money.rows[]` по провайдерам. Убрать из карточки строку «верхняя граница», когда она равна главной цифре; убрать прозу про валюты и Kiro из тела карточки.
  - Контракт: не более двух строк под цифрой, каждая ≤ 80 знаков; при `confirmedRub === null` — `DASH` 48 px и `money.heroMissing` с перечнем отсутствующих частей; `data-hero-recon` (строка сверки) остаётся под цифрой.
  - Владеющие тесты: `OverviewPage.test.ts:141-146` (цифра и подпись), `:202` (`DASH` без блока), `:207` (за слитую задачу); новые кейсы: строка «верхняя граница» отсутствует при равенстве, раскрытие показывает провайдеров, `money.heroMissing` при `confirmedRub: null`.
  - Приёмка: `npx vitest run src/pages/overview` зелёный; `rg "может отличаться" web/src/pages/overview` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 4.1, 4.2, 4.3, 4.6_
  - _Tests: mvp_

- [x] 3. «Вердикт»: имена проверок вместо значений
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (секция `.verdict`), `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json` (только если понадобится новый ключ перечня проверок).
  - Что сделать: собрать `section.panel.verdict[data-verdict]` с `header` (заголовок + `Chip` худшего статуса), `p.verdict__detail[data-verdict-detail]` — перечень **имён** сработавших проверок через « · » («Время на задачу · Задачи на переделку · Нарушения правил») без значений, и `p.verdict__limits` с `verdict.limitsNote` без хвоста «Те же числа подсвечивают чипы выше». Удалить легенду из трёх точек (`swatch-red|yellow|green`).
  - Контракт: значений замера (109.3, 29.8, 202) в `[data-verdict]` нет; при всех зелёных — `verdict.allOk`; без измеренных статусов — `verdict.unknown`.
  - Владеющие тесты: `OverviewPage.test.ts:163-171` — сейчас ожидает «28.6 min vs a 30 min target» в detail; переписывается на перечень имён; `:208-213` (вердикт с одним измеренным лимитом) переписывается на имя проверки; `:316` (`chip-unknown`) сохраняется.
  - Приёмка: `npx vitest run src/pages/overview` зелёный; `rg "swatch-red" web/src/pages/overview` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 5.2, 5.3, 5.6_
  - _Tests: mvp_

- [x] 4. Четыре карточки процесса и классификация `sparse`
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (секция `.overview__kpi-row`, функция `cards`).
  - Что сделать: перевести карточки на `KpiCard` из foundation; оставить четыре: «Слитые задачи», «Время на задачу», «Задачи на переделку», «Нарушения правил». Ввести вычисление статуса: `red` при превышении лимита; `sparse`, когда серверный статус `yellow` и выборка меньше 5 (`workP90.n`, `fixShare.merged`); `unknown`, когда серверный статус `yellow`, а выборка `null`/отсутствует — при этом значение печатается числом, не `DASH`; `green`/`yellow` — по серверному статусу. Порог 5 — константа клиента со ссылкой на `harness/domain/limits.py:14`.
  - Контракт: ноль строк — настоящий счётчик, `0` печатается (`merged: 0`); карточка «Нарушения» при нуле — чип `status.none`; статус вычисляется здесь один раз, вердикт (задача 3) его не пересчитывает.
  - Владеющие тесты: `OverviewPage.test.ts:149-155` — строка `:152` меняется на `data-status="sparse"` (фикстура `@golden/state.json` несёт `workP90.n = 4` при `status: "yellow"`); `:155` (`red`) и `:203-206` (`unknown`) сохраняются; новый кейс: `yellow` при `n: null` даёт `unknown` и число в значении.
  - Приёмка: `npx vitest run src/pages/overview` зелёный; `rg "sparse" src/pages/overview` находит одну ветку классификации.
  - _Type: ui_
  - _Requirements: 5.3, 5.4, 5.5_
  - _Tests: mvp_

- [x] 5. Мета-строка: окно, спеки, «за слитую задачу»
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (секция `.overview__meta`).
  - Что сделать: собрать одну строку из трёх частей: `overview.period` (окно), `overview.specsOnDisk` с отдельной ссылкой на `/projects` через 12 px-разрыв (не склейкой — сегодня «151см. Проекты»), «За слитую задачу ≈ N ₽» со ссылкой на `/money`. Пятая карточка «За слитую задачу» переезжает из ряда карточек сюда (решение `design.md`), читает `budget.summary` → `summary.specBudget.perMergeRub`, при `null` печатает `DASH` + `overview.perMergeSpecUnknown`.
  - Контракт: при `specsOnDisk.count <= 0` часть «спеки» скрыта целиком (`specsLine === null`), остальные две остаются; при `perMergeRub === null` — `DASH` с причиной, не голый прочерк; `data-period`, `data-specs` сохраняются.
  - Владеющие тесты: `OverviewPage.test.ts:158-160` (окно и спеки со ссылкой), `:207` (`DASH` за слитую), `:215,319` (`overview.periodEmpty`); новый кейс: ссылка «Проекты» отделена от числа (не в том же текстовом узле).
  - Приёмка: `npx vitest run src/pages/overview` зелёный; `rg "см. Проекты" src/pages/overview` находит ссылку как отдельный элемент.
  - _Type: ui_
  - _Requirements: 4.4, 4.5_
  - _Tests: mvp_

- [x] 6. Четыре графика: высоты и три состояния пустоты
  - Файлы: `web/src/pages/overview/OverviewPage.vue` (секции `.overview__split`, `.overview__pair`).
  - Что сделать: расставить `EfficiencyTrend` (12 колонок, 260 px), `SpendChart` (7, 220 px) + `ActivityHeatmap` (5, 220 px), `MergedFixChart` (6, 200 px) + `ViolationsChart` (6, 200 px). Для каждой панели — три состояния по `blockState`: `empty` (сегодняшний `.empty-state--empty` с её собственным ключом), `unavailable` (новый `.empty-state--unavailable` с `chart.unavailable`, ключ цитируется из `redesign-money`), `loading`. `chart.unavailable` в этой спеке **не заводится**.
  - Контракт: `data-widget="efficiency|spend|activity|merged-fix|violations"` сохраняются; ноль серий = `empty`, а не пустая ось; при `boot`-состоянии блока — `loading`.
  - Владеющие тесты: `OverviewPage.test.ts:173-182` (пустой тренд, остальные живут), `:184-194` (пустая активность при отсутствии блока), `:317-318` (`spend.noDays`, `merged-fix` пуст); новый кейс: `.empty-state--unavailable` при кадре `error`.
  - Приёмка: `npx vitest run src/pages/overview` зелёный; `rg "empty-state--unavailable" src/pages/overview` находит пять панелей.
  - _Type: ui_
  - _Requirements: 4.4, 5.1_
  - _Tests: mvp_

- [x] 7. Единственность значения в DOM (R5.2)
  - Файлы: `web/src/pages/overview/OverviewPage.vue` — правки только там, где найдено второе вхождение.
  - Что сделать: проверить, что `summary.workP90.value`, `summary.fixShare.value` и `summary.violations.total` печатаются **один раз** до `[data-widget="efficiency"]`: в карточке — значением, в вердикте — только именем проверки. Убедиться, что `byKind` в подписи карточки «Нарушения» — разбивка, а не повтор итога, и что лимит (30) может повторяться (это лимит, не замер).
  - Контракт: `wrapper.html()` до `[data-widget="efficiency"]` содержит `"28.6"` ровно один раз; `[data-verdict-detail]` не содержит цифр замера.
  - Владеющие тесты: `OverviewPage.test.ts` — новый кейс: подсчёт вхождений `"28.6"` в срезе HTML до первого графика.
  - Приёмка: `npx vitest run src/pages/overview` зелёный; кейс падает, если в `[data-verdict-detail]` вернуть число.
  - _Type: ui_
  - _Requirements: 5.2_
  - _Tests: mvp_

- [x] 8. Приёмка страницы: сплошной прогон и чек-лист состояний
  - Файлы: отчёт задачи; правки — только найденные расхождения.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (не только overview — страница читает `budget.summary` и `overview.money`, их форматтеры меняет `redesign-format`); пройти по таблице состояний `design.md` («Нулевые и единичные строки по секциям») строкой на клетку и отметить, что видно; проверить, что ни один новый id блока не заведён и `data-status` берётся только из шести значений.
  - Контракт: `OVERVIEW_BLOCKS` не изменился (7 id + `budget.summary`); левая цветная граница карточки отсутствует; `chart.unavailable` не объявлен в этой спеке.
  - Владеющие тесты: весь набор `web/`.
  - Приёмка: `npx vitest run` зелёный; чек-лист приложен к отчёту построчно; расхождений не осталось.
  - _Type: ui_
  - _Requirements: 5.5_
  - _Tests: mvp_

- [x] 9. Мета-строка: подпись охвата у «За слитую задачу» (R4.4, W-13)
  - `web/src/pages/overview/OverviewPage.vue`, `perMergeText`: рядом со значением печатать подпись `overview.perMergeSub` с `n = specBudget.merged`, как это уже делает `EfficiencyTrend.vue:231`; ключ уже стоит в `shared/i18n/legacy.ru.json:432` / `en.json:430` и сейчас не используется.
  - Приёмка: `npm test -- src/pages/overview` зелёный; элемент `[data-per-merge]` содержит подпись с числом слитых задач с ценой; при `perMergeRub === null` подпись не подменяет причину (`overview.perMergeSpecUnknown`).
  - _Type: ui_
  - _Tests: mvp_
  - _Requirements: 4.4_
