# Design: redesign-foundation

## Overview

Оболочка клиента: боковая навигация из 4 групп, шапка с индикатором состояния данных, полоса `warn`/`error`, палитра и шесть значений `data-status`, общее правило пустой секции и конверт `PageRoute` с тремя полями. Экраны эта спека не рисует — она поставляет то, на что опираются шесть страничных спек.

Источник требований: `.opencode/specs/redesign-foundation/requirements.md` (R1–R3, R11.6, R16, R17). Данные не меняются: `Data impact: none`, всё ниже — клиентская разметка, стили и контракт роутера.

Три правила, которые держат остальные решения и повторяются в каждом разделе:

1. **Граница и тень не встречаются на одном элементе.** Элемент либо имеет волосяную границу 1 px и никакой тени, либо тень и никакой границы. Широкие тени `0 10px 30px` (сегодня `--lift`, `tokens.css`) убираются из карточек совсем — они делали «границу плюс тень» на каждой KPI-карточке (`OverviewPage.vue:679`).
2. **Цвет статуса — один канал.** Цвет никогда не единственное, что несёт смысл: рядом всегда стоит подпись. Это следствие R16.1 и R16.3.
3. **Число без источника — `DASH`.** `null`, `undefined`, `NaN` и пустая строка читаются как «значения нет»; настоящий ноль печатается нулём (R17.1, R17.4; контракт форматтеров — `redesign-format`).

## Architecture

### Каркас и сетка

| Область | Ширина | Поведение |
|---|---|---|
| `aside.nav-rail` | 224 px при ≥ 1280 px; 56 px при 1080–1279 px; 0 при < 1080 px | при 1080–1279 px остаётся боковой навигацией с иконками и подсказками (R1.2: «боковая при ≥ 1080 px»), группы читаются по разделителям и `title` |
| `header.top-bar` | вся доступная ширина, `position: sticky; top: 0` | высота 64 px, `z-index: 20`, фон `--bg` без прозрачности |
| `main.content` | `max-width: 1240px`, `padding: 24px 24px 64px` | при ≥ 1680 px центрируется; при < 1080 px `padding: 16px 16px 48px` |
| `nav.nav-strip` | вся ширина, `overflow-x: auto` | при < 1080 px заменяет `aside`, прокручивается горизонтально (R1.8) |
| `.status-strip` | вся ширина контента | существует только при сообщениях уровня `warn`/`error` (R2.3) |

Высота шапки 64 px и `sticky` — чтобы индикатор состояния (R3.5) и название раздела (R1.3) оставались видны при прокрутке 2 500-px страницы Обзора.

### Навигация

`aside.nav-rail` содержит 4 блока `section.nav-group`, порядок — константа `NAV_GROUPS` (R1.2): «Обзор», «Работа», «Харнесс», «Телеметрия». Внутри — `a.nav-item` в порядке `order` своей страницы (R1.1: Обзор первый, `order` 10).

| Элемент | Размеры | Вид |
|---|---|---|
| `section.nav-group` | gap 2 px, `margin-bottom: 16px` | заголовок группы `span.nav-group__label` 11 px, `--dim`, uppercase, `padding: 8px 12px 4px` |
| `a.nav-item` | высота 32 px, `padding: 0 12px`, радиус 8 px | 13.5 px, `--muted`; иконка 16×16 + подпись с `left: 8px` |
| `a.nav-item[aria-selected="true"]` | — | фон `--raised`, текст `--ink`, полоска 2 px `--accent` слева на всю высоту |
| `a.nav-item` при 1080–1279 px | 56 px ширины | подпись скрыта (`.nav-item__label { display: none }`), иконка по центру, `title` = подпись |
| `nav.nav-strip a.nav-item` (< 1080 px) | высота 40 px, `padding: 0 12px`, `flex: 0 0 auto` | подписи видны, группы разделены `.nav-strip__sep` 1 px `--line` с отступом 12 px |

Страницы с `nav: false` и `redirect` в навигацию не попадают — это делает `collectTabs`, а не шаблон (R1.6).

### Шапка

`header.top-bar` — три зоны, `display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 16px; align-items: center`.

1. `div.top-bar__title` — `h2[data-view-title]` (R1.3): 20 px/1.25, 600, `--ink`; текст = `t(labelKey)` открытой страницы. Постоянный `h1` приложения («Дашборд харнесса») переезжает в `title` документа и `aria-label` шапки; визуально его больше нет, и тесты `app.test.ts:262`, `main.test.ts:89` обновляются вместе с этой правкой (R1.3 прямо требует «оболочка рисует `h2[data-view-title]`»).
2. `div.top-bar__state` — `FreshnessBadge` (см. «Свежесть данных»), высота 28 px.
3. `div.top-bar__actions` — `LangSwitch` (существующий, 28 px) и, если страница объявит, `slot name="actions"`.

### Полоса состояния

`div.status-strip` — `display: flex; flex-direction: column; gap: 8px; padding: 12px 24px 0`, внутри до трёх `StatusBanner` (R2.1–R2.3). Высота одного баннера 36 px (`padding: 9px 12px`, 12 px/1.45). При отсутствии сообщений элемента нет вовсе (R2.3) — `v-if`, не `hidden`.

### Разрыв контента по ширине

| Ширина окна | Навигация | Контент | Сетка страниц |
|---|---|---|---|
| ≥ 1280 px | rail 224 px | `max-width: 1240px`, `padding: 24px 24px 64px` | 12 колонок, gap 16 px |
| 1080–1279 px | rail 56 px | `padding: 24px 20px 64px` | 12 колонок, gap 16 px; страничные сетки схлопываются по своим правилам |
| 640–1079 px | strip, высота 40 px | `padding: 16px 16px 48px` | 6 колонок, gap 12 px |
| < 640 px | strip | `padding: 16px 12px 40px` | 1 колонка, gap 12 px |

Только тёмная тема (R16.1, D-10): `color-scheme: dark`, ни `prefers-color-scheme`, ни переключателя. Отдельной мобильной раскладки нет (D-19): ниже 640 px только ужимаются отступы и колонки.

## Components and Interfaces

Ниже — инвентарь, на который страничная спека может ссылаться по имени. Слоты названы как `slot name="..."`; props не описываются кодом, только смыслом.

### `AppShell`

Корень приложения. Слоты: `nav` (по умолчанию `NavRail` или `NavStrip`), `header` (`TopBar`), `status` (`StatusBanner` ×0…3), `default` (страница). Реализует R1, R2, R3.

### `NavRail` / `NavGroup` / `NavItem`

`NavRail` — `aside.nav-rail` с 4 `NavGroup`. `NavGroup` — `section.nav-group`, слоты: `label`, `default` (пункты). `NavItem` — `a.nav-item`, props: `path`, `labelKey`, `active`, `titleOnRail`. Слот `icon`. Реализует R1.1, R1.2, R1.6, R1.8.

### `TopBar`

`header.top-bar`. Слоты: `title` (`h2[data-view-title]`), `state` (`FreshnessBadge`), `actions`. Реализует R1.3, R3.1.

### `FreshnessBadge`

`div.freshness[data-freshness="live|cache|offline|connecting"]`, внутри `span.dot` 8×8, `span.freshness__text` и `span.freshness__moment.mono`. Хук `[data-boot-stale]` стоит на этом элементе **только** в состоянии `cache` (R3.5). Слот `default` не нужен. Реализует R3.1–R3.5.

### `StatusBanner`

`div.status-banner[data-level="warn|error"]`. Занятые классы сохраняются: `banner-warn` для `warn` (на нём держится `app.test.ts:390-420`) и `banner-error` для `error` (R2.2). Слоты: `default` (текст), `action` (ссылка/кнопка). Реализует R2.1–R2.3.

### `PageHeader`

`div.page-header` — заголовок раздела `h3.page-header__title` (13 px, uppercase, `--muted`) и слот `meta` справа. Используется страницами, которым нужен второй уровень заголовка; сама шапка даёт `h2[data-view-title]` (R1.3).

### `Panel`

`section.panel`. Слоты: `title` (`h2.panel__title`), `meta` (`span.panel__meta`), `actions`, `default`, `footer` (`.panel__caption`). Токены: фон `--panel`, граница 1 px `--line`, радиус 10 px, `padding: 16px`, `margin-bottom: 16px`. Реализует R16.2 (панель — фон, на котором проверен контраст).

### `KpiCard`

`div.kpi-card[data-status="red|yellow|green|sparse|unknown|neutral"]`. Слоты: `label`, `value`, `unit`, `sub`, `chip`, `action`. Значение — `span.kpi-card__value.mono` 32 px/1.1, 600. Реализует R16.1 (шесть значений), R17.4 (пустое значение — `DASH`).

### `Chip`

`span.chip[data-tone="red|yellow|green|gray"]`, высота 20 px, `padding: 1px 8px`, радиус 999 px, 11 px/1.6, uppercase-off (текст в нижнем регистре, как сегодня). Реализует R16.1, R16.4.

### `EmptyState`

`div.empty-state.empty-state--empty|unavailable|loading[data-empty-for]`. Слоты: `title` (`h3`), `body` (`p`), `action`. `data-empty-for` — id блока или имя секции, чтобы страничный тест мог адресовать состояние. Реализует R17.1, R17.3, R17.6.

### `BlockError`

`p.block-error[data-block-error="<code>"]` — текст из ключа `overview.blockError`-подобных страничных ключей; 12 px/1.45, `--dim`. Соседствует с `EmptyState`, не заменяет его. Вводится здесь, атрибут `data-block-error` — контракт для страничных спек.

### `TableShell`

`div.table-shell` — обёртка без `max-height` (R17.4 и Requirement 6.1 страницы Задач требуют одной прокрутки страницы). Слоты: `head` (`thead`), `body`, `empty` (`EmptyState` или `p.empty-cell`). Граница 1 px `--line-soft`, радиус 10 px; шапка `position: sticky; top: 64px` — под шапкой приложения.

### `ChartFrame`

`section.panel.chart-frame`. Слоты: `title`, `meta`, `chart` (сам `BaseChart`), `caption`, `empty`. Высоты задаёт страница через prop `height`.

### `Segmented`, `Button`, `LinkRow`

Существующие `.seg`, `.btn` и строки ссылок сохраняют имена классов; меняются только размеры: `.btn` высота 28 px, радиус 8 px; `.seg button` высота 24 px. Реализует R16.2 (контраст текста кнопки 13.6 : 1 на `--panel-2`).

## Data Models

### Токены (CSS custom properties)

Палитра. Контраст — по WCAG 2.1 (`(L1+0.05)/(L2+0.05)`), поверхность — та, на которой токен реально стоит.

| Токен | Hex | На `--bg` #0B121A | На `--panel` #121C28 | На `--panel-2` #18232F | Назначение |
|---|---|---|---|---|---|
| `--bg` | #0B121A | — | 1.42 : 1 к `--line` | — | поверхность приложения |
| `--bg-rail` | #0D151F | 1.03 : 1 | — | — | фон боковой навигации; отличается от `--bg` на 1.03, разделение даёт граница `--line` |
| `--panel` | #121C28 | 1.28 : 1 | — | — | панели и карточки |
| `--panel-2` | #18232F | 1.55 : 1 | 1.14 : 1 | — | кнопки, второстепенные поверхности |
| `--raised` | #1A2634 | 1.72 : 1 | 1.20 : 1 | 1.02 : 1 | активный пункт навигации, hover строки |
| `--ink` | #E8EEF4 | **16.10 : 1** | **14.70 : 1** | **13.61 : 1** | основной текст |
| `--muted` | #93A4B8 | **7.39 : 1** | **6.74 : 1** | **6.24 : 1** | подписи, вторичный текст |
| `--dim` | #7F91A5 | **5.82 : 1** | **5.31 : 1** | **4.92 : 1** | третичный текст, коды ошибок |
| `--accent` | #4DB3FF | **8.25 : 1** | **7.53 : 1** | **6.97 : 1** | ссылки, фокус, активная полоска |
| `--pos` | #5FD38D | **10.03 : 1** | **9.15 : 1** | **8.47 : 1** | «в норме» |
| `--warn` | #F5A524 | **9.22 : 1** | **8.42 : 1** | **7.79 : 1** | «близко к лимиту», `info` баннера |
| `--neg` | #FF7B7B | **7.50 : 1** | **6.85 : 1** | **6.34 : 1** | «выше лимита», `error` баннера |
| `--gray` | #A8B6C6 | **9.12 : 1** | **8.32 : 1** | **7.70 : 1** | `neutral`, `unknown`, `sparse` |
| `--line` | #223142 | 1.42 : 1 | 1.30 : 1 | — | граница панели |
| `--line-soft` | #1B2735 | 1.24 : 1 | 1.14 : 1 | — | внутренние разделители |
| `--line-2` | #31445A | 1.89 : 1 | 1.72 : 1 | — | hover границы, скроллбар |

Границы и разделители намеренно ниже 3 : 1: это не текст и не элемент управления, а декоративный контур (WCAG 1.4.11 к ним не применяется). Единственные нетекстовые элементы, которым нужен контраст 3 : 1, — фокус-кольцо и полоска активного пункта, оба `--accent` (8.25 : 1 к `--bg`).

Занятые токены `--text`, `--red`, `--yellow`, `--green`, `--blue`, `--amber`, `--overhead`, `--radius`, `--radius-sm`, `--ease-out`, `--ease-in-out`, `--dur-fast`, `--dur-enter` сохраняются как алиасы: `--text: var(--ink)`, `--red: var(--neg)`, `--yellow: var(--warn)`, `--green: var(--pos)`, `--blue: var(--accent)`. `--dim` меняет значение с #7D8FA3 (5.18 : 1 на панели) на #7F91A5 (5.31 : 1): старый не дотягивал до 4.5 : 1 на `--panel-2` (4.62 : 1 при пороге для мелкого текста), новый даёт 4.92 : 1.

Типографика.

| Токен | Размер / высота строки | Вес | Гарнитура | Применение |
|---|---|---|---|---|
| `--type-display` | 48 px / 1.05 | 600 | mono, `tabular-nums` | главная цифра hero |
| `--type-figure-lg` | 32 px / 1.1 | 600 | mono | значение `KpiCard` |
| `--type-figure` | 22 px / 1.2 | 600 | mono | цифры в панелях и таблицах итогов |
| `--type-title` | 20 px / 1.25 | 600 | sans | `h2[data-view-title]` |
| `--type-panel` | 13 px / 1.35 | 600 | sans, uppercase, `letter-spacing: .04em`, `--muted` | заголовок панели |
| `--type-body` | 13.5 px / 1.5 | 400 | sans | основной текст |
| `--type-small` | 12 px / 1.45 | 400 | sans | подписи, `.caption` |
| `--type-micro` | 11 px / 1.4 | 400 | sans | чипы, метки групп, `kpi-card__sub` |

Гарнитуры: sans — `"Segoe UI", system-ui, -apple-system, sans-serif` (как сегодня, `base.css:26`); mono — `ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace`. Все числа — `font-variant-numeric: tabular-nums`.

Шкала отступов: 4 / 8 / 12 / 16 / 24 / 32 / 48 px (`--space-1` … `--space-7`, индекс = значение/4 при 4,8,12,16 и далее явные имена `--space-6: 24px`, `--space-8: 32px`, `--space-12: 48px`). Межстрочный интервал между панелями — 16 px, внутри панели — 8 и 12 px, отступ контента — 24 px.

Радиусы: `--radius-sm: 6px` (чипы-квадраты, `code`), `--radius: 10px` (панели, карточки, кнопки), `--radius-pill: 999px` (чипы статуса). `--radius-sm` уже занят значением 6 px, `--radius` — 10 px; значения не меняются.

Повышение (elevation) — ровно два уровня:

| Уровень | Вид | Где |
|---|---|---|
| 0, базовый | `border: 1px solid var(--line)`, `box-shadow: none` | панели, карточки, таблицы, шапка (граница снизу) |
| 1, оверлей | `border: none`, `box-shadow: 0 16px 40px rgba(0, 0, 0, 0.45)` | панель детали задачи, поповеры, выпадающие списки |

`--lift` (`0 1px 0 rgba(255,255,255,.04) inset, 0 10px 30px rgba(0,0,0,.28)`) удаляется: он и есть «тонкая граница плюс широкая тень» на одной карточке. Инсет-блик 1 px допускается только на `--raised` (активный пункт навигации) как `box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05)` без границы.

### Свежесть данных

Состояние — одно из четырёх; переходы детерминированы (R3.1–R3.5).

| `data-freshness` | Когда | Что печатает | Цвет точки | Текст |
|---|---|---|---|---|
| `connecting` | сокет не открыт и с монтирования оболочки прошло ≤ 500 мс, при любом `boot` (в том числе `null`) | момент — `DASH`, если нет ни `boot.builtAt`, ни `at` блоков | `--dim`, полая (1 px кольцо) | «подключение…» |
| `live` | `useLiveBlocks().isOpen() === true` **и** `bootStale(...) === false` | `shortDateTime(max at)` по блокам маршрута; для `blocks: []` — `at` у `meta.shell` | `--pos` | «живые данные» + момент |
| `cache` | `bootStale(...) === true` **и** сокет открыт, **либо** сокет ещё не открыт в пределах 500 мс; при `boot !== null` | `shortDateTime(boot.builtAt)`, а если `Date.parse(builtAt)` не конечно — момент по блокам, иначе `DASH`; N = округлённый `bootAgeMs`, при `Infinity` — `DASH` | `--warn` | «из кэша сервера (N с)» + момент; на элементе `[data-boot-stale]` |
| `offline` | сокет не открыт дольше 500 мс после монтирования | момент по правилу `cache`, иначе `DASH` | `--neg` | «нет соединения» + момент |

Таймер 500 мс ставится один раз при монтировании оболочки (`setTimeout`, очищается в `onBeforeUnmount`); после него `offline` не переопределяется ничем, кроме открытия сокета. Состояние `cache` невозможно при `boot === null` (R3.3). Матрица «сокет × boot» замкнута в R3.3 текстом: клетка `boot === null` + `bootStale === true` недостижима.

Разметка: `div.freshness` — `display: inline-flex; gap: 8px; align-items: center; height: 28px`. Точка 8 px. Текст 12 px. Момент — та же строка, `--dim`, mono, 11 px, `margin-left: 4px`. Никаких тултипов с расшифровкой: состояние читается словами (R16.3 — цвет не единственный канал).

### Серьёзность

Шесть значений `data-status` (R16.1, R16.4). Рендер один и тот же во всех местах: чип `Chip` + цветная точка слева от значения, где значение есть. Левая цветная граница карточки, которой сегодня пользуется `OverviewPage.vue:34-38`, **удаляется** — она была вторым каналом того же сигнала (W-10).

| `data-status` | `data-tone` чипа | Текст чипа | Фон чипа | Граница чипа | Текст на фоне | Где цвет разрешён |
|---|---|---|---|---|---|---|
| `red` | `red` | «выше лимита» | #2E2732 | #803038 (1.96 : 1 к панели) | #FFD2D2 — **10.60 : 1** | чип, точка 6 px, полоска 2 px в «Вердикте» |
| `yellow` | `yellow` | «близко к лимиту» | #2D2C28 | #7A5310 (2.51 : 1) | #FBDDA8 — **10.66 : 1** | то же |
| `green` | `green` | «в норме» | #1B3234 | #2C6B49 (2.70 : 1) | #B9F0CE — **10.58 : 1** | то же |
| `sparse` | `gray` | «мало данных» | #212B38 | #3A4A5C (1.89 : 1) | #D3DFEB — **10.58 : 1** | то же |
| `unknown` | `gray` | «нет данных» | #212B38 | #3A4A5C | #D3DFEB — 10.58 : 1 | то же |
| `neutral` | `gray` | «без лимита» | #212B38 | #3A4A5C | #D3DFEB — 10.58 : 1 | то же |

Фоны чипов — это `--panel` с наложением соответствующего цвета при альфе 0.12 (`gray` — 0.10); границы — тот же цвет при 0.55. Тексты чипов — отдельные токены (`--chip-red-ink` и т. д.), потому что насыщенный `--neg` (#FF7B7B) на собственном фоне даёт 4.2 : 1 и для 11 px не годится.

Где цвет **запрещён**: фон панели, фон строки таблицы, фон карточки (кроме `--raised` при наведении), текст абзаца. Где цвет **разрешён**: `Chip`, точка 6 px в `KpiCard`, полоска 2 px слева от строки «Вердикта», `--warn`/`--neg` у `StatusBanner`, `--accent` у ссылок и фокус-кольца.

### Пустая секция и ошибка блока

Общая постановка (R17.1, R17.3, R17.4, R17.6). Алгоритм одинаков для всех секций:

1. `store.has([id]) === false` и `store.blockError(id) === null` → `EmptyState kind="loading"` с текстом `loadingText`, заголовок секции печатает `DASH` вместо «0 из N» (R17.4).
2. `store.has([id]) === false` и `store.blockError(id) !== null` → `EmptyState kind="unavailable"`, сразу под ним `BlockError` с `data-block-error="<code>"`; заголовок — `DASH`.
3. `store.has([id]) === true` и строк ноль → `EmptyState kind="empty"` с текстом, называющим фильтр или окно, и действием «Сбросить», если пустота вызвана фильтром; заголовок — «0 из N» (настоящий счётчик, R17.1).
4. Строк больше нуля → данные; `EmptyState` нет.

`EmptyState` — `padding: 32px 16px`, центрирование текста, `min-height: 96px`, чтобы переход «loading → empty» не дёргал макет. `kind` меняет только цвет иконки-точки: `empty` — `--dim`, `unavailable` — `--neg`, `loading` — `--warn` с анимацией пульса 1200 мс (гасится при `prefers-reduced-motion`).

## Error Handling

| Ситуация | Что видит пользователь | Реализует |
|---|---|---|
| `boot === null` (нет документа, пуст, бит, `v !== 1`) | `freshness=connecting`, момент `DASH`, полоса пуста | R3.1 |
| `builtAt` не читается | `freshness=cache`, N = `DASH`, момент по блокам или `DASH`; нечитаемая строка не печатается | R3.1 |
| Сокет закрыт > 500 мс | `freshness=offline` при любом `bootStale`; «нет соединения» перекрывает «из кэша» | R3.4 |
| Предупреждения источников | `StatusBanner level="warn" class="banner-warn"`, до 4 строк текста + «… ещё N» | R2.2 |
| `summary.build.status !== 'ok'` | `StatusBanner level="error" class="banner-error"`, текст `build.missing`/`build.stale` не меняется | R2.2 |
| Блок не пришёл / отдал `error` / пуст | три состояния `EmptyState` + `BlockError` (см. выше) | R17.1, R17.3, R17.4 |
| Кадр `error` при уже пришедшем блоке | данные остаются, `BlockError` добавляется строкой; `EmptyState` не появляется | R17.3 |
| Адрес вне маршрутов | catch-all ведёт на `/overview`; `#/agents` — редирект на `/observability` | R11.6 |
| Причина «live не догоняет» | не чинится: индикатор показывает `cache`/`offline`, полоса не занимает места | Non-Goal 4 спеки |

## Testing Strategy

Режим `mvp`: один сценарий на поведение, существующие овнер-тесты обновляются там, где меняется структура. Тестовые файлы и точки привязки:

| Тест | Что проверяет | Реализует |
|---|---|---|
| `web/src/app/app.test.ts:214-217` | `collectTabs`: `nav: false` и `redirect` не дают вкладки, `group` доезжает до `Tab` | R1.2, R1.6, R11.6 |
| `web/src/app/app.test.ts:342-365` | `[data-boot-stale]` появляется в состоянии `cache` и снимается первым live-кадром; окно 500 мс учитывается в `FakeSocket` | R3.3, R3.5 |
| `web/src/app/app.test.ts:262`, `main.test.ts:89` | название приложения переехало из `h1` в `title`/`aria-label`, `h1` больше нет | R1.3 |
| новый `web/src/app/freshness.test.ts` | четыре состояния по таблице: `boot === null`, `builtAt: "not-a-date"`, открытый сокет, закрытый дольше 500 мс (фейковые таймеры) | R3.1–R3.4 |
| новый `web/src/shared/ui/block-state.test.ts` | три состояния блока (`loading`/`failed`/`loaded`) и монтирование `BlockError` с `data-block-error` | R17.3, R17.4, R17.6 |
| новый `web/src/app/tokens.test.ts` | читает `tokens.css` и сверяет 12 пар контраста из таблицы палитры с допуском ±0.05; падение — если пара ниже 4.5 : 1 | R16.2 |
| `web/tests/i18n-parity.test.ts`, `i18n-keys.test.ts` | ключи `nav.group.*`, `status.sparse`, тексты индикатора и пустых состояний в `ru` и `en` | R16.4, R17 |

Чего **не** тестируем: пиксельную ширину rail (проверяется в `design.md` глазами и в `impeccable`-детекторе), порядок групп в DOM сверх одной проверки на 4 группы, hover-состояния.
