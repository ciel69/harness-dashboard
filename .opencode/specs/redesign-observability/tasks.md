# Implementation Plan: redesign-observability

Mode: строгая последовательность · Tests: mvp у каждой задачи, кроме документации · Tier T2

## Task Dependency Graph

{"waves": [
  {"id": 0, "tasks": ["1", "2", "3", "4"], "dependsOn": []},
  {"id": 1, "tasks": ["5", "6"], "dependsOn": [0]},
  {"id": 2, "tasks": ["7"], "dependsOn": [1]},
  {"id": 3, "tasks": ["8"], "dependsOn": [2]}
 ]
}

План перестраивает `web/src/pages/observability/ObservabilityPage.vue` с влитыми «Агентами» и «Сессией» по `requirements.md` (R11.1–R11.5, R12.1–R12.5) и `design.md`: читаемая ось, один `OtelSessions`, список сессий со ссылками `#/session/<id>`, карточки Grafana в одном оформлении, подписанное «Покрытие данных», страница `#/session/:id` без синтаксиса URL в тексте. Блоков реестра нет (`blocks: []`): все данные — `/api/otel/*`; бэкенд, каталог `ops/otel/series-map.json` и таймаут запросов не меняются (Non-Goals 1–4).

Зависимости внешние: `redesign-foundation` (редирект `PageRoute.redirect`, `nav: false`, `EmptyState`, токены) и `redesign-format` (`shortTime`, `int`, `DASH`). Обе спеки влиты (`5de45c9`, `dbb030a`). От `redesign-money` эта спека не зависит.

**Факт по базе `8c6207d` (`fact`: `Get-ChildItem web/src/shared/ui -Recurse -File`).** Из оболочки foundation в коде есть `Chip`, `EmptyState`, `BlockError`, `StatusBanner`, `BaseChart`, навигация. Компонентов `Panel`, `KpiCard`, `ChartFrame`, `Segmented`, `TableShell` нет. Эта спека **не заводит новых shared-компонентов**: страница строится существующими классами — `panel`, `panel-head`, `panel-grid`, `seg`, `btn`, `empty-state`, `table-wrap`, `empty-cell`, `caption`, `hint`; виджеты сами рисуют свои рамки (`BaseChart`, `EmptyState`). Классы `obs__head`, `obs__grid`, `obs__title`, `Panel`, `TableShell`, `ChartFrame`, `Segmented` из `design.md` не создаются; фиксированные высоты панелей (260/320/240/280 px) и сетка 2 × 2 из `design.md` — оформление, не требование R11/R12, и в план не входят.

**Состояние кода, которое меняет объём работы (`fact`, прочитано в коде).**
- `#/agents` **уже** редирект: `pages/agents/index.ts` объявляет `redirect: "/observability"`, а `app/app.test.ts:233-253,309` проверяет, что у записи нет `component`. Остаётся второй `<OtelSessions>` в `pages/agents/AgentsPage.vue:23` и панель «Снято в этом выпуске» (`agents.retired.*`, `AgentsPage.vue:42-50`): они не видны (router их не монтирует), но остаются в коде и в каталогах — убрать их и перенести текст в `docs/frontend.md` (R12.1, R11.5).
- «Сессия» **уже** вне навигации: `pages/session/index.ts` — `nav: false`; не хватает списка сессий как входа и пустого состояния без `#/session/<id>` в тексте.
- Заголовок страницы рисует оболочка: `TopBar.vue:39` — `h2[data-view-title]` на каждом маршруте. Поэтому страница **не** добавляет второй `h2.obs__title` «Наблюдаемость»; «полоса окна» — это существующая строка `div.obs-page__controls` с `MetricRange` сразу под заголовком оболочки (`ObservabilityPage.vue:32-38`). Раздел «Каркас» `design.md` приводится в соответствие `architect`.
- Карточки Grafana на странице наблюдаемости уже есть (`ObservabilityPage.vue:56-88`, `data-grafana`, `data-grafana-link="tokens|prom|tempo"`, `data-grafana-note`, `data-grafana-down`), но их оформление живёт в `<style scoped>` этой страницы, а `SessionPage.vue` печатает голый URL ссылкой (`link-rows`, текст ссылки — `tokensHref`) — ровно W-26/W-27.
- Ось времени: `widgets/otel-sessions/model/to-option.ts:68` — `shortTime(ts * 1000)`, число, а `shortTime` (`format.ts:221-227`) понимает только ISO-строку.
- Значение `obs.sessions.dimDisabled` сегодня — «{dim}: нет метки в каталоге» (`widgets/otel-sessions/i18n/ru.json:6`): ровно формулировка, которую запрещает R11.4.

**Волна 0 — четыре независимые правки (разные файлы).** Задача 1 — ось, легенда и подпись недоступного измерения (`widgets/otel-sessions`). Задача 2 — запрос `sum by (session_id)` (`entities/otel`). Задача 3 — страница `#/session/:id` и общий стиль карточек Grafana (`pages/session`, `app/styles`). Задача 4 — документация: текст `agents.retired.*` переезжает в `docs/frontend.md`.

**Волна 1 — список и уборка.** Задача 5 — виджет списка сессий (читает запрос из задачи 2). Задача 6 — удаление `AgentsPage` и его каталогов (после задачи 4: сначала текст уходит в документацию, потом исчезает из кода). Файлы разные.

**Волна 2 — сборка страницы.** Задача 7 — `ObservabilityPage`: список сессий, карточки на общем стиле, «Покрытие данных».

**Волна 3 — приёмка.** Задача 8 — сплошной прогон, чек-лист по таблице состояний.

### Как таблица состояний ложится на задачи

Таблица «Пустота и отказ по секциям» из `requirements.md` — четыре состояния одного окна (`useRangeQuery`: `loading` · `unavailable` · `empty` · одна точка/строка). Каждая клетка принадлежит ровно одной задаче; задача называет свои клетки в строке «Состояния».

| Секция | Задача | Клетки |
|---|---|---|
| «Окно» (`MetricRange`) | 7 | пустого состояния нет по построению (локальное состояние, сети нет); задача проверяет, что полоса одна и стоит над панелями |
| «Стоимость и задержки» (`OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft`) | 8 | все четыре — существующее поведение виджетов, код не меняется; задача сверяет чек-листом |
| «Сессии» (`OtelSessions`) | 1 | `loading`, `unavailable`, `empty` (`obs.sessions.noData`, причина измерения), один столбик |
| «Список сессий» | 5 | `loading`, `unavailable`, `empty` (`obs.sessions.emptyWindow`), одна строка-ссылка, пустой `session_id`, метки нет в каталоге |
| «Покрытие данных» (`OtelCoverage`) | 7 | подпись и отделение; состояния виджета (`obs.coverage.*`) не меняются |
| «PromQL» и «Токены по типам» (`OtelConsole`, `OtelTokens`) | 8 | виджеты уже в базе после правки 29.11.2026: консоль — `loading`, `unavailable` (любой `5xx`, включая `500`/`501`/`503` производителя), `empty` (мгновение/окно), отказ (только `4xx`/`3xx`, с текстом производителя), таблица, график; токены — `loading`, `unavailable`, `empty`, строка на тип; задача сверяет чек-листом |
| «Grafana» | 7 | одна дверь, `data-grafana-down` при `null`; «не применимо» для нуля и одной |
| `#/session/:id` | 3 | без id, с id и без конфига, с id и конфигом (две ссылки) |

### Решения, которые план фиксирует, чтобы исполнитель их не придумывал

- **Список сессий — новый виджет, а не код страницы.** Состояния `loading`/`ok`/`empty`/`unavailable` рождает `useRangeQuery`, а он живёт в виджетах (каждый `Otel*` владеет запросом, состоянием и своим каталогом). Новый слайс `widgets/otel-session-list/` (`OtelSessionList.vue`, `index.ts`, `i18n/ru.json`, `i18n/en.json`, `OtelSessionList.test.ts`) читает один запрос из `entities/otel` и монтируется страницей. Это не «новый блок реестра» (Non-Goal 1): `sessions.summary` по-прежнему не потребляется.
- **Строка списка — обычная ссылка `<a href="#/session/<id>">`, не `RouterLink`.** Тесты страницы монтируются без роутера, приложение живёт на hash-истории; `id` кодируется `encodeURIComponent`. Пустой `session_id` — не ссылка, а текст `obs.sessions.unlabeled`. Порядок строк — по убыванию числа событий (сумма значений серии за окно, `int()`), при равенстве по `session_id`; ограничение — топ-50 (выбор `design.md` из O-1), константа `SESSION_LIST_LIMIT` в виджете.
- **Окно в тексте «Нет сессий за окно {window}»** — подпись периода из `obs.range.period.<period>` (1 ч / 6 ч / 24 ч / 7 д); страница передаёт её виджету пропом `windowLabel`.
- **Каталог.** Новые ключи пишутся в каталог слайса, который их печатает; значения существующих ключей правятся там, где ключ объявлен. `fact`: `app/i18n-register.ts` регистрирует файлы по пути (`pages` < `shared` < `widgets`), позднее значение побеждает — ключ, объявленный дважды, молча уступает позднему. Поэтому: `obs.sessions.emptyWindow`, `obs.sessions.noLabel`, `obs.sessions.colId`, `obs.sessions.colCount`, `obs.sessions.listTitle` — в `widgets/otel-session-list/i18n/`; `session.pick` — в `pages/session/i18n/`; новые значения `obs.sessions.dimDisabled`, `obs.coverage.title`, `obs.coverage.subtitle` — в каталогах своих виджетов (`widgets/otel-sessions/i18n/`, `widgets/otel-coverage/i18n/`). Ключей **шесть новых**, а не пять, как в `requirements.md`: списку нужен заголовок панели (`obs.sessions.listTitle`, ru «Список сессий», en «Session list»), а такого ключа нет; `architect` приводит строку «Новые ключи — два»/«пять» в соответствие. Паритет ru/en держит `web/tests/i18n-parity.test.ts`.
- **Предложенные значения (`assumption`: тексты придуманы планом, владелец может сменить одну строку в двух каталогах, остальное не меняется).** `obs.sessions.dimDisabled`: ru «{dim}: продьюсер не записывает этот разрез», en «{dim}: the producer does not record this split» — причина на языке интерфейса, без слова «каталог» (R11.4). `obs.coverage.title`: ru «Покрытие данных», en «Data coverage»; `obs.coverage.subtitle`: ru «Качество данных: рантайм × поле», en «Data quality: runtime × field» (R12.4: подписано как качество данных). `obs.sessions.noLabel`: ru «В каталоге метрик нет метки session_id; список сессий недоступен» — дословно из требования; en — «The metric catalogue has no session_id label; the session list is unavailable». `obs.sessions.emptyWindow`: ru «Нет сессий за окно {window}», en «No sessions in {window}». `session.pick`: ru «Выберите сессию из списка в «Наблюдаемости»», en «Pick a session from the list in Observability». `obs.sessions.colId` — ru «Сессия», en «Session»; `obs.sessions.colCount` — ru «Событий», en «Events».
- **Общий стиль карточек Grafana.** Правила `.obs-grafana__card*` переезжают из `<style scoped>` страницы в новый глобальный файл `web/src/app/styles/link-cards.css` (подключается в `app/main.ts` рядом с `./styles/tables.css`) под нейтральными именами `grafana-cards`, `grafana-card`, `grafana-card--link`, `grafana-card--note`, `grafana-card__title`, `grafana-card__note`; тесты на старые имена классов не опираются (`rg "obs-grafana" web/src -g '*.ts'` — 0), они ищут `data-grafana-link|note|down`. Файл создаёт задача 3, страницу наблюдаемости на него переводит задача 7.
- **Хуки.** Не меняются: `data-grafana`, `data-grafana-link`, `data-grafana-note`, `data-grafana-down`, `data-widget`, `data-period`, `data-refresh`, `data-block="session"`. Новые: `data-widget="otel-session-list"` (виджет), `a.session-row` и `data-session-row` на строке списка, `data-session-unlabeled` на строке без id — `rg -F` по `web/src` даёт 0 для `session-row`, `data-session-row`, `data-session-unlabeled`, `otel-session-list`. Хук `data-field` на странице не нужен (он занят `OtelCoverage.vue:58`, и план его не трогает).
- **Время оси — UTC.** `new Date(ts * 1000).toISOString()` всегда UTC; локальная зона не подставляется ни на одном шаге; `shortTime` и `format.test.ts:104-116` не меняются (R11.1).

Правила для исполнителей: Docker, `orca-orch`, самопроверка и самогейт запрещены; запросов к живому Prometheus тесты не делают (`otelQueryRange` подменён); `shared/lib/useRangeQuery.ts` и таймаута в клиенте не меняются.

## Tasks

- [ ] 1. «Сессии»: ось из ISO-строк, легенда выше оси, причина недоступного измерения
  - Файлы: `web/src/widgets/otel-sessions/model/to-option.ts` (`:68` категории, `:86-87` легенда и `grid`), `web/src/widgets/otel-sessions/i18n/ru.json` и `en.json` (значение `obs.sessions.dimDisabled`), `web/src/widgets/otel-sessions/OtelSessions.test.ts` (`:80-102`, `:177-199`).
  - Что сделать: (а) `sortedTs.map((ts) => shortTime(ts * 1000))` заменить на `shortTime(new Date(ts * 1000).toISOString())` — вход сборщика становится ISO-строкой, выход `shortTime` не меняется. (б) `grid: { left: 44, right: 16, top: 28, bottom: 28 }` получает `top: 44`, чтобы легенда не налезала на подписи оси; `legend: { data: names }` остаётся. (в) Значение `obs.sessions.dimDisabled` — по разделу «Решения» (ru «{dim}: продьюсер не записывает этот разрез», en «{dim}: the producer does not record this split»); ключ не переименовывается, плейсхолдер `{dim}` остаётся. Остальное в виджете (`emptyText`, переключатель, один `setOption` при смене измерения) не меняется.
  - Контракт: `option.xAxis.data` — массив строк `"YYYY-MM-DD HH:MM"` (UTC); `bars[…].data` по составу не меняется: `[2, null, 5]` — `null` на месте пропуска, не `0`; `toSessionsOption([], …) === null` и `toSessionsOption(null, …) === null`; `shortTime` и `shared/lib/format.ts` не правятся.
  - Состояния («Сессии»): `loading` → `.empty-state--loading` `obs.sessions.loading`; `unavailable` → `obs.sessions.unavailable`; ноль данных → пустое состояние `BaseChart` с `obs.sessions.noData` (при выключенном измерении — причина из `obs.sessions.dimDisabled`); одна точка → один столбик. Состояния уже реализует виджет (`OtelSessions.vue:203-214`); задача фиксирует их тестом, код состояний не меняет.
  - Владеющие тесты: `OtelSessions.test.ts:177-199` («stacks one bar per label value…») — ожидание `opencode.data` (`[2, null, 5]`) остаётся, добавляется утверждение `option.xAxis.data`: для `ts` = 1000, 1060, 1120 → `["1970-01-01 00:16", "1970-01-01 00:17", "1970-01-01 00:18"]` (литералы UTC; на машине не в UTC тест остаётся зелёным) и `option.grid.top` = 44; `:80-102` — утверждения `toContain("нет метки в каталоге")` (`:99`) меняются на новое значение `obs.sessions.dimDisabled`, строка `toContain("Рантайм")` (`:98`) остаётся.
  - Приёмка: `npx vitest run src/widgets/otel-sessions` зелёный; `rg "нет метки в каталоге|no label in the catalog" web/src/widgets/otel-sessions` — 0 совпадений в значениях каталогов.
  - _Type: ui_
  - _Requirements: 11.1, 11.2, 11.3, 11.4_
  - _Tests: mvp_

- [ ] 2. Запрос списка сессий: `sum by (session_id)` по `sessionCount`
  - Файлы: `web/src/entities/otel/model/queries.ts` (рядом с `sessionsQuery`, `:96-108`), `web/src/entities/otel/index.ts` (экспорт), `web/src/entities/otel/model/queries.test.ts` (`:155-185`, `:203-250`).
  - Что сделать: добавить `sessionListQuery(map: SeriesMap, stepSec: number): string | null`. Возвращает `null`, когда метки нет в каталоге: `map.series.sessionCount.labels` не содержит `"session_id"` или `state !== "present"` (по образцу `isDimensionEnabled`, `to-option.ts:33-35`); иначе — строку `sum by (session_id) (increase(${name(map, "sessionCount")}[${stepSec}s]))`. Имя метрики берётся из каталога через существующий `name()` (`queries.ts:26`), в строку ничего не вшивается руками.
  - Контракт (дословно): при измеренном каталоге результат равен `sum by (session_id) (increase(claude_code_session_count_total[90s]))` для `stepSec = 90`; запрос не содержит `vector(0)` и `or on()`; переименование метрики в каталоге меняет строку (правила «hard rules» `:203-250`); запись, миграций и новых блоков нет.
  - Не трогать: `sessionsQuery`, `coverageQueries`, `series-map.json`.
  - Владеющие тесты: `queries.test.ts` — один `describe("sessionListQuery")` с тремя поведениями, по одному кейсу: строка запроса по измеренному каталогу; `null` для каталога без `session_id` в `labels`; `null` для `state: "absent-by-design"` (негативный). Новый сборщик добавляется в перечень, который обходят «hard rules» (`never contains vector(0) or or on()`, `uses only names from the catalog`, `follows the map`).
  - Приёмка: `npx vitest run src/entities/otel` зелёный; `rg "sessionListQuery" web/src` — определение, экспорт, тест и (после задачи 5) виджет.
  - _Type: ui_
  - _Requirements: 12.5_
  - _Tests: mvp_

- [ ] 3. `#/session/:id`: пустое состояние без синтаксиса URL, карточки Grafana
  - Файлы: `web/src/pages/session/SessionPage.vue` (шаблон `:22-50`, `<style scoped>`), `web/src/pages/session/i18n/ru.json` и `en.json` (новый ключ `session.pick`), `web/src/app/styles/link-cards.css` (новый), `web/src/app/main.ts` (один `import "./styles/link-cards.css";` после `tables.css`), `web/src/pages/session/SessionPage.test.ts` (`:56-95`).
  - Что сделать: (а) без id — `EmptyState kind="empty" for="session"` с заголовком `session.pick` и `a.btn[href="#/observability"]` с текстом `obs.tab`; текста `#/session/<id>` на странице больше нет. (б) С id и конфигом Grafana — `h2` `session.title`, строка `session.bound`, затем две карточки (`a.grafana-card.grafana-card--link`, `span.grafana-card__title` = `session.links.tokens` / `session.links.trace`, `span.grafana-card__note` = `…Note`), ссылки как сегодня (`tokensDashboardUrl`, `exploreUrl` + `traceQlBySession`); голый URL в тексте не печатается, TraceQL-запрос уходит в `title` ссылки. (в) С id, но без конфига — `p[data-grafana-down]` с существующим ключом `obs.grafana.down` (переиспользуется, не создаётся; `session.grafanaUnavailable` остаётся в каталоге), id на экране остаётся, ссылок нет. (г) Новый файл `link-cards.css` содержит правила `.grafana-cards`, `.grafana-card`, `.grafana-card--link`, `.grafana-card--note`, `.grafana-card__title`, `.grafana-card__note`, перенесённые из `<style scoped>` страницы наблюдаемости (`ObservabilityPage.vue:168-243`, правила `.obs-grafana__*` — значения и состояния наведения без изменений); сама страница наблюдаемости на них переходит в задаче 7. Если после правки `session.none` не читается ни одним файлом (`rg -F "session.none" web/src`), ключ удаляется из обоих каталогов.
  - Контракт: `data-block="session"` остаётся на корне; в `SessionPage` нет текста с `#/session/`; при `grafanaBase === null` нет ни одной ссылки на Grafana; `session.pick` — в обоих каталогах слайса и больше нигде.
  - Состояния (`#/session/:id`): без id → `EmptyState` `session.pick` и ссылка на список; с id, конфига нет → `obs.grafana.down`, id напечатан; с id и конфигом → две карточки; «не применимо» (страница данных не грузит) для ответа и ошибки запроса.
  - Владеющие тесты: `SessionPage.test.ts:62` («Сессия {id}» — `session.bound`) без правок; `:64-71` — две ссылки и их `href` без правок, утверждение `links[1].text()` равно TraceQL меняется на `links[1].attributes("title")` равно TraceQL и текст ссылки содержит `session.links.trace`; `:74-83` (нет конфига: «Grafana недоступна», ссылок нет, id на месте) без правок; `:90-91` — «Сессия не выбрана» меняется на `session.pick`, а `findAll("a")` длиной 0 — на ровно одну ссылку `a[href="#/observability"]` и ни одной на Grafana.
  - Приёмка: `npx vitest run src/pages/session src/app` зелёный; `rg -F "#/session/<id>" web/src/pages/session` — 0 совпадений в значениях каталогов; `npx vitest run tests/i18n-parity.test.ts` зелёный.
  - _Type: ui_
  - _Requirements: 12.2, 12.3_
  - _Tests: mvp_

- [ ] 4. Документация: панель «Снято в этом выпуске» переезжает в `docs/frontend.md`
  - Файлы: `docs/frontend.md` (раздел «Что мы потеряли», `:175` и дальше).
  - Что сделать: перенести текст трёх пунктов `agents.retired.kpi|matrix|logs` вместе с заголовком `agents.retired.title` и подписью `agents.retired.caption` — дословно, русские значения из `web/src/pages/agents/i18n/ru.json` — подразделом раздела «Что мы потеряли»; указать, что панель убрана из интерфейса (`#/agents` — редирект на `#/observability`, D-4; R12.1, D-6). Остальной текст `docs/frontend.md` и строка таблицы слоёв `:23` не меняются.
  - Контракт: в документации появляются все пять русских значений (`title`, `caption`, `kpi`, `matrix`, `logs`) без перефразирования; задача идёт **до** задачи 6, потому что та удаляет каталог, из которого текст копируется.
  - Не трогать: любой код, каталоги `web/src/**`.
  - Владеющие тесты: нет — документ без кода.
  - Приёмка: `rg "agents.retired|Снято в этом выпуске" docs/frontend.md` — находит перенесённый текст; в каталогах кода он ещё есть (удаляет задача 6).
  - _Type: docs_
  - _Requirements: 12.1_
  - _Tests: no_

- [ ] 5. Виджет «Список сессий»: пять состояний и ссылки на `#/session/<id>`
  - Файлы: `web/src/widgets/otel-session-list/OtelSessionList.vue`, `web/src/widgets/otel-session-list/index.ts`, `web/src/widgets/otel-session-list/i18n/ru.json`, `en.json` (пять ключей: `obs.sessions.listTitle`, `emptyWindow`, `noLabel`, `colId`, `colCount`), `web/src/widgets/otel-session-list/OtelSessionList.test.ts`.
  - Что сделать: виджет с пропами `range` (`Range` или `Ref<Range>`, как у `OtelSessions`), `catalog?: SeriesMap` (по умолчанию измеренный), `windowLabel: string`; запрос — `useRangeQuery` над `otelQueryRange(sessionListQuery(map, range.step), range)` (задача 2). Серии складываются по `metric.session_id`: значения (`increase`) суммируются по точкам окна, пустая или отсутствующая метка — одна строка `obs.sessions.unlabeled`. Панель `section.panel[data-widget="otel-session-list"]`, `h2` `obs.sessions.listTitle`; таблица двух колонок (`obs.sessions.colId`, `obs.sessions.colCount`), число — `int()`; строка с id — `a.session-row[data-session-row][href="#/session/<encodeURIComponent(id)>"]` с id как текст (mono); строка без id — текст без `href`, `data-session-unlabeled`. Порядок и `SESSION_LIST_LIMIT = 50` — из раздела «Решения». `sessionListQuery(...) === null` — состояние `noLabel`: запрос не отправляется. Публикуется `OtelSessionList` через `index.ts`.
  - Контракт: ровно пять состояний — `loading` (`.empty-state--loading`, `obs.sessions.loading`), `unavailable` (`obs.sessions.unavailable` без названия окна и без «нет данных»), `empty` («Нет сессий за окно {window}» с `windowLabel`), `noLabel` («В каталоге метрик нет метки session_id; список сессий недоступен»), `ok` (таблица); запрос без ответа остаётся в `loading` (таймаута нет, Non-Goal 2); `sessions.summary` не читается, блоков реестра нет.
  - Состояния («Список сессий»): ответа нет → `loading`; ошибка (`status !== "success"` или брошенное значение) → `unavailable`; успех без серий (`isRangeEmpty`) → `empty` с названием окна, а не «нет метки»; одна серия → одна строка-ссылка; пустой `session_id` → строка без ссылки; метки нет в каталоге → `noLabel`.
  - Владеющие тесты: новый `OtelSessionList.test.ts` — по одному утверждению на состояние (`loading`, `empty`, `unavailable`, `noLabel`), строка `a.session-row` с `href` `#/session/<id>`, пустой `session_id` без `href` и с `obs.sessions.unlabeled`, порядок по убыванию (три серии) и усечение до 50 (51 серия → 50 строк), идентификатор со слэшем кодируется. `otelQueryRange` подменяется, как в `OtelSessions.test.ts`.
  - Приёмка: `npx vitest run src/widgets/otel-session-list tests` зелёный (в том числе `tests/check-fsd.test.ts` и `tests/i18n-parity.test.ts`); `rg "\"obs\.sessions\.(listTitle|emptyWindow|noLabel|colId|colCount)\"" web/src/widgets/otel-session-list/i18n` — ровно 10 совпадений.
  - _Type: ui_
  - _Requirements: 12.5_
  - _Tests: mvp_

- [ ] 6. Удалить `AgentsPage`: второй `OtelSessions` и панель заметок уходят из кода
  - Файлы: `web/src/pages/agents/AgentsPage.vue` (удаляется), `web/src/pages/agents/AgentsPage.test.ts` (удаляется), `web/src/pages/agents/i18n/ru.json`, `en.json` (удаляются), `web/src/pages/agents/index.ts` (строка `export { default as component } …` и комментарий о том, что удаление — работа этой спеки, правятся).
  - Что сделать: убрать `AgentsPage.vue`, его тест и каталоги `agents.links.*`, `agents.grafanaUnavailable`, `agents.retired.*` (текст уже в `docs/frontend.md`, задача 4). `pages/agents/index.ts` остаётся записью маршрута: `path: "/agents"`, `name: "agents"`, `redirect: "/observability"`, `labelKey: "tab.agents"`, `blocks: []`; экспорт компонента удаляется, комментарий переписывается — компонента у перенаправления нет. Ключ `tab.agents` в `legacy` остаётся (его читает `labelKey` записи).
  - Контракт: `#/agents` по-прежнему ведёт на `#/observability` (`app/app.test.ts:315` «sends #/agents to the page it now belongs to», `:233-253,309` — запись без `component`); `<OtelSessions` встречается во всём `web/src` ровно один раз (в `ObservabilityPage.vue`); текста «Снято в этом выпуске» в каталогах нет.
  - Не трогать: `legacy.*.json`, `app/router.ts`.
  - Владеющие тесты: `AgentsPage.test.ts:82` (текст «Снято в этом выпуске») удаляется вместе с файлом (R12.1); `app/app.test.ts` редирект без правок.
  - Приёмка: `npx vitest run src/app src/pages` зелёный; `rg "<OtelSessions" web/src -g "*.vue"` — ровно 1 совпадение; `rg "agents.retired|AgentsPage" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 11.5, 12.1_
  - _Tests: mvp_

- [ ] 7. `ObservabilityPage`: список сессий, карточки Grafana, «Покрытие данных»
  - Файлы: `web/src/pages/observability/ObservabilityPage.vue` (шаблон `:30-90`, `<style scoped>` `:151-244`), `web/src/widgets/otel-coverage/i18n/ru.json` и `en.json` (значения `obs.coverage.title`, `obs.coverage.subtitle`), `web/src/pages/observability/ObservabilityPage.test.ts` (`:103-110`, `:313`, `:323`, `:336-360`, `:363-379`, `:410-447`).
  - Что сделать: (а) после `<OtelSessions>` — `<OtelSessionList :range="metricRange.range" :catalog="activeCatalog" :window-label="t('obs.range.period.' + metricRange.period.value)" />`. (б) **Одна** карточка Grafana (`ul.grafana-cards` и `li.grafana-card*`, в базе — `grafana-card grafana-card--link` с `data-grafana-link="tempo"`) переводится на классы `grafana-cards`, `grafana-card*` из `link-cards.css` (задача 3); соответствующие правила `.obs-grafana__card*` из `<style scoped>` удаляются, правило `.obs-grafana__down` и разметка `p[data-grafana-down]` остаются; хуки `data-grafana*` не меняются. Карточек «токены по типам» и «Explore: Prometheus» в базе нет и быть SHALL не должно: обе стали панелями `OtelConsole` и `OtelTokens` (правка 29.11.2026, R12.2). (в) «Покрытие данных»: секция `section.panel.obs-page__coverage` получает верхний отступ и тонкую границу (`border-top: 1px solid var(--line-soft)`, `margin-top: var(--space-6)` в `<style scoped>`), значения заголовка и подзаголовка виджета — по разделу «Решения»; порядок на странице: панели метрик → «Сессии» → «Список сессий» → «Покрытие данных» → «PromQL» + «Токены по типам» → «Grafana». (г) Полоса окна не получает второго заголовка: `MetricRange` остаётся единственным и стоит выше всех панелей.
  - Контракт: ровно один `.metric-range` и один `[data-widget="otel-sessions"]` на странице; полоса окна идёт в документе раньше любой панели; `data-grafana-down` и `data-grafana-link` меняют вид, не поведение; при `useGrafanaBase() === null` карточка скрыта, `OtelSessions`, список и остальные виджеты рисуются как обычно.
  - Состояния: «Окно» — пустого состояния нет; «Покрытие данных» — состояния `obs.coverage.loading|unavailable|noData|notAttributable` не меняются; «Grafana» — `data-grafana-down` при `null`, одна карточка при базе; «PromQL» и «Токены» — состояния виджетов `OtelConsole` и `OtelTokens` не меняются (правка 29.11.2026); «Список сессий» и «Сессии» — задачи 5 и 1.
  - Владеющие тесты: `ObservabilityPage.test.ts:103-110` — `VIEWS` получает `OtelSessionList`; `:323` — число `otelQueryRange` на открытие `7` становится `8` (список спрашивает один раз), `:329`, `:429` (`otelQuery` — 1) без правок; `:363-379` («re-asks every view exactly once on a period change») — список в числе виджетов, на тех же экземплярах; `:336-360` (карточки Grafana) и `:410-430` (Grafana недоступна) без правок; новые кейсы: `compareDocumentPosition` — `.metric-range` раньше `[data-widget="otel-cost"]`, «Список сессий» после «Сессии», `.obs-page__coverage` после списка и раньше `[data-grafana]`; один `.metric-range`.
  - Приёмка: `npx vitest run src/pages/observability src/widgets` зелёный; `rg "obs-grafana__card" web/src` — 0 совпадений; `rg "<OtelSessions" web/src -g "*.vue"` — 1 совпадение.
  - _Type: ui_
  - _Requirements: 11.5, 12.2, 12.4, 12.5_
  - _Tests: mvp_

- [ ] 8. Приёмка страницы: сплошной прогон, чек-лист состояний, снимки
  - Файлы: отчёт задачи; правки — только найденные расхождения в файлах задач 1–7.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (красный тест сначала проверяется в worktree и на базе); пройти по таблице «Пустота и отказ по секциям» строкой на клетку (для четырёх метрических виджетов — только сверка существующего поведения, код не меняется); снять `#/observability` и `#/session/<id>` на 1440 и 390 px после загрузки: на оси сессий даты, а не 13-значные числа; легенда не налезает на подписи; в «Списке сессий» ссылки ведут на `#/session/<id>`; карточки Grafana на двух страницах выглядят одинаково; «Покрытие данных» отделено и подписано как качество данных; открыть `#/agents` и убедиться, что он ведёт на «Наблюдаемость», а в боковой навигации нет «Агентов» и «Сессии».
  - Контракт: `blocks: []` у `observability` и `session` не изменены; новых блоков реестра нет; `OtelSessions` — одно вхождение на продукт; ключи этой спеки есть в обоих каталогах своих слайсов и нигде больше: `obs.sessions.listTitle|emptyWindow|noLabel|colId|colCount`, `session.pick`; значения `obs.sessions.dimDisabled`, `obs.coverage.title|subtitle` заменены.
  - Владеющие тесты: весь набор `web/`; `OtelSessions.test.ts:177`, `queries.test.ts`, `SessionPage.test.ts`, `ObservabilityPage.test.ts` зелёные.
  - Приёмка: `npx vitest run` зелёный; `rg "<OtelSessions" web/src -g "*.vue"` — 1; `rg "agents.retired|AgentsPage" web/src` — 0; чек-лист по клеткам приложен к отчёту построчно; расхождений не осталось.
  - _Type: ui_
  - _Requirements: 11.5, 12.1, 12.3, 12.5_
  - _Tests: mvp_
