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
- Ось времени и измерение сняты правкой 29.11.2026: `widgets/otel-sessions/model/to-option.ts` больше нет, панель печатает число за окно (см. задачу 1). `shortTime` в `web/src` не используется вовсе — оси и подписи идут через `localClock`/`localDateTime`.

**Волна 0 — четыре независимые правки (разные файлы).** Задача 1 — «Сессии»: прирост за окно числом (`widgets/otel-sessions`, `entities/otel`). Задача 2 — запрос списка сессий: сам счётчик (`entities/otel`). Задача 3 — страница `#/session/:id` и общий стиль карточек Grafana (`pages/session`, `app/styles`). Задача 4 — документация: текст `agents.retired.*` переезжает в `docs/frontend.md`.

**Волна 1 — список и уборка.** Задача 5 — виджет списка сессий (читает запрос из задачи 2). Задача 6 — удаление `AgentsPage` и его каталогов (после задачи 4: сначала текст уходит в документацию, потом исчезает из кода). Файлы разные.

**Волна 2 — сборка страницы.** Задача 7 — `ObservabilityPage`: список сессий, карточки на общем стиле, «Покрытие данных».

**Волна 3 — приёмка.** Задача 8 — сплошной прогон, чек-лист по таблице состояний.

### Как таблица состояний ложится на задачи

Таблица «Пустота и отказ по секциям» из `requirements.md` — четыре состояния одного окна (`useRangeQuery`: `loading` · `unavailable` · `empty` · одна точка/строка). Каждая клетка принадлежит ровно одной задаче; задача называет свои клетки в строке «Состояния».

| Секция | Задача | Клетки |
|---|---|---|
| «Окно» (`MetricRange`) | 7 | пустого состояния нет по построению (локальное состояние, сети нет); задача проверяет, что полоса одна и стоит над панелями |
| «Стоимость и задержки» (`OtelCost`, `OtelToolLatency`, `OtelRetries`, `OtelTtft`) | 8 | все четыре — существующее поведение виджетов, код не меняется; задача сверяет чек-листом |
| «Сессии» (`OtelSessions`) | 1 | `loading`, `unavailable`, `empty` (`obs.sessions.empty`), `noSeries` (нет счётчика в каталоге), число и разрез «основные / субагенты»; правка 29.11.2026: число новых серий за окно (`unless`), ноль числом |
| «Список сессий» | 5 | `loading`, `unavailable`, `empty` (`obs.sessions.emptyWindow`), одна строка-ссылка с временем старта, пустой `session_id`, метки нет в каталоге |
| «Покрытие данных» (`OtelCoverage`) | 7 | подпись и отделение; состояния виджета (`obs.coverage.*`) не меняются |
| «Ретраи» (`OtelRetries`) и «Токены по типам» (`OtelTokens`) | 8 | ретраи — прирост за окно числом (`0` печатается), `empty` только без серий; токены — `loading`, `unavailable`, `empty`, строка на тип; задача сверяет чек-листом. Поля PromQL на странице нет и быть SHALL NOT: консоль снята правкой 29.11.2026 |
| «Grafana» | 7 | одна дверь, `data-grafana-down` при `null`; «не применимо» для нуля и одной |
| `#/session/:id` | 3 | без id, с id и без конфига, с id и конфигом (две ссылки) |

### Решения, которые план фиксирует, чтобы исполнитель их не придумывал

- **Список сессий — новый виджет, а не код страницы.** Состояния `loading`/`ok`/`empty`/`unavailable` рождает `useRangeQuery`, а он живёт в виджетах (каждый `Otel*` владеет запросом, состоянием и своим каталогом). Новый слайс `widgets/otel-session-list/` (`OtelSessionList.vue`, `index.ts`, `i18n/ru.json`, `i18n/en.json`, `OtelSessionList.test.ts`) читает один запрос из `entities/otel` и монтируется страницей. Это не «новый блок реестра» (Non-Goal 1): `sessions.summary` по-прежнему не потребляется.
- **Строка списка — обычная ссылка `<a href="#/session/<id>">`, не `RouterLink`.** Тесты страницы монтируются без роутера, приложение живёт на hash-истории; `id` кодируется `encodeURIComponent`. Пустой `session_id` — не ссылка, а текст `obs.sessions.unlabeled`. Порядок строк — по времени первого замера (новые сверху, при равенстве по `session_id`); ограничение — **12** строк (`SESSION_LIST_LIMIT` в виджете): это **отклонение кондуктора от выбора 50 из O-1, решение 29.11.2026** — 50 строк хешей съедали полстраницы и выдавливали матрицу покрытия и дверь в Grafana ниже сгиба, а список не предмет страницы.
- **Окно в тексте «Нет сессий за окно {window}»** — подпись периода из `obs.range.period.<period>` (1 ч / 6 ч / 24 ч / 7 д); страница передаёт её виджету пропом `windowLabel`.
- **Каталог.** Новые ключи пишутся в каталог слайса, который их печатает. `fact`: `app/i18n-register.ts` регистрирует файлы по пути (`pages` < `shared` < `widgets`), позднее значение побеждает. Поэтому `obs.sessions.*` для списка (`listTitle`, `emptyWindow`, `noLabel`, `colId`, `colStarted`, `listCaption`) живут в `widgets/otel-session-list/i18n/`, а `caption|empty|noSeries|split.*` — в `widgets/otel-sessions/i18n/`; `session.pick` — в `pages/session/i18n/`. Правка 29.11.2026 сняла `obs.sessions.dimDisabled|dim.*|noData|colCount`, `obs.retries.noData|series` и весь `obs.console.*`. Паритет ru/en держит `web/tests/i18n-parity.test.ts`.
- **Предложенные значения (`assumption`: тексты придуманы планом, владелец может сменить одну строку в двух каталогах).** `obs.coverage.title`: ru «Покрытие данных», en «Data coverage»; `obs.coverage.subtitle`: ru «Качество данных: рантайм × поле», en «Data quality: runtime × field» (R12.4: подписано как качество данных). `obs.sessions.noLabel`: ru «В каталоге метрик нет метки session_id; список сессий недоступен», en — «The metric catalogue has no session_id label; the session list is unavailable». `obs.sessions.emptyWindow`: ru «Нет сессий за окно {window}», en «No sessions in {window}». `session.pick`: ru «Выберите сессию из списка в «Наблюдаемости»», en «Pick a session from the list in Observability». `obs.sessions.colId` — ru «Сессия», en «Session»; `obs.sessions.colStarted` — ru «началась», en «started». Правка 29.11.2026: `obs.sessions.caption` — ru «новых сессий за {window} · на {at}», en «new sessions over {window} · at {at}»; `obs.sessions.split.main|subagent` — ru «основные»/«субагенты»; `obs.sessions.empty` — ru «стек не отдал счётчик сессий за {window}»; `obs.sessions.noSeries` — ru «в каталоге нет счётчика сессий»; `obs.retries.caption` — ru «ретраев за {window} · на {at}»; `obs.retries.empty` — ru «стек не отдал счётчик ретраев за {window}»; `obs.sessions.listCaption` — ru «начались за {window} · строк: {rows} из {total}» (en — «started over {window} · rows: {rows} of {total}»; `{total}` — сколько сессий началось в окне всего, `{rows}` — сколько напечатано под пределом 12).
- **Общий стиль карточек Grafana.** Правила `.obs-grafana__card*` переезжают из `<style scoped>` страницы в новый глобальный файл `web/src/app/styles/link-cards.css` (подключается в `app/main.ts` рядом с `./styles/tables.css`) под нейтральными именами `grafana-cards`, `grafana-card`, `grafana-card--link`, `grafana-card--note`, `grafana-card__title`, `grafana-card__note`; тесты на старые имена классов не опираются (`rg "obs-grafana" web/src -g '*.ts'` — 0), они ищут `data-grafana-link|note|down`. Файл создаёт задача 3, страницу наблюдаемости на него переводит задача 7.
- **Хуки.** Не меняются: `data-grafana`, `data-grafana-link`, `data-grafana-note`, `data-grafana-down`, `data-widget`, `data-period`, `data-refresh`, `data-block="session"`. Новые: `data-widget="otel-session-list"` (виджет), `a.session-row` и `data-session-row` на строке списка, `data-session-unlabeled` на строке без id — `rg -F` по `web/src` даёт 0 для `session-row`, `data-session-row`, `data-session-unlabeled`, `otel-session-list`. Хук `data-field` на странице не нужен (он занят `OtelCoverage.vue:58`, и план его не трогает).
- **Время оси — UTC.** `new Date(ts * 1000).toISOString()` всегда UTC; локальная зона не подставляется ни на одном шаге; `shortTime` и `format.test.ts:104-116` не меняются (R11.1).

Правила для исполнителей: Docker, `orca-orch`, самопроверка и самогейт запрещены; запросов к живому Prometheus тесты не делают (`otelQueryRange` подменён); `shared/lib/useRangeQuery.ts` и таймаута в клиенте не меняются.

## Tasks

- [x] 1. «Сессии»: прирост за окно числом вместо `increase` за шаг (переписана 29.11.2026)
  - Файлы: `web/src/entities/otel/model/queries.ts` (`sessionsInWindowQuery`, `retriesInWindowQuery`), `web/src/widgets/otel-sessions/OtelSessions.vue` и `model/totals.ts`, `web/src/widgets/otel-sessions/i18n/ru.json` и `en.json`, `web/src/widgets/otel-sessions/OtelSessions.test.ts`.
  - Что сделать: (а) меру заменить на счёт серий, которых не было в начале окна — `count by (is_subagent) (count_over_time(счётчик[<окно>]) unless счётчик offset <окно>)` — и спрашивать её мгновенно в `range.end`; `increase(…[step])`, `sum(c) - sum(c offset w)` и **разность счётчиков** `count by (…) (…) - count by (…) (… offset …)` для этого счётчика SHALL NOT строиться (серия создаётся со значением `1`, не растёт и исчезает с концом сессии: измерено 6 953 точки, ненулевых 0; разница сумм дала 48 против 102 начавшихся; разность счётчиков — это векторная арифметика, и Prometheus выбрасывает наборы меток без партнёра: на окне без живой сессии в начале ответ пустой, группа разреза пропадает, измеренный `-1` печатался дважды). (б) Панель печатает число (`--type-figure-lg`, `int()`), под ним разрез «основные / субагенты» по `is_subagent`, подпись `obs.sessions.caption` с `localClock`. (в) Переключатель измерений `agent | model | runtime` снят: этих меток у счётчика нет, `runtime` считался по чужой серии. (г) `zerosAreData: true` в `useRangeQuery`, чтобы `0` печаталось числом.
  - Контракт (дословно по коду, `web/src/entities/otel/model/queries.ts:149-162`): `sessionsInWindowQuery(seriesMap, 3600, "is_subagent")` = `count by (is_subagent) (count_over_time(claude_code_session_count_total[3600s]) unless claude_code_session_count_total offset 3600s) or (count by (is_subagent) (count_over_time(claude_code_session_count_total[3600s])) * 0)`; без разреза — `count(count_over_time(claude_code_session_count_total[3600s]) unless claude_code_session_count_total offset 3600s) or vector(0)`. Разрез не применяется, если метки нет в каталоге; `0` печатается, `empty` — только для ответа без единой серии.
  - Почему именно так, а не прежней формой (`fact`: прочитано в коде и в комментарии сборщика, `queries.ts:76-148`). **`unless` — операция над множествами, а не вычитание:** она оставляет ровно те серии слева, у которых нет партнёра справа, поэтому ответ не может стать отрицательным и ни одна группа разреза не может исчезнуть из-за отсутствия партнёра. **Слева `count_over_time`, а не голый счётчик:** голый счётчик выбирает то, что живо в мгновение вопроса (измерено 76 серий), и сессия, начавшаяся и кончившаяся внутри окна, в ответ не попадает; `count_over_time` выбирает всё, у чего в окне есть хотя бы один замер (133 серии), а его значение никто не читает — в `unless` идут только наборы меток. **Два нуля, и они разные.** Итог кончается `or vector(0)`: это единственный ноль этого модуля, потому что «ни одна сессия не началась» здесь измерение, а не пропущенная цена, и `count(...)` без метки совпадает с `vector(0)` точно, добавляя ноль только к пустому ответу. Разрез заполняется **по группе** через `count by (…) (count_over_time(…[W])) * 0`: `or vector(0)` рядом с `by (…)` не несёт метки, не совпадает ни с одной группой и нарисовал бы фантомную строку «без метки 0», а итог, складывающий строки, вырос бы на строку, которую никто не считал. Прежняя форма — `sum by (is_subagent)(…) - sum by (is_subagent)(… offset 3600s)`, и точно так же разность счётчиков — этим условиям не отвечает: `fact` 29.11.2026, измерено 48 против 102 начавшихся, пустой вектор на окне, в начале которого не было ни одной живой сессии, и `-1` дважды; она запрещена и Requirement 8.5 спеки `frontend-vue`, поэтому вернуть её нельзя.
  - Состояния («Сессии»): `loading` → `obs.sessions.loading`; `unavailable` → `obs.sessions.unavailable`; `noSeries` → `obs.sessions.noSeries`, запрос не отправляется; `empty` → `obs.sessions.empty` с названием окна; `ok` → число и разрез.
  - Владеющие тесты: `OtelSessions.test.ts` — запрос и его мгновенность, ноль числом, пустота только без серий, разрез, подпись `15:55` под `TZ=Europe/Moscow`, `noSeries` без запроса.
  - Приёмка: `npx vitest run src/widgets/otel-sessions src/entities/otel` зелёный; `rg "toSessionsOption|dimDisabled|sessionsQuery" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 11.1, 11.4_
  - _Tests: mvp_

- [x] 2. Запрос списка сессий: сам счётчик по `session_id` (переписана 29.11.2026)
  - Файлы: `web/src/entities/otel/model/queries.ts`, `web/src/entities/otel/index.ts`, `web/src/entities/otel/model/queries.test.ts`.
  - Что сделать: `sessionListQuery(map: SeriesMap): string | null`. Возвращает `null`, когда метки нет в каталоге (`labels` не содержит `"session_id"`) или `state !== "present"`; иначе — `sum by (session_id) (${name(map, "sessionCount")})`. Имя берётся из каталога через `name()`.
  - Контракт (дословно): при измеренном каталоге результат равен `sum by (session_id) (claude_code_session_count_total)`; `increase` в строке SHALL NOT быть (измерено: 112 серий, все суммы ноль); запрос не содержит `vector(0)` и `or on()`; переименование метрики меняет строку.
  - Не трогать: `coverageQueries`, `series-map.json`.
  - Владеющие тесты: `queries.test.ts` — `describe("sessionListQuery")`: строка по измеренному каталогу и отсутствие `increase`; `null` без `session_id`; `null` для `absent-by-design`; новый сборщик в перечне «hard rules».
  - Приёмка: `npx vitest run src/entities/otel` зелёный; `rg "sessionListQuery" web/src` — определение, экспорт, тест и виджет.
  - _Type: ui_
  - _Requirements: 12.5_
  - _Tests: mvp_

- [x] 3. `#/session/:id`: пустое состояние без синтаксиса URL, карточки Grafana
  - Файлы: `web/src/pages/session/SessionPage.vue` (шаблон `:22-50`, `<style scoped>`), `web/src/pages/session/i18n/ru.json` и `en.json` (новый ключ `session.pick`), `web/src/app/styles/link-cards.css` (новый), `web/src/app/main.ts` (один `import "./styles/link-cards.css";` после `tables.css`), `web/src/pages/session/SessionPage.test.ts` (`:56-95`).
  - Что сделать: (а) без id — `EmptyState kind="empty" for="session"` с заголовком `session.pick` и `a.btn[href="#/observability"]` с текстом `obs.tab`; текста `#/session/<id>` на странице больше нет. (б) С id и конфигом Grafana — `h2` `session.title`, строка `session.bound`, затем две карточки (`a.grafana-card.grafana-card--link`, `span.grafana-card__title` = `session.links.tokens` / `session.links.trace`, `span.grafana-card__note` = `…Note`), ссылки как сегодня (`tokensDashboardUrl`, `exploreUrl` + `traceQlBySession`); голый URL в тексте не печатается, TraceQL-запрос уходит в `title` ссылки. (в) С id, но без конфига — `p[data-grafana-down]` с существующим ключом `obs.grafana.down` (переиспользуется, не создаётся; `session.grafanaUnavailable` остаётся в каталоге), id на экране остаётся, ссылок нет. (г) Новый файл `link-cards.css` содержит правила `.grafana-cards`, `.grafana-card`, `.grafana-card--link`, `.grafana-card--note`, `.grafana-card__title`, `.grafana-card__note`, перенесённые из `<style scoped>` страницы наблюдаемости (`ObservabilityPage.vue:168-243`, правила `.obs-grafana__*` — значения и состояния наведения без изменений); сама страница наблюдаемости на них переходит в задаче 7. Если после правки `session.none` не читается ни одним файлом (`rg -F "session.none" web/src`), ключ удаляется из обоих каталогов.
  - Контракт: `data-block="session"` остаётся на корне; в `SessionPage` нет текста с `#/session/`; при `grafanaBase === null` нет ни одной ссылки на Grafana; `session.pick` — в обоих каталогах слайса и больше нигде.
  - Состояния (`#/session/:id`): без id → `EmptyState` `session.pick` и ссылка на список; с id, конфига нет → `obs.grafana.down`, id напечатан; с id и конфигом → две карточки; «не применимо» (страница данных не грузит) для ответа и ошибки запроса.
  - Владеющие тесты: `SessionPage.test.ts:62` («Сессия {id}» — `session.bound`) без правок; `:64-71` — две ссылки и их `href` без правок, утверждение `links[1].text()` равно TraceQL меняется на `links[1].attributes("title")` равно TraceQL и текст ссылки содержит `session.links.trace`; `:74-83` (нет конфига: «Grafana недоступна», ссылок нет, id на месте) без правок; `:90-91` — «Сессия не выбрана» меняется на `session.pick`, а `findAll("a")` длиной 0 — на ровно одну ссылку `a[href="#/observability"]` и ни одной на Grafana.
  - Приёмка: `npx vitest run src/pages/session src/app` зелёный; `rg -F "#/session/<id>" web/src/pages/session` — 0 совпадений в значениях каталогов; `npx vitest run tests/i18n-parity.test.ts` зелёный.
  - _Type: ui_
  - _Requirements: 12.2, 12.3_
  - _Tests: mvp_

- [x] 4. Документация: панель «Снято в этом выпуске» переезжает в `docs/frontend.md`
  - Файлы: `docs/frontend.md` (раздел «Что мы потеряли», `:175` и дальше).
  - Что сделать: перенести текст трёх пунктов `agents.retired.kpi|matrix|logs` вместе с заголовком `agents.retired.title` и подписью `agents.retired.caption` — дословно, русские значения из `web/src/pages/agents/i18n/ru.json` — подразделом раздела «Что мы потеряли»; указать, что панель убрана из интерфейса (`#/agents` — редирект на `#/observability`, D-4; R12.1, D-6). Остальной текст `docs/frontend.md` и строка таблицы слоёв `:23` не меняются.
  - Контракт: в документации появляются все пять русских значений (`title`, `caption`, `kpi`, `matrix`, `logs`) без перефразирования; задача идёт **до** задачи 6, потому что та удаляет каталог, из которого текст копируется.
  - Не трогать: любой код, каталоги `web/src/**`.
  - Владеющие тесты: нет — документ без кода.
  - Приёмка: `rg "agents.retired|Снято в этом выпуске" docs/frontend.md` — находит перенесённый текст; в каталогах кода он ещё есть (удаляет задача 6).
  - _Type: docs_
  - _Requirements: 12.1_
  - _Tests: no_

- [x] 5. Виджет «Список сессий»: пять состояний и ссылки на `#/session/<id>` (правка 29.11.2026)
  - Файлы: `web/src/widgets/otel-session-list/OtelSessionList.vue`, `model/rows.ts`, `index.ts`, `i18n/ru.json`, `en.json` (`obs.sessions.listTitle`, `emptyWindow`, `noLabel`, `colId`, `colStarted`, `listCaption`), `OtelSessionList.test.ts`.
  - Что сделать: виджет с пропами `range`, `catalog?`, `windowLabel`; запрос — `useRangeQuery` над `otelQueryRange(sessionListQuery(map), range)` (задача 2). Строка — серия, чей **первый замер в окне позже первого шага окна**: такая сессия началась, пока окно было открыто; существовавшая до окна строкой не становится. Колонки — `obs.sessions.colId` и `obs.sessions.colStarted` (`localClock` первого замера); строка с id — `a.session-row[href="#/session/<id>"]`, без id — текст, `data-session-unlabeled`. Порядок — по времени старта, новые сверху; `SESSION_LIST_LIMIT = 12` (отклонение кондуктора 29.11.2026 от выбора 50 из O-1 — причина в «Решениях» выше и в `design.md`); подпись `obs.sessions.listCaption`. `sessionListQuery(...) === null` — состояние `noLabel`, запрос не отправляется.
  - Контракт: ровно пять состояний — `loading`, `unavailable`, `empty` («Нет сессий за окно {window}»), `noLabel`, `ok`; `empty` наступает и тогда, когда ответ принёс серии, но все они начались до окна; запрос без ответа остаётся в `loading` (таймаута нет, Non-Goal 2).
  - Состояния («Список сессий»): ответа нет → `loading`; ошибка → `unavailable`; ни одной начавшейся в окне сессии → `empty` с названием окна; одна → одна строка-ссылка с временем; пустой `session_id` → строка без ссылки; метки нет в каталоге → `noLabel`.
  - Владеющие тесты: `OtelSessionList.test.ts` — по утверждению на состояние; строка `a.session-row` с `href`; пустой `session_id` без `href`; серия с первым замером на первом шаге окна строкой не становится; порядок по времени старта; усечение до 12 (сохраняются новые); слэш в id кодируется; колонка печатает `localClock` под `TZ=Europe/Moscow`.
  - Приёмка: `npx vitest run src/widgets/otel-session-list tests` зелёный; `rg "colCount" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 12.5_
  - _Tests: mvp_

- [x] 6. Удалить `AgentsPage`: второй `OtelSessions` и панель заметок уходят из кода
  - Файлы: `web/src/pages/agents/AgentsPage.vue` (удаляется), `web/src/pages/agents/AgentsPage.test.ts` (удаляется), `web/src/pages/agents/i18n/ru.json`, `en.json` (удаляются), `web/src/pages/agents/index.ts` (строка `export { default as component } …` и комментарий о том, что удаление — работа этой спеки, правятся).
  - Что сделать: убрать `AgentsPage.vue`, его тест и каталоги `agents.links.*`, `agents.grafanaUnavailable`, `agents.retired.*` (текст уже в `docs/frontend.md`, задача 4). `pages/agents/index.ts` остаётся записью маршрута: `path: "/agents"`, `name: "agents"`, `redirect: "/observability"`, `labelKey: "tab.agents"`, `blocks: []`; экспорт компонента удаляется, комментарий переписывается — компонента у перенаправления нет. Ключ `tab.agents` в `legacy` остаётся (его читает `labelKey` записи).
  - Контракт: `#/agents` по-прежнему ведёт на `#/observability` (`app/app.test.ts:315` «sends #/agents to the page it now belongs to», `:233-253,309` — запись без `component`); `<OtelSessions` встречается во всём `web/src` ровно один раз (в `ObservabilityPage.vue`); текста «Снято в этом выпуске» в каталогах нет.
  - Не трогать: `legacy.*.json`, `app/router.ts`.
  - Владеющие тесты: `AgentsPage.test.ts:82` (текст «Снято в этом выпуске») удаляется вместе с файлом (R12.1); `app/app.test.ts` редирект без правок.
  - Приёмка: `npx vitest run src/app src/pages` зелёный; `rg "<OtelSessions" web/src -g "*.vue"` — ровно 1 совпадение; `rg "agents.retired|AgentsPage" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 11.5, 12.1_
  - _Tests: mvp_

- [x] 7. `ObservabilityPage`: список сессий, карточки Grafana, «Покрытие данных»
  - Файлы: `web/src/pages/observability/ObservabilityPage.vue` (шаблон `:30-90`, `<style scoped>` `:151-244`), `web/src/widgets/otel-coverage/i18n/ru.json` и `en.json` (значения `obs.coverage.title`, `obs.coverage.subtitle`), `web/src/pages/observability/ObservabilityPage.test.ts` (`:103-110`, `:313`, `:323`, `:336-360`, `:363-379`, `:410-447`).
  - Что сделать: (а) после `<OtelTokens>` — `<OtelSessionList :range="metricRange.range" :catalog="activeCatalog" :window-label="t('obs.range.period.' + metricRange.period.value)" />`. (б) **Одна** карточка Grafana (`ul.grafana-cards` и `li.grafana-card*`, в базе — `grafana-card grafana-card--link` с `data-grafana-link="tempo"`) переводится на классы `grafana-cards`, `grafana-card*` из `link-cards.css` (задача 3); соответствующие правила `.obs-grafana__card*` из `<style scoped>` удаляются, правило `.obs-grafana__down` и разметка `p[data-grafana-down]` остаются; хуки `data-grafana*` не меняются. Карточек «токены по типам» и «Explore: Prometheus» в базе нет и быть SHALL не должно: токены стали панелью `OtelTokens`, а карточка Prometheus снята — сервер и так проксирует её источник (правка 29.11.2026, R12.2). **Поля PromQL на странице нет и быть SHALL NOT**: консоль `widgets/otel-console`, поставленная первой редакцией 29.11.2026, удалена второй редакцией того же дня (слайс, каталог `obs.console.*`, `consoleExampleQuery`, тесты). (в) «Покрытие данных»: секция `section.panel.obs-page__coverage` получает верхний отступ и тонкую границу (`border-top: 1px solid var(--line-soft)`, `margin-top: var(--space-6)` в `<style scoped>`), значения заголовка и подзаголовка виджета — по разделу «Решения»; порядок на странице: «Задержка» + «Стоимость» → «Сессии» + «Ретраи» → «TTFT» + «Токены по типам» → «Список сессий» → «Покрытие данных» → «Grafana». (г) Полоса окна не получает второго заголовка: `MetricRange` остаётся единственным и стоит выше всех панелей.
  - Контракт: ровно один `.metric-range` и один `[data-widget="otel-sessions"]` на странице; полоса окна идёт в документе раньше любой панели; `data-grafana-down` и `data-grafana-link` меняют вид, не поведение; при `useGrafanaBase() === null` карточка скрыта, `OtelSessions`, список и остальные виджеты рисуются как обычно; `findAll("input, textarea")` на странице пуст.
  - Состояния: «Окно» — пустого состояния нет; «Покрытие данных» — состояния `obs.coverage.loading|unavailable|noData|notAttributable` не меняются; «Grafana» — `data-grafana-down` при `null`, одна карточка при базе; «Токены» — состояния `OtelTokens` не меняются (правка 29.11.2026); «Список сессий», «Сессии» и «Ретраи» — задачи 5, 1 и 2.
  - Владеющие тесты: `ObservabilityPage.test.ts` — `VIEWS` без консоли, с `OtelSessionList`; число `otelQueryRange` на открытие `6`, `otelQuery` — `4` (покрытие, токены, сессии, ретраи); «re-asks every view exactly once on a period change» — оба набора в числе; карточки Grafana и «Grafana недоступна» без правок; новые кейсы: `compareDocumentPosition` — `.metric-range` раньше `[data-widget="otel-cost"]`, «Сессии» раньше «Ретраев», «Ретраи» раньше «Токенов», токены раньше списка, список раньше `.obs-page__coverage`, покрытие раньше `[data-grafana]`; один `.metric-range`; ни одного `input`/`textarea`.
  - Приёмка: `npx vitest run src/pages/observability src/widgets` зелёный; `rg "obs-grafana__card" web/src` — 0 совпадений; `rg "<OtelSessions" web/src -g "*.vue"` — 1 совпадение; `rg "otel-console|obs\.console" web/src` — 0 совпадений.
  - _Type: ui_
  - _Requirements: 11.5, 12.2, 12.4, 12.5_
  - _Tests: mvp_

- [x] 8. Приёмка страницы: сплошной прогон, чек-лист состояний, снимки
  - Файлы: отчёт задачи; правки — только найденные расхождения в файлах задач 1–7.
  - Что сделать: прогнать `npx vitest run` в `web/` целиком (красный тест сначала проверяется в worktree и на базе); пройти по таблице «Пустота и отказ по секциям» строкой на клетку (для четырёх метрических виджетов — только сверка существующего поведения, код не меняется); снять `#/observability` и `#/session/<id>` на 1440 и 390 px после загрузки: на оси сессий даты, а не 13-значные числа; легенда не налезает на подписи; в «Списке сессий» ссылки ведут на `#/session/<id>`; карточки Grafana на двух страницах выглядят одинаково; «Покрытие данных» отделено и подписано как качество данных; открыть `#/agents` и убедиться, что он ведёт на «Наблюдаемость», а в боковой навигации нет «Агентов» и «Сессии».
  - Контракт: `blocks: []` у `observability` и `session` не изменены; новых блоков реестра нет; `OtelSessions` — одно вхождение на продукт; ключи этой спеки есть в обоих каталогах своих слайсов и нигде больше: `obs.sessions.listTitle|emptyWindow|noLabel|colId|colStarted|listCaption|caption|empty|noSeries|split.main|split.subagent`, `session.pick`; ключей `obs.sessions.colCount|dim.*|dimDisabled|noData` и `obs.console.*` нет нигде; `obs.retries.caption|empty` на месте, `obs.retries.noData|series` сняты.
  - Владеющие тесты: весь набор `web/`; `OtelSessions.test.ts`, `OtelRetries.test.ts`, `OtelSessionList.test.ts`, `queries.test.ts`, `SessionPage.test.ts`, `ObservabilityPage.test.ts` зелёные.
  - Приёмка: `npx vitest run` зелёный; `rg "<OtelSessions" web/src -g "*.vue"` — 1; `rg "agents.retired|AgentsPage" web/src` — 0; чек-лист по клеткам приложен к отчёту построчно; расхождений не осталось.
  - _Type: ui_
  - _Requirements: 11.5, 12.1, 12.3, 12.5_
  - _Tests: mvp_
