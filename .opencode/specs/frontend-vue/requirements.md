# Requirements Document

Scope: клиентская часть дашборда (`harness-dashboard`): переписать фронтенд с esbuild + vanilla JS (`src/`) на Vue 3 + TypeScript + Vite по архитектуре FSD, графики — ECharts; первым доказательством служат шесть обзорных видов OTel-метрик, перенесённых из `otel-metrics` (задача 22)

_Tests: mvp_ (владеющий тест на поведение, перечисление границ, без fuzz и golden-файлов; обязательная часть каждой задачи — отрицательная проверка; допущение записано в `design.md`, раздел «Допущения»)

## Introduction

Сегодняшний клиент — один esbuild-бандл из `src/main.js` (4033 строки), девять разделов, самописные SVG-графики (`src/charts/svg.js`, `renderChart`, `renderCostChart`, `renderEfficiencyTrend` и др.), три node-теста, импортирующие `src/` напрямую. Спека `otel-metrics` вводит Prometheus + Tempo + Grafana и откладывает шесть дашбордов Grafana; владелец перенёс их сюда: **те же серии, но рисуем их сами, в нашем приложении, готовой библиотекой ECharts**, а Grafana хранит дашборд токенов `otel-tokens` и всё, чего приложение не моделирует. **Правка 29.11.2026 (решение владельца, вторая редакция):** токены по типам живут в приложении — сервер проксировал Prometheus с самого начала (`harness/app/handlers/otel.py`), недоставало интерфейса, а не данных (Requirement 11.4). Произвольного PromQL в приложении нет: консоль, поставленная туда первой редакцией того же дня, снята по второй реплике владельца («зачем мне самому что-то писать, если это уже готовый дашборд»). Продуктовые экраны (деньги, леджер, evals, задачи, проекты, правила, ревью) переезжают на новый стек без смены поведения и контракта `/api/state`.

## Glossary

- **FSD** — Feature-Sliced Design: слои `app / pages / widgets / features / entities / shared`; слой может импортировать только слои ниже себя.
- **Слайс** — каталог внутри слоя (`entities/otel`), кроме `app` и `shared`, у которых есть только сегменты.
- **Публичный API слайса** — его `index.ts`; снаружи слайса импортируется только он.
- **Информер** — график, который реагирует на изменение данных: опция графика — вычисляемое значение от реактивных данных, а обновление идёт через `setOption` на том же экземпляре ECharts, без пересоздания.
- **Прокси otel** — новый read-only обработчик бэкенда `/api/otel/*`, ходящий в Prometheus от имени браузера.
- **Каталог серий** — `ops/otel/series-map.json`: измеренные имена серий и меток; единственное место, откуда запросы берут имена.
- **Состояние запроса** — одно из `loading | ok | empty | unavailable`: `empty` (пустой ответ) и `unavailable` (хранилище не ответило) — разные состояния.
- **Легаси** — текущий клиент: `src/`, `index.html`, `styles.css`, `scripts/build.mjs` (esbuild), `tests/*.test.mjs`.
- **Голден** — `tests/fixtures/golden/state.json`, замороженный `/api/state`; в нём волатильные поля заменены строкой `<volatile>`.

## Non-Goals

- **Сужено 29.11.2026:** серия `otel-tokens` (токены по типам) не остаётся только в Grafana — панель «Токены по типам» стоит в приложении (`widgets/otel-tokens`, `sum by (type)` по `claude_code_token_usage_tokens_total` из `ops/otel/series-map.json`); дашборд `ops/grafana/dashboards/tokens-by-type.json` остаётся как альтернатива и как вход со страницы сессии (Requirement 11.3, 11.4).
- Установка стека Grafana/Prometheus/Tempo, плагины продьюсеров, `otel-accept.py`, сверка с `money-truth` — спека `otel-metrics`; здесь они только читаются.
- Удаление бэкенд-блоков `summary.agents`, `summary.efficiency`, `summary.logs`, `summary.sessions.detail` — задача 18 `otel-metrics`; новый клиент обязан переживать их отсутствие, но не удаляет.
- Любое изменение контракта `/api/state`, голдена, `/api/events`, `/api/eval-run`, `/api/eval-job/*`.
- Dev-сервер Vite и HMR: страницу по-прежнему отдаёт `serve.py`; режим разработки — `npm run watch`.
- Поллинг-режим `TRANSPORT = 'poll'` легаси (мёртвая ветка при `TRANSPORT = 'sse'`).
- Тёмная тема, новые экраны сверх перечисленных, мобильная вёрстка.
- **Сужено 29.11.2026 (решение владельца, вторая редакция):** замена Grafana как консоли — нет; ad-hoc PromQL в приложении **не живёт** — поле запроса снято в тот же день, потому что владельцу не нужно писать запросы руками («это уже готовый дашборд»). Панель переезжает в приложение, только если сервер уже проксирует её источник и вопрос у неё курируемый (Requirement 11.4). За Grafana остаются полные дашборды (`otel-tokens`, `ops/grafana/dashboards/`), алерты и всё, чего страница не моделирует: Explore над Tempo, дерево трасс, произвольные панели.
- Описание хранилищ Orca/ledger и их читателей: ни один читатель бэкенда не меняется.

## Requirements

### Requirement 1: Стек и сборка

**User Story:** As a владелец, I want собирать новый клиент той же командой, что и сегодня, so that сервер, статус сборки и привычный порядок работы не ломались.

#### Acceptance Criteria

1. WHEN выполняется `node scripts/build.mjs` (он же `npm run build`) THE сборка SHALL собрать вход `web/src/app/main.ts` в один файл `dist/app.js` (IIFE), один `dist/app.css` и `dist/app.js.map`, и вернуть код 0.
2. WHEN сборка завершилась THE она SHALL записать `dist/build.json` с ключами `builtAt`, `entry`, `bundler` и `files: [{path, size, mtimeMs}]`; ключ `esbuild` SHALL отсутствовать (его никто не читает); `files` SHALL содержать только файлы репозитория (`web/**`, `ops/otel/series-map.json`), без `node_modules` и виртуальных модулей сборщика, а `path` — относительный POSIX-путь без суффикса `?...`.
3. WHEN выполняется `node scripts/build.mjs --watch` THE сборка SHALL пересобирать бандл и переписывать `dist/build.json` после каждой удачной пересборки.
4. IF `node_modules` отсутствует THEN THE `node scripts/build.mjs` SHALL завершиться кодом 2 с сообщением, называющим `npm install`; IF сборка упала THEN THE код SHALL быть 1, а прежний `dist/build.json` SHALL остаться нетронутым.
5. WHEN после сборки вызывается `harness.views.status.build_status()` THE он SHALL вернуть `status == "ok"`; WHEN `entry` манифеста лежит под `web/src/` THE `build_status()` SHALL судить только по файлам из `files[]` (изменён размер или mtime новее `mtimeMs` + допуск → `stale` с этим путём в `changed`) и SHALL NOT обходить каталог в поисках неперечисленных файлов: `files[]` содержит только модули графа сборки, поэтому `*.d.ts`, `*.test.ts` и любой файл вне графа от входа не делают сборку устаревшей (новый модуль графа немыслим без правки уже перечисленного файла, который его импортирует, — эта правка и даёт `stale`); WHEN `entry` лежит под `src/` THE поведение SHALL остаться прежним (обход `src/`, неперечисленный `*.js` → `stale`); тексты строк `build-status` в `py -3 serve.py --selftest` SHALL остаться байт-в-байт прежними.
6. WHEN браузер запрашивает `/app.css` THE сервер SHALL отдать `dist/app.css` (`text/css; charset=utf-8`, `Cache-Control: no-store`); WHEN `dist/app.js` либо `dist/app.css` отсутствует THE ответ на **соответствующий** маршрут SHALL быть 503 с телом, называющим `npm run build` (проверка 503 в `harness/app/handlers/static.py` распространяется на весь бандл, не только на `/app.js`); маршрут `/styles.css` SHALL работать до перехода (Requirement 13).
7. WHEN запускается `npm test` THE выполнится Vitest (`jsdom`) над `web/**/*.test.ts`; WHEN запускается `npm run typecheck` THE `vue-tsc --noEmit` SHALL вернуть код 0; WHEN запускается `npm run check:fsd` THE выполнится проверка Requirement 2.
8. WHEN читается `package.json` THE `dependencies` SHALL быть ровно `vue`, `vue-router`, `pinia`, `echarts` (обёртка над ECharts своя, без `vue-echarts`: владение жизненным циклом экземпляра нужно информеру); всё остальное SHALL лежать в `devDependencies`.

### Requirement 2: Архитектура FSD и её проверка

**User Story:** As a владелец, I want чтобы границы слоёв проверялись машиной, so that архитектура не разъезжалась от задачи к задаче.

#### Acceptance Criteria

1. WHEN читается дерево `web/src/` THE оно SHALL состоять из каталогов `app`, `pages`, `widgets`, `features`, `entities`, `shared` и ничего кроме них (плюс `vite-env.d.ts`).
2. WHEN файл слоя L импортирует модуль THE цель SHALL лежать в слое не выше L по порядку `shared < entities < features < widgets < pages < app`; импорт «вверх» SHALL быть нарушением.
3. WHEN файл слайса слоя `entities`, `features`, `widgets` или `pages` импортирует другой слайс того же слоя THE это SHALL быть нарушением; `shared` и `app` слайсов не имеют.
4. WHEN импорт выходит за пределы своего слайса THE цель SHALL быть публичным API слайса (`<layer>/<slice>` либо `<layer>/<slice>/index.ts`), а не глубоким путём; для `shared` разрешён импорт сегмента (`shared/<segment>`) через его `index.ts`.
5. WHEN встречается импорт `echarts` или `echarts/*` THE он SHALL находиться в `web/src/shared/ui/chart/`; WHEN встречается `fetch(` или `new EventSource(` THE они SHALL находиться в `web/src/shared/api/`.
6. WHEN запускается `node scripts/check-fsd.mjs [--root <dir>]` THE код SHALL быть 0 при чистом дереве, 1 при нарушении (по строке `<файл>:<строка> <правило>` на нарушение), 2 при неверных аргументах или отсутствующем корне; правила разрешают алиас `@/` → `web/src/` и относительные пути.
7. WHEN выполняется `rg -n "createElementNS|svgEl|document.write" web/src` THE код SHALL быть 1 (рукописного SVG и DOM-склейки нет).

### Requirement 3: Графики на ECharts, информер

**User Story:** As a владелец, I want чтобы каждый график был готовой библиотекой, реагирующей на данные, so that графики не перерисовывались вручную.

#### Acceptance Criteria

1. WHEN в приложении рисуется график THE он SHALL рисоваться через единственный компонент `BaseChart` слоя `shared/ui/chart` (ECharts `echarts/core` с точечным подключением модулей, рендерер SVG); виджеты передают ему только `option`.
2. WHEN меняется реактивный источник опции (ответ запроса, срез store, фильтр) THE `option` SHALL пересчитаться как `computed` и `BaseChart` SHALL вызвать `setOption` у **того же** экземпляра ECharts ровно один раз на одно изменение; экземпляр, его DOM-контейнер и `dispose` SHALL остаться нетронутыми.
3. WHEN `option` не изменился по ссылке THE `setOption` SHALL NOT вызываться.
4. WHEN набор серий уменьшился THE `BaseChart` SHALL удалить исчезнувшие серии (`replaceMerge: ['series']`), а не оставлять прежние.
5. WHEN компонент размонтируется THE экземпляр SHALL быть уничтожен (`dispose`) и подписка на размер снята; WHEN задан `group` THE графики с одним `group` SHALL делить указатель оси (`echarts.connect`), что заменяет общий курсор по дням легаси.
6. WHEN график получает состояние `empty` или `unavailable` THE `BaseChart` SHALL NOT рисовать оси с нулями: вместо него показывается блок состояния (`EmptyState`) с причиной.

### Requirement 4: Слой данных

**User Story:** As a пользователь, I want чтобы страницы читали тот же `/api/state` с теми же гарантиями, so that поведение не менялось.

#### Acceptance Criteria

1. WHEN клиент запрашивает `/api/state` THE он SHALL слать `If-None-Match` из ETag предыдущего ответа на тот же query, на 304 SHALL оставлять данные, на не-2xx SHALL показывать баннер ошибки с текстом сервера, а не пустую страницу; `forgetTags()` SHALL сбрасывать теги (порт `src/api.js`).
2. WHEN приходит кадр `/api/events` типа `invalidate` с непустым `payload.sections` THE клиент SHALL запросить `?sections=<имена через запятую>` и влить ответ; без `sections` — перечитать всё; `reload` — сбросить теги и перечитать всё; `job` — передать фичe eval-run; `hello` и `ping` — игнорировать.
3. WHEN приходит частичный ответ секций THE значения SHALL вливаться по своему пути (`summary.cost` заменяет только `summary.cost`, имя без точки заменяет ключ верхнего уровня), `revision` обновляться, `generatedAt` не трогаться; остальные блоки `summary` SHALL остаться.
4. WHEN вкладка скрыта THE соединение `/api/events` SHALL закрываться, при возврате видимости SHALL открываться и данные перечитываться.
5. WHEN блок payload отсутствует, пуст или заменён строкой `<volatile>` (как в голдене) THE страница SHALL показать пустое состояние или прочерк `—`, а не ошибку рендера, `NaN`, `Invalid Date` или `undefined`.
6. WHEN страницы читают данные THE payload SHALL оставаться неизменяемым: производные поля легаси (`isPriced`, `specName`, `costGateRub`) считаются отдельным `computed`, а не дописываются в `ledger[]`.

### Requirement 5: Прокси `/api/otel/*` на бэкенде

**User Story:** As a владелец, I want чтобы браузер не знал адреса Prometheus, so that базовые URL жили в конфигурации сервера, а не в JS.

#### Acceptance Criteria

1. WHEN сервер запущен THE он SHALL отвечать на `GET /api/otel/query`, `GET /api/otel/query_range` и `GET /api/otel/config`, регистрируемые в таблице маршрутов `server.py` и в `ROUTES`; любой другой путь `/api/otel/*` SHALL получать 404, а не проксироваться.
2. WHEN вызывается `query` THE параметры SHALL быть `query` (обязателен, ≤ 4096 символов) и `time` (необязателен, число); WHEN вызывается `query_range` THE параметры SHALL быть `query`, `start`, `end`, `step` (числа, `step ≥ 1`, `end ≥ start`, число точек `(end-start)/step ≤ 11000`); нарушение SHALL давать 400 `{"error": <причина>, "kind": "otel"}`.
3. WHEN параметры верны THE прокси SHALL построить URL **заново** из `<PROMETHEUS_BASE>/api/v1/query` или `/api/v1/query_range` и белого списка параметров (`query`, `time` либо `query`, `start`, `end`, `step`), не пересылая ни исходную query-строку, ни заголовки, ни неизвестные параметры (в том числе `match[]`, `timeout`, `lookback_delta`), запросить его методом GET и вернуть тело и статус Prometheus как есть (`Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`), включая 400 с текстом ошибки PromQL.
4. IF Prometheus недоступен THEN THE прокси SHALL ответить 502 `{"error": "prometheus-unreachable", "kind": "otel"}`; IF обмен целиком (соединение, запрос и чтение всего тела) не уложился в 10 секунд общего времени THEN 504 `{"error": "prometheus-timeout", "kind": "otel"}`; в обоих случаях `GET /api/state` SHALL оставаться 200 и не менять голден.
5. WHEN вызывается `GET /api/otel/config` THE ответ SHALL быть `{"grafanaBase": <GRAFANA_BASE>}` и не содержать `PROMETHEUS_BASE`.
6. WHEN читается `harness/config.py` THE в нём SHALL быть `PROMETHEUS_BASE` (по умолчанию `http://127.0.0.1:9090`) и `GRAFANA_BASE` (по умолчанию `http://127.0.0.1:3000`) с переопределением через `HARNESS_PROMETHEUS_BASE` и `HARNESS_GRAFANA_BASE`; WHEN выполняется `rg -n -e "127\.0\.0\.1:9090" -e "127\.0\.0\.1:3000" web/src` THE код SHALL быть 1; WHEN в `harness/config.py` ищется присваивание `GRAFANA_BASE` THE оно SHALL быть ровно одно: константу заводит эта спека (задача 4), а `otel-metrics` (задача 11) её переиспользует и не заводит второй раз (если та задача окажется в основной ветке раньше, задача 4 переиспользует готовую константу и добавляет только `PROMETHEUS_BASE`).
7. WHEN выполняются `py -3 tests/test_layering.py`, `py -3 tests/test_module_budget.py`, `py -3 tests/test_state_parity.py` THE все SHALL вернуть код 0; новый модуль обработчика SHALL быть не длиннее 400 строк.
8. WHEN на `/api/otel/query` приходит POST THE ответ SHALL NOT быть 2xx; прокси SHALL NOT выполнять запись в Prometheus.

### Requirement 6: Каталог серий измеряется, а не придумывается

**User Story:** As a владелец, I want чтобы ни одно имя метрики не было выдумано, so that графики не молчали из-за опечатки.

#### Acceptance Criteria

1. WHEN в репозитории лежит `ops/otel/series-map.json` THE он SHALL содержать для каждого поля (`cost`, `toolDuration`, `sessionCount`, `retryCount`, `spanCalls`, `ttft`) имя серии, тип, список измеренных меток, метку рантайма (или `null`) и состояние `present | absent-by-design | absent-until-event`.
2. WHEN запускается `py -3 scripts/otel-series-probe.py --check` THE код SHALL быть 0, если каждое имя серии каталога встречается в `docs/otel-stack.md` (допускается шаблон `_*` документа), в `ops/otel/predicates.json` или в списке метрик spanmetrics-коннектора документа; 1 — если встречается имя, которого нигде нет; 2 — если для режима `--live` Prometheus недоступен.
3. WHEN запускается `py -3 scripts/otel-series-probe.py --live` THE скрипт SHALL сверить каталог с `GET /api/v1/label/__name__/values` и `GET /api/v1/labels?match[]=<серия>`: серия `present`, которой нет у Prometheus, SHALL давать код 1, серия `absent-until-event` без живых точек SHALL давать код 0.
4. WHEN строится любой запрос из `web/src` THE имя метрики в нём SHALL быть именем из каталога (проверка по построенным строкам запросов, а не по исходникам).

### Requirement 7: «Нет данных» не равно нулю

**User Story:** As a владелец, I want различать отсутствие данных и ноль, so that пустая ячейка не выдавала себя за измерение.

#### Acceptance Criteria

1. WHEN запрос вернул пустой результат THE состояние SHALL быть `empty`, а виджет SHALL показать текст «нет данных» (en: «no data»); число `0` SHALL NOT появляться ни в тексте, ни в данных серии на месте отсутствующих значений.
2. WHEN строится запрос THE строка SHALL NOT содержать `or on()`; пропущенные точки SHALL оставаться `null` с `connectNulls: false`. **Правило про ноль сужено 29.11.2026 — оно о величине, а не о счётчике событий, и записано так, как исполнено в коде (`entities/otel/model/queries.ts`):** `vector(0)` SHALL NOT подставляться на место **измерения** — денег, токенов, задержки: там ноль утверждал бы «вы ничего не потратили / не потратили токенов / задержка нулевая», а это ложь о данных, которых нет, и такой пробел остаётся пробелом. Счётчик **событий за окно** — другое: «ни одна сессия не началась» и «ни одного ретрая» суть измерения, и панель, которой нечего сложить, обязана ответить `0`, а не текстом о сломанном стеке. Поэтому у запроса сессий два разных нуля, и оба законны: итог без разреза кончается `or vector(0)` (агрегация `count(…)` без метки совпадает с `vector(0)` точно, и ноль добавляется только к пустому ответу), а разрез заполняется **по группе** — `count by (…) (count_over_time(…[<окно>])) * 0` — потому что `or vector(0)` рядом с `by (…)` не несёт метки, не совпадает ни с одной группой и нарисовал бы фантомную строку «без метки 0», которую итог, складывающий строки, прибавил бы к счёту. Эти два нуля — единственные в `web/src` (`sessionsInWindowQuery`, `queries.ts:158-161`), и `queries.test.ts` держит их форму.
3. WHEN прокси ответил 502/504 или запрос завершился сетевой ошибкой THE состояние SHALL быть `unavailable` и текст SHALL быть «метрики недоступны»; он SHALL отличаться от «нет данных».
4. WHEN рисуется стоимость THE серия SHALL делиться по метке `currency`, суммы разных валют SHALL NOT складываться, подпись SHALL быть «по данным продьюсера, не счёт» (en: «producer data, not an invoice»).
5. WHEN ячейка покрытия не имеет данных THE она SHALL читаться «нет данных»; WHEN метки рантайма у серии нет THE она SHALL читаться «не определяется по рантайму» — третье состояние, не нулевое.

### Requirement 8: Шесть обзорных видов OTel

**User Story:** As a владелец, I want видеть в своём приложении те же серии, что должны были лечь в Grafana, so that деньги, задержки и покрытие были в одном окне.

#### Acceptance Criteria

1. WHEN открыт вид «Стоимость» (`otel-cost`) THE он SHALL строить `sum by (currency) (increase(<имя из каталога>[<step>s]))` (имя из каталога — `claude_code_cost_usage_USD_total`) столбцами со стеком по `currency` и подписью из 7.4; запрос без `by (currency)` SHALL NOT строиться.
2. WHEN открыт вид «Задержка инструментов» (`otel-tool-latency`) THE он SHALL показывать p50, p95, p99 через `histogram_quantile` по `claude_code_tool_duration_milliseconds_bucket` и, если каталог знает метку инструмента, столбцы p95 по инструментам (до 10).
3. WHEN открыт вид «Ретраи» (`otel-retries`) THE он SHALL строить прирост счётчика `claude_code_retry_count_total` **за окно целиком** (`sum(increase(счётчик[<окно>]))`), спрошенный в конце окна, и печатать его числом; `increase(…[<step>])` SHALL NOT строиться: счётчик разреженный, и ставка за шаг отвечает нулём в каждой точке окна (измерено 29.11.2026: 241 ноль за шесть часов). `0` — законный ответ и SHALL печататься числом; «нет данных» SHALL NOT печататься над окном, в котором серии есть, — это состояние остаётся только для ответа без единой серии. Подпись SHALL называть, что показывает число (`obs.retries.caption`, «ретраев за {window} · на {at}»), и печатать местное время через `localClock`. **Ограничение счёта, известное и принятое (это свойство чтения, а не дефект панели):** ретрай, записанный на серию, которая впервые появилась внутри окна **уже с ненулевым значением**, не считается — у окна нет стартового значения этой серии, чтобы вычесть, и никакой PromQL его не восстановит. Теряются максимум ретраи сессии, которая началась и сретраила между двумя скрейпами; поэтому «0 ретраев» на панели читается как «столько насчитал `increase` за окно», а не как «ретраев не было вовсе».
4. WHEN открыт вид «TTFT» (`otel-ttft`) THE при состоянии каталога `absent-by-design` он SHALL показывать короткое «Провайдер не отдаёт TTFT» (`obs.ttft.absent`) и SHALL NOT выполнять запрос и NOT подменять TTFT длительностью шага; техническая причина остаётся **в данных** — поле `note` записи `ttft` в `ops/otel/series-map.json` (со ссылкой на `docs/otel-stack.md`), на панель она не печатается; при состоянии `present` SHALL строить квантили по серии каталога.
5. WHEN открыт вид «Сессии» (`otel-sessions`) THE он SHALL показывать, сколько сессий **началось** за окно: число серий, которых не было в начале окна — `count by (is_subagent) (count_over_time(счётчик[<окно>]) unless счётчик offset <окно>) or (count by (is_subagent) (count_over_time(счётчик[<окно>])) * 0)` с разрезом и `count(count_over_time(счётчик[<окно>]) unless счётчик offset <окно>) or vector(0)` без него (дословно по `entities/otel/model/queries.ts:158-161`, мгновенный ответ в конце окна), числом и разрезом «основные / субагенты» по измеренной метке `is_subagent`; `increase(…[<step>])` SHALL NOT строиться (серия создаётся со значением `1` и не растёт — измерено 29.11.2026: 6 953 точки, ненулевых 0, при 56 начавшихся сессиях), и **ни одна арифметика вместо `unless`** SHALL NOT строиться: разница сумм (`sum(c) - sum(c offset w)`) вычитает закончившиеся сессии за начало новых (48 против 102 начавшихся), а разность счётчиков (`count by (…) (…) - count by (…) (… offset …)`) — векторная арифметика, которая выбрасывает наборы меток без партнёра: пустой вектор на окне без живой сессии в начале, пропавшая группа разреза и измеренный `-1` — её штатное поведение. `0` печатается числом, «нет данных» — только когда ответ не принёс ни одной серии. Переключателя измерений `agent | model | runtime` SHALL NOT быть: этих меток у счётчика нет, а `runtime` считался по чужой серии (вызовы агентов, не сессии).
6. WHEN открыт вид «Покрытие» (`otel-coverage`) THE он SHALL показывать теплокарту «рантайм × поле» с тремя состояниями из 7.5; WHEN период, шаг или автообновление меняются THE **все восемь** панелей страницы SHALL обновиться через информер (Requirement 3) с автообновлением раз в 30 секунд и паузой на скрытой вкладке. Восемь — это «Стоимость», «Задержка инструментов», «Сессии», «Ретраи», «TTFT», «Покрытие данных», «Список сессий», «Токены по типам» (ровно столько компонентов монтирует `pages/observability/ObservabilityPage.vue`, и тот же перечень называет Requirement 11.4(а)).

### Requirement 9: Продуктовые страницы переносятся без смены поведения

**User Story:** As a владелец, I want чтобы денежные и учётные экраны работали так же, so that переход на новый стек не терял данных.

#### Acceptance Criteria

1. WHEN страница `overview`, `tasks`, `money`, `projects`, `rules`, `evals` или `review` монтируется с голденом THE она SHALL отрисоваться без ошибок и показать числа голдена, форматированные так же, как легаси (проверка по ключевым значениям страницы в тесте страницы).
2. WHEN рисуются графики Overview (расходы по дням, активность, слитые/починки, нарушения, тренд эффективности) и Money (стоимость по периодам) THE они SHALL быть информерами по Requirement 3 над срезами store; в тренде версия рубрики SHALL быть бейджем у значения и в подсказке.
3. WHEN вызывается `finiteRub` и `reconciliationLine` THE их поведение SHALL совпасть с тестом `tests/money-recon.test.mjs` (пять проверок, оба языка), перенесённым в Vitest без изменения ожиданий.
4. WHEN вызываются `providerBlockView` и `providerLineView` THE их строки SHALL совпасть с восемью фикстурами и всеми проверками `tests/spend-providers.test.mjs` на двух языках, перенесёнными в Vitest без изменения ожидаемых строк.
5. WHEN на странице Evals нажат запуск THE фича SHALL слать `POST /api/eval-run`, получать кадры `job` и опрашивать `GET /api/eval-job/<id>` с резервным ожиданием 10 секунд после потери кадра, и отменять `POST /api/eval-job/<id>/cancel`; IF `allowRun` ложно THEN кнопка запуска SHALL отсутствовать.
6. WHEN строка леджера открывается в панели задачи THE страница SHALL давать ссылку на Tempo Explore с TraceQL `{ span.harness.task_key = "<key>" }`.
7. WHEN `summary.agents`, `summary.efficiency`, `summary.logs` и `summary.sessions.detail` отсутствуют в payload THE все страницы SHALL отрисоваться без ошибок.

### Requirement 10: Снятые виды и их замены

**User Story:** As a владелец, I want знать, что заменило каждый удаляемый вид, so that потеря была объявлена, а не случайна.

#### Acceptance Criteria

1. WHEN открыт раздел «Агенты» THE страница SHALL показывать вид «Сессии» (Requirement 8.5) и блок ссылок в Grafana; таблица KPI агентов по рубрике SHALL отсутствовать (потеря 11.3a `otel-metrics`).
2. WHEN ищется замена `views/effmatrix.js` THE матрицы «агент × проект» SHALL не быть в новом клиенте; из её одиннадцати проверок SHALL быть перенесены: паритет словарей по языкам (в тест i18n) и бейдж версии в подсказке тренда (в тест тренда Overview); остальные SHALL быть явно перечислены как снятые вместе с видом.
3. WHEN ищется замена `views/logs.js` THE классификации логов провайдера в клиенте SHALL не быть (потеря 11.3c `otel-metrics`).
4. WHEN открывается `#session/<id>` THE маршрут SHALL показывать две ссылки: Grafana `otel-tokens` с `var-session_id=<id>` и Tempo Explore с TraceQL `{ span.session_id = "<id>" }`; старые хэши `#tasks/<key>`, `#projects/<repo>`, `#projects/<repo>/spec/<name>` SHALL работать.

### Requirement 11: Ссылки в Grafana

**User Story:** As a владелец, I want чтобы ссылка в Grafana открывала только то, чего приложение не рисует, so that меня не перекидывали за данными, которые сервер уже проксирует.

#### Acceptance Criteria

1. WHEN строится ссылка THE базовый URL SHALL быть `grafanaBase` из `GET /api/otel/config`, загруженным один раз; WHEN конфиг недоступен THE ссылки SHALL скрываться, а блок показывать «Grafana недоступна».
2. WHEN строится ссылка Explore THE она SHALL иметь вид `<base>/explore?schemaVersion=1&panes=<URL-кодированный JSON>&orgId=1`, где JSON содержит источник (`prom` для PromQL, `tempo` для TraceQL), запрос и диапазон, и SHALL разбираться обратно в тот же объект.
3. WHEN строится ссылка на дашборд токенов THE она SHALL быть `<base>/d/otel-tokens?var-session_id=<id>`.
4. WHEN открывается страница наблюдаемости THE она SHALL содержать: (а) панели, каждая из которых сама задаёт свой курируемый вопрос и показывает данные, которые сервер уже проксирует: «Стоимость», «Задержка инструментов», «Сессии», «Ретраи», «TTFT», «Покрытие данных», «Список сессий», «Токены по типам»; (б) панель «Токены по типам» (`widgets/otel-tokens`) — `sum by (type)` по `claude_code_token_usage_tokens_total` из каталога, таблица «тип · токенов · доля», нарастающий счётчик, к которому окно не применяется, и подпись это говорит; (в) одну дверь в Grafana — Explore: Tempo, с пояснением, что трасса есть дерево спанов, а не ряд по времени, и такого вида у страницы нет. **Поля произвольного PromQL SHALL NOT быть — ни на странице наблюдаемости, ни где-либо ещё в клиенте**: ни `input`, ни `textarea`, ни кнопки «Выполнить» над выражением. **Правка 29.11.2026 (вторая редакция того же дня, решение владельца: «зачем мне самому что-то писать, если это уже готовый дашборд, тут должны быть графики метрик, данные для которых бэкенд сам запрашивает, не я!»):** первая редакция этого дня ставила на страницу консоль PromQL (`widgets/otel-console`) и требовала поле, режим «мгновенно | за окно», таблицу ответа и печать отказа производителя; консоль снята целиком вместе с каталогом `obs.console.*` и тестами, серверный прокси `/api/otel/query` и `/api/otel/query_range` остаётся — он и есть источник данных панелей. До обеих редакций критерий требовал ровно три карточки Grafana в конце страницы и запрещал поле PromQL целиком.

### Requirement 12: Локализация

**User Story:** As a пользователь, I want те же два языка и те же подстановки, so that тексты не менялись.

#### Acceptance Criteria

1. WHEN вызывается `t(key, vars)` THE поведение SHALL совпасть с легаси: подстановка `{name}` одним проходом по `\w+`, неизвестное имя остаётся буквально, нет ключа — откат на `en`, затем сам ключ; без плюрализации и экранирования.
2. WHEN сравниваются `en` и `ru` THE наборы ключей и множества `{плейсхолдеров}` каждого ключа SHALL совпасть, по объединению словаря легаси и словарей слайсов (`web/src/**/i18n/*.json`).
3. WHEN в `web/src` встречается `t('<литерал>')` THE ключ SHALL существовать в `en`.

### Requirement 13: Переход и удаление легаси

**User Story:** As a владелец, I want чтобы после перехода не осталось двух клиентов, so that не поддерживать оба.

#### Acceptance Criteria

1. WHEN выполняется переход THE `index.html` SHALL подключать `/app.css` и `/app.js` и содержать корень `<div id="app">`, `src/`, `styles.css` и `tests/*.test.mjs` SHALL быть удалены, а `esbuild` SHALL быть убран из `devDependencies`.
2. IF Vitest-файлов `money-recon`, `spend-providers` или паритета i18n нет либо они красные THEN THE переход SHALL быть запрещён и `tests/*.test.mjs` SHALL остаться.
3. WHEN переход завершён THE маршрут `/styles.css` SHALL быть убран из `STATIC_FILES` и `ROUTES`.
4. WHEN `src/` удалён THE `rg -c -e renderAgents -e initEffMatrix -e bindLogs -e renderSession dist/app.js` SHALL вернуть код 1 (так закрывается приёмка задачи 11 `otel-metrics`).
5. WHEN переход завершён THE `py -3 serve.py --selftest`, `py -3 tests/test_state_parity.py`, `npm run build`, `npm test`, `npm run typecheck`, `npm run check:fsd` SHALL вернуть код 0.
6. WHEN `ops/otel/deletion-patterns.json` ищет по `src` THE пустой каталог SHALL не ломать харнесс: переход SHALL проверить, что `py -3 scripts/otel-accept.py --deletion-baseline ui` не падает кодом 2 (если харнесс присутствует в репозитории).

7. WHEN выполняются задачи 1–22 THE их ветки SHALL сливаться только в интеграционную ветку `frontend-vue` (создаётся от основной ветки до задачи 1), а не в основную; WHEN задача 23 ещё не закрыта THE каталог `web/` SHALL отсутствовать в основной ветке (`git ls-tree -r <основная> --name-only | rg "^web/"` — код 1), чтобы собранный в основной ветке легаси (`node scripts/build.mjs` на дереве `src/`, как требует приёмка задачи 11 `otel-metrics`) оставался воспроизводимым; ветка `frontend-vue` вливается в основную один раз, закрытием задачи 23, после слияния в неё основной ветки.

### Requirement 14: Документация и стык с `otel-metrics`

**User Story:** As a владелец, I want чтобы документы и соседняя спека не противоречили друг другу, so that задача 22 не закрывалась по неверному условию.

#### Acceptance Criteria

1. WHEN переход завершён THE `docs/frontend.md` SHALL описывать структуру FSD, команды, информер и правила «нет данных», а `README.md` SHALL содержать актуальные команды и список разделов (девять разделов легаси исключаются).
2. WHEN читается `docs/frontend.md` THE в нём SHALL быть раздел «Что мы потеряли» со ссылками на 10.1–10.3 и раздел «Стык с otel-metrics» с перечнем правок, которые должен внести владелец в `otel-metrics` (задача 22 — один дашборд вместо семи, R11.2 — одно значение `uid`, задача 11 — граница UI).
3. WHEN `docs/otel-stack.md` не содержит разделов «Матрица: фактическая» и «Дашборды» THE `docs/frontend.md` SHALL не ссылаться на них как на существующие.
