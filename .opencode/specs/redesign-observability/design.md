# Design: redesign-observability

## Overview

Страница `#/observability` — единственная, которая не читает борд: `route.blocks` пуст, всё приходит из `/api/otel/*`. После слияния с «Агентами» (`#/agents` — редирект) и снятия «Сессии» из навигации она отвечает за все семь метрических панелей, окно запроса, список сессий и карточки Grafana.

Сегодня: 9 `section`, 7 заголовков, 2 500 знаков, окно — свободно стоящий `MetricRange`, а «Сессии» рисовались дважды (на этой странице и на «Агентах»), ось графика печатала epoch-миллисекунды (W-24, W-27, W-29).

Источник требований: `.opencode/specs/redesign-observability/requirements.md` (R11.1–R11.5, R12.1–R12.5). Токены, `Panel`, `EmptyState`, `BlockError`, `Chip`, `Segmented`, `Button`, `TableShell` — из `.opencode/specs/redesign-foundation/design.md`.

Главное решение: **окно одно и стоит в одной полосе с заголовком** — не отдельной панелью. `MetricRange` — элемент управления, а не секция, и четыре состояния ему не нужны (foundation, «Пустая секция»).

## Architecture

### Каркас

| # | Область | Колонки | Высота | Содержимое | Реализует |
|---|---|---|---|---|---|
| 1 | `.obs__head` | 12 | 56 px | `h2` «Наблюдаемость», `MetricRange` справа (период + «Обновить») | R12 — окно одно |
| 2 | `.obs__grid` — 2 × 2 | 12 | ряд 1 — по «Задержке» (419 px при 1440×900), ряд 2 — 324 px | **«Задержка инструментов»** (широкая колонка, 1.55fr: две поверхности внутри) + «Стоимость» (узкая, 1fr); «Ретраи» (широкая) + «TTFT» (узкая) | — |
| 3 | `Panel` «Сессии» | 12 | 320 px | `OtelSessions` — один экземпляр | R11.5 |
| 4 | `Panel` «Список сессий» | 12 | 240 px | таблица 2 колонки, строки-ссылки | R12.5 |
| 5 | `Panel` «Покрытие данных» | 12 | 280 px | матрица 6 × 7 | R12.4 |
| 6 | `Panel` «Grafana» | 12 | 120 px | три карточки-ссылки + примечание | R12.2 |

Смещения при 1440×900: шапка 64, отступ 24 → полоса 88–144, ряд 1 сетки 160–579 (высоту задаёт «Задержка»: тренд 300 px с подписью, рядом рейтинг на восемь строк), ряд 2 — 595–919, «Сессии» с 935. До сгиба видны полоса окна, первый ряд метрик целиком и почти весь второй.

### Разрыв по ширине

| Ширина | `.obs__grid` | «Покрытие» | Таблица сессий |
|---|---|---|---|
| ≥ 1280 px | 2 × 2 (по 6 колонок), «Задержка» в широкой | 12 | 2 колонки: «Сессия» 1fr, «Событий» 120 px |
| 640–1279 px | 1 колонка, четыре строки | 12 | то же |
| < 640 px | 1 колонка | матрица прокручивается горизонтально внутри `TableShell` | 2 колонки сохраняются |

Внутри «Задержки» две поверхности стоят рядом при вьюпорте ≥ 768 px и складываются друг под друга ниже (при 390 px — тренд, подпись, рейтинг, подпись).

Высоты панелей фиксированы: 260 px для метрической (график 200 px + заголовок 24 + подпись 24 + padding 12), 320 px для «Сессий», 240 px для списка, 280 px для покрытия.

### Радиусы на этой странице

Шкала и запрет литерала — foundation, «Радиусы: ни одного острого угла» (поправка владельца №4). Здесь больше всех канв и ни одной CSS-карточки графика, поэтому ступени называются по элементам один раз.

| Элемент | Токен |
|---|---|
| `Panel` и `ChartFrame` — «Стоимость», «Задержка», «Ретраи», «TTFT», «Сессии», «Список сессий», «Покрытие», «Grafana», панель `#/session/:id` | `--r-md` |
| `Segmented` — окно (`MetricRange`), p50/p95/p99, измерения сессий; кнопки 24 px | `--r-sm` на кнопке и на контейнере |
| `Button` «Обновить» (`.btn` 28 px) | `--r-sm` |
| карточки Grafana (44 px, три в ряд) | `--r-sm`: 44-px строка в `--r-md` читается капсулой, ступень строки здесь вернее ступени панели |
| `div.table-shell` — «Список сессий», матрица покрытия | `--r-md` |
| `a.session-row` — строка-ссылка | `--r-sm` на фоне строки при наведении; сама строка остаётся в таблице без радиуса |
| `link-rows` на `#/session/:id` (две строки по 64 px) | `--r-sm` |
| `span.chip` (если появится статус) | `--r-pill` |
| шапка и разделители строк матрицы покрытия, `thead` | острые — foundation, «Что остаётся острым» |

| График | Радиус |
|---|---|
| `OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft` — линейные | `lineStyle.cap: 'round'` и `lineStyle.join: 'round'`; тултип `borderRadius: 8`; плашка легенды линейной серии — круг (`legend.icon: 'circle'`), у HTML-легенды `var(--r-pill)` |
| `OtelSessions` — стек по метке | `cornerRadius: [4,4,0,0]` **только у верхнего сегмента** столбика, остальные `0`; тултип `8`; плашки легенды столбиковых серий `var(--r-xs)` |
| полосы рейтинга «Самые медленные инструменты» (HTML, не канва) | `0 4 4 0` (`BAR_END_RADIUS`): скруглён только конец значения, корень полосы острый — та же геометрия, что у столбиков |
| матрица покрытия (не канва, HTML) | каждая ячейка-плашка 32 px — `var(--r-xs)`; сама таблица `--r-md` |

## Components and Interfaces

### Полоса окна

```
header.obs__head
├─ h2.obs__title                  obs.tab («Наблюдаемость»)
└─ div.obs__range                 MetricRange: Segmented (1 ч | 6 ч | 24 ч | 7 д) + Button «Обновить»
```

`MetricRange` — существующий компонент; меняется только место: `display: flex; align-items: center; justify-content: space-between; height: 56px; padding: 0 16px`. Сегменты высотой 24 px (`--type-micro`), кнопка «Обновить» — `.btn` 28 px. Окно по умолчанию — 6 ч (`obs.range.period.6h`).
Ни пустого состояния, ни ошибки у полосы нет: это локальное состояние, запросов она не делает (foundation, таблица пустот; R12).

### Метрические панели

Четыре панели одной анатомии: `Panel` с `h2`, графиком и одной подписью под ним. «Задержка» — исключение: она держит две поверхности (ниже).

| Панель | Заголовок | Метрика | Подпись | Пусто | Ошибка | Реализует |
|---|---|---|---|---|---|---|
| Стоимость | `obs.cost.title` | денежный ряд по окну | `obs.cost.caption` («по данным продьюсера, не счёт») | `obs.cost.empty` («За окно {window} данных нет») | `obs.cost.unavailable` | R12.2 |
| Задержка инструментов | `obs.toolLatency.title` | две поверхности: тренд p50 / p95 / p99 и рейтинг топ-8 по p95 (ниже) | `obs.toolLatency.trendCaption`, `obs.toolLatency.rankCaption` | `obs.toolLatency.empty` («За окно {window} данных нет») | `obs.toolLatency.unavailable` | — |
| Ретраи | `obs.retries.title` | один ряд `obs.retries.series` | — | `obs.retries.noData` («За окно {window} данных нет») | `obs.retries.unavailable` | — |
| TTFT | `obs.ttft.title` | ряд TTFT | — | `obs.ttft.noData` («За окно {window} данных нет»); при `abs` в каталоге — `obs.ttft.absent` («Провайдер не отдаёт TTFT») | `obs.ttft.unavailable` | — |

Пустое состояние четырёх панелей называет **окно**, а не печатает «нет данных»: имя окна собирает `windowNameOf` в `features/metric-range` и страница отдаёт его панели как `window-label` — тот же контракт, который уже читал `otel-session-list`. Одна фраза на все четыре виджета, подстановка — `{window}`. Короткое `obs.ttft.absent` печатается без причины: техническая причина (`note` в `series-map.json`) остаётся в данных и на панель не выводится.

### «Задержка инструментов»: две поверхности

Панель отвечает на два вопроса, и у каждого своя поверхность (правка по замечанию владельца 2026-11-29: «очень тяжело читается и воспринимается»). До неё на одном холсте рисовались три квантильные линии **и** десять колонок p95 по инструментам: при 240 точках окна колонка занимает меньше пикселя, и панель читалась как сплошная стена — ни тренда, ни медленного инструмента.

| Поверхность | Что рисует | Чернила | Пусто | Запрос |
|---|---|---|---|---|
| Тренд — `model/to-option.ts` | ровно три линии: p50, p95, p99. Ни одной серии по инструменту, ни заливки под линиями, ни пейджера: в легенде три записи, и все три видны | p95 — предмет панели, единственный `--accent` холста (2 px); p50 — медиана, роль `--gray` (опорная линия); p99 — хвост, `--warn` | общий `EmptyState` с `obs.toolLatency.empty` | `toolLatencyQuery(map, 0.5 \| 0.95 \| 0.99)` |
| Рейтинг «Самые медленные инструменты» — `model/to-ranking.ts` | горизонтальные полосы: топ-8 инструментов по p95 за окно, по убыванию; полное имя (переносится, не обрезается) над полосой; значение в `--muted` в конце строки; один `--accent` на все полосы, легенды нет | `--accent` (одна шкала: это порядок, не категории) | `obs.toolLatency.noLabel`, если в каталоге нет метки инструмента — запрос не отправляется; иначе общий `EmptyState` с `obs.toolLatency.empty` | `toolLatencyByToolQuery(map, rangeSec)` — `topk(10, histogram_quantile(0.95, sum by (le, tool_name) …))` |

Правила рейтинга:

- **Сортировка** — по p95 за окно (последняя конечная точка серии), по убыванию; при равенстве — по ключу инструмента, чтобы два прогона одного окна печатали один порядок.
- **Потолок** — 8 строк (`TOOL_RANKING_LIMIT`). Запрос отдаёт 10, рейтинг показывает 8: блок — взгляд, а не список.
- p95 = 0 и серия без конечных точек строки не получают: нулевая полоса в списке медленных утверждала бы измерение, которого не было.
- Инструмент без метки печатается `obs.toolLatency.toolMissing` («инструмент не указан») и ключуется `missing-tool`.
- Полоса: `--accent` целиком, высота 6 px, радиус `0 4 4 0` (`BAR_END_RADIUS` — скруглён только конец значения); рост при появлении 240 ms `--ease-out` через `clip-path`, при `prefers-reduced-motion` роста нет. Ширина полосы — доля от лидера в процентах, минимум 4 %, чтобы короткая полоса не была волоском.
- Тренд получает холст 300 px (`--chart-height` на блоке), а не 260: рядом с ним восемь строк рейтинга, и 260 оставляли дыру под подписью (измерено при 1440).

Состояния: запрос один, поэтому пустой или недоступный ответ показывает **одну** общую плашку на всю панель, а рейтинг в этих состояниях не рисуется вовсе; при `ok` рейтинг может быть пуст сам по себе (нет метки в каталоге или окно не содержит ни одного замера) — тогда он говорит об этом своей плашкой. Каждая поверхность несёт одно предложение о том, на что отвечает (`obs.toolLatency.trendCaption`, `obs.toolLatency.rankCaption`), а не тултип.

### «Сессии»

`Panel` на 12 колонок, 320 px. Один экземпляр `OtelSessions` (R11.5) с `range` из полосы окна и `catalog` из `seriesMap`.

| Элемент | Содержимое | Размер | Реализует |
|---|---|---|---|
| `h2.panel__title` | `obs.sessions.title` | `--type-panel` | R11.5 |
| `Segmented` измерений | «агент · модель · рантайм» (`obs.sessions.dim.*`), высота 24 px | `--type-micro` | R11.4 |
| недоступное измерение | кнопка `disabled`, `title` — `obs.sessions.dimDisabled` | — | R11.4 |
| график | стек по метке, 220 px | — | R11.1, R11.3 |
| пусто | `EmptyState kind="empty"` с `obs.sessions.noData` | — | R11.2 |
| ошибка | `EmptyState kind="unavailable"` с `obs.sessions.unavailable` — ключ **каталога виджета** `widgets/otel-sessions/i18n/ru.json:8`, страница его не заводит | — | R12.5 |
| загрузка | `EmptyState kind="loading"` с `obs.sessions.loading` | — | R12.5 |

Ось и легенда (R11.1, R11.3): категории оси — ISO-производные строки, прошедшие `shortTime` (правка входа сборщика, не выход `shortTime`); легенда `legend: { data: names }` с `grid.top: 44` — на 16 px ниже сегодняшних 28, чтобы подписи не наезжали на ось. Высота легенды 18 px, шрифт 11 px.

### «Список сессий»

`TableShell` на 12 колонок, 240 px, две колонки.

| Колонка | Ключ | Ширина | Содержимое | Реализует |
|---|---|---|---|---|
| Сессия | новый `obs.sessions.colId` (ru «Сессия», en «Session») | `1fr` | `session_id` как текст ссылки, mono 11 px | R12.5 |
| Событий | новый `obs.sessions.colCount` (ru «Событий», en «Events») | 120 px | сумма `increase` за окно, `int()` | R12.5 |

Строка — `a.session-row[href="#/session/<id>"]`. Пустой `session_id` — **не ссылка**: строка печатает `obs.sessions.unlabeled` («без метки») и остаётся текстом. Порядок — по убыванию числа событий; ограничение числа строк задаёт `design`-выбор из O-1: топ-50.

Четыре состояния — по `useRangeQuery`:

| Состояние | Что видно | Реализует |
|---|---|---|
| `loading` | `.empty-state--loading` с `obs.sessions.loading` | R12.5 |
| `empty` (успешный ответ, ноль серий) | «Нет сессий за окно {окно}» — новый ключ `obs.sessions.emptyWindow` (ru «Нет сессий за окно {window}», en «No sessions in {window}») | R12.5 |
| `unavailable` | `obs.sessions.unavailable` без названия окна | R12.5 |
| `ok` | таблица строк | R12.5 |
| метки нет в каталоге (`labels` не содержит `session_id`) | «В каталоге метрик нет метки session_id; список сессий недоступен» — новый ключ `obs.sessions.noLabel` (ru/en дословно) | R12.5 |

### «Покрытие данных»

`Panel` на 12 колонок, 280 px, отделён визуально от деловых графиков (R12.4): заголовок `obs.coverage.title` + подзаголовок `obs.coverage.subtitle` («Рантайм × поле»), над матрицей полоса отбивки 1 px `--line-soft` и `margin-top: 8px`. Матрица — `TableShell` 6 строк × 7 колонок (рантайм + шесть полей `obs.coverage.field.*`), ячейка 32 px высотой, `obs.coverage.data ({count})`, `obs.coverage.noData`, `obs.coverage.notAttributable` («не определяется по рантайму» — третье состояние, не ноль).

**Пустой столбец — это ответ, а не дефект.** В каталоге `runtimeLabel` есть только у `spanCalls` (`ops/otel/series-map.json`), поэтому теплокарта над матрицей заполняет один столбец из шести, а остальные пять стоят пустыми. Красить «не определяется по рантайму» нулём или бледной заливкой нельзя: это была бы ложь о измерении, которого не было (R7.5, инвариант 1 `to-option.ts`). Пустой столбец и есть сообщение — «продьюсер не разрезает это поле по рантайму», — а таблица под холстом печатает причину словами в каждой клетке.

### «Grafana»

`Panel` на 12 колонок, 120 px: заголовок `obs.grafana.title` и `.obs-grafana__cards` — три карточки-ссылки в ряд (`grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px`), каждая 44 px высоты, с названием и пояснением:

| Карточка | Ключи | `data-grafana-link` | Реализует |
|---|---|---|---|
| Токены | `obs.grafana.tokens` + `obs.grafana.tokensNote` | `tokens` | R12.2 |
| Prometheus | `obs.grafana.prom` + `obs.grafana.promNote` | `prom` | R12.2 |
| Tempo | `obs.grafana.tempo` + `obs.grafana.tempoNote` | `tempo` | R12.2 |

Четвёртым элементом — `p.obs-grafana__note` с `obs.grafana.adhoc` («произвольные запросы живут в Grafana…»), без рамки. При `useGrafanaBase() === null` карточки скрыты, остаётся `p[data-grafana-down]` с `obs.grafana.down` («Grafana недоступна»).

### Слияние «Агентов» и старая закладка

| Что | Куда | Реализует |
|---|---|---|
| `OtelSessions` с `#/agents` | второй экземпляр **удалён**, остаётся один здесь | R11.5, R12.2 |
| Панель Grafana с `#/agents` | карточки этой страницы | R12.2 |
| Панель «Снято в этом выпуске» | **удалена из UI**; текст (`agents.retired.*`) переносится в `docs/frontend.md` | R12.1 |
| Маршрут `#/agents` | редирект через `PageRoute.redirect: "/observability"` (механизм — `redesign-foundation` Requirement 11.6) | — |
| Закладка `#agents` без слэша | `normaliseHash` ведёт её на `/overview` (`legacy-hash.ts:65`: имя не в `LEGACY_VIEWS`); так было и в старом клиенте, поэтому поведение не чинится | — |
| Вкладка «Агенты» | отсутствует: `collectTabs` пропускает страницу с `redirect` | R11.5 |

Панель «Снято в этом выпуске» исчезает **здесь**, а не в foundation: до выхода этой спеки `#/agents` уже редиректится, поэтому текст заметок пропадает из интерфейса раньше, чем его перенесут в документацию — это ожидаемое следствие, названное в Requirement 11.6 спеки foundation.

### `#/session/:id`

Отдельный маршрут, `blocks: []`, в навигации отсутствует.

| Состояние | Что видно | Реализует |
|---|---|---|
| без id | `EmptyState` с новым ключом `session.pick` (ru «Выберите сессию из списка в «Наблюдаемости»», en «Pick a session from the list in Observability») и `a.btn` на `#/observability` | R12.3 |
| с id, конфиг Grafana есть | `h2` `session.title`, строка `session.bound` («Сессия {id}»), две ссылки: `session.links.tokens` + `session.links.tokensNote` (URL дашборда) и `session.links.trace` + `session.links.traceNote` (текст ссылки — сам TraceQL-запрос) | R12.3 |
| с id, конфига нет | `p` с `obs.grafana.down` (переиспользуется, не создаётся), ссылки скрыты | R12.3 |

Разметка: `section.panel` шириной 12 колонок, 240 px, `link-rows` в две строки по 64 px.

## Data Models

Ни одного блока реестра: страница подписана только на `meta.shell` через оболочку. Все данные — `/api/otel/*`.

| Область | Источник | Реализует |
|---|---|---|
| окно | `useMetricRange()` → `Range {start, end, step}` | — |
| стоимость, задержка, ретраи, TTFT | `OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft` через `useRangeQuery` | — |
| сессии | `sessionsQuery(map, "agent"|"model"|"runtime", step)` | R11.1, R11.4 |
| список сессий | новый `sum by (session_id)(increase(sessionCount[step]))` в `entities/otel/model/queries.ts` | R12.5 |
| покрытие | `OtelCoverage` → `coverage.ts` | R12.4 |
| Grafana | `useGrafanaBase()` → `/api/otel/config` → `grafanaBase` | R12.2 |

Каталог метрик — `ops/otel/series-map.json`: `sessionCount` объявляет метки `currency`, `is_subagent`, `project_id`, `session_id` (`state: "present"`, строки 64-73), поэтому запрос по `session_id` исполним; `agent` и `model` в нём отсутствуют, и это причина, по которой два переключателя бывают `disabled` (R11.4).

### Четыре состояния одного ответа

Одно правило на все шесть панелей (`useRangeQuery`):

| Состояние | Признак | Что на экране |
|---|---|---|
| `loading` | запрос в полёте | `.empty-state--loading` + `obs.*.loading` |
| `ok` | `status === "success"` и серии непусты (`classifyAnswer`, `useRangeQuery.ts:74-80`) | график |
| `empty` | успех и `data.result` пуст (`isRangeEmpty`, `:62-65`) | `.empty-state--empty` + `obs.*.noData`/`empty` |
| `unavailable` | `status !== "success"` или брошенное значение (`failureState`, `:68-71`) | `.empty-state--unavailable` + `obs.*.unavailable` |

Таймаута в клиенте нет; запрос без ответа остаётся в `loading` навсегда, и это Non-Goal 2 спеки, а не дизайн-решение.

### Ноль строк и одна строка

| Секция | Ноль | Одна |
|---|---|---|
| метрические панели | `.empty-state--empty` со своим ключом; ось не рисуется | одна точка — график рисуется, `EmptyState` нет |
| «Сессии» | `obs.sessions.noData` | один столбик |
| «Список сессий» | `obs.sessions.emptyWindow` с названием окна | одна строка-ссылка; колонка «Событий» = `1` или число |
| «Покрытие» | `obs.coverage.noData`, матрица не рисуется | одна ячейка со счётчиком |
| «Grafana» | не применимо — три фиксированные ссылки | не применимо |

## Error Handling

| Ситуация | Что видно | Реализует |
|---|---|---|
| метрический стек недоступен (`502`/`504` или сеть) | `EmptyState kind="unavailable"` на каждой панели со своим `obs.*.unavailable`; страница не падает | R12.5 |
| ответ `status: "error"` (прокси ответил, стек нет) | то же `unavailable` через `classifyAnswer` | — |
| продьюсер не отдаёт TTFT | `obs.ttft.absent` вместо пустоты | — |
| каталог без метки `session_id` | список сессий печатает `obs.sessions.noLabel` | R12.5 |
| сессия без id (`session_id: ""`) | строка не ссылка, подпись `obs.sessions.unlabeled` | R12.5 |
| Grafana не сконфигурирована | `data-grafana-down` + `obs.grafana.down`; виджеты работают | R12.2 |
| старая закладка `#agents` | уходит на `/overview` (так было и до редизайна) | — |
| старая закладка `#/agents` | редирект на `/observability` | — |
| `#/session/<id>` без конфига Grafana | `obs.grafana.down`, ссылки скрыты, id напечатан | R12.3 |
| редирект `#/agents` при отсутствии `#/observability` | невозможно: маршрут есть всегда, страница собирается в том же бандле | — |

## Testing Strategy

Режим `mvp`. Овнеры: `web/src/pages/observability/ObservabilityPage.test.ts`, `widgets/otel-sessions/OtelSessions.test.ts`, `entities/otel/model/queries.test.ts`, `pages/session/SessionPage.test.ts`.

| Проверка | Точка | Реализует |
|---|---|---|
| `OtelSessions` ровно один на продукт | `rg "<OtelSessions"` по `web/src` даёт одно вхождение — в `ObservabilityPage.vue` | R11.5 |
| тренд — три серии и ни одной по инструменту | `OtelToolLatency.test.ts`: `series.map(type)` = `["line","line","line"]`, имена `p50/p95/p99`, `legend.type !== "scroll"`, `areaStyle` нет | правка 2026-11-29 |
| рейтинг — порядок и потолок | `OtelToolLatency.test.ts`: десять ответов → восемь строк, первая — самая медленная, ширина первой полосы 100 %, значение взято из последней конечной точки | правка 2026-11-29 |
| рейтинг без метки в каталоге | `OtelToolLatency.test.ts`: три запроса (без `topk`), плашка `obs.toolLatency.noLabel`, строк нет | правка 2026-11-29 |
| одна плашка на пустом/недоступном ответе | `OtelToolLatency.test.ts`: `.empty-state` ровно один, `[data-tool-rank]` отсутствует | правка 2026-11-29 |
| ось — человеческие даты | `toSessionsOption` даёт `xAxis.data` из ISO-производных строк (`OtelSessions.test.ts:177`) | R11.1 |
| легенда не перекрывает ось | опция сборщика: `grid.top: 44` | R11.3 |
| недоступное измерение с причиной | `OtelSessions.test.ts:80` сохраняется; `title` содержит `obs.sessions.dimDisabled` | R11.4 |
| четыре состояния списка сессий | `loading` / `empty` / `unavailable` / `noLabel` — по одному утверждению на состояние | R12.5 |
| строка `session_id` — ссылка `#/session/<id>` | `a.session-row` с `href` | R12.5 |
| пустой `session_id` — не ссылка | строка с `obs.sessions.unlabeled`, без `href` | R12.5 |
| один запрос `sum by (session_id)` | `queries.test.ts`: строка запроса и один тест на поведение | R12.5 |
| «Покрытие» отделено | `[data-grafana]` и `.obs-page__coverage` не соседние по `compareDocumentPosition` с графиками | R12.4 |
| редирект `#/agents` | `app.test.ts` случай `redirect` (foundation) | R11.5 |
| текст «Снято в этом выпуске» отсутствует в UI | `AgentsPage.test.ts:82` удаляется вместе с панелью | R12.1 |

Не тестируется: пиксельная высота панелей, работа легенды при 20+ метках (проверяется глазами), вид матрицы покрытия сверх одной проверки состояния.

### Ключи

Новые ключи этой спеки — пять: `obs.sessions.emptyWindow`, `obs.sessions.noLabel`, `obs.sessions.colId`, `obs.sessions.colCount`, `session.pick` (все в `ru` и `en`).

Правка «Задержки» 2026-11-29 добавила шесть ключей — `obs.toolLatency.unit`, `obs.toolLatency.trendCaption`, `obs.toolLatency.rankTitle`, `obs.toolLatency.rankCaption`, `obs.toolLatency.rankValue` (`{value} {unit}`) и `obs.toolLatency.noLabel` — и сняла `obs.toolLatency.toolSeries`: легенды по инструментам больше нет.
Существующие ключи: `obs.tab`, `obs.range.label`, `obs.range.period.1h|6h|24h|7d`, `obs.range.refresh`, `obs.cost.*`, `obs.toolLatency.*`, `obs.retries.*`, `obs.ttft.*`, `obs.sessions.title|loading|noData|unavailable|unlabeled|dim.*|dimDisabled`, `obs.coverage.*`, `obs.grafana.*`, `session.title|bound`, `session.links.*`, `chart.unavailable` (цитируется, владелец — `redesign-money`), `obs.grafana.down` (переиспользуется на `#/session/:id`).
