# Implementation Plan: redesign-money

Mode: строгая последовательность · Tests: mvp у каждой задачи · Tier T2

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2"], "dependsOn": []},
  {"id": 1, "tasks": ["3", "4"], "dependsOn": [0]},
  {"id": 2, "tasks": ["5", "6"], "dependsOn": [1]},
  {"id": 3, "tasks": ["7", "8"], "dependsOn": [2]},
  {"id": 4, "tasks": ["9"], "dependsOn": [3]},
  {"id": 5, "tasks": ["10"], "dependsOn": [4]}
 ],
 "after": {"6": ["5"], "8": ["7"]}
}

План перестраивает `web/src/pages/money/MoneyPage.vue` по композиции из `design.md`: hero, полоса из четырёх карточек, «Только спеки», график интервалов, две таблицы, сводка спек. Расчёт денег, блоки реестра, протокол и сервер не меняются (Non-Goal 3).

Зависимости внешние: волна 0 требует `redesign-foundation` (токены, `Chip`, `EmptyState`, `BlockError`, `data-block-error`, шесть значений `data-status`) и `redesign-format` (форматтеры `ru-RU`, `DASH` для пустой строки). Обе спеки влиты (`5de45c9`, `dbb030a`).

**Факт по базе `5de45c9` (`fact`: `Get-ChildItem web/src/shared/ui -Recurse -Filter *.vue`).** Из оболочки foundation в коде есть `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart`. Компонентов `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` нет. Эта спека **не заводит новых shared-компонентов**: разметка из `design.md` строится классами (`panel`, `money-hero`, `kpi` …) в `MoneyPage.vue`, а там, где компонент есть (`Chip`, `EmptyState`, `BlockError`), используется он. Классы `.kpi`, `.kpi-value`, `.kpi-sub`, `.kpi-label` остаются на карточках, чтобы существующие селекторы тестов не терялись.

**Волна 0 — каркас и независимая правка.** Задача 1 — секции, порядок, единая сетка `kpi-grid` (R7.3). Задача 2 — перенос видимого текста с `exactNum` на `int` в `provider-spend.ts:204` (передача от `redesign-format` R15.6, Non-Goal 4); это другие файлы, чем у задачи 1, поэтому они параллельны.

**Волна 1 — hero и график.** Задача 3 — hero: цифра, строка охвата, `money.heroLabel`, `DASH` с причиной. Задача 4 — график интервалов (`CostChart.vue`): два новых ключа `chart.unavailable`, `money.costEmpty`, состояние `unavailable`. Разные файлы — параллельны.

**Волна 2 — «Как считается» и полоса карточек.** Задача 5 — раскрытие hero: строки провайдеров, служебные метки словами. Задача 6 — четыре карточки в одну линию, кредиты отдельно со своим правилом. Оба в `MoneyPage.vue`, поэтому `after`: 6 после 5.

**Волна 3 — «Только спеки» и таблицы.** Задача 7 — вторичная поверхность «Только спеки» (R7.1, R7.6) и ключи `money.specTotalWhySmaller`, `money.specTasks`. Задача 8 — «Траты по проектам» и «Самые дорогие задачи». Оба в `MoneyPage.vue`, `after`: 8 после 7.

**Волна 4 — сводка спек.** Задача 9 — таблица спек уходит со страницы, остаётся сводка и ссылка на `/projects` (R9).

**Волна 5 — приёмка.** Задача 10 — сплошной прогон, `pending`-состояние страницы, чек-лист по таблице «Пустота и отказ по секциям».

### Как таблица состояний ложится на задачи

Таблица «Пустота и отказ по секциям» из `requirements.md` — четыре клетки на секцию (блок не пришёл · кадр `error` · ноль строк · ровно одна строка). Каждая клетка принадлежит ровно одной задаче; задача называет свои четыре клетки в строке «Состояния».

| Секция | Задача | Клетки |
|---|---|---|
| Страница до первого блока (`data-money-pending`) | 10 (страница) · 1 (ветка `v-if="pending"` сохранена) | не пришёл, `error` |
| Hero «Счёт» | 3 | не пришёл, `error` (две других клетки — «не применимо») |
| «Структура»: роли и четыре карточки | 6 | все четыре |
| «Структура»: «Только спеки» | 7 | все четыре |
| «Динамика»: `CostChart` | 4 | все четыре |
| «Разрезы»: траты по проектам | 8 | все четыре |
| «Разрезы»: самые дорогие задачи | 8 | все четыре |
| «Разрезы»: сводка спек | 9 | все четыре |
| Подпись провайдеров (под графиком) | 4 | все четыре |

### Решения, которые план фиксирует, чтобы исполнитель их не придумывал

- **`money.heroLabel` — один ключ.** Значение по D-7a — «Всего по данным провайдеров» (en «Total across the providers' data»), в обоих каталогах `legacy.ru.json` и `legacy.en.json`. Дизайн рисует ключ, а не строку; разворот решения владельца — правка одного значения в двух файлах, больше ничего не меняется. **Факт на 29.11.2026**: в базе `5de45c9` значения ещё старые («Подтверждено счётчиками» / «Confirmed by counters»; `legacy.ru.json`, `legacy.en.json`, ключ `money.heroLabel`), задача 3 их заменяет.
- **Единица кредитов — `moneyCell` + `unit.rub` для рублей, `num(value, 2)` + `unit.credits` для кредитов.** Кредиты никогда не идут через `money()`/`moneyCell()`, потому что те добавляют «₽» или печатаются рядом с ним.
- **`data-provider-block` остаётся на подписи провайдеров под графиком** (`CostChart.vue:66`; тесты `MoneyPage.test.ts:243, 299, 306` ищут первый такой элемент на странице). Раскрытие hero получает **свой хук `data-hero-detail`**, иначе `find("[data-provider-block]")` в тех тестах найдёт hero раньше графика. Это отклонение от строки «`div.money-hero__detail[data-provider-block]`» в `design.md` (Components, секция 1, и Testing Strategy) — оно закрывает коллизию имён; `design.md` правит `architect`, не исполнитель.
- **`data-specs-table` на `/money` удаляется целиком** (R9.1); хук принадлежит `redesign-projects` и здесь не воссоздаётся. Утверждения о нём в `MoneyPage.test.ts:229-233, 266` переписываются этой спекой, потому что R9.1 отменяет сам элемент; строки с числовым выводом в них остаются байт-в-байт (форматтерами владеет `redesign-format`).
- **Диапазоны `MoneyPage.test.ts`.** Этой спеке принадлежат `182-187, 247-342, 373-449` и перенос селекторов внутри `188-246` (там меняется место и селектор, не строка числа); `343-372` принадлежит `redesign-format`, но селекторы `.kpi`/`.kpi-value` в нём остаются рабочими, потому что классы сохранены.
- **Новых id блоков нет:** `MONEY_BLOCKS` (`pages/money/index.ts`) не меняется.

Правила для исполнителей: оговорки об оценках и смешанных валютах живут только за «Как считается» (D-8); слово «задачи» без охвата не печатается (R7.6); `exactNum` в `MoneyPage.vue:717` (`title`) остаётся; Docker, `orca-orch`, самопроверка и самогейт запрещены.

## Tasks

- [ ] 1. Каркас страницы: секции, порядок, единая сетка
  - Файлы: `web/src/pages/money/MoneyPage.vue` (шаблон и `<style scoped>`, строки `909-926`).
  - Что сделать: разложить страницу на шесть секций из `design.md` («Сетка страницы на 1440×900»): `.money__hero` (12), `.money__kpi-band` (4 × 3), `.money__spec-total` (12), `CostChart` (12), `.money__projects` (12), `.money__bottom` (7 + 5). Задать 12-колоночную сетку, gap 16 px. Класс `kpi-grid` становится `repeat(4, minmax(0, 1fr))` с двумя `@media` (`max-width: 1279px` → 2, `max-width: 639px` → 1); модификаторы `kpi-grid-3` и `kpi-grid-4` удаляются из CSS (`:924-925`) и из шаблона (`:72, 79, 90` — там остаётся `class="kpi-grid"`), `kpi-grid-hero` (`:926`) сохраняется. Содержимое секций на этом шаге не меняется — только обёртки, порядок и сетка. Ветка `v-if="pending"` с `data-money-pending` сохраняется без изменений.
  - Контракт: в `MoneyPage.vue` не остаётся ни одного `kpi-grid-3` / `kpi-grid-4`; порядок секций — ровно как в таблице; при 640–1279 px карточки идут 2 + 2, при < 640 px — по одной; хуки `data-money-hero`, `data-money-kpis`, `data-spec-total`, `data-spec-total-caption`, `data-projects-table`, `data-top-table`, `data-money-pending` на своих местах.
  - Не трогать: `widgets/money-charts/*`, `entities/*`, `shared/lib/*`, каталоги i18n.
  - Владеющие тесты: `web/src/pages/money/MoneyPage.test.ts` — существующие кейсы `182-374` проходят без правок; новый кейс: порядок секций по `compareDocumentPosition` (`[data-money-hero]` раньше `[data-money-kpis]`, раньше `[data-spec-total]`, раньше `[data-widget="money-cost"]`).
  - Приёмка: `npx vitest run src/pages/money` зелёный; `rg "kpi-grid-3|kpi-grid-4" web/src/pages/money` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 7.3_
  - _Tests: mvp_

- [ ] 2. Перенос `exactNum` → `int` в подписи провайдеров
  - Файлы: `web/src/entities/money/lib/provider-spend.ts:204` (и импорт `:8`), `web/src/entities/money/lib/provider-spend.test.ts:210-222`.
  - Что сделать: в строке `tokens: exactNum(figure(entry.tokens))` заменить `exactNum` на `int`; убрать `exactNum` из импорта `:8`, если иного использования в файле нет (`rg exactNum web/src/entities/money` — проверить до правки). Обновить ожидания `provider-spend.test.ts:210-222` под новый вывод: число токенов теперь группируется U+00A0, как все остальные числа страницы, а не U+2009. Строка `MoneyPage.vue:717` (`tokensTitle: exactNum(tokens)`) **не меняется** — `title` остаётся на замороженном `exactNum`.
  - Контракт: видимый текст токенов в подписях провайдеров — `int(...)`; `exactNum` не удаляется из `shared/lib` и не правится; правки `shared/lib/format.ts` и `format.test.ts` нет.
  - Не трогать: `web/src/shared/lib/*`, `MoneyPage.vue` (в том числе `:717`).
  - Владеющие тесты: `web/src/entities/money/lib/provider-spend.test.ts:210-222` (строки провайдерских подписей, один кейс на перенос). Негативная проверка: кейс падает, если вернуть `exactNum` (разделитель U+2009 вместо U+00A0).
  - Приёмка: `npx vitest run src/entities/money` зелёный; `rg "exactNum" web/src/entities/money/lib/provider-spend.ts` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 7.4_
  - _Tests: mvp_

- [ ] 3. Hero: одна цифра, подпись охвата, причина при `DASH`
  - Файлы: `web/src/pages/money/MoneyPage.vue` (секция `.money__hero`, функции hero в `<script setup>`: `heroLabelText`, `heroTasksLine`, `heroMissingLine`, `heroUpperLine`), `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json` (значение одного ключа `money.heroLabel`).
  - Что сделать: собрать `section.panel.money-hero[data-money-hero]` из `design.md` («Секция 1 — hero»): `p.money-hero__caption` с `money.heroLabel`; `div.money-hero__figure.mono` с `moneyCell(confirmedRub)` и `span.unit` (`unit.rub`) в `--type-display`; `p.money-hero__cohout` с `money.heroTasks` — одна строка ≤ 80 знаков, без хвоста «может отличаться…», с «цена у N из M строк» по строкам ledger; `button.money-hero__detail` с `money.detailSummary` и `aria-expanded` (содержимое раскрытия делает задача 5, здесь кнопка и пустая область `div[data-hero-detail]`, скрытая). Строка «верхняя граница» не показывается, когда равна главной цифре (R4.3 родителя). Значение `money.heroLabel` в обоих каталогах — по D-7a: ru «Всего по данным провайдеров», en «Total across the providers' data»; вернуть решение — правка одного значения, остальное не меняется. Строка сверки `data-money-recon` остаётся под цифрой.
  - Контракт: при `confirmedRub === null` — `DASH` 48 px, чип `money.notMeasured` и подпись причины `money.heroMissing` с перечнем отсутствующих частей, ноль не печатается и число из соседнего блока не подставляется (R7.5); подпись охвата по ролям (`money.rolesCaption`, «Счёт задач по ролям») — отдельной фразой, знаменатели не согласуются числом (R7.2); `money.heroLabel` — единственное место, где живёт название охвата.
  - Состояния (hero): блок `overview.money` не пришёл → `DASH` + `money.heroMissing`, раскрытие скрыто; кадр `error` → `DASH` + `BlockError[data-block-error="<code>"]` под цифрой; ноль строк и одна строка — не применимо (hero не список).
  - Владеющие тесты: `MoneyPage.test.ts:187-195` — селектор `.kpi-value` заменяется на `.money-hero__figure` (число `862,48` не меняется), строки `hero.text()` про «not linked to tasks», «upper bound», «Kiro ≈», «sessions 1/2» **уезжают в задачу 5** (здесь удаляются из утверждений hero и возвращаются там как утверждения раскрытия); `:265`, `:316` — тот же перенос селектора; **`:316` получает новое утверждение текста `money.heroMissing`** (сегодня оно держит только `"—"`; без него R7.5 не наблюдаем); новый кейс: `rg "may differ|может отличаться"` в `[data-money-hero]` — 0, `money.heroLabel` читается из каталога (ru и en) и не равен «Подтверждено счётчиками».
  - Приёмка: `npx vitest run src/pages/money` зелёный; `rg "может отличаться" web/src/pages/money` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 7.1, 7.2, 7.5_
  - _Tests: mvp_

- [ ] 4. График интервалов: `money.costEmpty`, `chart.unavailable`, кадр `error`
  - Файлы: `web/src/widgets/money-charts/CostChart.vue` (`chartState`, `emptyText` на `:187, 234`, шаблон), `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json` (два новых ключа), `web/src/widgets/money-charts/` (его собственный тест, если есть).
  - Что сделать: завести два ключа в **обоих** каталогах: `chart.unavailable` (**владелец: эта спека**; overview, harness и observability его только цитируют; ru «График недоступен», en «Chart unavailable» — взять существующую формулировку `BaseChart.vue:65`, если она уже есть в каталоге слайса, иначе эти значения), `money.costEmpty` (ru «Нет оценённых задач: costReported равен 0 везде, рисовать нечего», en «No priced task yet: costReported is 0 everywhere, so there is nothing to plot.»). `emptyText` читает `money.costEmpty` вместо `eff.noCost`; для кадра `error` на `overview.trend` или `overview.money` (`store.blockError(id)`) `chartState` становится `unavailable`, `BaseChart` получает `unavailable-text = t("chart.unavailable")`, а `BlockError[data-block-error]` с кодом стоит под заголовком панели. Подпись провайдеров остаётся: при кадре `error` — та же фраза «провайдер: не измерено» + `data-block-error`. `Segmented`-вид «Дни / Недели» (`.seg`, 24 px) и хуки `data-grain`, `data-widget="money-cost"`, `data-cost-caption`, `data-provider-block` сохраняются; ключи `chart.weekly` / `chart.daily` не меняются.
  - Контракт: `chart.unavailable` объявляется ровно в `legacy.ru.json` и `legacy.en.json` и нигде больше; `eff.noCost` не удаляется (его читает другой код — проверить `rg "eff.noCost" web/src`, удалять только при 0 других читателей); при нуле оценённых задач рисуется `.empty-state--empty`, а не пустая ось; одна оценённая задача — рисуется один столбик.
  - Состояния (интервалы и подпись провайдеров): блок не пришёл → `.empty-state--empty` с `money.costEmpty`, подпись провайдеров — «провайдер: не измерено»; кадр `error` → `.empty-state--unavailable` с `chart.unavailable` + `data-block-error`, подпись — та же фраза + `data-block-error`; ноль строк → тот же `money.costEmpty` (ноль оценённых задач и есть причина), пустой список провайдеров — «провайдер: не измерено»; одна строка → один столбик и одна строка провайдера.
  - Владеющие тесты: `MoneyPage.test.ts:236-240` (тест сверяет текст «No priced task yet…» — текст `money.costEmpty` en совпадает дословно, кейс остаётся зелёным без правок), `:243-246` (три строки провайдеров), `:267`, `:292-307` (пустой список); новый кейс: при кадре `error` на `overview.trend` — `[data-widget="money-cost"] .empty-state--unavailable` существует и текст равен `chart.unavailable`, `[data-block-error]` несёт код.
  - Приёмка: `npx vitest run src/pages/money src/widgets/money-charts` зелёный; `rg "\"chart.unavailable\"" web/src/shared/i18n` — ровно 2 совпадения (ru, en).
  - _Type: ui_
  - _Requirements: 8.1, 8.3_
  - _Tests: mvp_

- [ ] 5. «Как считается»: раскрытие hero, строки провайдеров, метки словами
  - Файлы: `web/src/pages/money/MoneyPage.vue` (область `div.money-hero__detail[data-hero-detail]` и ее скрипт: `valuation`, `heroOverheadLine`, `heroUpperLine`, `noteText`), `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json` (только значения существующих ключей подписей, где остались сырые метки).
  - Что сделать: наполнить раскрытие из `design.md` («Секция 1»): строки `summary.money.rows[]` по провайдерам — имя, слагаемое, «счётчик месяца» или «сумма записанных сессий» по строке (R7.7); в раскрытие переезжают «не привязано к задачам N ₽», «Kiro ≈ N ₽» (через `money.heroEstimate`, кредиты с единицей «кр.»), «верхняя граница» (только когда она отличается от главной цифры), `valuation.details`, текст `noteText` (бывший `data-money-note`), «Хранилище не видит …». Закрытое раскрытие — не в DOM (`v-if` по `aria-expanded`), анимации высоты нет. Служебные метки в подписях («ledger», «estimate», «unmarked, spec-run», «kiro-credits-and-bills») заменить словами интерфейсного языка в **обоих** каталогах; оговорки «может отличаться от трат там, где строка смешала валюты» (две на странице) остаются только в раскрытии. Хук раскрытия — `data-hero-detail`, **не** `data-provider-block` (он остаётся на подписи графика, `CostChart.vue:66`).
  - Контракт: сообщение о неполноте, которое меняет решение («часть спек без цены»), остаётся видимым **без** раскрытия (R8.3) — оно живёт в «Только спеки» (задача 7), здесь его не прячут; в `[data-money-hero]` до раскрытия нет слов «ledger», «estimate», «unmarked»; кредиты — только `num(…, 2)` + «кр.», никогда с «₽».
  - Состояния (раскрытие hero): блок не пришёл → область не рисуется, кнопка скрыта; кадр `error` → то же; ноль провайдеров → строки `money.projEmpty`-стиля «провайдер: не измерено» внутри раскрытия, ноль не печатается; один провайдер → одна строка.
  - Владеющие тесты: `MoneyPage.test.ts:190-195` — утверждения «No data: tasks», «not linked to tasks 1,50 ₽», «100,0% of the whole bill», «sessions 1/2», «upper bound 862,48 ₽», «Kiro ≈ 7,31 ₽» переносятся на `[data-hero-detail]` после клика по `.money-hero__detail`; строки числового вывода не меняются; `:198-200` (`data-money-recon`) сохраняется; `:351` (`data-money-note`) переносится в `[data-hero-detail]`; `:226` (`data-projects-unknown`) не затрагивается. Новые кейсы: закрытое раскрытие не содержит строк провайдеров, открытое — содержит; в закрытом hero нет «ledger».
  - Приёмка: `npx vitest run src/pages/money` зелёный; `rg "unmarked, spec-run|kiro-credits-and-bills" web/src/shared/i18n web/src/pages/money` — 0 совпадений в видимых значениях (код-идентификаторы в комментариях и в `title` не считаются; вывод `rg` приложить).
  - _Type: ui_
  - _Requirements: 7.7, 8.1, 8.2, 8.3_
  - _Tests: mvp_

- [ ] 6. Полоса из четырёх карточек: роли и кредиты отдельно
  - Файлы: `web/src/pages/money/MoneyPage.vue` (секция `.money__kpi-band`, `roleCards`, `data-roles-caption`, `data-money-kpis`), `web/src/entities/money` (только если `specBudgetView` отдаёт кредиты внутри `specTotalCards` — карточка «Кредиты (оценка)» из группы «Только спеки» переезжает сюда).
  - Что сделать: четыре карточки в одну линию, `data-kpi="work|gate-routine|gate-deep|credits"`: «Работа воркеров» `moneyCell(summary.cost.workRub)` + «₽» (`eff.legendWork` в подписи), «Рутинные гейты» (`eff.legendGate`), «Глубокие гейты» (`money.deepSub`), «Кредиты (оценка)» — `num(summary.credits.total, 2)` + `span.unit` `unit.credits` («кр.»), подпись `money.creditsNote` без числа («отдельная единица, с рублями не складываются»). Правило рядом с кредитами стоит всегда (R7.4); у `$` (баланс DeepSeek) своя подпись «$», с рублями не складывается. `data-status="neutral"` у всех четырёх; значения цифр в `--type-figure-lg`. Подпись `money.rolesCaption` («Счёт задач по ролям») — отдельной фразой над полосой. Слова «задачи» без охвата в карточках нет (R7.6: «задачи (ledger)» и «задачи спек» разведены).
  - Контракт: кредиты не проходят через `money()`/`moneyCell()`; в `[data-kpi="credits"]` нет «₽»; ни одна карточка полосы не печатает «задачи» голым словом; из группы «Только спеки» карточка кредитов уходит (задача 7 это видит).
  - Состояния (карточки): блок `overview.money` не пришёл → четыре `DASH` и `data-status="unknown"` (сегодняшний `.empty-state` `money.empty`/`money.emptyBody` «Цены ещё не собраны» сохраняется, пока ни одна задача не оценена); кадр `error` → то же + `BlockError[data-block-error]`; ноль → `0,00 ₽` и `0,00 кр.` — настоящие счётчики, а не `DASH` (ноль оценённых задач → `.empty-state` `money.empty`); одна строка → три карточки ролей по одной строке `cost`.
  - Владеющие тесты: `MoneyPage.test.ts:204-211` (`data-money-kpis` при нуле оценённых), `:317` (без блока), `:340-348` (три карточки ролей и доли — селектор `.kpi` остаётся рабочим, потому что классы сохранены; ожидается четвёртая карточка кредитов `data-kpi="credits"`), `:351`; новые кейсы: `[data-kpi="credits"]` не содержит «₽» и содержит «кр.»; полоса — четыре `.kpi` подряд (`[data-money-kpis] .kpi` длиной 4), тест `kpi-grid` без модификаторов.
  - Приёмка: `npx vitest run src/pages/money` зелёный; `[data-money-kpis]` ссылается только на один класс сетки `kpi-grid`.
  - _Type: ui_
  - _Requirements: 7.2, 7.3, 7.4, 7.6, 8.2_
  - _Tests: mvp_

- [ ] 7. «Только спеки»: вторичная поверхность и строка «почему меньше»
  - Файлы: `web/src/pages/money/MoneyPage.vue` (секция `.money__spec-total`, `specTotalCards`, `data-spec-total*`), `web/src/shared/i18n/legacy.ru.json`, `legacy.en.json` (два новых ключа).
  - Что сделать: собрать `section.panel.money-spec-total[data-spec-total]` из `design.md` («Секция 3»): `h2.panel__title` «Только спеки» (значение `money.specTotalCaption` в ключе не меняется, заголовок панели сокращается в разметке), `span.panel__meta` — `money.specTotalComplete` или `money.specTotalIncomplete`, `p.money-spec-total__why` с `money.specTotalWhySmaller` (одна строка, 24 px), три части в одну строку через 32 px: «Задачи спек» (`money.specTasks`) `moneyCell(summary.specBudget.tasksRub)`, «Кондуктор» (`money.specTotal.conductor`), «Итого» (`money.specTotal.total`) с «≈» при `!complete`. Ключи **в обоих каталогах**: `money.specTotalWhySmaller` ru «Меньше главной цифры: здесь только траты, привязанные к спекам — задачи спек, оценка кредитов, кондуктор.», en «Smaller than the main figure: only spend tied to specs — spec tasks, the credit estimate, the conductor.»; `money.specTasks` ru «Задачи спек», en «Spec tasks». Карточка кредитов из этой группы удалена (переехала в задачу 6). Хуки `data-spec-total`, `data-spec-total-part="tasks|conductor|total"`, `data-spec-total-caption` сохраняются.
  - Контракт: `Задачи спек` (`specBudget.tasksRub`, 2527,72 ₽) и «задачи» из hero-подписи (`summary.cost.totalRub`, 3432,59 ₽) — разные имена на одном экране (R7.6); `chart.unavailable` здесь не используется; секция не рисуется вовсе при `specTotalCards === null` (пустой рамки нет); при нескольких пропущенных частях неполнота видна без раскрытия (R8.3).
  - Состояния («Только спеки»): блок `budget.summary` не пришёл → секции нет; кадр `error` → секции нет, код ошибки показывается в общем `data-block-error` страницы (`data-spec-total-caption` при `specTotalCards === null` не существует); ноль строк → `DASH` в частях, «Итого» `≈ 0,00 ₽` + `money.specTotalIncomplete`; одна строка → одна спека в разрезе, обычная сводка.
  - Владеющие тесты: `MoneyPage.test.ts:354-374` (`data-spec-total-part`, селекторы `.kpi-value` остаются рабочими; ожидания `"≈ 0,00?"`, `"6,00?"`, `"at least: a part is not known yet"` не меняются — их вывод держит `redesign-format`; `:373` — секция отсутствует без блока); новые кейсы: `[data-spec-total] .money-spec-total__why` печатает `money.specTotalWhySmaller` (ru и en); hero-подпись содержит «tasks» (`money.heroPartTasks`), секция — «Spec tasks» (`money.specTasks`), в полосе карточек голого слова «tasks» нет.
  - Приёмка: `npx vitest run src/pages/money` зелёный; `rg "money.specTotalWhySmaller|money.specTasks" web/src/shared/i18n` — по 2 совпадения (ru, en) на ключ.
  - _Type: ui_
  - _Requirements: 7.1, 7.6, 8.3_
  - _Tests: mvp_

- [ ] 8. Таблицы «Траты по проектам» и «Самые дорогие задачи»
  - Файлы: `web/src/pages/money/MoneyPage.vue` (секции `.money__projects`, `.money__bottom`, левая часть; `projectRows`, `topRows`).
  - Что сделать: «Траты по проектам» — на 12 колонок, 8 колонок таблицы (Проект 260 · Сессии 80 · Токены 110 · ₽ 110 · $ 90 · Руб 110 · Доля 90 · Сорт 80, `design.md` секции 5–6); «Самые дорогие задачи» — на 7 колонок (Задача 200 · Репо 140 · Итог 90 · Всего ₽ 100 · Работа 90 · Гейты 90) в `.money__bottom` слева, справа остаётся место под сводку спек (задача 9). Сырые подписи под таблицей проектов (`data-projects-alloc|residual|unknown`) остаются, пока они меняют чтение числа; оговорки о смешанных валютах переходят за «Как считается» (задача 5), здесь — только то, что меняет чтение. Токены в таблице проектов — `compactNum` (как сейчас); `title` с точным значением остаётся на `exactNum` (`MoneyPage.vue:717`, не трогать). Пустота — `.empty-cell`, не `EmptyState`, как в таблице состояний.
  - Контракт: заголовки колонок обеих таблиц и их хуки (`data-projects-table`, `data-projects-count`, `data-top-table`, `data-top-count`) сохраняются; счётчик «проектов 0» при нуле строк не печатается; `exactNum` не удаляется и не заменяется.
  - Состояния (по проектам): блок `money.by-project` не пришёл → `p.empty-cell` `money.projEmpty` («Сессий с ценой по проектам пока нет.»), страница жива; кадр `error` → `p.empty-cell` + `BlockError[data-block-error]`; ноль строк → та же фраза; одна строка → строка таблицы. (Дорогие задачи): блок `tasks.rows` не пришёл → `p.empty-cell` `money.empty` («Цены ещё не собраны»), топ не рисуется; кадр `error` → та же фраза + `BlockError`; ноль строк → та же фраза; одна строка → одна строка, топ из одного.
  - Владеющие тесты: `MoneyPage.test.ts:210-226` (проекты, 4 строки; `data-projects-*`), `:249-268` (медленный `money.by-project`: `.empty-cell` и остальная страница живёт), `:270-288` (кадр `money.by-project` заполняет таблицу), `:340-348` (топ/роли); новые кейсы: `.empty-cell` + `data-block-error` при кадре `error` на `money.by-project` и на `tasks.rows`.
  - Приёмка: `npx vitest run src/pages/money` зелёный; на странице нет `kpi-grid-3`/`kpi-grid-4`.
  - _Type: ui_
  - _Requirements: 9.1, 8.2_
  - _Tests: mvp_

- [ ] 9. Сводка спек и ссылка вместо таблицы
  - Файлы: `web/src/pages/money/MoneyPage.vue` (секция `.money__bottom`, правая панель «Стоимость по спекам»; `specRows`, `specsCountText`, `specsNoteText`; из шаблона удаляется `data-specs-table`), `web/src/pages/money/MoneyPage.test.ts`.
  - Что сделать: заменить таблицу семи колонок (спека/задач/слито/с ценой/потрачено/за слитую/токены) на сводку из `design.md` («Секции 5–6»): `p[data-specs-count]` с `money.specsCount` («задач 41 в 41 спеках»), средняя цена на спеку, кнопка-ссылка `a.btn` на `#/projects` с существующим ключом `overview.specsLink` («см. Проекты»), названием места назначения словами (R9.2). Читает `projects.list` → `summary.specs` (для счётчика). Таблица спек на `/money` не рисуется — её единственный дом `/projects/:repo` (`redesign-projects`, не эта спека); хук `data-specs-table` на `/money` не воссоздаётся, `data-specs-note` удаляется вместе с таблицей. Ссылка на `/projects` отделена от числа (отдельный элемент, не склейка «41см. Проекты»).
  - Контракт: `[data-specs-table]` на странице отсутствует; блок `projects.list` не заводится заново и не заменяется (`MONEY_BLOCKS` не меняется); при нуле строк ссылка на `/projects` остаётся.
  - Состояния (сводка спек): блок `projects.list` не пришёл → секции нет (по `design.md`: «Стоимость по спекам» скрыта), `.empty-cell` `money.specsEmpty` («Спек в ledger пока нет.») не рисуется как фальшивый ноль; кадр `error` → `.empty-cell` + `BlockError[data-block-error]` под заголовком панели; ноль строк → `.empty-cell` `money.specsEmpty`, ссылка остаётся; одна строка → «задач N в 1 спеке» + ссылка. **Расхождение таблицы клеток и `design.md`**: `requirements.md` для клетки «блок не пришёл» требует `.empty-cell` `money.specsEmpty`, `design.md` («Нулевые и единичные строки») — «секции нет». Исполнитель реализует `requirements.md` (побеждает при расхождении, шапка файла): `.empty-cell` `money.specsEmpty`; `design.md` приводит в соответствие `architect`.
  - Владеющие тесты: `MoneyPage.test.ts:229-233` (счётчик `data-specs-count` остаётся: «6 task(s) in 1 spec(s)»; ячейка таблицы `td:nth-child(5)` и текст `25,9 тыс.` **удаляются**, потому что таблицы нет — строки числового вывода форматтера не переписываются), `:266` (`data-specs-table` `exists()` меняется с `true` на `false`); новые кейсы: `[data-specs-table]` отсутствует и ссылка `a[href="#/projects"]` существует; ссылка не в том же текстовом узле, что число.
  - Приёмка: `npx vitest run src/pages/money` зелёный; `rg "data-specs-table" web/src/pages/money` — совпадения только в тесте (утверждение «отсутствует»).
  - _Type: ui_
  - _Requirements: 9.1, 9.2_
  - _Tests: mvp_

- [ ] 10. Приёмка страницы: сплошной прогон, `pending`-состояние, чек-лист состояний
  - Файлы: отчёт задачи; правки — только найденные расхождения в `web/src/pages/money/MoneyPage.vue` и `MoneyPage.test.ts`.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (страница читает `overview.money`, `budget.summary`, `projects.list` — форматтеры меняет `redesign-format`, подпись провайдеров — задача 2); пройти по таблице «Пустота и отказ по секциям» из `requirements.md` строкой на клетку и отметить, что видно; проверить строку «Страница целиком»: пока ни один блок страницы не пришёл (`store.has` пуст и `blockError` нулевой) — `data-money-pending` и `page.money.pending` («Читаем доску…»), ни одной секции; тот же `pending` — если у всех блоков кадр `error`; проверить, что новых id блоков нет, `data-status` берётся только из шести значений foundation, нет `kpi-grid-3`/`kpi-grid-4`.
  - Контракт: `MONEY_BLOCKS` не изменился (`meta.shell`, `overview.money`, `overview.trend`, `projects.list`, `money.by-project`, `tasks.rows`, `budget.summary`); ключи этой спеки — `chart.unavailable`, `money.costEmpty`, `money.specTotalWhySmaller`, `money.specTasks` — есть в обоих каталогах; `money.heroLabel` — один ключ, значение «Всего по данным провайдеров» (ru) / «Total across the providers' data» (en) в обоих каталогах; `exactNum` вызывается только на `MoneyPage.vue:717` (`title`).
  - Владеющие тесты: весь набор `web/`; `MoneyPage.test.ts:473-476` (`pending`, `[data-money-hero]` отсутствует до первого блока) остаётся без правок.
  - Приёмка: `npx vitest run` зелёный; `rg "chart.unavailable|money.costEmpty|money.specTotalWhySmaller|money.specTasks" web/src/shared/i18n` — по 2 совпадения на ключ; чек-лист по клеткам приложен к отчёту построчно (все 4 × 9 клеток таблицы); расхождений не осталось.
  - _Type: ui_
  - _Requirements: 7.1, 7.5, 9.1_
  - _Tests: mvp_
