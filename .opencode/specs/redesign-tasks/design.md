# Design: redesign-tasks

## Overview

Страница `#/tasks` — реестр из 498 строк, 33 тыс. знаков в одной панели, с вложенной прокруткой (`max-height: 66vh` во `.table-wrap`) внутри прокручиваемой страницы и девятью несвёрнутыми фильтрами (W-14, W-15, W-16). Задача дизайна: оставить один реестр без пагинации и группировки (D-13), сделать так, чтобы 498 строк читались, и вынести деталь в отдельную область.

Источник требований: `.opencode/specs/redesign-tasks/requirements.md` (R6.1–R6.7). Оболочка, токены, `Panel`, `TableShell`, `EmptyState`, `BlockError`, `Chip`, `Segmented`, `Button` — из `.opencode/specs/redesign-foundation/design.md`. Новых токенов нет.

Ключевое решение: **страница прокручивается одна**, таблица живёт прямо в потоке — `div.table-shell` без `max-height` и без `overflow`, шапка таблицы `position: sticky; top: 0` внутри страницы (R6.1). Деталь задачи — оверлей уровня 1 (elevation из foundation), который не отнимает ширину у реестра (R6.4).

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

Шапка таблицы: `thead th { position: sticky; top: 0; z-index: 2; background: var(--panel); border-bottom: 1px solid var(--line) }`. Прилипает к верху контента, а не к верху окна, потому что шапка приложения уже `sticky top: 0` высотой 64 px — `thead` получает `top: 64px` только в режиме, где шапки приложения нет; в обычном режиме она прилипает к верхней границе области контента (контент прокручивается вместе с документом, поэтому `top: 0` работает относительно области прокрутки документа).

### Разрыв по ширине

| Ширина | Колонок в таблице | Скрыты | Реализует |
|---|---|---|---|
| ≥ 1280 px | 6 в «Кратко», 23 в «Все поля» | — | R6.2 |
| 1080–1279 px | 6 | `repo` скрыт только в «Все поля» (колонки 7–23 уезжают в деталь) | R6.2 |
| 640–1079 px | 5 | `repo` и `createdAtParsed` скрыты | R6.2 |
| < 640 px | 3 | `repo`, `createdAtParsed`, `claim` скрыты; остаются задача, итог, цена | R6.2 |

Скрытые колонки не теряют данные: они доступны в детали (`TaskPanel`), и это прямо сказано в подписи над таблицей при узкой ширине.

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
| `input#f-q` | высота 32 px, ширина `min(420px, 100%)`, радиус `--radius-sm` | R6.2 |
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
| `aside.task-panel` | `position: fixed; top: 0; right: 0; bottom: 0; width: 480px; max-width: 94vw; padding: 16px 18px 40px; background: var(--bg-soft); border-left: 1px solid var(--line)` — **уровень 1 foundation** (тень `0 16px 40px rgba(0,0,0,.45)`, без радиуса) | R6.4, R6.6 |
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

Не тестируется: пиксельные высоты строк (проверяются детектором), поведение sticky-шапки в jsdom (там нет раскладки), виртуализация (её нет).

### Ключи

Новые ключи этой спеки — два: `tasks.blockMissing` (ru «Данные задач ещё не пришли», en «The task ledger has not arrived yet») и `tasks.unknownKey` (ru «Задачи {key} нет в ledger», en «No task {key} in the ledger»); `tasks.blockError` объявлен в требованиях, но эта страница его не печатает — код ошибки идёт в `BlockError[data-block-error]` из foundation.

Существующие ключи, на которые опирается разметка: `tasks.title`, `tasks.count`, `tasks.empty`, `tasks.compact`, `tasks.full`, `tasks.sortBy`, `filter.search`, `filter.searchHint`, `filter.reset`, `filter.all`, `filter.repo`, `filter.spec`, `filter.outcome`, `filter.mode`, `filter.runtime`, `filter.workMin`, `filter.workMax`, `col.*` (23 ключа колонок), `claim.*`, `kind.*`, `panel.close`, `panel.aria`, `group.identity`, `group.rounds`, `group.time`, `group.cost`, `group.tokens`, `group.credits`, `group.runtime`, `field.*`.
