# Design: redesign-projects

## Overview

Три адреса одной страницы: индекс `#/projects` (44 карточки в одной сетке, без `section`, без сортировки), страница проекта `#/projects/<repo>` (четыре KPI, две таблицы по спекам, график по дням) и глубокий адрес `#/projects/<repo>/spec/<name>` (карточка спеки поверх страницы проекта). Сегодня у индекса 0 `<section>` и 2 358 px прокрутки, у проекта — 10 колонок в таблице спек на 1 390 px.

Источник требований: `.opencode/specs/redesign-projects/requirements.md` (R10.1–R10.5). Оболочка, токены, `Panel`, `KpiCard`, `EmptyState`, `BlockError`, `TableShell`, `ChartFrame` — из `.opencode/specs/redesign-foundation/design.md`. Новых токенов нет.

Главное решение: **индекс — сетка карточек с одной главной цифрой на карточку** (R10.2), и этот же `item.totalRub` задаёт порядок (R10.1). Сортировка не прячется в настройки: она объявлена строкой над сеткой и повторяется в подписи каждой карточки через `title`.

## Architecture

### Индекс: сетка

| Ширина | Колонок | Ширина карточки | Сетка | Реализует |
|---|---|---|---|---|
| ≥ 1280 px | 4 | 277–286 px | `repeat(auto-fill, minmax(272px, 1fr))`, gap 16 px. Пол — **272, а не 280**, по замеру: при окне 1440 содержимое оболочки 1158 px (1440 − 224 px рельса − 2 × 24 px отступа − 10 px скроллбара), а четыре карточки по 280 px и три зазора по 16 требуют 1168 px, то есть на 10 px больше — с полом 280 сетка отдавала три карточки по 375 px, ровно обратное «четыре в ряд». С полом 272 при том же окне выходит четыре дорожки по 277,5 px ((1158 − 3 × 16) / 4); от 1488 px содержимое упирается в `--content-max` и перестаёт расти — 1192 px дают 286 px на карточку | R10.1 |
| 1080–1279 px | 3 | 300–320 px | то же правило, контент 984–1184 px даёт 3 колонки | R10.1 |
| 640–1079 px | 2 | 300–460 px | то же правило | R10.1 |
| < 640 px | 1 | 100 % | то же правило | R10.1 |

Высота карточки 168 px: заголовок 24, сумма 44, четыре строки по 22, нижняя отбивка 10. Сетка не пересчитывается вручную — `auto-fill` даёт ровно эти числа на указанных ширинах.

Над сеткой — `.projects__index-head` высотой 40 px: `h2.projects__title` (`--type-title` «Проекты»), справа `p.projects__sort` с ключом `projects.sortSpend` (новый). Это **подпись, не кнопка**: R10.1 фиксирует один порядок — убывание по `totalRub` с разрешением равенства по имени, — поэтому переключать нечего, и элемент управления, который ничего не меняет, был бы обманом. При желании владельца сменить сортировку это будет новая спека с полем `PageRoute`-подобного контракта, а не скрытый режим в этой странице.

### Индекс: карточка

```
a.project-card[data-project-card]
├─ div.project-card__head
│  ├─ span.project-card__name            repo
│  └─ span.project-card__go              «→»
└─ div.project-card__figure.mono          moneyCell(item.totalRub) + span.unit «₽»  (главная цифра)
   div.project-card__rows
   ├─ div.project-card__row               Задачи · int(item.tasks)
   ├─ div.project-card__row               projects.perMerge · item.perMergedRub
   ├─ div.project-card__row               projects.pricedKpi · «price / tasks»
   └─ div.project-card__row               projects.overheadLabel · item.overheadRub
```

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `span.project-card__name` | `repo` как есть | `--type-body` 13.5 px, 600 | R10.2 |
| `div.project-card__figure` | `moneyCell(item.totalRub)` + `span.unit` «₽»; при `totalRub === null` — `DASH` | `--type-figure-lg` **32 px/1.1**, mono; это единственное число такого размера в карточке | R10.2 |
| `div.project-card__row` | четыре пары «подпись — значение», значение mono `--type-small` | 22 px высоты, `--muted` подпись | R10.2 |
| `a.project-card` | вся карточка — ссылка на `#/projects/<repo>` | фон `--panel`, граница 1 px `--line`, радиус `var(--r-md)`, без тени | R10.2 |
| наведение | фон `--raised`, без сдвига и без тени | переход `background 150ms var(--ease-out)` | — |

Главное поле — **то же `item.totalRub`**, которое задаёт сортировку (R10.1 и R10.2 называют одно поле). Это то, что печатает `cardSpend` в `.pc-spend` (`ProjectsPage.vue:398`); подписи `projects.total` в карточке нет — цифра говорит сама, а расшифровка слагаемых живёт в `title` (сегодняшний `spendTitle`: «OpenCode … · вне задач … · Kiro ≈ …»).

Вторичное по весу: `projects.tasksKpi`, `projects.perMerge`, `projects.pricedKpi`, `projects.overheadLabel`. Токены на карточке печатаются словом через `compactNum` («12,4 млн»), а не суффиксом `M` (R10.3).

### Страница проекта

| Область | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|
| `.project__head` | 12 | 64 px | `a.back-link` «Все проекты», `span.project__meta` (`projects.meta`), `h2.project__title` = repo | R10.5 |
| карточка спеки `#/projects/<repo>/spec/<name>` | 12 | 148 px | `Panel` «Спека» + три бюджетные ячейки | R10.4 |
| `.project__kpis` | 12 (4 × 3) | 112 px | 4 `KpiCard`: «Потрачено всего», «₽ за слитую», «Задачи», «Цена известна» | R10.2 |
| `p.project__overhead` | 12 | 24 px | строка «вне задач: …» | — |
| `Panel` «Спеки проекта» (ledger) | 12 | по строкам | таблица 7 колонок | R10.4 |
| `Panel` «Спеки на диске» | 12 | по строкам | таблица 5 колонок, **под** ledger-таблицей | R10.4 |
| `ChartFrame` график по дням | 12 | 260 px | `ProjectChart` | — |

Порядок «Спеки проекта» → «Спеки на диске» → график: сначала то, что стоит денег, потом то, что лежит на диске, потом динамика.

### Таблица спек: семь колонок и три уехавшие

| Колонка | Ключ | Ширина px | Остаётся | Реализует |
|---|---|---|---|---|
| Спека | `projects.colSpec` | 300 | да | R10.4 |
| Задач | `money.colTasks` | 90 | да | R10.4 |
| Слито | `money.colMerged` | 90 | да | R10.4 |
| С ценой | `money.colPricedShort` | 110 | да | R10.4 |
| Потрачено, ₽ | `projects.colSpent` | 130 | да | R10.4 |
| ₽ за слитую | `money.colPerMergeShort` | 130 | да | R10.4 |
| Токены | `money.colTokensShort` | 130 | да | R10.4 |
| полная цена ≈ | `projects.colFullPrice` | — | **уходит** в карточку спеки и в раскрытие строки | R10.4 |
| кондуктор | `projects.colConductor` | — | **уходит** туда же | R10.4 |
| кредиты | `projects.colCredits` | — | **уходит** туда же | R10.4 |

Сумма семи колонок — 980 px в контейнере 1 240 px: 260 px остаётся воздухом, и таблица перестаёт быть 10-колоночной простынёй. Числовые колонки — `--type-small` mono с `tabular-nums`, выравнивание правое; «Спека» — `--type-body`, 600.

Раскрытие строки: `<tr class="spec-row" tabindex="0">` + вторая строка `<tr class="spec-row__detail">` с тремя уехавшими значениями в три ячейки по 130 px; раскрывается по клику/`Enter`, `aria-expanded` на первой строке. Карточка спеки (`#/projects/<repo>/spec/<name>`) показывает те же три значения всегда — она и есть «раскрытие по умолчанию» для одной спеки.

### Существующие хуки, которые сохраняются

`data-project-card` (новый, на карточке индекса), `data-project-grid` (сетка), `data-project-detail`, `data-project-title`, `data-project-meta`, `data-project-kpis`, `data-project-overhead`, `data-project-specs` (ledger-таблица), `data-project-specs-count`, `data-project-specs-disk`, `data-project-specs-disk-count`, `data-spec-card`, `data-spec-card-name`, `data-projects-missing`, `data-projects-pending`, `data-budget-total`, `data-budget-conductor`, `data-budget-credits`, `data-budget-loop`.

### Радиусы на этой странице

Шкала и запрет литерала — foundation, «Радиусы: ни одного острого угла» (поправка владельца №4). Страница не выбирает ступеней.

| Элемент | Токен |
|---|---|
| `a.project-card` (индекс, 168 px) | `--r-md`; наведение меняет только фон, радиус не трогает |
| `Panel` — карточка спеки, «Спеки проекта», «Спеки на диске» | `--r-md` |
| `ChartFrame` графика по дням | `--r-md` |
| карточки `.kpi` страницы проекта | `--r-md`; внутренний блик — `calc(var(--r-md) - 1px)` |
| `div.table-shell` двух таблиц спек | `--r-md` |
| `a.back-link` | без радиуса: это текст со стрелкой, а не кнопка |
| `tr.spec-row` и `tr.spec-row__detail` | `--r-sm` на фоне раскрытой строки; `border-top` между строками остаётся острым |
| `span.chip` (если появится статус спеки) | `--r-pill` |
| `.empty-cell`, `EmptyState` | без собственного радиуса |

| График | Радиус |
|---|---|
| `ProjectChart` (столбики по дням проекта) | `cornerRadius: [4,4,0,0]` в `itemStyle` серии; тултип `borderRadius: 8`; при добавлении второй серии, стековой — радиусы только у верхнего сегмента |

## Components and Interfaces

Индекс использует `a.project-card`; страница проекта — `Panel`, `KpiCard`, `TableShell`, `ChartFrame` из foundation.

| Компонент | Слоты | Где |
|---|---|---|
| `a.project-card` | `name`, `figure`, `unit`, `rows` | индекс |
| `Panel` | `title`, `meta`, `default`, `footer` | все панели проекта |
| `TableShell` | `head`, `body`, `empty` | «Спеки проекта», «Спеки на диске» |
| `ChartFrame` | `title`, `meta`, `chart`, `caption`, `empty` | график по дням |
| `EmptyState` | `title`, `body`, `action` | пустой индекс, неизвестный репо, пустая таблица |

Слоты не расширяются: всё, что нужно карточке, укладывается в её собственные элементы.

## Data Models

Страница читает четыре id: `projects.list`, `overview.specs`, `tasks.rows`, `budget.summary` — как в `PROJECTS_BLOCKS` (`pages/projects/index.ts`). Новых id нет.

| Область | Путь | Блок |
|---|---|---|
| индекс, карточки | `summary.projects[]` (`repo`, `totalRub`, `tasks`, `perMergedRub`, `priced`, `overheadRub`, `specs`, `tokens`) | `projects.list` |
| сортировка | `item.totalRub`, при равенстве `item.repo` через `a.localeCompare(b, "ru")` | `projects.list` |
| KPI проекта | `summary.projects` по `repo` | `projects.list` |
| карточка спеки | `summary.specs` (строка по имени) + `summary.specBudget.items` | `projects.list`, `budget.summary` |
| «Спеки проекта» | `summary.specs` + три бюджетных ячейки + строки `ledger` этого репо | `projects.list`, `budget.summary`, `tasks.rows` |
| «Спеки на диске» | `summary.specsOnDisk.items` | `overview.specs` |
| график по дням | строки `ledger` выбранного репо | `tasks.rows` |

Сортировка — `fact` по R10.1: убывание `totalRub`, `null` в конец, при равенстве `localeCompare(b, "ru")`. Порядок зависит от локали, и это принято: имена репозиториев латинские, `ru` сортирует их по кодовой точке, что совпадает с сегодняшним порядком сервера.

### Ноль, один проект и отсутствующий блок

| Состояние | Что видно | Реализует |
|---|---|---|
| `projects.list` не пришёл | `.empty-cell` с `projects.empty` («Проектов в ledger пока нет.»); при первой загрузке — `data-projects-pending` с `page.projects.pending` («Читаем доску…») | R10.1, R17.4 foundation |
| кадр `error` на `projects.list` | `.empty-cell` + `BlockError[data-block-error="<code>"]` | R17.3 foundation |
| ноль проектов | тот же `projects.empty` — и есть ноль проектов; сетки нет | R10.1 |
| ровно один проект | сетка из одной карточки шириной в одну дорожку (277,5 px при 1440, 286 px на пределе `--content-max`), не растягивается на всю строку (`auto-fill`, не `auto-fit`) | R10.1 |
| репо в адресе не найден | `data-projects-missing` + `projects.missing` («Проекта {repo} в ledger нет. Показаны все проекты.»), **все карточки остаются на экране** | R10.5 |
| `specName` не найден в проекте | карточка спеки есть, внутри `projects.specNotFound` («Спека «{name}» не найдена в этом проекте») | R10.4 |
| ноль строк в «Спеки проекта» | `.empty-cell` с `projects.specsEmpty`; таблица не рисуется, заголовков нет | R10.4 |
| одна строка | одна строка с семью ячейками; раскрытие доступно так же | R10.4 |
| ноль строк в «Спеки на диске» | панель **скрыта целиком** (`v-if="diskRows.length"` сегодня); нулевой счётчик не печатается | R10.4 |
| ноль дней в графике | `EmptyState kind="empty"` с `projects.chartEmpty` («В этом проекте нет задач с датой.») | — |
| `budget.summary` не пришёл | таблица спек без трёх бюджетных ячеек (их и нет в семи колонках), карточка спеки без них; `BlockError` под заголовком панели | R10.4 |

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| `totalRub === null` на карточке | `DASH` 32 px в `.project-card__figure`, остальные строки живут | R10.2, R17.6 foundation |
| `perMergedRub === null` в KPI проекта | `DASH` + `projects.perMergeSub` с числом слитых | R10.2 |
| `overheadRub === null` | карточка индекса печатает подпись `projects.overheadLabel` («вне задач») и `DASH` в значении — приглушённый цвет (`dim`), как у любого неизвестного числа на странице; отдельной фразы «нет данных» в карточке нет (отдельного ключа `projects.overheadNoData` карточка не заводит: значение — это число, и его отсутствие печатается тем же `DASH`). Строка `p.project__overhead` на странице проекта остаётся фразой: при неизвестном overhead — `projects.overheadNoData` («вне задач: нет данных») | R10.2, R17.6 foundation |
| карточка спеки без `specCard.money` | таблица трёх бюджетных значений не рисуется, факты (прогресс, режим, изменена) остаются | R10.4 |
| `tasks.rows` не пришёл | график по дням в `projects.chartEmpty`; таблица спек показывает строки `summary.specs` без `ledger`-части | R10.4 |
| `overview.specs` не пришёл | панель «Спеки на диске» скрыта | R10.4 |
| ошибка рендера `ProjectChart` | `EmptyState kind="unavailable"` с `chart.unavailable` (ключ вводит `redesign-money`, здесь цитируется), страница жива | R17.3 foundation |
| переход на `#/projects/<repo>` из карточки | `RouterLink` с `encodeURIComponent(repo)`; имя с `/` кодируется, как сегодня (`cardHref`) | R10.1 |

## Testing Strategy

Режим `mvp`. Овнер — `web/src/pages/projects/ProjectsPage.test.ts`; строки `:189-350`, где стоят `25.9k`, правит `redesign-format` (Requirement 15.4), эта спека ребейзится на неё.

| Проверка | Точка | Реализует |
|---|---|---|
| индекс сортирует по убыванию `totalRub`, `null` в конце | `[data-project-grid] a.project-card` в порядке убывания; фикстура даёт одну карточку — `mvp`-случай с тремя синтетическими проектами | R10.1 |
| равенство разрешается `localeCompare("ru")` | два проекта с равным `totalRub` встают по имени | R10.1 |
| строка сортировки видна | `.projects__sort` с текстом `projects.sortSpend`, элемент — `p`, не `button` | R10.1 |
| главная цифра карточки — `totalRub` | `.project-card__figure` содержит `moneyCell(totalRub)` и имеет класс `--type-figure-lg` | R10.2 |
| токены словом | `.project-card` не содержит суффикса `M` и содержит «млн»/«тыс.»/«млрд» | R10.3 |
| таблица спек — семь `<th>` | `[data-project-specs] thead th` длиной 7; бюджетные значения — в `.spec-row__detail` | R10.4 |
| «Спеки на диске» под ledger-таблицей | сравнение `compareDocumentPosition` двух панелей | R10.4 |
| ноль проектов, неизвестный репо, `pending` | `:367-385` сохраняются | R10.1, R10.5 |
| раскрытие строки показывает три уехавших значения | `.spec-row__detail` содержит `projects.colFullPrice` и два бюджетных числа | R10.4 |

Не тестируется: пиксельная ширина карточки (детектор), hover, плавность перехода раскрытия (его нет — см. «Движение» ниже).

### Движение

Только два перехода, оба из foundation: фон карточки при наведении `150ms var(--ease-out)`, фон раскрытой строки `150ms var(--ease-out)`. Раскрытие строки — мгновенная смена `display`, без анимации высоты: у таблицы с 41 строкой анимация каждой строки читается как дрожание. При `prefers-reduced-motion: reduce` переходы фона гасятся вместе с остальными в оболочке.

### Ключи

Новый ключ этой спеки — один: `projects.sortSpend` (ru «По убыванию суммы проекта», en «Descending by project spend»), объявлен R10.1.

Существующие ключи, на которые опирается разметка: `projects.empty`, `projects.missing`, `projects.caption`, `page.projects.pending`, `projects.total`, `projects.perMerge`, `projects.tasksKpi`, `projects.pricedKpi`, `projects.overheadLabel`, `projects.overheadNoData`, `projects.tasksSub`, `projects.perMergeSub`, `projects.pricedSub`, `projects.specsCount`, `projects.specNotDispatched`, `projects.specStale`, `projects.specInProgress`, `projects.specsHead`, `projects.specsDiskHead`, `projects.specsEmpty`, `projects.specNotFound`, `projects.specCardHead`, `projects.chartEmpty`, `projects.colSpec`, `projects.colSpent`, `projects.colFullPrice`, `projects.colConductor`, `projects.colCredits`, `projects.colProgress`, `projects.colMode`, `projects.colMtime`, `projects.colStatus`, `money.colTasks`, `money.colMerged`, `money.colPricedShort`, `money.colPerMergeShort`, `money.colTokensShort`, `chart.unavailable` (цитируется).
