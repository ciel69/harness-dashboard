# Design: redesign-overview

## Overview

Страница `#/overview` — единственный экран, который читают каждый день: главная денежная цифра, вывод («Вердикт») и четыре карточки процесса, затем динамика и качество. Сегодня это одна прокрутка 2 589 px, где вывод стоит **ниже** фактов, hero держит 4–5 строк прозы, а три числа повторяются дважды (W-7, W-8, W-11).

Источник требований: `.opencode/specs/redesign-overview/requirements.md` (R4.1–R4.6, R5.1–R5.6). Оболочка, токены, шесть значений `data-status`, `EmptyState`, `BlockError`, `Panel`, `KpiCard`, `ChartFrame` — из `.opencode/specs/redesign-foundation/design.md`; эта страница их только применяет.

Композиция: 12-колоночная сетка с gap 16 px (foundation, «Разрыв контента по ширине»). Всё, что выше первого графика, — одна секция «Итог»: hero + «Вердикт» в одном ряду, под ними четыре карточки, под ними строка окна и строка спек. Графики идут ниже и не претендуют на первый экран.

## Architecture

### Порядок секций и пролёты

| # | Секция | Колонки (из 12) | Высота | Содержимое | Реализует |
|---|---|---|---|---|---|
| 1 | `.overview__summary` | 12 | 200 px | hero (5 колонок) + «Вердикт» (7 колонок) | R5.1, R4.1–R4.3 |
| 2 | `.overview__kpi-row` | 12 | 120 px | 4 карточки по 3 колонки | R4.4, R5.2, R5.3 |
| 3 | `.overview__meta` | 12 | 44 px | строка окна + строка спек в одну линию | R4.4, R4.5 |
| 4 | `EfficiencyTrend` | 12 | 360 px | график + 4 статистики над ним | R5.1 (первый график — после вывода) |
| 5 | `.overview__split` | 12 | 320 px | `SpendChart` (7) + `ActivityHeatmap` (5) | — |
| 6 | `.overview__pair` | 12 | 280 px | `MergedFixChart` (6) + `ViolationsChart` (6) | — |

Между секциями 16 px (`--space-4`), внутри секции 12 px. Панели — `Panel` из foundation: фон `--panel`, граница 1 px `--line`, радиус 10 px, `padding: 16px`, без тени.

### Что видно на 1440×900 без прокрутки

Расчёт: шапка 64 px, `padding-top` контента 24 px, ширина контента 1240 px − 48 px отступов = 1192 px (колонка 84.67 px при 11 промежутках по 16 px).

| Слой | Смещение по вертикали | Итог |
|---|---|---|
| Шапка + отступ | 64 + 24 = 88 px | — |
| Секция 1 (hero + вердикт) | 88 … 288 px | целиком |
| Секция 2 (4 карточки) | 304 … 424 px | целиком |
| Секция 3 (окно + спеки) | 440 … 484 px | целиком |
| Секция 4 `EfficiencyTrend` | 500 … 860 px | заголовок, 4 статистики и верх графика |
| Секция 5 | 876 px … | за сгибом |

За сгибом 900 px остаются: нижняя треть `EfficiencyTrend`, `SpendChart`, `ActivityHeatmap`, `MergedFixChart`, `ViolationsChart`. Это и есть требование R5.1: вывод выше первого графика, а первый график начинается на 500 px, то есть целиком в первом экране по заголовку и по ключевым числам.

### Вёрстка по ширине

| Ширина | Сетка | Секция 1 | Секция 2 | Секция 5 / 6 |
|---|---|---|---|---|
| ≥ 1280 px | 12 колонок | hero 5 + вердикт 7 | 4 × 3 | 7 + 5, 6 + 6 |
| 1080–1279 px | 12 колонок | hero 5 + вердикт 7 | 2 × 6, две строки | 7 + 5, 6 + 6 |
| 640–1079 px | 6 колонок | hero 6, вердикт 6 | 2 × 3, две строки | каждая панель на 6 |
| < 640 px | 1 колонка | hero, вердикт | 1 × 4 | по одной |

Пустых ячеек нет ни в одном режиме: при 1080–1279 px ряд карточек делится 2 + 2, при < 640 px — на четыре отдельные строки.

## Components and Interfaces

### Секция 1 — hero + «Вердикт»

```
div.overview__summary
├─ section.panel.money-hero[data-hero]            (grid-column: span 5)
│  ├─ p.money-hero__caption                        money.heroLabel → «Всего по данным провайдеров»
│  ├─ div.money-hero__figure.mono                  одна цифра, --type-display
│  ├─ p.money-hero__cohout                          подпись охвата, --type-small, --muted
│  └─ button.money-hero__detail[aria-expanded]      «Как считается»
└─ section.panel.verdict[data-verdict]            (grid-column: span 7)
   ├─ header.panel__head
   │  ├─ h2.panel__title                           overview.verdict
   │  └─ span.chip[data-tone]                      одно из шести значений, R16.1
   ├─ p.verdict__detail[data-verdict-detail]        только имена сработавших проверок
   └─ p.verdict__limits                           limit-значения, не измеренные
```

**Hero — одна цифра** (R4.1). Элементы:

| Элемент | Текст / содержимое | Размер | Реализует |
|---|---|---|---|
| `p.money-hero__caption` | ключ `money.heroLabel`; значение меняется на «Всего по данным провайдеров» по D-7a — **предложение ждёт подтверждения владельца**; если он откажет, остаётся «Подтверждено счётчиками», и больше ничего не меняется | `--type-small`, `--muted`, `letter-spacing: .04em` | R4.6 |
| `div.money-hero__figure` | `moneyCell(summary.money.confirmedRub)` + `span.unit` «₽» | `--type-display` (48 px/1.05), mono, `tabular-nums` | R4.1, R4.6 |
| `p.money-hero__cohout` | одна строка: `money.heroTasks` без части «может отличаться…» — «задачи 3432,59 ₽ · цена у 603 из 1433 строк» | `--type-small`, `--muted`, до 80 знаков | R4.1, R4.4 |
| `button.money-hero__detail` | `money.detailSummary` («Подробнее») → раскрывает второй элемент: строки `summary.money.rows[]` по провайдерам | `.btn`, высота 28 px | R7.1, R7.7 (в части `overview`) |

Правил три и они жёсткие: цифра одна; строк под ней **не больше двух**, каждая ≤ 80 знаков (R4.1); строки «верхняя граница», если она равна главной цифре, нет вовсе (R4.3). Проза «может отличаться от трат там, где строка смешала валюты», «Kiro ≈ 28541…», «не привязано 69.6% общего счёта» из hero уходит целиком — в «Как считается» (D-8, R4.2).

**«Вердикт» — без чисел замера** (R5.1, R5.2). Содержимое:

| Элемент | Что печатает | Чего не печатает | Реализует |
|---|---|---|---|
| `span.chip[data-tone]` | одно из шести значений §5.1, худшее из измеренных | — | R5.3 |
| `p.verdict__detail[data-verdict-detail]` | перечень **имён** сработавших проверок: «Время на задачу · Задачи на переделку · Нарушения правил», через « · » | измеренных значений: ни 109.3, ни 29.8 %, ни 202 | R5.2 |
| `p.verdict__limits` | лимиты политики: «Лимиты: 30 мин на задачу, 10 % переделок, 0 нарушений» (ключ `verdict.limitsNote`, сегодняшний текст без «Те же числа подсвечивают чипы выше») | измеренных значений | R5.3 |

Убирается легенда из трёх точек (`swatch-red|yellow|green`, `OverviewPage.vue:78`): шкала теперь одна и читается по чипам ниже, а не по отдельной легенде (W-10).

### Секция 2 — карточки процесса

`div.overview__kpi-row` из четырёх `KpiCard` (foundation), каждая `grid-column: span 3`, высота 120 px.

| Карточка | `data-kpi` | Главное число | Подпись | Статус | Реализует |
|---|---|---|---|---|---|
| «Слитые задачи» | `merged` | `int(summary.counts.merged)` | `overview.mergedSub` без изменений | `neutral` | R4.4 |
| «Время на задачу» | `work` | `num(summary.workP90.value, 1)` + «мин» | `overview.workSub`: «90 % задач закрылись быстрее · цель 30 мин · замерено 443 из 498» | `red` / `yellow` / `sparse` / `green` / `unknown` | R5.3, R5.4 |
| «Задачи на переделку» | `fix` | `num(summary.fixShare.value, 1)` + «%» | `overview.fixSub` | то же | R5.3, R5.4 |
| «Нарушения правил» | `violations` | `int(summary.violations.total)` | `byKind` через « · », при нуле — `viol.none` | `red`, при нуле `neutral` + `status.none` | R5.3 |

Статус карточки вычисляется один раз, здесь же, и в «Вердикте» не пересчитывается (R5.6): карточка и вердикт читают `overview.kpi` и `overview.violations`, вердикт берёт уже посчитанные статусы.

**Пятая карточка «За слитую задачу» на этой странице не стоит.** Требование R4.4 и D-4a её сохраняют, но композиция выше отдаёт ряд четырём карточкам, а «за слитую задачу» переезжает в строку меты (секция 3) как ссылка-значение: «За слитую задачу ≈ 85,81 ₽ → /money». Это не отмена D-4a (карточка остаётся в продукте), а её место: одна денежная цифра на экране — hero, второй денежной карточке рядом с ним не место. Пятая карточка **читает `budget.summary`** (`summary.specBudget.perMergeRub`) — id существует и уже входит в `OVERVIEW_BLOCKS` (`pages/overview/index.ts`), новых id не заводится.

### Секция 3 — мета-строка

`p.overview__meta` — одна строка, `display: flex; gap: 24px; align-items: baseline`, `--type-small`, `--muted`, высота 20 px:

| Часть | Содержимое | Реализует |
|---|---|---|
| окно | `overview.period`: «Данные за 13.11 – 28.11.2026: дней 16, задач 498» | R4.4 |
| спеки | `overview.specsOnDisk` + отдельный элемент-ссылка «Проекты» через 12 px-разрыв, а не склейкой | R4.5 |
| за слитую | «За слитую задачу ≈ 85,81 ₽» + ссылка на `/money` | R4.4, D-4a |

При `count <= 0` часть «спеки» скрывается целиком (`specsLine === null`, R4.5 и таблица пустот спеки), остальные две остаются.

### Секции 4–6 — графики и качество

| Секция | Компонент | Высота графика | Что над графиком | Реализует |
|---|---|---|---|---|
| 4 | `EfficiencyTrend` в `ChartFrame` | 260 px (`BaseChart` default, `BaseChart.vue:98`) | `h2.panel__title` «Эффективность», строка `eff.caption` под графиком, 4 статистики `div.eff-stats` над графиком (каждая 84 px) | — |
| 5 | `SpendChart` (7 колонок) | 220 px | заголовок «Траты по дням», окно справа | — |
| 5 | `ActivityHeatmap` (5 колонок) | 220 px | заголовок с подписью «Активных дней за год: N · действий: M» | — |
| 6 | `MergedFixChart` (6) | 200 px | заголовок «Слито задач против задач с переделкой» | — |
| 6 | `ViolationsChart` (6) | 200 px | заголовок «Нарушения по правилам» | — |

Высота графиков уменьшена против сегодняшних 470/436/351/395 px (замер 28.11.2026): страница перестаёт быть 2 589 px, сохраняя все пять визуализаций.

## Data Models

Страница читает семь id, ни одного нового: `meta.shell`, `overview.kpi`, `overview.violations`, `overview.money`, `overview.specs`, `overview.trend`, `overview.activity`, плюс `budget.summary` для пятой карточки (существующий, в `OVERVIEW_BLOCKS`).

| Секция | Путь | Блок |
|---|---|---|
| hero, цифра | `summary.money.confirmedRub` | `overview.money` |
| hero, подпись | `summary.cost.totalRub`, `summary.overhead.taskPricedRows`, `summary.overhead.taskRows` | `overview.money` |
| «Как считается», провайдеры | `summary.money.rows[]` | `overview.money` |
| вердикт | `summary.workP90`, `summary.fixShare`, `summary.violations`, `summary.limits` | `overview.kpi`, `overview.violations` |
| «Слитые» | `summary.counts.merged/rows/active/closed` | `overview.kpi` |
| «Время» | `summary.workP90.value/limit/n/status` | `overview.kpi` |
| «Переделки» | `summary.fixShare.value/limit/withFix/merged/status` | `overview.kpi` |
| «Нарушения» | `summary.violations.total/byKind/status` | `overview.violations` |
| окно | `summary.window.from/to/days/rows` | `overview.kpi` |
| спеки | `summary.specsOnDisk.count/undispatched/stale` | `overview.specs` |
| за слитую | `summary.specBudget.perMergeRub/merged` | `budget.summary` |
| траты | `summary.days`, `summary.spend`, `summary.weeks` | `overview.trend` |
| активность | `summary.activity` | `overview.activity` |

### Нулевые и единичные строки по секциям

Правило состояний — foundation, «Пустая секция и ошибка блока». Здесь — что конкретно видно (R17 делегирует проверку этой спеке).

| Секция | Блок не пришёл | Кадр `error` | Ноль строк / ноль значения | Ровно одна строка |
|---|---|---|---|---|
| hero | `DASH` 48 px + `money.heroMissing` с перечнем отсутствующих частей; «Как считается» скрыта | `DASH` + `BlockError` с кодом под цифрой | Не применимо: hero не список. `confirmedRub = null` — тот же `DASH` + `money.notMeasured` | Не применимо |
| «Вердикт» | чип `data-status="unknown"`, текст `verdict.unknown` («данных пока нет»), лимиты печатаются | то же + `BlockError` | Не применимо: вердикт — не список; при всех нулях чип `green` и `verdict.allOk` | Не применимо |
| «Слитые» | `DASH`, `data-status="unknown"` | `DASH` + `BlockError` | `0` — **исключение R17.1**, настоящий счётчик; подпись `overview.mergedSub` с «слито 0» | обычная отрисовка |
| «Время» | `DASH`, `data-status="unknown"` | то же + `BlockError` | `0,0 мин` + статус `green`, если лимит не нарушен; при `n = 0` — `sparse` или `unknown` по R5.4 | обычная отрисовка |
| «Переделки» | `DASH`, `data-status="unknown"` | то же + `BlockError` | `0,0 %` + `green` (ноль переделок — хорошая новость) | обычная отрисовка |
| «Нарушения» | `DASH`, `data-status="unknown"` | то же + `BlockError` | `0` + чип `status.none` («нет») + `viol.none` в подписи | обычная отрисовка |
| строка «спеки» | скрыта | скрыта + `data-block-error` на `[data-specs]` | скрыта: ноль спек не печатается (не счётчик) | «спеки на диске: 1, без задач 0» |
| `EfficiencyTrend` | `EmptyState kind="empty"` с `ovw.trend.empty`, заголовок панели остаётся | `EmptyState kind="unavailable"` с `chart.unavailable` (ключ вводит `redesign-money`, здесь цитируется) | пусто по правилу «нет серии»: та же пустота, что «блок не пришёл» | один столбик рисуется, `EmptyState` нет |
| `SpendChart` | `EmptyState kind="empty"` с `spend.noDays` («Нет данных о тратах») | `unavailable` + `chart.unavailable` | `spend.noDays` — ноль дней и есть причина | один столбик |
| `ActivityHeatmap` | `EmptyState kind="empty"`, заголовок «Активных дней за год: 0» | `unavailable` + `chart.unavailable` | сетка года рисуется, подпись «Активных дней за год: 0 · действий: 0» — настоящий счётчик | обычная сетка |
| `MergedFixChart` | `EmptyState kind="empty"` | `unavailable` + `chart.unavailable` | пусто по «нет серии» | один столбик |
| `ViolationsChart` | `EmptyState kind="empty"` | `unavailable` + `chart.unavailable` | `viol.none` («нарушений не записано»), график не рисуется | одна точка |

### Где живёт единственное вхождение значения (R5.2)

Требование: среди первых двух секций не более одной печатает путь. Реализация:

| Значение | Единственный носитель в DOM | Что рядом не печатает его |
|---|---|---|
| `summary.workP90.value` (28.65 при фикстуре «золотой доски») | `[data-kpi="work"] .kpi-card__value` | `[data-verdict-detail]` содержит только имена проверок; `[data-verdict] span.chip` — слово статуса |
| `summary.fixShare.value` | `[data-kpi="fix"] .kpi-card__value` | то же |
| `summary.violations.total` | `[data-kpi="violations"] .kpi-card__value` | то же; `byKind` в подписи карточки — разбивка, не повтор итога |
| `summary.workP90.limit` (30) | `[data-verdict-limits]` и `overview.workSub` | Это лимит, а не замер: повтор допустим и назван в R4.4 |

Проверка (один `mvp`-случай): на фикстуре `OverviewPage.test.ts` строка `"28.6"` встречается в `wrapper.html()` ровно один раз до `[data-widget="efficiency"]`; в `[data-verdict-detail]` её нет.

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| `overview.money` не пришёл | hero `DASH` + `money.heroMissing`; остальные секции живут | R4.1, R17 |
| `overview.money` прислал `confirmedRub: null` | `DASH` + `money.notMeasured`, ноль не печатается | R4.1 |
| `overview.money` кадр `error` | `DASH` + `BlockError[data-block-error="<code>"]` | R17.3 |
| `overview.kpi` не пришёл | «Время» и «Переделки» `DASH` + `data-status="unknown"`; вердикт `unknown`; строка окна `overview.periodEmpty` | R17.4, R5.3 |
| `overview.violations` не пришёл | карточка «Нарушения» `DASH` + `unknown`; вердикт считает по двум оставшимся | R5.6 |
| `perMergeRub === null` | в мете-строке `DASH` + `overview.perMergeSpecUnknown` («Не посчитано: итог спеки неполный…») | R4.4, D-4a |
| `summary.specsOnDisk.count = 0` | часть «спеки» скрыта | R4.5 |
| Любая пустота в графике | `EmptyState` с одной из трёх причин (`empty`/`unavailable`/`loading`), нулевая ось не рисуется | R17.1 |
| Внутренняя ошибка рендера виджета | панель показывает `EmptyState kind="unavailable"` + `chart.unavailable`, страница не падает (сегодня так работает `BaseChart`) | R17.3 |

## Testing Strategy

Режим `mvp`. Файл `web/src/pages/overview/OverviewPage.test.ts` — овнер; фикстура импортируется как `import golden from "@golden/state.json"` (строка 21; алиас — `tsconfig.json:20`, `vite.config.ts:55`).

| Проверка | Точка | Реализует |
|---|---|---|
| hero печатает одну цифру `862.48`, подпись охвата не длиннее 80 знаков, строк под ней ≤ 2 | `[data-hero] .money-hero__figure`, `[data-hero] .money-hero__cohout` | R4.1 |
| строки «верхняя граница» нет, когда она равна цифре | `[data-hero]` не содержит `money.heroUpper` | R4.3 |
| оговорки достижимы только по «Как считается» | `[data-hero] .money-hero__detail` → раскрытый блок с `summary.money.rows[]` | R4.2, D-8 |
| «Вердикт» стоит выше первого графика | `wrapper.find("[data-verdict]").element.compareDocumentPosition(chart)` — `verdict` раньше `[data-widget="efficiency"]` | R5.1 |
| значение `28.6` встречается один раз до графика | `wrapper.html()` до `[data-widget="efficiency"]` | R5.2 |
| `data-status` карточки «Время» = `sparse` (фикстура: `workP90.n = 4`, `status = "yellow"`) | `[data-kpi="work"]` | R5.4 |
| `data-status` «Нарушения» = `red`, `unknown` без блока | строки 155 и 206 файла сохраняются | R5.3 |
| `—` объясняется причиной | `[data-kpi="perMerge"]` при `perMergeRub: null` печатает `overview.perMergeSpecUnknown` | R4.4, D-4a |
| три состояния графиков | `.empty-state--empty`, `.empty-state--unavailable`, `.empty-state--loading` на `[data-widget="spend"]` | R17.1 |
| ноль строк не печатает `0` в hero, но печатает в «Слитых» | `[data-hero]` = `DASH`, `[data-kpi="merged"]` = `0` | R17.1 |

Не тестируется: пиксельная высота секций, порядок виджетов в DOM сверх одного сравнения «вердикт раньше первого графика», анимация появления (foundation гасит её при `prefers-reduced-motion`).

Новые ключи, которые эта спека вводит: только `overview.blockError` (из требований). `chart.unavailable` цитируется и принадлежит `redesign-money`. Существующие ключи, на которые опирается разметка: `money.heroLabel`, `money.heroTasks`, `money.heroMissing`, `money.notMeasured`, `money.detailSummary`, `overview.verdict`, `verdict.*`, `overview.merged`, `overview.mergedSub`, `overview.workP90`, `overview.workSub`, `overview.fixShare`, `overview.fixSub`, `overview.violations`, `overview.perMerge`, `overview.perMergeSpecUnknown`, `overview.period`, `overview.periodEmpty`, `overview.specsOnDisk`, `overview.specsLink`, `viol.none`, `spend.noDays`, `ovw.trend.empty`, `status.none`, `status.sparse`, `status.unknown`.
