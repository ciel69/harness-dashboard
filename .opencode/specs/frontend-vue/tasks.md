# Implementation Plan: frontend-vue

_Tests: mvp_

Mode: stabilize

## Overview

Новый клиент (Vue 3 + TypeScript + Vite + Pinia + ECharts, FSD) собирается в `web/` рядом с легаси и заменяет его одним переключением в задаче 23. Порядок: сборка и каталог серий → границы слоёв, прокси, общий слой → сущности → оболочка и виды OTel → страницы → переключение → документация. Тип задачи: `ui` — всё, что владеет `.vue`-файлом; остальное `backend`. Тесты — режим `mvp`: один владеющий тест на поведение, в каждой задаче есть отрицательная проверка. Ни один воркер не останавливает, не удаляет и не перезапускает контейнеры (`docker`): «стек недоступен» имитируется мёртвым портом; живая приёмка серий (`--live`) идёт при поднятом владельцем стеке, код 2 — стоп и вопрос.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": "T1", "tasks": ["1", "2"], "dependsOn": [] },
    { "id": "T2", "tasks": ["3", "4", "5", "6", "7"], "dependsOn": ["T1"] },
    { "id": "T3", "tasks": ["8", "9", "10", "11"], "dependsOn": ["T2"] },
    { "id": "T4", "tasks": ["12", "13", "14", "15", "16"], "dependsOn": ["T3"] },
    { "id": "T5", "tasks": ["17", "18", "19"], "dependsOn": ["T4"] },
    { "id": "T6", "tasks": ["20", "21", "22"], "dependsOn": ["T4"] },
    { "id": "T7", "tasks": ["23"], "dependsOn": ["T5", "T6"] },
    { "id": "T8", "tasks": ["24"], "dependsOn": ["T7"] }
  ]
}
```

Граница волн: в T2 задача 4 правит `harness/app/cli.py` и `server.py`, которые в T1 правит задача 1 (поэтому разные волны); T5 и T6 независимы друг от друга и обе ждут T4, потому что идут через оболочку (12), `BaseChart` (7) и стор (10). Ровно один владелец у каждого файла внутри волны; общий для страниц `app/router.ts` не правится страницами — они подключаются через `import.meta.glob`.

## Tasks

- [x] 1. Сборка на Vite: каркас `web/`, обёртка `scripts/build.mjs`, статус сборки
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_
  - _Tests: mvp_
  - Файлы: `package.json`, `package-lock.json`, `scripts/build.mjs`, `web/vite.config.ts`, `web/vitest.config.ts`, `web/tsconfig.json`, `web/src/app/main.ts` (минимальный вход: монтирует пустое приложение), `web/src/vite-env.d.ts`, `harness/app/cli.py` (только `STATIC_FILES`), `harness/app/handlers/static.py`, `harness/views/status.py`, `tests/test_build_vue.py`, `tests/test_static_routes.py` (создаётся здесь, в задаче 23 расширяется).
  - Что: `scripts/build.mjs` — обёртка над JS API Vite (`@vitejs/plugin-vue`, `build.lib` в формате `iife`, имена `app.js`, `app.css`, `app.js.map` в `dist/`); версии точные, не `^`. `dist/build.json`: `{ builtAt, entry: "web/src/app/main.ts", bundler: "vite@<версия>", files: [{path, size, mtimeMs}] }` — без ключа `esbuild`, без `node_modules`, без `\0`-виртуальных модулей, `path` — POSIX и без `?query`. `--watch` переписывает манифест после каждой удачной пересборки. Нет `node_modules` → сообщение с `npm install`, код 2; сбой сборки → код 1, прежний `build.json` не меняется. `package.json`: `dependencies` ровно `vue`, `vue-router`, `pinia`, `echarts`; скрипты `build`, `watch`, `test` (`vitest run`), `typecheck` (`vue-tsc --noEmit`), `check:fsd` (`node scripts/check-fsd.mjs`); `esbuild` остаётся в `devDependencies` до задачи 23 — не потому что его использует сборка (после этой задачи `build.mjs` его не вызывает), а чтобы легаси-дерево `src/` можно было собрать вручную (`npx esbuild`) на ветке `frontend-vue`, пока оно не удалено; убирается вместе с `src/` в задаче 23. Алиасы Vite: `@` → `web/src`, `@golden` → `tests/fixtures/golden`, `@ops` → `ops`. `STATIC_FILES` получает `"/app.css": (dist/app.css, "text/css; charset=utf-8")`; `/styles.css` не трогать. `handlers/static.py`: сейчас ответ 503 с текстом «run npm run build» даётся только для `route == "/app.js"`, а отсутствующий `/app.css` вернул бы 404 `{"error": "not found"}`; проверка обобщается на весь бандл — `/app.js` и `/app.css` (оба при отсутствии файла → 503 с `npm run build` в теле; `/app.js.map` ведёт себя как сейчас). `status.py`: режим выбирается по `entry`. Для `entry` под `web/src/` статус судит **только по `files[]`** (размер отличается или mtime новее `mtimeMs` + допуск → `stale`), каталог не обходится: манифест хранит модули графа сборки, а `vite-env.d.ts`, `*.test.ts` и файлы вне графа в него не попадают — обход сделал бы `stale` после каждой сборки (новый модуль графа невозможен без правки импортирующего перечисленного файла — эта правка и даёт `stale`). Для `entry` под `src/` — прежнее поведение (обход `src/`, `.js`); `BUILD_COMMAND`, ключи блока и тексты строк `build-status` в `--selftest` не меняются. Ветка: задачи 1–22 идут в интеграционную ветку `frontend-vue` (Requirement 13.7); первая сборка этой задачи открывает окно, в котором страница на этой ветке мертва до задачи 23 (`design.md`, D3).
  - Приёмка: `node scripts/build.mjs` — код 0, затем `Test-Path dist/app.js, dist/app.css, dist/build.json` — три True; `py -3 tests/test_build_vue.py` — код 0 (владеющий тест: манифест без ключа `esbuild`, все `path` — модули графа сборки в репозитории (`web/**` и данные `ops/**`, втянутые алиасом `@ops`) либо продукт `dist/` (Requirement 2, правка 02.12.2026 — прежняя редакция этой приёмки сужала критерий до `web/**` и покраснела на `ops/otel/series-map.json`), `build_status()` = `ok` после сборки; **отрицательные**: добавленные после сборки `web/src/vite-env2.d.ts` и `web/src/app/x.test.ts` статус **не** меняют (остаётся `ok`), а правка перечисленного в манифесте `web/src/app/main.ts` (размер или mtime) → `stale` с этим путём; старый режим `entry` под `src/` в синтетическом репозитории по-прежнему даёт `stale` на неперечисленный `src/foo.js`; копия `scripts/build.mjs` во временном репозитории без `node_modules` завершается кодом 2 с `npm install` в stderr); `py -3 tests/test_static_routes.py` — код 0 (сервер на временном `build_root`: `GET /app.css` при наличии `dist/app.css` → 200, `text/css; charset=utf-8`, `no-store`; **отрицательные**: без `dist/app.css` → 503 с `npm run build` в теле, без `dist/app.js` → 503 с тем же, `/app.js.map` без файла не даёт 200); `py -3 serve.py --selftest` — код 0; `py -3 tests/test_state_parity.py` — код 0; `npm run typecheck` — код 0.

- [x] 2. Каталог серий и сверка с документом: `series-map.json`, `otel-series-probe.py`
  - _Type: backend_
  - _Requirements: 6.1, 6.2, 6.3_
  - _Tests: mvp_
  - Файлы: `ops/otel/series-map.json`, `scripts/otel-series-probe.py`, `tests/test_series_probe.py`.
  - Что: начальный каталог — как в `design.md`, «Data Models» (имена только из раздела «Имена, которые плагин реально шлёт» документа и `ops/otel/predicates.json`; `spanCalls` — из раздела «Корреляция»). `otel-series-probe.py`: `--check` (статика, без сети) сверяет каждое непустое имя каталога с `docs/otel-stack.md` (шаблон `_*` документа покрывает суффиксы), `ops/otel/predicates.json` и списком метрик spanmetrics; `--catalog <файл>` подменяет каталог (для теста); `--live [--prometheus <url>]` сверяет с `GET /api/v1/label/__name__/values` и `GET /api/v1/labels?match[]=<имя>`; `--write` (только вместе с `--live`) дописывает измеренные `labels` и `runtimeLabel` в каталог, не трогая `state`. Коды: 0 — сошлось, 1 — расхождение, 2 — Prometheus недоступен (только `--live`). Серия `present`, которой нет у Prometheus, — код 1; `absent-until-event` без точек — код 0; `absent-by-design` (`name: null`) в сеть не ходит.
  - Приёмка: `py -3 tests/test_series_probe.py` — код 0 (**отрицательные**: каталог с выдуманным именем `claude_code_invented_total` через `--catalog` → код 1 и это имя в выводе; `--live --prometheus http://127.0.0.1:1` → код 2; `ttft` с `name: null` не даёт ни кода 1, ни обращения к сети); `py -3 scripts/otel-series-probe.py --check` — код 0; при поднятом владельцем стеке `py -3 scripts/otel-series-probe.py --live` — код 0 или код 2 (стек лежит — воркер останавливается и сообщает, контейнеров не трогает).

- [x] 3. Проверка слоёв FSD: `scripts/check-fsd.mjs`
  - _Type: backend_
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7_
  - _Tests: mvp_
  - Файлы: `scripts/check-fsd.mjs`, `web/tests/check-fsd.test.ts`, `web/tests/fixtures/fsd-clean/**`, `web/tests/fixtures/fsd-up/**`, `web/tests/fixtures/fsd-cross-slice/**`, `web/tests/fixtures/fsd-deep/**`, `web/tests/fixtures/fsd-echarts/**`, `web/tests/fixtures/fsd-fetch/**`, `web/src/shared/index.ts` (пустая публичная точка слоя), `web/src/entities/.gitkeep`, `web/src/features/.gitkeep`, `web/src/widgets/.gitkeep`, `web/src/pages/.gitkeep`, `web/src/app/.gitkeep`.
  - Что: `node scripts/check-fsd.mjs [--root <dir>]` (по умолчанию `web/src`) обходит `*.ts`, `*.vue`, `*.js`, разбирает `import … from`, `import()` и `export … from`, понимает алиас `@/` и относительные пути. Правила: (1) в корне только `app pages widgets features entities shared` и `vite-env.d.ts`; (2) импорт вверх по порядку `shared < entities < features < widgets < pages < app`; (3) импорт другого слайса того же слоя (слайс = первый каталог после слоя; `app` и `shared` слайсов не имеют); (4) импорт извне слайса — только через `<layer>/<slice>` либо `<layer>/<slice>/index.ts` (для `shared` — `shared/<segment>` либо `shared/<segment>/index.ts`); (5) `echarts`/`echarts/*` только в `shared/ui/chart/`; `fetch(` и `new EventSource(` только в `shared/api/`; (6) подстроки `createElementNS`, `svgEl`, `document.write` запрещены везде. Вывод — по строке `<файл>:<строка> <правило>`. Коды: 0 чисто, 1 нарушение, 2 неверные аргументы или нет корня.
  - Приёмка: `npx vitest run web/tests/check-fsd.test.ts` — код 0 (владеющий тест: `fsd-clean` → 0; **пять отрицательных деревьев** — импорт вверх, кросс-слайс, глубокий путь, `echarts` вне `shared/ui/chart`, `fetch(` вне `shared/api` — каждое → код 1 с названием своего правила; `--root` на несуществующий каталог → 2; неизвестный флаг → 2); `node scripts/check-fsd.mjs` на реальном `web/src` — код 0; `rg -n "createElementNS|svgEl|document.write" web/src` — код 1.

- [x] 4. Прокси `/api/otel/*` и конфигурация баз
  - _Type: backend_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8_
  - _Tests: mvp_
  - Файлы: `harness/config.py`, `harness/app/handlers/otel.py`, `harness/app/handlers/__init__.py` (строка в docstring), `harness/app/server.py`, `harness/app/cli.py`, `tests/test_otel_handler.py`.
  - Что: `config.py`: `PROMETHEUS_BASE = os.environ.get("HARNESS_PROMETHEUS_BASE", "http://127.0.0.1:9090")`, `GRAFANA_BASE = os.environ.get("HARNESS_GRAFANA_BASE", "http://127.0.0.1:3000")` — константа `GRAFANA_BASE` принадлежит этой спеке; `otel-metrics` (задача 11) переиспользует её, и присваивание в `config.py` должно остаться единственным (если определение уже есть в основной ветке — переиспользовать, добавить только `PROMETHEUS_BASE`). `ServerContext` получает поля `prometheus_base`, `grafana_base`, `otel_timeout` (по умолчанию 10.0); `cli.py` заполняет их из `config`. `handlers/otel.py` по контракту модулей (`handles(route)`, `handle(request, ctx, path)`, путь с query-строкой): `GET /api/otel/query` (`query` ≤ 4096 символов, `time` число), `GET /api/otel/query_range` (`query`, `start`, `end`, `step` — числа, `step ≥ 1`, `end ≥ start`, `(end-start)/step ≤ 11000`), `GET /api/otel/config` → `{"grafanaBase": ...}` без `PROMETHEUS_BASE`. Плохие параметры → 400 `{"error", "kind": "otel"}`; проксирование методом GET: URL **строится заново** из `<prometheus_base>/api/v1/query[_range]` и белого списка `query/time/start/end/step` — исходная query-строка, заголовки и неизвестные параметры (`match[]`, `timeout`, `lookback_delta`) не пересылаются; статус и тело Prometheus возвращаются как есть (`application/json; charset=utf-8`, `no-store`); недоступен → 502 `{"error": "prometheus-unreachable", "kind": "otel"}`; `otel_timeout` — **общий бюджет всего обмена** (соединение, запрос, чтение тела), а не таймаут сокета: `urlopen(timeout=…)` ограничивает каждую сокетную операцию отдельно и не остановил бы ответ, идущий по кусочку, поэтому тело читается кусками с проверкой дедлайна `time.monotonic()`; превышение → 504 `{"error": "prometheus-timeout", "kind": "otel"}`; любой иной `/api/otel/*` → 404; POST на `/api/otel/*` — не 2xx. `server.py`: маршрут в `_route` до статики и пути в `ROUTES`. Модуль ≤ 400 строк, ≤ 3 классов, импорты — по таблице `test_layering` (`app` → `util/domain/sources/views/telemetry/app`).
  - Приёмка: `py -3 tests/test_otel_handler.py` — код 0 (заглушка Prometheus на `http.server` в потоке теста; недоступность — **мёртвый порт**, который тест занимает и освобождает, контейнеры не трогаются; таймаут — `otel_timeout = 0.3` и две заглушки: одна спит до ответа, другая отдаёт тело по байту с паузой так, что каждая сокетная операция короче 0.3 с, а весь ответ длиннее; случаи: успешное проксирование `query` и `query_range`, ошибка PromQL 400 передаётся как есть; **отрицательные**: нет `query` → 400, `step=0` → 400, 11001 точка → 400, `/api/otel/other` → 404, POST → не 2xx, мёртвый порт → 502, спящая заглушка → 504, заглушка «по байту» → 504 (общий бюджет, а не сокетный); заглушка записывает полученный запрос — неизвестные параметры (`match[]=x`, `timeout=1`) и заголовки клиента до неё не доходят, а в URL только пять разрешённых имён; ответ `config` не содержит подстроки `9090`; в `harness/config.py` ровно одно присваивание `GRAFANA_BASE`; при 502 `GET /api/state` по-прежнему 200); `py -3 tests/test_layering.py`, `py -3 tests/test_module_budget.py`, `py -3 tests/test_state_parity.py`, `py -3 serve.py --selftest` — все код 0.

- [x] 5. Общий слой: клиенты API, события, `useRangeQuery`, формат
  - _Type: backend_
  - _Requirements: 4.1, 4.2, 4.4, 7.1, 7.2, 7.3_
  - _Tests: mvp_
  - Файлы: `web/src/shared/api/{http.ts,state-client.ts,otel-client.ts,events.ts,index.ts}`, `web/src/shared/lib/{format.ts,useRangeQuery.ts,usePolling.ts,index.ts}`, `web/src/shared/api/state-client.test.ts`, `web/src/shared/api/events.test.ts`, `web/src/shared/lib/useRangeQuery.test.ts`, `web/src/shared/lib/format.test.ts`.
  - Что: сигнатуры — из `design.md`, «Components and Interfaces». `state-client.ts` — порт `src/api.js` (`fetchState`, `forgetTags`, ETag на ключ query, 304 → `{status:304,json:null}`, не-2xx не запоминает тег). `events.ts`: `openEventStream` открывает `EventSource('/api/events')`, разбирает кадр по `message.type` (в теле JSON; именованных `event:` сервер не шлёт), `job` дополнительно рассылает `subscribeJobs`; возвращает `close`. `otel-client.ts`: `otelQuery`, `otelQueryRange`, `otelConfig` — только `GET /api/otel/*`, HTTP 502/504 и сетевая ошибка превращаются в `OtelUnavailableError`. `useRangeQuery`: состояния `loading|ok|empty|unavailable` (`empty` — `status: success` и пустой `result`; `unavailable` — `OtelUnavailableError` или `status: error`), автообновление раз в `intervalMs` (30000), пауза при `document.visibilityState !== 'visible'`, `refresh()`. `format.ts` — порт `src/format.js` (`esc`, `num`, `int`, `money`, `moneyCell`, `moneyExact`, `compactNum`, `exactNum`, `dayRange`, `shortTime`, `shortDateTime`, `DASH`) с теми же выходными строками.
  - Приёмка: `npx vitest run web/src/shared` — код 0 (владеющие тесты: ETag/304 по ключам; **отрицательные**: не-2xx не сохраняет тег, ответ 502 даёт `unavailable`, а не `empty`; пустой `result` даёт `empty`, а не `ok` с нулями; кадр `hello`/`ping` не вызывает ни `onFrame`-реакции, ни `subscribeJobs`; скрытая вкладка останавливает таймер; выходные строки `format.ts` совпадают с легаси на таблице из 12 значений, включая `null`, `NaN`, `''`); `npm run typecheck` — код 0; `node scripts/check-fsd.mjs` — код 0.

- [x] 6. Общий слой: i18n, перенос словаря легаси, паритет
  - _Type: backend_
  - _Requirements: 12.1, 12.2, 12.3_
  - _Tests: mvp_
  - Файлы: `scripts/i18n-export.mjs`, `web/src/shared/i18n/{t.ts,registry.ts,index.ts,legacy.en.json,legacy.ru.json}`, `web/src/shared/i18n/t.test.ts`, `web/tests/i18n-parity.test.ts`, `web/tests/i18n-keys.test.ts`.
  - Что: `scripts/i18n-export.mjs` загружает `src/i18n.js` и пишет `legacy.en.json` и `legacy.ru.json` механически, значения не редактируются (скрипт одноразовый, после задачи 23 не нужен и удаляется там же). `t(key, vars)` и `registerMessages(locale, table)`; `t` — как легаси: `{name}` одним проходом по `\w+`, неизвестное имя остаётся буквально, нет ключа — `en`, затем сам ключ; язык — реактивный `lang` в `localStorage` под тем же ключом, что у легаси (`src/state.js`). `i18n-parity.test.ts`: объединение `legacy.*` и `web/src/**/i18n/*.json` (`import.meta.glob`): множество ключей и множества плейсхолдеров каждого ключа одинаковы в `en` и `ru`. `i18n-keys.test.ts`: каждый `t('<литерал>')` в `web/src/**` существует в `en`.
  - Приёмка: `npx vitest run web/src/shared/i18n web/tests/i18n-parity.test.ts web/tests/i18n-keys.test.ts` — код 0 (**отрицательные**: синтетический словарь с ключом только в `en` падает; ключ с разными плейсхолдерами в двух языках падает; `t('нет.такого')` возвращает сам ключ; `t('a {x} {y}', {x: 1})` оставляет `{y}`); `node scripts/i18n-export.mjs` — код 0 и в `legacy.en.json` больше 1000 ключей (`node -e "process.exit(Object.keys(require('./web/src/shared/i18n/legacy.en.json')).length > 1000 ? 0 : 1)"`).
  - _Отклонение по числу ключей (запись кондуктора, 2026-11-25):_ приёмка требует `legacy.en.json`
    больше 1000 ключей. Это число недостижимо: в `src/i18n.js` 1248 строк ключей, но **620 из них —
    дубликаты внутри того же объектного литерала** (второй `key:` перекрывает первый), поэтому
    уникальных строк ровно **621 в `en` и 623 в `ru`** (две подсказки есть только по-русски). Замерено
    `Object.keys(I18N.en).length` и тем же для `ru` на неизменённом `src/i18n.js`.
    Принятое вместо магического числа свойство — **механическая точность переноса**: `legacy.en.json`
    и `legacy.ru.json` содержат ровно те ключи и значения, что объявлены в `src/i18n.js`, и паритет
    проверяется по объединению легаси и `web/src/**/i18n/*.json` (множества ключей и множества
    плейсхолдеров каждого ключа совпадают). Это строже, чем «больше 1000»: число можно накрутить
    дубликатами, а равенство множеств — нет.
    Команда `node -e "...length > 1000..."` из приёмки по этой причине даёт код 1 и **не является
    провалом задачи**: она проверяет несуществующее свойство словаря.
- [x] 7. `BaseChart` и `EmptyState`: единственный путь к ECharts, информер
  - _Type: ui_
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher` (`.kiro/agents/dispatch.json`, если файла нет — общее правило конвейера), несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/shared/ui/chart/{BaseChart.vue,EmptyState.vue,echarts-setup.ts,index.ts}`, `web/src/shared/ui/chart/BaseChart.test.ts`.
  - Что: `echarts-setup.ts` подключает через `echarts/core` только нужные модули (линия, столбцы, теплокарта, календарь, тултип, легенда, сетка, `dataZoom`, `markLine`, `SVGRenderer`). `BaseChart` — контракт `BaseChartProps` из `design.md`: один экземпляр на компонент, создаётся при первом `option !== null` и `state === 'ok'`; следит за `option` (по ссылке) и вызывает `instance.setOption(option, { notMerge: false, replaceMerge: ['series'] })` ровно один раз на изменение; при той же ссылке — ни разу; `ResizeObserver` → `resize()`; `onBeforeUnmount` → `dispose()` и отписка; `group` → `echarts.connect`. `state: 'empty' | 'unavailable'` рисует `EmptyState` с причиной (`emptyText`/`unavailableText`) вместо осей; `getInstance()` в `expose`.
  - Приёмка: `npx vitest run web/src/shared/ui/chart` — код 0 (владеющий тест информера: смена `option` → `echarts.getInstanceByDom(el)` возвращает **тот же** объект, `setOption` вызван на 1 больше, `dispose` не вызван; **отрицательные**: та же ссылка → 0 вызовов; переход от двух серий к одной → в `getOption().series` ровно одна; `state='empty'` → нет `<svg>` осей и есть текст причины; размонтирование → `dispose` вызван один раз; `group` у двух графиков → общий `connect`); `node scripts/check-fsd.mjs` — код 0; `rg -n "from 'echarts" web/src --glob "!web/src/shared/ui/chart/**"` — код 1.

- [x] 8. `entities/otel`: построители запросов и состояния покрытия
  - _Type: backend_
  - _Requirements: 6.4, 7.2, 7.4, 7.5, 8.1, 8.2, 8.3, 8.4, 8.5_
  - _Tests: mvp_
  - Файлы: `web/src/entities/otel/{index.ts,model/series-map.ts,model/queries.ts,model/coverage.ts,model/queries.test.ts,model/coverage.test.ts}`.
  - Что: `series-map.ts` импортирует `@ops/otel/series-map.json` (тип `SeriesMap`). `queries.ts` — функции `costQuery`, `toolLatencyQuery`, `toolLatencyByToolQuery`, `retriesQuery`, `ttftQuery`, `sessionsQuery`, `coverageQueries` ровно с шаблонами из `design.md`; имя метрики берётся только из каталога, `_bucket` дописывается для гистограмм; `null` возвращается для `absent-by-design`, для измерения без метки и для `toolLabel === null`. `coverage.ts`: `cellState(field, runtime, answer)` → `data | no-data | not-attributable | unavailable` (`not-attributable` — у серии нет метки рантайма). Любой запрос содержит только имена каталога; ни один не содержит `vector(0)` и `or on()`.
  - Приёмка: `npx vitest run web/src/entities/otel` — код 0 (владеющий тест: точные строки запросов на каталоге-фикстуре; **отрицательные**: `costQuery` всегда содержит `by (currency)`; ни в одной построенной строке нет `vector(0)` и `or on()`; `ttftQuery` при `absent-by-design` → `null`; `sessionsQuery(..,'runtime')` при `runtimeLabel === null` → `null`; каталог с лишним полем не пропускает имя вне каталога — тест собирает имена из всех запросов и проверяет `⊂ series-map`); `node scripts/check-fsd.mjs` — код 0.

- [x] 9. `entities/grafana-link`: ссылки Explore и дашборда токенов
  - _Type: backend_
  - _Requirements: 11.1, 11.2, 11.3_
  - _Tests: mvp_
  - Файлы: `web/src/entities/grafana-link/{index.ts,model/links.ts,model/useGrafanaBase.ts,model/links.test.ts}`.
  - Что: `exploreUrl`, `parseExploreUrl`, `tokensDashboardUrl`, `traceQlByTask`, `traceQlBySession` — сигнатуры из `design.md`; форма `<base>/explore?schemaVersion=1&panes=<URL-кодированный JSON>&orgId=1`; `useGrafanaBase()` загружает `otelConfig()` один раз и отдаёт `Ref<string | null>` (`null` — недоступна). Базовый URL в код не зашит.
  - Приёмка: `npx vitest run web/src/entities/grafana-link` — код 0 (**круговой разбор**: `parseExploreUrl(exploreUrl(...))` равен исходному объекту для PromQL и TraceQL с кавычками и фигурными скобками; `tokensDashboardUrl(base)` без `var-session_id`, а с id — с ним; **отрицательные**: id с `&`, `"` и пробелом кодируется и разбирается обратно; ошибка `otelConfig` → `useGrafanaBase` остаётся `null` и не бросает; многократные вызовы грузят конфиг один раз); `rg -n "127\.0\.0\.1:3000|127\.0\.0\.1:9090" web/src` — код 1.

- [x] 10. `entities/app-state` и `features/realtime`: стор `/api/state` и канал событий
  - _Type: backend_
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_
  - _Tests: mvp_
  - Файлы: `web/src/entities/app-state/{index.ts,model/store.ts,model/merge.ts,model/guards.ts,model/store.test.ts,model/merge.test.ts}`, `web/src/features/realtime/{index.ts,model/useRealtime.ts,model/useRealtime.test.ts}`.
  - Что: Pinia-стор: `data` (`shallowRef`, не мутируется), `loading`, `error`, `loadAll()`, `refreshSections(names)`, геттеры-защитники `asArray`, `asNumber`, `isVolatile` (строка `<volatile>` и `null` считаются отсутствием блока). `merge.ts`: вливание секций по пути (`summary.cost` заменяет только `summary.cost`, имя без точки — ключ верхнего уровня), `revision` обновляется, `generatedAt` не трогается. `useRealtime`: `openEventStream`; `invalidate` с `sections` → `refreshSections`, без — `loadAll`; `reload` → `forgetTags()` и `loadAll`; скрытая вкладка закрывает поток, возврат — открывает и перечитывает.
  - Приёмка: `npx vitest run web/src/entities/app-state web/src/features/realtime` — код 0 (**отрицательные**: частичный ответ `?sections=summary.cost` не стирает остальные блоки `summary`; payload, заранее `Object.freeze`-нутый рекурсивно, не вызывает исключений при загрузке и слиянии; блок `<volatile>` и отсутствующий блок дают пустое значение защитника, а не исключение; не-2xx сохраняет прежние данные и выставляет `error`; `invalidate` без `sections` вызывает полную загрузку; кадр `hello` не вызывает ничего; скрытая вкладка закрывает поток); `node scripts/check-fsd.mjs` — код 0.

  - _Отклонение (принято кондуктором 2026-11-25):_ команда приёмки записана как
    `npx vitest run web/src/...`, но `web/vitest.config.ts` задаёт `root: web` и алиас `@` —
    буквальная команда конфиг не подхватывает и на `master` тоже даёт «no tests». Каноническая
    команда: `npx vitest run --config web/vitest.config.ts src/entities/app-state
    src/features/realtime`; прогнана кондуктором — 32/32.

- [x] 11. `entities/money`: порт `finiteRub`, `reconciliationLine`, `providerBlockView`, `providerLineView`
  - _Type: backend_
  - _Requirements: 9.3, 9.4_
  - _Tests: mvp_
  - Файлы: `web/src/entities/money/{index.ts,lib/reconciliation.ts,lib/provider-spend.ts,lib/reconciliation.test.ts,lib/provider-spend.test.ts}`.
  - Что: чистый перенос функций с теми же именами и сигнатурами из `src/main.js` (`finiteRub`, `reconciliationLine`, `providerLineView`, `providerBlockView` и их приватных помощников `providerEntryLine`, `providerTotalLine`, `estimateView`, `rubles`, `providerName`, `utcDayKey`) без смены логики; зависимости — `t`, `format`. Тесты — перенос `tests/money-recon.test.mjs` (пять проверок, оба языка) и `tests/spend-providers.test.mjs` (восемь фикстур × два языка, знак зазора, устаревшая строка, оценка en/ru, нулевая/нулевая/отсутствующая/отрицательная оценка, пустые состояния, счёт «+N без дневной цифры») **с теми же ожидаемыми строками**; исходные `.mjs` остаются до задачи 23 и не меняются.
  - Приёмка: `npx vitest run web/src/entities/money` — код 0 (перенос полный, считается по отчёту Vitest, а не по `rg -c`: `rg -c` даёт число **строк на файл**, а не сумму утверждений, и вместе с определениями-помощниками врёт; по данным ревью в легаси это 1 `test(` + 6 `check(` в `money-recon`, 1 `check(` в `spend-providers` (проверки там идут циклом по фикстурам) и 3 `test(` + 12 `check(` в `efficiency-matrix`. Реальные счета, которые должны сохраниться: `money-recon` — 5 проверок, `spend-providers` — 8 фикстур × 2 языка плюс остальные группы; команда: `npx vitest run web/src/entities/money --reporter=json --outputFile=%TEMP%/money.json`, затем `node -e "const r=require(process.env.TEMP+'/money.json'); process.exit(r.numFailedTests===0 && r.numPassedTests>=5+8 ? 0 : 1)"` — код 0; **отрицательные**: `estimatedRub: null` не печатает ни одного голого `0`, `confirmedRub: '5'` печатает прочерк, нулевая/отрицательная оценка не добавляет строку); `node tests/money-recon.test.mjs` и `node tests/spend-providers.test.mjs` — код 0 (легаси не сломан); `node scripts/check-fsd.mjs` — код 0.

  - _Отклонение (принято кондуктором 2026-11-25):_ та же поправка команды приёмки: канон —
    `npx vitest run --config web/vitest.config.ts src/entities/money` (прогнано кондуктором:
    16/16). Первый заход гейт отклонил за `lib/i18n-harness.ts` и `lib/i18n-alias.ts`: модуль
    получал переводы из собственной заглушки, а не из `shared/i18n`; в текущей ветке заглушки
    удалены, прод читает `@/shared/i18n`, тесты регистрируют `legacy.en.json`/`legacy.ru.json`.

- [x] 12. Оболочка приложения: маршруты, раскладка, язык, баннеры, глобальные стили
  - _Type: ui_
  - _Requirements: 4.5, 9.7, 10.4, 12.1_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/app/{main.ts,App.vue,router.ts,legacy-hash.ts,providers.ts,i18n-register.ts}`, `web/src/app/styles/{tokens.css,base.css,tables.css}`, `web/src/features/lang-switch/{index.ts,LangSwitch.vue}`, `web/src/app/app.test.ts`.
  - Что: `router.ts` — `createWebHashHistory`, маршруты и вкладки из `import.meta.glob('../../pages/*/index.ts', { eager: true })` (`route` страницы — `{ path, name, order, labelKey }`); `legacy-hash.ts` нормализует `#tasks/<key>`, `#projects/<repo>`, `#projects/<repo>/spec/<name>`, `#session/<id>`, `#<view>` в `#/...` до установки роутера; неизвестный хэш → `overview`. `App.vue`: вкладки, `LangSwitch`, баннер ошибки загрузки (`app.loadError`), баннер сборки по `summary.build.status != 'ok'` («сборка устарела: `npm run build`» / «сборка не найдена», не блокирует страницы), строка предупреждений источников; `i18n-register.ts` собирает `web/src/**/i18n/{en,ru}.json` через `import.meta.glob`. Глобальные стили — только токены, базовая раскладка и таблицы из `styles.css` (стили страниц переносят задачи страниц в `<style scoped>`).
  - Приёмка: `npx vitest run web/src/app` — код 0 (**отрицательные**: хэш `#nonsense` → `overview`; `#tasks/demo-showcase%2F1.1` разбирается в ключ задачи; голденовый payload с блоками `<volatile>` не бросает; `summary.build.status = 'missing'` показывает баннер, а `ok` — нет; тест роутера подменяет `pages/*` синтетическими страницами и проверяет порядок вкладок по `order`); `npm run build` — код 0; `npm run typecheck` — код 0; `node scripts/check-fsd.mjs` — код 0.

- [x] 13. Виды «Стоимость» и «Задержка инструментов» (`otel-cost`, `otel-tool-latency`)
  - _Type: ui_
  - _Requirements: 7.1, 7.2, 7.3, 7.4, 8.1, 8.2_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/widgets/otel-cost/{index.ts,OtelCost.vue,model/to-option.ts,OtelCost.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/widgets/otel-tool-latency/{index.ts,OtelToolLatency.vue,model/to-option.ts,OtelToolLatency.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: виджет принимает `range: Ref<Range>` (контракт `useRangeQuery`), строит запрос из `entities/otel`, `option = computed` от данных, рисует через `BaseChart`. «Стоимость»: столбцы со стеком по значению `currency`, по серии на валюту, общей суммы нет, подпись «по данным продьюсера, не счёт» (en: «producer data, not an invoice»). «Задержка инструментов»: линии p50/p95/p99 и (если каталог знает метку инструмента) столбцы p95 по инструментам, до 10. Пустой ответ — текст «нет данных», сбой — «метрики недоступны»; `connectNulls: false`, нулей вместо пропусков нет.
  - Приёмка: `npx vitest run web/src/widgets/otel-cost web/src/widgets/otel-tool-latency` — код 0 (мок `shared/api` отдаёт матрицу с валютами `USD` и `RUB`: две серии в стеке, суммарной серии нет, подпись есть на обоих языках; **отрицательные**: пустой `result` → «нет данных» и нет значения `0` в данных графика; 502 → «метрики недоступны» и это другой текст; смена `range` → тот же экземпляр ECharts и ровно один дополнительный `setOption`; `toolLabel === null` → нет столбцов по инструментам, p50/p95/p99 есть); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 14. Виды «Ретраи», «TTFT», «Сессии» (`otel-retries`, `otel-ttft`, `otel-sessions`)
  - _Type: ui_
  - _Requirements: 7.1, 7.3, 8.3, 8.4, 8.5_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/widgets/otel-retries/{index.ts,OtelRetries.vue,OtelRetries.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/widgets/otel-ttft/{index.ts,OtelTtft.vue,OtelTtft.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/widgets/otel-sessions/{index.ts,OtelSessions.vue,model/to-option.ts,OtelSessions.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: «Ретраи» — `increase` по серии каталога; нет серии → «нет данных» с пояснением «серии пока нет» (не «ретраев не было»: отсутствие серии не доказывает отсутствие ретраев), не нулевая линия. «TTFT» — при `absent-by-design` показывает «продьюсер не отдаёт TTFT» с причиной из `note` каталога и **не выполняет запрос**; при `present` строит квантили по `ttftQuery`. «Сессии» — переключатель измерения `agent | model | runtime`; стек по значению метки; для `runtime` запрос строится по `spanCalls`; измерение без метки отключено с причиной.
  - Приёмка: `npx vitest run web/src/widgets/otel-retries web/src/widgets/otel-ttft web/src/widgets/otel-sessions` — код 0 (**отрицательные**: `retryCount` без точек → «нет данных» + «серии пока нет», нет `0` и нет текста «ретраев не было»; `ttft` с `absent-by-design` → `otelQueryRange` не вызван ни разу, текст причины виден; `ttft` с синтетической записью `present` → запрос вызван с `ttftQuery`; измерение `runtime` при `runtimeLabel === null` — `disabled` с причиной; переключение измерения — тот же экземпляр ECharts, один `setOption`); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 15. Вид «Покрытие» (`otel-coverage`): теплокарта «рантайм × поле»
  - _Type: ui_
  - _Requirements: 7.5, 8.6_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/widgets/otel-coverage/{index.ts,OtelCoverage.vue,model/grid.ts,OtelCoverage.test.ts,i18n/en.json,i18n/ru.json}` (при выполнении задачи модуль назывался `model/to-option.ts`; переименован в `model/grid.ts` правкой 29.11.2026).
  - Что: теплокарта ECharts, строки — рантаймы из каталога, столбцы — поля; три состояния ячейки — данные, «нет данных», «не определяется по рантайму» (серия без метки рантайма) — разные текст и стиль; точка данных существует только у ячейки с данными. Запросы — `coverageQueries` из `entities/otel` (мгновенные, `otelQuery`). Правка 29.11.2026, уже после закрытия задачи: теплокарта снята, поверхность одна — матрица; состояний четыре — `data`, `no-data`, `not-attributable`, `unavailable`; ячейка различается формой марки, а слова состояния печатаются один раз в легенде под матрицей (`model/grid.ts`, спека `redesign-observability`).
  - Приёмка: `npx vitest run web/src/widgets/otel-coverage` — код 0 (**отрицательные**: пустая ячейка читается «нет данных» и не равна `0` ни в тексте, ни в `option.series[0].data`; серия без метки рантайма читается «не определяется по рантайму» и отличается от пустой; 502 → все ячейки «метрики недоступны»; смена периода — тот же экземпляр, один `setOption`); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 16. `features/eval-run`: запуск, кадры `job`, резервный опрос, отмена
  - _Type: backend_
  - _Requirements: 9.5_
  - _Tests: mvp_
  - Файлы: `web/src/features/eval-run/{index.ts,model/useEvalRun.ts,model/useEvalRun.test.ts}`.
  - Что: `useEvalRun({ allowRun })`: `start(body)` — `POST /api/eval-run`; прогресс из `subscribeJobs` (не из другой фичи); если финальный кадр не пришёл за `JOB_FRAME_GRACE_MS = 10000` — опрос `GET /api/eval-job/<id>` (`cache: 'no-store'`) до терминального состояния; `cancel()` — `POST /api/eval-job/<id>/cancel`; `canRun` ложно при `allowRun === false`; запрос идёт только через `shared/api/http.ts`.
  - Приёмка: `npx vitest run web/src/features/eval-run` — код 0 (фейковые таймеры; **отрицательные**: `allowRun=false` → `start` не вызывает сеть и `canRun === false`; кадр `job` пришёл вовремя → опроса нет; кадр потерян → опрос ровно через 10 секунд; ответ 403 на `POST` → ошибка в состоянии, без зависшего «идёт»; отмена после терминального состояния не шлёт запрос); `node scripts/check-fsd.mjs` — код 0.

- [x] 17. Страница «Наблюдаемость»: шесть видов, период, одна карточка Grafana
  - _Type: ui_
  - _Requirements: 8.6, 11.1, 11.4_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/features/metric-range/{index.ts,MetricRange.vue,model/useMetricRange.ts,model/useMetricRange.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/observability/{index.ts,ObservabilityPage.vue,ObservabilityPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: `metric-range` — выбор периода `1h | 6h | 24h | 7d` (по умолчанию `6h`), шаг `max(15, ceil(range/240))` секунд, кнопка «Обновить», общий `Ref<Range>`. Страница `/observability` (`order` после `evals`) собирает панели, каждая из которых сама задаёт свой курируемый вопрос, и **одну** карточку Grafana — «Explore: Tempo» (`data-grafana-link="tempo"`, подпись: трасса — дерево спанов, а не ряд по времени). Карточек «токены по типам — Grafana» (`tokensDashboardUrl(base)`) и «Explore: Prometheus» и подписи о том, что произвольные запросы живут в Grafana, нет и быть SHALL не должно: токены по типам — панель `widgets/otel-tokens` (правка 29.11.2026, R11.4(а)). Нет `grafanaBase` → «Grafana недоступна», виджеты работают. **Поля произвольного PromQL на странице нет и быть SHALL NOT** (правка 29.11.2026, вторая редакция того же дня): консоль `widgets/otel-console`, поставленная первой редакцией, удалена вместе с каталогом `obs.console.*` и тестами — владелец сказал, что писать запросы руками ему не нужно, «это уже готовый дашборд». Серверный прокси `/api/otel/*` остаётся источником данных панелей.
  - Приёмка: `npx vitest run web/src/features/metric-range web/src/pages/observability` — код 0 (**отрицательные**: смена периода → каждый виджет делает ровно один новый запрос и один `setOption` на прежнем экземпляре; `otelConfig` падает → «Grafana недоступна», виджеты отрисованы; скрытая вкладка → автообновление остановлено; на странице нет ни одного `input`/`textarea`); `rg -n 'type="text"|<textarea|v-model.*promql|data-console-input' web/src/pages/observability web/src/widgets` — код 1; `rg -n 'otel-console|obs\.console' web/src` — код 1; `npm run build` — код 0; `node scripts/check-fsd.mjs` — код 0.

- [x] 18. Страницы «Агенты» и «Сессия»: вид «Сессии» и ссылки вместо снятых таблиц
  - _Type: ui_
  - _Requirements: 9.7, 10.1, 10.2, 10.3, 10.4, 11.1, 11.3_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/pages/agents/{index.ts,AgentsPage.vue,AgentsPage.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/session/{index.ts,SessionPage.vue,SessionPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: «Агенты» — вид `otel-sessions` (задача 14), блок ссылок в Grafana и явная плашка «Снято в этом выпуске»: KPI агентов по рубрике, матрица «агент × проект», классификация логов провайдера (ссылки на `docs/frontend.md` не нужны). «Сессия» — маршрут `/session/:id`: две ссылки — `tokensDashboardUrl(base, id)` и Explore по Tempo с `traceQlBySession(id)`. Из одиннадцати проверок `tests/efficiency-matrix.test.mjs` переносятся две (паритет словарей — задача 6, бейдж версии в подсказке тренда — задача 19); остальные девять снимаются вместе с видом.
  - Приёмка: `npx vitest run web/src/pages/agents web/src/pages/session` — код 0 (**отрицательные**: payload без `summary.agents`/`summary.efficiency`/`summary.logs`/`summary.sessions.detail` отрисовывается без ошибок; `grafanaBase === null` → «Grafana недоступна», страница живёт; в DOM нет таблицы KPI агентов); `rg -n "summary\.agents|summary\.efficiency|summary\.logs|sessions\.detail" web/src/pages/agents web/src/pages/session` — код 1; `node scripts/check-fsd.mjs` — код 0.

- [x] 19. Страница «Обзор»: графики расходов, активности, слитых/починок, нарушений, тренда эффективности
  - _Type: ui_
  - _Requirements: 9.1, 9.2, 9.7, 10.2, 3.5_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/widgets/overview-charts/{index.ts,SpendChart.vue,ActivityHeatmap.vue,MergedFixChart.vue,ViolationsChart.vue,EfficiencyTrend.vue,model/spend.ts,model/activity.ts,model/merged-fix.ts,model/violations.ts,model/efficiency-trend.ts,model/*.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/overview/{index.ts,OverviewPage.vue,OverviewPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: каждый график — `computed`-опция от среза стора, рисует `BaseChart`; источники — `summary.spend.days` (стек `rub/usdRub/creditsRub/subscriptionsRub`, неизмеренные дни — контурные), `summary.activity.year.days` (календарная теплокарта, переключатель траты/действия), `summary.weeks`/`summary.days` (слитые против починок), `summary.violations.byKind`, `summary.efficiency.trend` (отрезки `segments`; версия рубрики — бейдж у значения и в подсказке; разрыв `v1 → v2` только если `break` не `null`). Общий указатель по дням — `group`. KPI, вердикт и строки-итоги — как в легаси `renderOverview`. Отсутствующий блок (`efficiency`, `activity`) — пустое состояние графика, не исключение.
  - Приёмка: `npx vitest run web/src/widgets/overview-charts web/src/pages/overview` — код 0 (страница с `@golden/state.json`: ключевые числа голдена на экране; **отрицательные**: payload без `summary.efficiency` → график тренда в состоянии `empty`, остальные живы; `trend.break === null` → в опции нет линии разрыва; в подсказке тренда есть бейдж версии `v1` (перенос последней проверки `effmatrix`); патч секции `summary.spend` через стор → тот же экземпляр ECharts и один `setOption`); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 20. Страницы «Деньги» и «Проекты»
  - _Type: ui_
  - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.7, 4.5_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/widgets/money-charts/{index.ts,CostChart.vue,ProjectChart.vue,model/cost.ts,model/project.ts,model/*.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/money/{index.ts,MoneyPage.vue,MoneyPage.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/projects/{index.ts,ProjectsPage.vue,ProjectsPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: «Деньги» — `reconciliationLine`, `providerBlockView` (задача 11), KPI из `summary.cost`/`summary.credits`/`summary.overhead`, график стоимости по периодам (столбцы со стеком + линия «за слитое»), распределение по проектам, спеки, топ-10 оплаченных задач; «Проекты» — индекс и детали `#/projects/<repo>` и `#/projects/<repo>/spec/<name>`, график проекта. Все числа форматируются `entities/money` и `shared/lib/format`; `null` печатается прочерком.
  - Приёмка: `npx vitest run web/src/widgets/money-charts web/src/pages/money web/src/pages/projects` — код 0 (страницы с `@golden/state.json`; **отрицательные**: `summary.spend.providers = []` → «провайдер: не измерено», не нуль; `summary.cost` отсутствует → пустые состояния; глубокий маршрут `projects/demo-showcase/spec/demo-green` открывает карточку спеки, неизвестный репозиторий — пустое состояние; смена `summary.cost` через стор → тот же экземпляр, один `setOption`); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 21. Страница «Задачи»: таблица леджера и панель задачи
  - _Type: ui_
  - _Requirements: 4.6, 9.1, 9.6, 9.7_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/entities/task/{index.ts,model/rows.ts,model/rows.test.ts}`, `web/src/widgets/task-panel/{index.ts,TaskPanel.vue,TaskPanel.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/tasks/{index.ts,TasksPage.vue,TasksPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: `entities/task/rows.ts` считает производные поля легаси (`isPriced`, `specName`, `costGateRub`) как `computed` над неизменяемым `ledger[]`; таблица — те же колонки (`TASK_COLUMNS` легаси), фильтры, сортировка, плотность, выбор строки с глубокой ссылкой `#/tasks/<key>`; панель задачи показывает поля строки и ссылку «трейс задачи» — Explore по Tempo с `traceQlByTask(key)`; нет `grafanaBase` — ссылки нет, панель работает.
  - Приёмка: `npx vitest run web/src/entities/task web/src/widgets/task-panel web/src/pages/tasks` — код 0 (страница с `@golden/state.json`: шесть строк; **отрицательные**: глубоко замороженный payload не вызывает ошибок, а исходные строки `ledger[]` остаются без добавленных ключей; фильтр, которому не соответствует ни одна строка, → пустое состояние; ссылка трейса содержит `span.harness.task_key` и ключ строки; `grafanaBase === null` → ссылки нет); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 22. Страницы «Правила», «Evals», «Ревью»
  - _Type: ui_
  - _Requirements: 9.1, 9.5, 9.7_
  - _Tests: mvp_
  - Скиллы воркера (UI-задача): профиль, который репозиторий объявляет для `ui-polisher`, несёт свои обязательные скиллы; в брифе их не предписывать.
  - Файлы: `web/src/pages/rules/{index.ts,RulesPage.vue,RulesPage.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/evals/{index.ts,EvalsPage.vue,EvalsPage.test.ts,i18n/en.json,i18n/ru.json}`, `web/src/pages/review/{index.ts,ReviewPage.vue,ReviewPage.test.ts,i18n/en.json,i18n/ru.json}`.
  - Что: «Правила» — `rules[]`, `summary.violations.byRule[]`, последний `reviews[].decide[]`; «Evals» — `evals[]`, `orcaSpaces[]`, `evalTasks[]`, блок запуска на `useEvalRun` (задача 16), прогресс, отмена; «Ревью» — последний отчёт (`history`, `propose`, `decide`, `revert`, `regressions`, `markdown`) и сводка `summary.evals`/`workP90`/`fixShare`. Тексты и поля — как в легаси.
  - Приёмка: `npx vitest run web/src/pages/rules web/src/pages/evals web/src/pages/review` — код 0 (страницы с `@golden/state.json`: три правила, один прогон, один отчёт; **отрицательные**: `allowRun === false` → кнопки запуска нет; `evals = []` и `reviews = []` → пустые состояния; `orcaSpaces === '<volatile>'` → страница отрисована, список пуст); `node scripts/check-fsd.mjs` — код 0; `npm run typecheck` — код 0.

- [x] 23. Переключение: `index.html`, удаление легаси, статические маршруты
  - _Type: backend_
  - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7_
  - _Tests: mvp_
  - Файлы: `index.html`, `styles.css` (удаляется), `src/**` (удаляется), `tests/efficiency-matrix.test.mjs`, `tests/money-recon.test.mjs`, `tests/spend-providers.test.mjs` (удаляются), `scripts/i18n-export.mjs` (удаляется), `package.json`, `package-lock.json`, `harness/app/cli.py` (`STATIC_FILES`), `harness/app/server.py` (`ROUTES`), `tests/test_static_routes.py`.
  - Что: предусловия — (а) `npx vitest run web/src/entities/money web/tests/i18n-parity.test.ts` код 0, иначе задача не начинается и `tests/*.test.mjs` остаются; (б) границу ветки: `git ls-tree -r <основная> --name-only | rg "^web/"` — код 1 (в основной нет `web/`, Requirement 13.7), основная ветка влита в `frontend-vue`, `git status` чист; закрытие задачи — единственное слияние `frontend-vue` в основную. Проверка отсутствия `/app.css` → 503 теперь живёт в задаче 1; здесь `tests/test_static_routes.py` только расширяется. `index.html`: `<link rel="stylesheet" href="/app.css">`, `<div id="app">`, `<script src="/app.js">`; никаких `data-i18n` легаси-разметки. Удалить перечисленное; `esbuild` убрать из `devDependencies` и из lock-файла. `STATIC_FILES` и `ROUTES` теряют `/styles.css`. `status.py` не правится: ветка `src/` остаётся для контракта `--selftest`.
  - Приёмка: `py -3 tests/test_static_routes.py` — код 0 (**отрицательные**: `GET /styles.css` → 404; `/` отдаёт `index.html`, содержащий `/app.css` и не содержащий `styles.css`; `GET /app.css` при отсутствии файла по-прежнему 503 с `npm run build` — случай из задачи 1 остаётся зелёным); `Test-Path src, styles.css` — оба False; `npm run build` — код 0, затем `rg -c -e renderAgents -e initEffMatrix -e bindLogs -e renderSession dist/app.js` — код 1; `npm test`, `npm run typecheck`, `npm run check:fsd` — все код 0; `py -3 serve.py --selftest`, `py -3 tests/test_state_parity.py`, `py -3 tests/test_layering.py`, `py -3 tests/test_module_budget.py` — все код 0; если `scripts/otel-accept.py` есть в репозитории — `py -3 scripts/otel-accept.py --deletion-baseline ui` не завершается кодом 2.
  - _Отклонение (принято кондуктором 2026-11-26):_ две паритетные проверки с оракулом в удалённом легаси заменены самодостаточными владеющими тестами с записанными литералами — `web/src/shared/lib/format.test.ts` (двенадцать входов, строка на форматтер) и `web/src/shared/config/storage-keys.test.ts` (три ключа `localStorage` и чтение/запись под `harness.lang`).
    `tests/telemetry-links.test.mjs` удалён, а не переписан на бандл: встроенного `GRAFANA_BASE` в `dist/app.js` больше нет — адрес приходит клиенту из `GET /api/otel/config` (`useGrafanaBase`),
    `typeof`-защиту и формы ссылок держит `web/src/app/grafana-links.test.ts`, подстановку значения — `tests/test_build_vue.py`.

- [x] 24. Документация: `docs/frontend.md` и `README.md`
  - _Type: docs_
  - _Requirements: 14.1, 14.2, 14.3_
  - _Tests: no_
  - Файлы: `docs/frontend.md`, `README.md`.
  - Что: `docs/frontend.md` — структура FSD и карта слоёв, команды (`npm run build|watch|test|typecheck|check:fsd`), информер (источник, триггер, доказательство), правила «нет данных ≠ 0», прокси `/api/otel/*` и `PROMETHEUS_BASE`/`GRAFANA_BASE`, каталог серий и `otel-series-probe.py`; раздел «Что мы потеряли» — три пункта из 10.1–10.3; раздел «Стык с otel-metrics» — правки, которые вносит владелец в `otel-metrics`: задача 22 сокращается до одного дашборда `otel-tokens` (остальные шесть переехали сюда), R11.2 ждёт одно значение `uid` вместо семи, задача 11 меняет границу («UI» — теперь `web/`, `GRAFANA_BASE` принадлежит этой спеке и заведён задачей 4, задача 11 `otel-metrics` его переиспользует, а не заводит), разделы «Матрица: фактическая» и «Дашборды» документа `otel-stack.md` называются обещанными, пока их не напишет задача 19. `README.md`: команды без esbuild, девять разделов и ссылки на `src/main.js`/`styles.css` заменены актуальным списком страниц и путём `web/`.
  - Приёмка: `rg -c "Что мы потеряли" docs/frontend.md` и `rg -c "Стык с otel-metrics" docs/frontend.md` — оба код 0; `rg -n -e "esbuild" -e "styles.css" -e "src/main.js" README.md` — код 1; `rg -n "view-overview" README.md` — код 1 (старая фраза «six view sections» удалена).

## Notes

- Допущение владельцу: режим тестов `mvp` принят без вопроса (подчинённый запуск не может спросить); `_Tests:` в каждой задаче правится на `yes` или `no` без пересборки графа. Задача 24 — `no`: документы проверяются командой `rg`.
- Задачи `ui` идут профилем, который репозиторий объявляет для `ui-polisher` (`.kiro/agents/dispatch.json`; если файла нет — общее правило конвейера); в брифе скиллы не предписываются, отчёт начинается со строки, которую требует профиль.
- Контейнеры (`docker`) воркеры не останавливают, не удаляют и не перезапускают; приёмки, где нужна недоступность, — мёртвый порт.
- **База для задач 1–22 — интеграционная ветка `frontend-vue`, не основная** (Requirement 13.7, `design.md` D3): воркеры создаются от неё, ветки задач сливаются в неё, в основную до закрытия задачи 23 не сливается ничего; окно, в котором страница на этой ветке мертва, открывает первая сборка задачи 1. Это отступление от обычного порядка «слияние в основную»; его принимает конвейер, записав базу в диспатч.
- Задача 4 первой в волне T2 трогает `harness/app/cli.py` и `server.py`; задача 1 (T1) уже изменила `cli.py` — воркер берёт ветку после слияния T1.
- Стык с `otel-metrics`: до правки владельцем задачи 22 в `otel-metrics` её приёмка («7 файлов») не выполнима — шесть из семи дашбордов переехали сюда; перечень правок — `docs/frontend.md`, раздел «Стык с otel-metrics» (задача 24).
- Задача 23 необратима для `src/`; перед ней воркер убеждается, что `git status` чист и ветка перехода собрана с последней волны (T5 и T6 смержены).
