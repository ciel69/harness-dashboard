# Design: redesign-tasks

## Overview

Страница `#/tasks` — реестр из 498 строк, 33 тыс. знаков в одной панели, с вложенной прокруткой (`max-height: 66vh` во `.table-wrap`) внутри прокручиваемой страницы и девятью несвёрнутыми фильтрами (W-14, W-15, W-16). Задача дизайна: оставить один реестр без пагинации и группировки (D-13), сделать так, чтобы 498 строк читались, и вынести деталь в отдельную область.

Источник требований: `.opencode/specs/redesign-tasks/requirements.md` (R6.1–R6.7). Оболочка, токены, `Panel`, `TableShell`, `EmptyState`, `BlockError`, `Chip`, `Segmented`, `Button` — из `.opencode/specs/redesign-foundation/design.md`. Новых токенов нет.

Ключевое решение: **страница прокручивается одна**, таблица живёт прямо в потоке — `div.table-shell` без `max-height` и без `overflow`, шапка таблицы `position: sticky` внутри страницы (R6.1). Над ней липнут заголовок со счётчиком и фильтры: две поверхности под 64 px шапкой приложения, полоса 100 px (188 px с раскрытыми фильтрами) — раздел «Липкая полоса: шапка и фильтры». Деталь задачи — оверлей уровня 1 (elevation из foundation), который не отнимает ширину у реестра (R6.4).

## Architecture

### Каркас страницы

| # | Область | Высота | Содержимое | Реализует |
|---|---|---|---|---|
| 1 | `.tasks__header` | 56 px | заголовок «Задачи», справа счётчик «N of M строк · K с нарушением», переключатель плотности | R6.2, R6.5 |
| 2 | `.tasks__filters` | 44 px свёрнуто, 132 px открыто | поиск всегда виден; остальные 8 полей за кнопкой «Фильтры» | R6.2 |
| 3 | `.tasks__table` | по содержимому (≈ 498 × 33 px) | `table.tasks-table` в потоке, шапка sticky | R6.1, R6.5 |
| 4 | `.task-panel` | 100 vh, ширина 480 px | деталь выбранной строки, оверлей | R6.4, R6.6 |

Ширина контента — 1240 px (foundation). При 1440 px окне реестр занимает всю ширину: деталь не сжимает его, а накрывает справа затемнением.

### Одна прокрутка

`main.content` — единственный скроллер. Что убирается:

| Сегодня | Станет | Реализует |
|---|---|---|
| `div.table-wrap { max-height: 66vh; overflow: auto }` (`tables.css:3`) | `div.table-shell { overflow: visible; max-height: none }` | R6.1 |
| `.panel-head` с 9 фильтрами в одну строку (`TasksPage.vue:29-75`) | `.tasks__header` (заголовок + счётчик) и `.tasks__filters` (поиск + кнопка) | R6.2 |
| переключатель «Кратко / Все поля» в шапке панели | `Segmented` в `.tasks__header`, справа от счётчика | R6.2 |

Шапка таблицы: `thead th { position: sticky; top: var(--top-bar-h); z-index: 1; background: var(--panel-2); box-shadow: 0 1px 0 var(--line) }` — это сегодняшнее правило `tables.css:18-23`, и оно остаётся. Прокручивается документ (`.shell` и `.shell__content` без `overflow`, `base.css:95-119`), поэтому `top` считается от верха окна, а 64 px — высота липкой шапки приложения (`top-bar.css:14-21`, `--top-bar-h` = 64 px, `tokens.css:148`). У страницы задач `top` шапки таблицы — не 64 px, а низ липкой полосы: 164 px свёрнуто, 252 px с раскрытыми фильтрами. Полоса — следующий раздел.

### Липкая полоса: шапка и фильтры

Источник — указание владельца от 29.11.2026: «на странице задач шапка и фильтры должны быть всегда зафиксированы вверху». Оно уточняет R6.1 (одна прокрутка) и R6.2 (шапка и фильтры): сегодня липкая только шапка таблицы (`tables.css:18-23`), а заголовок со счётчиком, переключатель плотности и фильтры уходят вверх — на второй строке экрана читатель теряет счётчик, «Кратко / Все поля» и фильтры. Дословной строки в `requirements.md` пока нет; её дописывает `architect` отдельной правкой (эта правка меняет только `design.md` и `tasks.md`).

Имена областей проектные: в коде область 1 — существующий `div.panel-head` (`TasksPage.vue:30-51`, правила `base.css:179-186`), область 2 — `div.filters` (`TasksPage.vue:54`, получает `data-tasks-filters` в задаче 3). Полоса новых классов не заводит.

**Две липкие поверхности, а не один контейнер.** Обёртка с `position: sticky` потребовала бы фиксированной высоты, а полоса растёт со 100 до 188 px, когда фильтры раскрыты; поэтому липкие ровно два элемента — шапка и фильтры, — каждый со своим `top` и своим непрозрачным фоном. Смещения связаны так, что между слоями не видно строк: `top` фильтров равен `top` шапки плюс её высота.

#### Лестница смещений

| Слой | Селектор | `top` | Высота | Занимает в окне | Фон |
|---|---|---|---|---|---|
| 1, шапка | `div.panel-head` | `64px` = `var(--top-bar-h)` | 56 px | 64–120 | `--panel` #131418, непрозрачный |
| 2, фильтры | `[data-tasks-filters]` | `120px` = `calc(var(--tasks-band-top) + var(--tasks-band-header-h))` | 44 px свёрнуто / 132 px открыто | 120–164 / 120–252 | `--panel`, непрозрачный |
| 3, шапка таблицы | `thead th` (уже sticky) | `164px` / `252px` = `calc(var(--tasks-band-top) + var(--tasks-band-h))` | по содержимому | 164 и ниже / 252 и ниже | `--panel-2` (`tables.css:22`, не меняется) |

Высота полосы `--tasks-band-h` = 100 px свёрнуто, 188 px раскрыто. Числа живут в одном месте — четырёх custom-property на корне страницы `section.panel[data-tasks-band]`, — чтобы смещение шапки таблицы не могло разойтись с высотой полосы:

```css
section.panel[data-tasks-band] {
  --tasks-band-top: 64px;        /* --top-bar-h, tokens.css:148 */
  --tasks-band-header-h: 56px;
  --tasks-band-filters-h: 44px;
  --tasks-band-h: calc(var(--tasks-band-header-h) + var(--tasks-band-filters-h));
}
section.panel[data-tasks-band][data-filters-open="true"] { --tasks-band-filters-h: 132px; }
```

`data-filters-open` дублирует состояние `open` из задачи 3 (`"true"`/`"false"`); `data-tasks-band` — хук для тестов. Все три имени новых хуков (`data-tasks-band`, `data-band-stuck`, `data-filters-open`) в `web/src` свободны (`rg` — 0 совпадений), `IntersectionObserver` в `web/src` не используется ни разу.

#### Лестница z-index

| Слой | z-index | Откуда | Кого перекрывает |
|---|---|---|---|
| строки таблицы, `td` | auto (0) | `tables.css:33-49` — фон зебры без позиционирования | — |
| шапка таблицы `thead th` | 1 | `tables.css:21`, не меняется | строки |
| шапка полосы `div.panel-head` | 2 | новое правило страницы | строки и шапку таблицы |
| фильтры `[data-tasks-filters]` | 2 | новое правило страницы | то же |
| `header.top-bar` приложения | 20 | `top-bar.css:16`, не меняется | полосу (перекрытия нет и по геометрии: полоса начинается с 64 px) |
| `div.scrim` / `aside.task-panel` | 20 / 21 | «Область 4» | всё перечисленное |

Значения 2 у обоих слоёв достаточно, а не 2 и 3: слои не перекрываются (низ шапки = верх фильтров), и `z-index: 2` уже выше `thead th` с его единицей. Панель `section.panel` не создаёт контекст наложения (нет `position`, `z-index`, `transform`), поэтому обе поверхности соревнуются с `thead th` в одном контексте `.shell` (`z-index: 1`, `base.css:95-99`) — сравнение честное.

**Края полосы.** Панель имеет `padding: 16px` (`var(--space-4)`, `base.css:168`) и радиус 10 px (`--radius`, `tokens.css:130`; в таблице «Радиусы» ниже тот же 10 px назван `--r-md` — в коде такого токена ещё нет, поэтому правила пишутся на `--radius`), поэтому оба липких слоя выходят за отступ отрицательными полями и возвращают его внутренним: `margin: -16px -16px 0; padding: 0 16px` у шапки и `margin: 0 -16px; padding: 0 16px 12px` у фильтров. Без этого в 16 px жёлобах панели по краям видны уезжающие строки. Верхние углы полосы — `border-radius: var(--radius) var(--radius) 0 0`; `margin-bottom` шапки — `0` вместо `--space-3`, зазор переезжает во внутренний `padding-top` фильтров. Шапка держит одну строку (`flex-wrap: nowrap`, `min-width: 0`, счётчик с `text-overflow: ellipsis`): перенос в полосе изменил бы её высоту и развёл бы смещение шапки таблицы с реальным низом полосы.

**Что полоса не делает.** Ни один её предок до документа не создаёт контейнер прокрутки или обрезки — `overflow: hidden|auto|clip`, `contain: paint`, ненулевой `transform`: иначе `position: sticky` молча перестаёт липнуть (ровно это случилось с `.table-wrap { overflow: auto }`, `tables.css:15`). `section.panel` (`base.css:164-171`) ни одного из этих свойств не имеет, `tasks-table-wrap` оборачивает только таблицу. Собственный `overflow` полосы — `visible`: он же нужен кольцу `focus-visible` 2 px `--accent`.

#### Раскрытые фильтры и складка

Полоса остаётся липкой и в раскрытом виде: указание владельца — «всегда». Стек растёт до 188 px, шапка таблицы уезжает на 252 px, видимая площадь строк уменьшается на 88 px — это принимается, потому что второго «под складкой» не добавляется: контейнера прокрутки у таблицы в этой спеке нет (задача 2 убирает `overflow`), полоса липнет **поверх** строк, а не отнимает у них поток, поэтому высота полосы оплачивается ровно один раз. Альтернатива «в раскрытом виде полоса уезжает со страницей» отклонена: она нарушает «всегда» и отнимает у читателя ровно те поля, которые он в этот момент заполняет. Свёрнутое состояние — умолчание, 44 px; раскрытие не запоминается между загрузками (`ref(false)` в задаче 3).

При окне 900 px по высоте и раскрытых фильтрах под полосой остаётся 900 − 64 − 188 = 648 px строк — 19 строк по 33 px.

#### Волос только когда прилипло

Граница полосы — не рамка, а тень: 1 px `--line`, нарисованный `box-shadow` (появление линии не сдвигает раскладку), плюс широкая часть `--elevation-1` — `0 34px 66px -46px #000`, без верхнего инсет-блика: блик принадлежит панели, стоящей на поле, а не полосе под шапкой. В покое тени нет вовсе — `box-shadow: none`. Двойной линии вверху страницы не бывает: у панели рамки нет (foundation, правило 1), а `thead th` рисует свою линию (`tables.css:23`) ниже, под полосой.

```css
[data-band-stuck="true"] [data-tasks-filters] {
  box-shadow: 0 1px 0 var(--line), 0 34px 66px -46px #000;
}
```

Состояние липкости — флаг `data-band-stuck="true|false"` на `section.panel[data-tasks-band]`: пассивный слушатель `scroll` на `window` (свёрнутый через `requestAnimationFrame`), снятый в `onBeforeUnmount`, ставит `"true"` при `window.scrollY > 0` и `"false"` обратно; один вызов на монтировании. `IntersectionObserver` отвергнут: в коде он не используется ни разу, в jsdom его нет, и наблюдатель не даёт тесту сигнала. Флаг приблизителен — срабатывает примерно на 24 px раньше настоящего прилипания (верхний отступ `.shell__content` = `var(--space-6)`, `base.css:117`), и это допустимо: линия — подсказка границы, а не сигнал раскладки.

#### Фокус и клавиатура

Поле внутри полосы не прячется под шапкой приложения: у всех фокусируемых потомков обоих слоёв — `scroll-margin-top: calc(var(--tasks-band-top) + var(--tasks-band-header-h) + 8px)` = 128 px, то есть браузер, подводя поле к верху окна, оставляет его на 8 px ниже нижней кромки шапки полосы. У фокусируемых элементов вне полосы (`tbody tr`, `[data-unknown-key]`, подпись `.caption`) — `scroll-margin-top: calc(var(--tasks-band-top) + var(--tasks-band-h) + 8px)` = 172 px свёрнуто и 260 px раскрыто: строка не уезжает под полосу. `scroll-padding-top` у `.shell__content` не ставится — это общий CSS оболочки, страница правит только своё. Порядок обхода естественный (шапка → фильтры → таблица), `tabindex` больше нуля не используется, ловушки фокуса нет.

#### 390 px

Полоса сохраняет оба слоя, высоты не меняются (56 и 44/132), поэтому лестница смещений та же: 64 · 120 · 164 (252). Шапка переходит на `padding: 0 12px` и `gap: 8px`; счётчик схлопывается в компактную форму — первая фраза до разделителя « · » (`498 of 498 rows` / `строк 498 из 498`), полная строка уходит в `title`. Форму выбирает `matchMedia("(max-width: 639px)")` с обработчиком `change`; в jsdom `matches` = `false`, поэтому существующий тест `TasksPage.test.ts:251-266` продолжает видеть полную строку и не меняется. Новых ключей нет: компактная форма — срез того же `t("tasks.count", …)`. Переключатель плотности остаётся с двумя подписями: 70 px заголовка + 119 px `seg` + 99 px счётчика + 16 px зазоров + 24 px отступов = 328 px из 390. Шапка таблицы по-прежнему липнет под полосой, колонок три (таблица «Разрыв по ширине»).

#### Состояния

Полоса липнет во всех четырёх состояниях таблицы, потому что контейнер фильтров рисуется всегда (задача 3): блок не пришёл и кадр `error` — полоса на месте, счётчик печатает `DASH`, поля отключены; ноль строк и одна строка — полоса на месте, счётчик настоящий. Таблица «Ноль строк, одна строка и счётчик» от этого не меняется.

### Разрыв по ширине

| Ширина | Колонок в таблице | Скрыты | Реализует |
|---|---|---|---|
| ≥ 1280 px | 6 в «Кратко», 23 в «Все поля» | — | R6.2 |
| 1080–1279 px | 6 | `repo` скрыт только в «Все поля» (колонки 7–23 уезжают в деталь) | R6.2 |
| 640–1079 px | 5 | `repo` и `createdAtParsed` скрыты | R6.2 |
| < 640 px | 3 | `repo`, `createdAtParsed`, `claim` скрыты; остаются задача, итог, цена | R6.2 |

Скрытые колонки не теряют данные: они доступны в детали (`TaskPanel`), и это прямо сказано в подписи над таблицей при узкой ширине.

### Радиусы на этой странице

Шкала и запрет литерала — foundation, «Радиусы: ни одного острого угла» (поправка владельца №4). Страница — реестр, поэтому острого здесь больше, чем где-либо, и это единственная страница, где прямой угол у строки защищён правилом, а не забыт.

| Элемент | Токен |
|---|---|
| `div.table-shell` | `--r-md` |
| подсветка строки под курсором и выбранная строка | `--r-sm` на фоне строки, а не на `tr`: фон на `tr` в таблице со `border-collapse` не скругляется |
| `input#f-q`, все `select` и `input` в `.tasks__filters-more` | `--r-sm` |
| `button.tasks__filters-toggle`, `button.tasks__filters-reset`, `.btn` | `--r-sm` |
| `Segmented` плотности (24 px) | `--r-sm` |
| `span.warn-badge` (маркер нарушения) и чип с числом активных фильтров | `--r-pill` |
| `aside.task-panel` — оверлей справа на всю высоту | `--r-md` **только слева**: `border-radius: var(--r-md) 0 0 var(--r-md)`. Правый край панели совпадает с краем окна, а левый — настоящий угол поверхности: по поправке №4 он не может остаться прямым |
| `p.tasks__unknown-key` | `--r-sm` |
| `div.task-panel__kv`, `thead`, разделители строк таблицы | острые — foundation, «Что остаётся острым»: линия делит строки и не является границей блока |
| `scrim` | без радиуса: это затемнение на всё окно |

## Components and Interfaces

### Область 1 — заголовок

```
header.tasks__header
├─ h2.tasks__title                      tasks.title («Задачи»)
├─ span.tasks__count.mono               tasks.count: «498 из 498 строк · 155 с нарушением»
└─ div.tasks__density                    Segmented: tasks.compact | tasks.full
```

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `h2.tasks__title` | `tasks.title` | `--type-title` 20 px | R6.2 |
| `span.tasks__count` | `tasks.count` существующим ключом; при пустом фильтре — «0 of 6 rows · 0 with a violation», и это **настоящий счётчик** (R6.5) | `--type-small`, mono, `--muted` | R6.5 |
| `div.tasks__density` | `Segmented` из двух кнопок, высота 24 px, `--type-micro` | — | R6.2 |

Высота 56 px: заголовок 24 px строкой, счётчик 18 px, `align-items: center`, padding `0 16px`.

### Область 2 — фильтры

```
div.tasks__filters[data-tasks-filters]
├─ div.tasks__filters-row             (всегда)
│  ├─ label.tasks__search              filter.search
│  ├─ input#f-q.tasks__search-input    type="search", filter.searchHint
│  └─ button.tasks__filters-toggle     «Фильтры» + счётчик активных, aria-expanded
└─ div.tasks__filters-more            (раскрыто)
   ├─ 6 select: f-repo, f-spec, f-outcome, f-mode, f-runtime
   ├─ 2 input: f-minMax, f-maxMax
   └─ button.tasks__filters-reset      filter.reset
```

| Элемент | Размер | Реализует |
|---|---|---|
| `div.tasks__filters` | padding `0 16px 12px`, `display: grid; row-gap: 8px` | R6.2 |
| `input#f-q` | высота 32 px, ширина `min(420px, 100%)`, радиус `var(--r-sm)` | R6.2 |
| `button.tasks__filters-toggle` | `.btn`, высота 28 px; текст «Фильтры» + чип `Chip[data-tone="gray"]` с числом активных полей | R6.2 |
| `div.tasks__filters-more` | `display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px 12px`; при < 1080 px — 2 колонки | R6.2 |
| каждый `select`/`input` | высота 32 px, `--type-small` | R6.2 |

Свёрнуто (по умолчанию) видны: поиск 420 px, кнопка «Фильтры» с числом активных полей, кнопка сброса (только когда хоть одно поле не пусто). Раскрыто — все 8 полей. В раскрытом виде высота области 132 px: две строки полей по 32 px + 8 px зазор + 12 px отступ.

При `store.has(["tasks.rows"]) === false` контейнер получает `aria-disabled="true"`, все поля `disabled`, `title` — `tasks.blockMissing` (R6.5 и таблица пустот спеки).

### Область 3 — таблица

`div.table-shell` (foundation), внутри `table.tasks-table`. Плотность:

| Режим | Высота строки | Шрифт | Отступ ячейки |
|---|---|---|---|
| «Кратко» (по умолчанию) | 33 px | `--type-small` 12 px | `6px 10px` |
| «Все поля» | 28 px | `--type-micro` 11 px | `4px 8px` |

Плотный режим ниже, потому что 23 колонки уже требуют горизонтального внимания, а не воздуха.

Ширины колонок «Кратко» (px, сумма 1240): задача 260 · репо 160 · итог 110 · в работе 140 · цена 120 · создана 150. Ширины «Все поля» задаются так: `table-layout: fixed` не включается, вместо этого `td` получает `white-space: nowrap` для числовых и `max-width` для текстовых — задача 320, репо 180, остальные по 88–120.

Правила зебры и наведения — существующие (`tables.css:33-49`) с одной поправкой по foundation: фон чётных строк `rgba(255, 255, 255, 0.017)`, фон наведения `rgba(77, 179, 255, 0.05)`, выбранная строка `rgba(77, 179, 255, 0.1)` с внутренней полоской 2 px `--accent`. Цвет статуса в строке не появляется: единственный цветной элемент — маркер нарушения (foundation, «Серьёзность», где цвет разрешён).

Сортировка: `thead th.sortable` с `cursor: pointer`, `user-select: none` и треугольником 9 px `--accent` у активной; стрелка стоит после подписи, `margin-left: 3px` (существующее поведение, `tables.css:26`).

### Область 4 — деталь задачи

```
div.scrim                              (фон rgba(4,7,11,.55), z-index 20)
aside.task-panel[data-task-panel]      (fixed, справа, 480 px, z-index 21)
├─ header.task-panel__head
│  ├─ h2.task-panel__title            row.task + span.task-panel__repo
│  └─ button.task-panel__close        panel.close
├─ div.task-panel__chips               Chip × N: итог, нарушения, tzUnknown, overCap
└─ section.task-panel__group × 7
   ├─ h3.task-panel__group-title       существующие ключи: group.identity | group.rounds | group.time | group.cost | group.tokens | group.credits | group.runtime
   └─ div.task-panel__kv[data-field]   на каждом поле
      ├─ div.task-panel__k             метка, title = ключ поля
      └─ div.task-panel__v             значение, mono
```

| Элемент | Размер / поведение | Реализует |
|---|---|---|
| `aside.task-panel` | `position: fixed; top: 0; right: 0; bottom: 0; width: 480px; max-width: 94vw; padding: 16px 18px 40px; background: var(--bg-soft); border-left: 1px solid var(--line); border-radius: var(--r-md) 0 0 var(--r-md)` — **уровень 1 foundation** (тень `0 16px 40px rgba(0,0,0,.45)`, радиус скругляет левую сторону, правый край совпадает с краем окна) | R6.4, R6.6 |
| `div.scrim` | `position: fixed; inset: 0; background: rgba(4,7,11,.55)`, клик закрывает | R6.4 |
| `header.task-panel__head` | `padding-bottom: 12px`, `border-bottom: 1px solid var(--line-soft)`; заголовок `--type-title`, репо `--type-micro`, `--dim` | R6.6 |
| `div.task-panel__kv[data-field="<key>"]` | `display: grid; grid-template-columns: 132px minmax(0, 1fr); border-top: 1px solid var(--line-soft)`; на паре, а не на отдельной ячейке — это и есть якорь R6.6 | R6.6 |
| `div.task-panel__k` | `padding: 5px 0; --muted; --type-small`, `title` = ключ поля | R6.6 |
| `div.task-panel__v` | `padding: 5px 0; mono; --type-small; word-break: break-all` | R6.6 |

Ключи полей, которые читают тесты (`TaskPanel.test.ts:61-66`): `minutesTotal`, `costCoverage`, `tokensIn`, `costRub`. `valueOf` переписывается на `wrapper.find('[data-field="tokensIn"] .v')` и больше не зависит от порядка меток.

Открытие и закрытие: клик по строке — `router.replace({ name: "tasks", params: { key } })`, панель открывается по ключу из адреса; `Escape` и клик по `scrim` возвращают адрес без ключа. Анимация — `task-panel-in` 160 мс `--ease-out` по `transform: translateX(24px) → 0` и `opacity`; кнопка закрытия и `scrim` получают `focus-visible` кольцо 2 px `--accent` (foundation).

**Неизвестный ключ** (`#/tasks/nope`, ни одной строки `ledger` с таким ключом): панель **не открывается**, реестр остаётся на месте, под заголовком появляется `p.tasks__unknown-key[data-unknown-key]` с новым ключом `tasks.unknownKey` (ru «Задачи {key} нет в ledger», en «No task {key} in the ledger») и кнопкой сброса адреса (`filter.reset`). Сегодня такой адрес молча оставляет URL и не показывает ничего (`TasksPage.vue:682-684,697-709`); R6.6 требует назвать причину (R17.3 foundation — «пустота, называющая причину»).

### Маркер нарушения

| Свойство | Значение | Реализует |
|---|---|---|
| Форма | `span.warn-badge` — **чип, не иконка**: `Chip[data-tone="red"]` высотой 18 px с текстом | R6.3 |
| Текст | `kindsText(row)` через `kind.<kind>` («работали дольше 30 мин», «продолжили без разбора»), несколько видов — через «, » | R6.3 |
| Размещение | в колонке «Задача», сразу после текста задачи, `margin-left: 6px`, `vertical-align: middle` | R6.3 |
| Если видов больше двух | чип печатает первый + «+N» (например «работали дольше 30 мин +1»), полный перечень — в `title` и в `aria-label` | R6.3 |
| Наведение | `title` с полным перечнем (нативный тултип), `cursor: help` | R6.3 |
| Клавиатура | строка `tabindex="0"`, `Enter`/`Space` открывают деталь (`@keydown.enter.prevent` и `@keydown.space.prevent` уже стоят, `TasksPage.vue:130-131`); `Escape` закрывает панель; сам чип фокуса не получает и `aria-label` не читает отдельно — он часть строки | R6.3, R6.6 |
| Неизвестный `kind` | печатается сырой id (`t()` возвращает ключ) — сегодняшнее поведение, зафиксированное R6.3 | R6.3 |

Сегодня маркер — `svg.warn-mark` 10×10 с `aria-label` (`TasksPage.vue:141-152`): иконка не читается как текст, и R6.3 требует именно текстовую подпись. Замена иконки на чип убирает 155 svg-узлов из разметки.

## Data Models

Страница читает один id: `tasks.rows` (несёт весь `ledger`), плюс `meta.shell` оболочки. Новых id нет.

| Область | Путь | Блок |
|---|---|---|
| счётчик строк | `ledger.length` и число строк с `violationKinds.length > 0` | `tasks.rows` |
| таблица | `ledger[]` через `entities/task` (`DerivedTaskRow`) | `tasks.rows` |
| фильтры | значения `ledger[].repo`, `.spec`, `.outcome`, `.mode`, `.runtime` | `tasks.rows` |
| деталь | выбранная `DerivedTaskRow` по ключу из адреса | `tasks.rows` |
| Grafana-ссылка в детали | `/api/otel/config` → `grafanaBase` | не блок |

### Ноль строк, одна строка и счётчик

| Состояние | Что видно | Реализует |
|---|---|---|
| Блок не пришёл | таблицы нет; `EmptyState kind="loading"` (`data-empty-for="tasks"`); заголовок секции — «N of M» заменено на `DASH`; фильтры `aria-disabled` | R6.5, R17.4 foundation |
| Кадр `error` | `EmptyState kind="unavailable"` + `BlockError[data-block-error="<code>"]`; заголовок `DASH` | R17.3 foundation |
| Блок пришёл, фильтр не оставил строк | **одна** строка таблицы с `p.empty-cell` = `tasks.empty` («Под эти фильтры не подходит ни одна задача.»), `colspan` = число колонок; в заголовке «0 of 6 rows · 0 with a violation» — **настоящий счётчик, исключение R17.1**, не удаляется | R6.5 |
| Блок пришёл, ровно одна строка | обычная строка; счётчик «1 of 1 rows · K with a violation»; сортировка не рисует стрелку, если все ключи равны | R6.5 |
| Неизвестный ключ в адресе | `p.tasks__unknown-key[data-unknown-key]` + `tasks.unknownKey`; панель не открывается | R6.6 |
| Строк 498 (обычное состояние) | 498 `<tr>` в потоке документа, высота страницы ≈ 16 434 px при плотности 33 px; шапка sticky, прокрутка одна | R6.1 |

Виртуализация не вводится: 498 строк по 6 ячеек — 2 988 узлов, что ниже порога, на котором браузер начинает страдать; при этом D-13 прямо запрещает пагинацию и группировку, а виртуализация сломала бы `position: sticky` шапки и переход по `#/tasks/:key`.

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| `tasks.rows` не пришёл | фильтры отключены, `aria-disabled="true"`, `title` `tasks.blockMissing`; таблица — `EmptyState kind="loading"` | R6.5 |
| `tasks.rows` отдал `error` | `EmptyState kind="unavailable"` + `BlockError` с кодом | R17.3 foundation |
| Фильтр обнулил выборку | одна строка `tasks.empty`, счётчик «0 of N» остаётся | R6.5 |
| Ключ в адресе не найден | `tasks.unknownKey` под заголовком, панель закрыта | R6.6 |
| Ключ в адресе найден, но скрыт фильтром | панель закрывается, адрес очищается — сегодняшнее поведение (`TasksPage.vue:700-709`), сохраняется | R6.4 |
| `TaskPanel` без `grafanaBase` | ссылка Grafana не рисуется; панель продолжает работать (`useGrafanaBase()` вернул `null` — это «нет ссылки», не ошибка) | R6.6 |
| Поле в детали отсутствует | `DASH` + `title` с причиной (`TaskPanel.vue:390-392`, `.v.missing`) | R6.6, R17.6 foundation |
| Строк больше, чем помещается | прокрутка одна, шапка прилипает | R6.1 |

## Testing Strategy

Режим `mvp`. Овнеры: `web/src/pages/tasks/TasksPage.test.ts` и `web/src/widgets/task-panel/TaskPanel.test.ts`.

| Проверка | Точка | Реализует |
|---|---|---|
| одна прокрутка: `.table-shell` без `max-height` | `wrapper.find(".table-shell").attributes("style")` не содержит `max-height`; `tables.css` не применяет `overflow: auto` к нему | R6.1 |
| фильтры свёрнуты, поиск виден | `#f-q` существует, `.tasks__filters-more` отсутствует до клика по `.tasks__filters-toggle` | R6.2 |
| чип нарушения вместо svg | `[data-key="…"] .warn-badge` — `Chip[data-tone="red"]`, текст из `kind.*`; `svg.warn-mark` отсутствует | R6.3 |
| «+N» при трёх видах | чип печатает первый вид + «+2», `title` — полный перечень | R6.3 |
| счётчик остаётся настоящим | после пустого фильтра `.tasks__count` = «0 of 6 rows · 0 with a violation» — тест `:260` **не меняется** | R6.5 |
| одна строка после фильтра | `.tasks-table tbody tr` длиной 1, `.empty-cell` есть | R6.5 |
| `[data-field]` на паре | `wrapper.find('[data-field="tokensIn"] .v')` = `"1 000"` (U+00A0 после переноса `exactNum → int`) | R6.6, R6.7 |
| `[data-task-panel]` на корне | `wrapper.find("[data-task-panel]").exists()` | R6.6 |
| неизвестный ключ | `[data-unknown-key]` с текстом `tasks.unknownKey`, `[data-task-panel]` отсутствует | R6.6 |
| плотность меняет высоту строки | `.tasks-table[data-density="full"]` даёт те же 23 `<th>`, что и сегодня (`:210-225` сохраняется) | R6.2 |
| шапка и фильтры липкие | текст `<style scoped>` в `TasksPage.vue` содержит `position: sticky` в правиле `.panel-head` и в правиле `[data-tasks-filters]` — ровно два совпадения | R6.1, R6.2 |
| лестница смещений | тот же текст: `--tasks-band-top: 64px`, `--tasks-band-header-h: 56px`, `--tasks-band-filters-h: 44px` и `132px` под `[data-filters-open="true"]`; `top: var(--tasks-band-top)` у шапки, `top: calc(var(--tasks-band-top) + var(--tasks-band-header-h))` у фильтров | R6.1 |
| шапка таблицы под полосой | `top: calc(var(--tasks-band-top) + var(--tasks-band-h))` — смещение равно высоте полосы: 164 px свёрнуто, 252 px со `--tasks-band-filters-h: 132px` | R6.1 |
| полоса непрозрачна | объявление `background: var(--panel)` в обоих правилах и отсутствие `background: rgba(`, `background: color-mix(` и `background: transparent` (тень `inset … rgba(…)` к утверждению не относится — она не про фон) | R6.1 |
| флаг липкости | на монтировании `[data-tasks-band][data-band-stuck="false"]`; `Object.defineProperty(window, "scrollY", { value: 600, configurable: true })` + `dispatchEvent(new Event("scroll"))` → `"true"`; `scrollY = 0` и снова `scroll` → `"false"` | R6.1 |

Не тестируется: пиксельные высоты строк (проверяются детектором), поведение sticky в jsdom (раскладки нет — проверяются объявления в CSS и флаг `data-band-stuck`, а само прилипание — снимком в задаче 7), компактная форма счётчика на 390 px (jsdom отдаёт `matchMedia(...).matches === false`; снимок в задаче 7), виртуализация (её нет).

### Ключи

Новые ключи этой спеки — два: `tasks.blockMissing` (ru «Данные задач ещё не пришли», en «The task ledger has not arrived yet») и `tasks.unknownKey` (ru «Задачи {key} нет в ledger», en «No task {key} in the ledger»); `tasks.blockError` объявлен в требованиях, но эта страница его не печатает — код ошибки идёт в `BlockError[data-block-error]` из foundation.

Существующие ключи, на которые опирается разметка: `tasks.title`, `tasks.count`, `tasks.empty`, `tasks.compact`, `tasks.full`, `tasks.sortBy`, `filter.search`, `filter.searchHint`, `filter.reset`, `filter.all`, `filter.repo`, `filter.spec`, `filter.outcome`, `filter.mode`, `filter.runtime`, `filter.workMin`, `filter.workMax`, `col.*` (23 ключа колонок), `claim.*`, `kind.*`, `panel.close`, `panel.aria`, `group.identity`, `group.rounds`, `group.time`, `group.cost`, `group.tokens`, `group.credits`, `group.runtime`, `field.*`.
