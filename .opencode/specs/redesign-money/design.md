# Design: redesign-money

## Overview

Страница `#/money` отвечает на один вопрос: сколько стоит харнесс. Сегодня на ней две «главные суммы» без подписи охвата (37207.71 ₽ и ≈ 2528.87 ₽), три группы KPI разной нарезки (3 × 455 px и 4 × 338 px), девять абзацев-оговорок и таблица спек, дублирующая страницу «Проекты» (W-17, W-19, W-21, W-22, W-23).

Источник требований: `.opencode/specs/redesign-money/requirements.md` (R7.1–R7.7, R8.1–R8.3, R9.1–R9.2). Оболочка и токены — из `.opencode/specs/redesign-foundation/design.md`; новых токенов эта спека не вводит. Из общих компонентов страница использует только те, что реально лежат в `web/src/shared/ui`: `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart` (см. «Исправления относительно первой редакции»).

## Исправления относительно первой редакции

Шесть сознательных поправок, внесённых после того, как `tasks.md` сверил дизайн с репозиторием. Требования (`requirements.md`) не менялись.

1. **`money.heroLabel` не «ожидает ответа».** Значение «Всего по данным провайдеров» (D-7a) уже в master: оно пришло с merge обзора, лежит в обоих каталогах (`legacy.ru.json:345`, `legacy.en.json:343` — «All providers reported»). Откат — правка одной строки в двух каталогах. Причина: формулировка «сейчас — Подтверждено счётчиками» устарела и вводила исполнителя в заблуждение.
2. **Общих компонентов `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` нет.** `shared/ui` содержит `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart` и навигацию; foundation обещала больший набор и поставила меньший. Эта страница собирает разметку существующими классами и новых компонентов не вводит. Сохраняются семейства классов, на которые опираются тесты страницы: `kpi`, `kpi-head`, `kpi-label`, `kpi-value`, `kpi-sub`, `kpi-grid`, `kpi-hero`, `panel`, `panel-head`, `table-wrap`. Имена вида `panel__head`, `money-hero__*`, `money-spec-total__*` в деревьях ниже — это модификаторы поверх этих классов, а не замена им; везде, где ниже написано «`KpiCard`» или «`ChartFrame`», читать «блок на классе `kpi` / `panel`». Не построены и остаются за отдельной будущей единицей: `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` — добавлять их нужно осознанно, а не попутно с этой страницей. Причина: инвентарь foundation расходится с кодом, а выдуманный компонент сломал бы существующие тесты.
3. **Крючок `data-provider-block` занят.** Он уже стоит на подписи провайдера в `web/src/widgets/money-charts/CostChart.vue:66`, и три проверки (`MoneyPage.test.ts:243,299,306`) читают первый такой элемент. Раскрываемая область hero получает крючок `data-hero-detail`; `data-provider-block` остаётся за графиком. Причина: два элемента с одним крючком ломают `wrapper.find`.
4. **Сводка спек при отсутствии блока.** Раньше: «секции нет». Теперь по `requirements.md` (строка про «сводка спек»): `.empty-cell` с `money.specsEmpty`. Причина: требования главнее дизайна.
5. **Диапазон `MoneyPage.test.ts:188-246` — исключение.** `redesign-format` владеет в нём ожиданиями числовых строк; эта единица вправе менять только селекторы и размещение (`:229-233`, `:266`: `[data-specs-table]`, hero), числовые строки не трогаются. Причина: в диапазоне лежат hero- и `data-specs-table`-проверки, которые R7 и R9.1 ломают неизбежно.
6. **Новых ключей четыре, не три.** `requirements.md` называет три; берётся дизайн: `chart.unavailable`, `money.specTotalWhySmaller`, `money.costEmpty`, `money.specTasks`. Причина: `money.specTasks` («Задачи спек») нужен для R7.6, без него два «задачи» совпадают по подписи.

Композиция сверху вниз: один hero на всю ширину, одна полоса из четырёх карточек, вторичная поверхность «Только спеки», график интервалов, затем две таблицы и сводка спек. Ровно одна цифра претендует на главную (R7.1).

## Architecture

### Сетка страницы на 1440×900

Контент 1192 px (foundation: 12 колонок по 84.67 px, gap 16 px). Шапка 64 px, отступ контента 24 px.

| # | Секция | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|---|
| 1 | `.money__hero` | 12 | 168 px | одна цифра, подпись охвата, «Как считается» | R7.1, R7.5, R8.1 |
| 2 | `.money__kpi-band` | 12 | 124 px | 4 `KpiCard` по 3 колонки | R7.3, R7.4 |
| 3 | `.money__spec-total` | 12 | 152 px | вторичная поверхность «Только спеки» | R7.1 |
| 4 | `ChartFrame` «Затраты по интервалам» | 12 | 320 px | `CostChart` 240 px + подпись провайдеров | R8.1 |
| 5 | `.money__projects` | 12 | 340 px | таблица 8 колонок | R9.1 |
| 6 | `.money__bottom` | 12 | 360 px | «Самые дорогие задачи» (7) + «Стоимость по спекам» (5) | R9.1, R9.2 |

Вертикальные смещения: hero 88–256, полоса карточек 272–396, «Только спеки» 412–564, интервалы 580–900. До сгиба 900 px попадают все четыре слоя, кроме нижней части графика; таблицы начинаются на 916 px.

### Разрыв по ширине

| Ширина | Колонок | Полоса карточек | Секция 6 |
|---|---|---|---|
| ≥ 1280 px | 12 | 4 × 3 | 7 + 5 |
| 640–1279 px | 6 | 2 × 3, две строки | каждая панель на 6, столбиком |
| < 640 px | 1 | 1 × 12, четыре строки | по одной |

Полоса карточек — единственная KPI-сетка страницы; она же обслуживает требование R7.3 «одна адаптивная сетка». Класс — `kpi-grid` в `web/src/pages/money/MoneyPage.vue:909-926`, правило `grid-template-columns: repeat(4, minmax(0, 1fr))` и два `@media` (`max-width: 1279px` → 2, `max-width: 639px` → 1); модификаторы `kpi-grid-3` и `kpi-grid-4` удаляются вместе с применением в шаблоне (`:72,79,90`), `kpi-grid-hero` (`:926`) сохраняется.

### Радиусы на этой странице

Шкала и запрет литерала — foundation, «Радиусы: ни одного острого угла» (поправка владельца №4). Страница ступеней не выбирает.

| Элемент | Токен |
|---|---|
| `section.panel.money-hero[data-money-hero]` | `--r-md` |
| карточки полосы (`.kpi`) | `--r-md`; внутренний блик — `calc(var(--r-md) - 1px)` |
| `.money-spec-total` — вторичная поверхность «Только спеки» | `--r-md` |
| `button.money-hero__detail`, `.btn`, кнопка-ссылка на `#/projects` | `--r-sm` |
| `Segmented` «Дни / Недели» (кнопки 22 px) | `--r-sm` на каждой кнопке и на контейнере |
| `span.chip[data-tone="gray"]` «не измерено» в hero | `--r-pill` |
| `div.table-shell` — «Траты по проектам», «Самые дорогие задачи» | `--r-md`; разделители строк и `thead` остаются острыми |
| подпись провайдеров под графиком (`providerBlockView`) | без радиуса: это текст |
| `p.empty-cell`, `EmptyState` | без собственного радиуса: живут внутри панели или ячейки |

| График | Радиус |
|---|---|
| `CostChart` («Затраты по интервалам») | столбики `cornerRadius: [4,4,0,0]` в `itemStyle` серии; тултип `borderRadius: 8`; если серия станет стеком — радиусы только у верхнего сегмента |

## Components and Interfaces

### Секция 1 — hero

```
section.panel.money-hero[data-money-hero]
├─ div.money-hero__head
│  ├─ p.money-hero__caption              money.heroLabel
│  └─ span.chip[data-tone="gray"]        money.notMeasured — только когда цифры нет
├─ div.money-hero__body
│  ├─ div.money-hero__figure.mono         moneyCell(confirmedRub) + span.unit «₽»
│  └─ div.money-hero__side
│     ├─ p.money-hero__cohout             одна строка охвата
│     └─ button.money-hero__detail        money.detailSummary, aria-expanded
└─ div.money-hero__detail[data-hero-detail]       раскрываемая область
```

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `p.money-hero__caption` | ключ `money.heroLabel`; D-7a уже применён в обоих каталогах: «Всего по данным провайдеров» (ru) / «All providers reported» (en). Дизайн рисует ключ, а не строку: откат — правка одной строки в двух каталогах | `--type-small`, `--muted`, uppercase-off | R7.1 |
| `div.money-hero__figure` | `moneyCell(summary.money.confirmedRub)` + `span.unit` «₽»; при `null` — `DASH` 48 px и `money.notMeasured` подписью, ноль не печатается | `--type-display` 48 px/1.05, mono | R7.1, R7.5 |
| `p.money-hero__cohout` | «задачи 3432,59 ₽ · цена у 603 из 1433 строк» — `money.heroTasks` без хвоста «может отличаться…»; одна строка, ≤ 80 знаков | `--type-small`, `--muted` | R7.1, R8.1 |
| `button.money-hero__detail` | `money.detailSummary` («Подробнее»), `aria-expanded` | `.btn` высота 28 px | R8.1 |
| `div.money-hero__detail[data-hero-detail]` | строки `summary.money.rows[]` по провайдерам: имя, слагаемое, «счётчик месяца» или «сумма записанных сессий» — по строке | `--type-small`, mono 11 px для чисел | R7.7 |

Второй строки под цифрой нет вообще: «верхняя граница», когда она равна главной цифре, не показывается (R7.1 через R4.3), а «не привязано к задачам» и «Kiro ≈ …» живут только в раскрытии (D-8).

Раскрытие — `details`-подобное состояние кнопки: закрыто 0 px, открыто `auto`; анимация высоты не делается (см. «Движение»), потому что это текст, а не панель.

### Секция 2 — полоса из четырёх карточек

| Карточка | `data-kpi` | Главное число | Подпись | Статус | Реализует |
|---|---|---|---|---|---|
| «Работа воркеров» | `work` | `moneyCell(summary.cost.workRub)` + «₽», `--type-figure-lg` | «60 % · работа» (`eff.legendWork`) | `neutral` | R7.3 |
| «Рутинные гейты» | `gate-routine` | `moneyCell(summary.cost.gateRoutineRub)` + «₽» | «16 % · гейты» (`eff.legendGate`) | `neutral` | R7.3 |
| «Глубокие гейты» | `gate-deep` | `moneyCell(summary.cost.gateDeepRub)` + «₽» | `money.deepSub` («24 % от счёта») | `neutral` | R7.3 |
| «Кредиты (оценка)» | `credits` | `num(summary.credits.total, 2)` + «кр.» | `money.creditsNote` без числа: «отдельная единица, с рублями не складываются» | `neutral` | R7.4 |

**Решение дизайна, которое нужно назвать:** карточка «Кредиты (оценка)» переезжает из группы «Только спеки» в полосу из четырёх. Причина — R7.3 требует одну сетку на 4 колонки, а группа ролей состоит из трёх карточек: четвёртая ячейка иначе осталась бы пустой, и вернулась бы дыра, которую W-19 и называет. Состав полосы при этом не выдуман: все четыре значения — существующие пути `summary.cost` и `summary.credits`, и R7.4 прямо требует, чтобы кредиты стояли отдельно со своим правилом рядом. Группа «Только спеки» после переноса состоит из трёх частей, и это её собственный вид (см. секцию 3), а не KPI-сетка.

### Секция 3 — «Только спеки»

```
section.panel.money-spec-total[data-spec-total]
├─ header.panel__head
│  ├─ h2.panel__title                 money.specTotalCaption
│  └─ span.panel__meta                money.specTotalComplete | money.specTotalIncomplete
├─ p.money-spec-total__why             money.specTotalWhySmaller (новый ключ)
└─ div.money-spec-total__parts
   ├─ div.money-spec-total__part[data-spec-total-part="tasks"]
   ├─ div.money-spec-total__part[data-spec-total-part="conductor"]
   └─ div.money-spec-total__part[data-spec-total-part="total"]
```

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `h2.panel__title` | `money.specTotalCaption` («Итог по трём частям…»), сокращённый до «Только спеки» в `design`-тексте заголовка панели; само значение ключа не меняется | `--type-panel` | R7.1 |
| `p.money-spec-total__why` | `money.specTotalWhySmaller`: «Меньше главной цифры: здесь только траты, привязанные к спекам — задачи спек, оценка кредитов, кондуктор.» Одна строка, 24 px | `--type-small`, `--muted` | R7.1 |
| три части | «Задачи спек» (новый ключ `money.specTasks`, ru «Задачи спек», en «Spec tasks») `moneyCell(summary.specBudget.tasksRub)` · «Кондуктор» (`money.specTotal.conductor`) `moneyCell(conductorRub)` · «Итого» (`money.specTotal.total`) `moneyCell(totalRub)` с «≈» при `!complete` | `--type-figure` 22 px, mono, в одну строку через 32 px | R7.1, R7.6 |

«Задачи спек» — свой термин из §5.3 спеки, а не «задачи»: рядом с hero-подписью «задачи 3432,59 ₽» это два разных числа, и R7.6 требует разных имён. Здесь стоит «Задачи спек» и значение `summary.specBudget.tasksRub` (2 527,72 ₽ в замере); полоса карточек показывает `summary.cost` через свои карточки ролей и слова «задачи» не печатает.

Секция «Только спеки» не рисуется вовсе при `specTotalCards === null`: пустой рамки нет. Это не касается сводки спек из секции 6 — она при отсутствии блока показывает `.empty-cell` с `money.specsEmpty` (исправление 4).

### Секция 4 — интервалы

`ChartFrame` «Затраты по интервалам» на 12 колонок, 320 px: `h2` из `money.chartTitle`, справа `Segmented` «Дни / Недели» (22 px высоты кнопки, `--type-micro`), график `CostChart` высотой 240 px, под ним подпись провайдеров `providerBlockView` 12 px/1.45 в две строки максимум, остальное — в `title`. Реализует R8.1 (оговорки за раскрытием, на поверхности остаётся только подпись провайдера, потому что она меняет чтение цифры).

### Секции 5–6 — таблицы и сводка

| Панель | Колонки | Высота | Колонки таблицы (px) | Реализует |
|---|---|---|---|---|
| «Траты по проектам» | 12 | 340 px | Проект 260 · Сессии 80 · Токены 110 · ₽ 110 · $ 90 · Руб 110 · Доля 90 · Сорт 80 | R9.1 |
| «Самые дорогие задачи» | 7 | 360 px | Задача 200 · Репо 140 · Итог 90 · Всего ₽ 100 · Работа 90 · Гейты 90 | R9.1 |
| «Стоимость по спекам» | 5 | 360 px | **не таблица**: сводка и ссылка | R9.1, R9.2 |

«Стоимость по спекам» на этой странице — сводка: `p` с `money.specsCount` («задач 41 в 41 спеках»), средняя цена на спеку и кнопка-ссылка `a.btn` на `#/projects` с существующим ключом `overview.specsLink` («см. Проекты»). Сама таблица 7 колонок живёт на `/projects/:repo` (`redesign-projects`, R10.4) — R9.1 запрещает её здесь.

### Одно правило кредитов

Кредиты печатаются **одной формой**: `num(value, 2)` для числа и отдельный `span.unit` с `t("unit.credits")` («кр.»), никогда не склеенные в строку и никогда не с рублём.

| Место | Форма | Реализует |
|---|---|---|
| Карточка «Кредиты (оценка)» | `num(..., 2)` + `span.unit` «кр.» | R7.4 |
| Раскрытие hero, строка Kiro | `money.heroEstimate` — существующий текст с «кр.» внутри | R7.4 |
| Подпись `money.creditsNote` | без числа: «отдельная единица, с рублями не складываются» | R7.4 |

Правило запрещает три вещи: печатать кредиты через `money()`/`moneyCell()` (они добавляют «₽»), складывать кредиты с рублями в одной сумме, показывать кредиты без единицы.

## Data Models

Страница читает шесть id: `meta.shell`, `overview.money`, `overview.trend`, `projects.list`, `money.by-project`, `tasks.rows`, плюс `budget.summary` для секции 3 — итого семь, как в `MONEY_BLOCKS` (`pages/money/index.ts`). Новых id нет.

| Секция | Путь | Блок |
|---|---|---|
| hero цифра | `summary.money.confirmedRub` | `overview.money` |
| hero подпись | `summary.cost.totalRub`, `summary.overhead.taskPricedRows/taskRows` | `overview.money` |
| hero раскрытие | `summary.money.rows[]`, `summary.credits.valuation` | `overview.money` |
| карточки | `summary.cost.workRub/gateRoutineRub/gateDeepRub/deepSharePct`, `summary.credits.total` | `overview.money` |
| «Только спеки» | `summary.specBudget.tasksRub/conductorRub/totalRub/complete` | `budget.summary` |
| интервалы | `summary.days`, `summary.spend`, `summary.weeks` | `overview.trend` |
| по проектам | `summary.spendByProject` | `money.by-project` |
| дорогие задачи | `ledger` (топ-10 по `costRub`) | `tasks.rows` |
| сводка спек | `summary.specs` | `projects.list` |

### Нулевые и единичные строки

| Секция | Блок не пришёл | Кадр `error` | Ноль строк | Ровно одна строка |
|---|---|---|---|---|
| hero | `DASH` + `money.heroMissing`; «Как считается» скрыта | `DASH` + `BlockError[data-block-error]` | не применимо — не список | не применимо |
| карточки | четыре `DASH` + `data-status="unknown"` | то же + `BlockError` | `0,00 ₽` и `0,00 кр.` — настоящие счётчики | обычная отрисовка |
| «Только спеки» | секции нет | секции нет; `data-block-error` на `data-spec-total-caption` (`MoneyPage.vue:89`), если подпись отрисована | три части `DASH`, итог ≈ 0,00 ₽ + `money.specTotalIncomplete` | обычная сводка |
| интервалы | `EmptyState kind="empty"` с `money.costEmpty` | `kind="unavailable"` + `chart.unavailable` | тот же `money.costEmpty` | один столбик рисуется |
| по проектам | `p.empty-cell` с `money.projEmpty` | `p.empty-cell` + `BlockError` | та же фраза; счётчик «проектов 0» не печатается | одна строка таблицы |
| дорогие задачи | `p.empty-cell` с `money.empty` («Цены ещё не собраны») | `p.empty-cell` + `BlockError` | та же фраза | одна строка, топ из одного |
| сводка спек | `p.empty-cell` с `money.specsEmpty` | `p.empty-cell` + `BlockError` под заголовком | `money.specsEmpty` («Спек в ledger пока нет.») | «задач N в 1 спеке» |

Новые ключи этой спеки — четыре (в `requirements.md` названы три; берётся число из дизайна, исправление 6): `chart.unavailable`, `money.specTotalWhySmaller`, `money.costEmpty`, `money.specTasks` — все четыре в `ru` и `en`, вводятся здесь (страницы overview, harness и observability первые три цитируют). Существующие ключи, на которые опирается разметка: `money.heroLabel`, `money.heroTasks`, `money.heroMissing`, `money.notMeasured`, `money.detailSummary`, `money.work`, `money.gateRoutine`, `money.gateDeep`, `money.deepSub`, `money.creditsNote`, `money.specTotalCaption`, `money.specTotal.tasks`, `money.specTotal.conductor`, `money.specTotal.total`, `money.specTotalComplete`, `money.specTotalIncomplete`, `money.chartTitle`, `money.projTitle`, `money.projEmpty`, `money.top`, `money.topCaption`, `money.empty`, `money.specsTitle`, `money.specsCount`, `money.specsEmpty`, `overview.specsLink`, `eff.legendWork`, `eff.legendGate`, `unit.credits`, `unit.rub`.

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| `confirmedRub === null` | `DASH` 48 px + `money.notMeasured`; ноль не печатается | R7.1, R7.5 |
| `overview.money` не пришёл | hero `DASH`, четыре карточки `DASH`, «Только спеки» на месте (свой блок) | R7.5 |
| кадр `error` на `overview.money` | `DASH` + `BlockError` с кодом под цифрой | R17.3 foundation |
| `specBudget.complete === false` | «Итого» с «≈» и подпись `money.specTotalIncomplete` | R7.1 |
| `money.by-project` не пришёл, остальные пришли | таблица проектов в `money.projEmpty`, страница жива | R9.1 |
| `tasks.rows` не пришёл | «Дорогие задачи» в `money.empty`, топ не рисуется | R9.1 |
| `projects.list` не пришёл | секция «Стоимость по спекам» остаётся с `p.empty-cell` и `money.specsEmpty`, ссылка на `/projects` на месте | R9.2 |
| Ошибка рендера `CostChart` | `EmptyState kind="unavailable"`, страница не падает | R17.3 foundation |

## Testing Strategy

Режим `mvp`. Овнер — `web/src/pages/money/MoneyPage.test.ts`; строки `188-246` и `343-372` принадлежат `redesign-format` (вывод форматтеров). Исключение для `188-246`: ожидания числовых строк остаются за `redesign-format` и здесь не правятся, но эта единица вправе менять селекторы и размещение внутри диапазона (`:229-233`, `:266`), потому что R7 и R9.1 ломают hero- и `data-specs-table`-проверки (исправление 5).

| Проверка | Точка | Реализует |
|---|---|---|
| hero печатает одну цифру и одну строку охвата | `[data-money-hero] .money-hero__figure`, `.money-hero__cohout` | R7.1 |
| раскрытие показывает строки провайдеров, закрытое — нет | `[data-hero-detail]` (не `[data-provider-block]` — он за подписью графика) | R7.7 |
| полоса карточек — четыре в одну линию, сетка `repeat(4, …)` | `[data-money-kpis] .kpi` длиной 4; стиль проверяется в foundation-тесте токенов | R7.3 |
| кредиты без рублей и с единицей «кр.» | `[data-kpi="credits"]` не содержит «₽» | R7.4 |
| «Только спеки» печатает строку «почему меньше» | `[data-spec-total] .money-spec-total__why` | R7.1 |
| два числа «задачи» имеют разные подписи | hero-подпись содержит `money.heroPartTasks` («задачи»), секция 3 — `money.specTasks` («Задачи спек»); ни одна карточка полосы слова «задачи» не печатает | R7.6 |
| таблицы спек на странице нет | `[data-specs-table]` отсутствует | R9.1 |
| пустые состояния групп | `.empty-state--empty` в интервалах, `.empty-cell` в трёх таблицах | R8.1, R9.1 |
| `DASH` объясняется причиной в hero | `[data-money-hero]` содержит `money.heroMissing` без блока | R7.5 |

Не тестируется: пиксельные высоты секций, выравнивание колонок таблиц (проверяется глазами и детектором), раскрытие высоты hero-детали (анимации нет).
