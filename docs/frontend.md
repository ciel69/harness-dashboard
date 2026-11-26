# Фронтенд: Vue 3, FSD и шесть видов OTel

Статус: описание нового клиента `web/` (спека `frontend-vue`, задача 24), 26.11.2026. Документ
описывает устройство клиента, его команды и правила, которые нельзя нарушать незаметно; денежные
правила остаются в [`money-rules.md`](money-rules.md), стек и серии — в [`otel-stack.md`](otel-stack.md).

Клиент — Vue 3 + TypeScript + Vite по архитектуре FSD, графики — ECharts; сервер (`serve.py`) не
меняется, кроме отдачи `dist/app.css` и прокси `/api/otel/*`. Продуктовые экраны читают `/api/state`
с прежним контрактом, шесть обзорных видов OTel читают Prometheus через прокси бэкенда.

---

## 1. Структура FSD и карта слоёв

Слои идут снизу вверх: `shared < entities < features < widgets < pages < app`. Файл слоя может
импортировать только слои **ниже** себя; импорт вверх — нарушение. Слайс — каталог внутри слоя
(`entities/otel`); снаружи слайса импортируется только его публичный API — `index.ts`, а не глубокий
путь. У `app` и `shared` слайсов нет, у них есть сегменты (`shared/api`, `shared/lib`).

| Слой | Каталог | Слайсы на диске | Ответственность |
|---|---|---|---|
| `app` | `web/src/app` | — (сегменты: `styles/`, `*.ts`) | вход `main.ts`, роутер, провайдеры, регистрация i18n, оболочка `App.vue`, нормализация старых хэшей (`legacy-hash.ts`) |
| `pages` | `web/src/pages` | `overview`, `tasks`, `money`, `projects`, `agents`, `rules`, `evals`, `review`, `session`, `observability` | по странице на маршрут; каждая публикует `route = {path, name, order, labelKey}` и компонент |
| `widgets` | `web/src/widgets` | `otel-cost`, `otel-tool-latency`, `otel-retries`, `otel-ttft`, `otel-sessions`, `otel-coverage`, `overview-charts`, `money-charts`, `task-panel` | составные блоки страницы: шесть видов OTel, графики Overview и Money, панель задачи |
| `features` | `web/src/features` | `realtime`, `eval-run`, `lang-switch`, `metric-range` | действия пользователя: поток событий, запуск eval, переключение языка, выбор периода |
| `entities` | `web/src/entities` | `app-state`, `otel`, `grafana-link`, `money`, `task` | модель данных и её производные: состояние `/api/state`, каталог серий и построители запросов, ссылки Grafana/Explore, деньги, строки задачи |
| `shared` | `web/src/shared` | сегменты: `api`, `ui/chart`, `ui`, `lib`, `i18n`, `config` | единственные места для `fetch`/`EventSource` (`shared/api`) и `echarts` (`shared/ui/chart`); формат чисел, опрос, `t()`, ключи `localStorage` |

Алиасы: `@/` → `web/src/`, `@golden` → каталог голдена `tests/fixtures/golden/`, `@ops` →
`ops/`. Роутер не перечисляет страницы по именам: `app/router.ts` собирает их через
`import.meta.glob('../../pages/*/index.ts', { eager: true })`, поэтому новая страница — это новый
каталог `pages/<name>` с `index.ts`, и ни один файл выше `pages/` не правится. Вкладки сортируются по
`order`; старые хэши без слэша (`#tasks/<key>`, `#projects/<repo>`) нормализуются в `#/...` до
установки роутера, то есть работают.

Правила проверяет машина — `scripts/check-fsd.mjs` (по умолчанию корень `web/src`):

1. в корне `web/src` только `app`, `pages`, `widgets`, `features`, `entities`, `shared` и
   `vite-env.d.ts`;
2. импорт только вниз по порядку слоёв;
3. нет импорта другого слайса того же слоя;
4. извне слайса — только публичный API (`<layer>/<slice>` или его `index.ts`);
5. `echarts`/`echarts/*` — только в `shared/ui/chart/`, `fetch(` и `new EventSource(` — только в
   `shared/api/`;
6. подстроки `createElementNS`, `svgEl`, `document.write` запрещены везде (рукописного SVG нет).

Вывод — строка `<файл>:<строка> <правило>` на нарушение. Коды: **0** дерево чисто, **1** есть
нарушения, **2** неверные аргументы или нет корня.

## 2. Команды

| Команда | Что делает | Что проверяет |
|---|---|---|
| `npm install` | ставит зависимости из `package.json` (`vue`, `vue-router`, `pinia`, `echarts` — в `dependencies`, всё остальное в `devDependencies`) | — |
| `npm run build` | `node scripts/build.mjs`: собирает `web/src/app/main.ts` в `dist/app.js` (IIFE), `dist/app.css` и `dist/app.js.map`, пишет `dist/build.json` (`builtAt`, `entry`, `bundler`, `files[]`) | код 2 без `node_modules` (с сообщением `npm install`), код 1 при падении сборки; прежний манифест тогда не трогается |
| `npm run watch` | то же в режиме наблюдения: пересборка и перезапись `dist/build.json` после каждой удачной сборки | — |
| `npm test` | `vitest run --config web/vitest.config.ts` (jsdom) | `web/**/*.test.ts` |
| `npm run typecheck` | `vue-tsc --noEmit -p web/tsconfig.json` | типы, код 0 |
| `npm run check:fsd` | `node scripts/check-fsd.mjs` | правила раздела 1, коды 0/1/2 |

Сборка — обёртка над Vite JS API: `.vue` компилирует официальный `@vitejs/plugin-vue`, поэтому
`esbuild` в проекте не используется. `dist/` не коммитится. Сервер отдаёт `/app.js` и `/app.css` из
`dist/`; если файла нет, **соответствующий** маршрут отвечает 503 с командой `npm run build`, а
страница показывает баннер. `dist/build.json` — контракт для `harness.views.status.build_status()`:
пока `entry` лежит под `web/src/`, устаревание судится только по файлам из `files[]` (размер или
`mtime` новее записанного), без обхода каталога, поэтому `*.d.ts`, `*.test.ts` и файлы вне графа
сборки не делают сборку устаревшей.

## 3. Информер

**Информер** — график, который реагирует на изменение данных: опция графика — `computed` от
реактивного источника, а обновление идёт через `setOption` на **том же** экземпляре ECharts, без
пересоздания. Единственный путь к ECharts — `shared/ui/chart/BaseChart.vue` (и `echarts-setup.ts`,
подключающий только нужные модули через `echarts/core`, рендерер SVG); виджеты передают ему только
`option`.

- **Источник.** Два: ответ прокси `/api/otel/*` через композабл `useRangeQuery` (состояния
  `loading | ok | empty | unavailable`) либо срез Pinia-стора, наполненного `/api/state`.
- **Триггер.** Смена периода, шага или измерения; таймер 30 секунд (`intervalMs`, пауза, пока
  вкладка скрыта — `document.visibilityState !== 'visible'`); кадр `invalidate` из `/api/events`
  (для стора); ручное «Обновить» — `refresh()`.
- **Результат.** `option = computed(() => toOption(data))`; `BaseChart` следит за ссылкой `option` и
  зовёт `instance.setOption(option, { notMerge: false, replaceMerge: ['series'] })` ровно один раз на
  изменение и ни разу при той же ссылке. Набор серий, уменьшившийся между обновлениями,
  удаляется (`replaceMerge`), а не остаётся прежним.
- **Доказательство.** Тест `shared/ui/chart/BaseChart.test.ts`: `echarts.getInstanceByDom(el)`
  возвращает **тот же** объект после смены данных; счётчик `setOption` растёт ровно на 1; при той же
  ссылке `option` — на 0; `dispose` не вызван; исчезнувшая серия в `getOption().series` отсутствует;
  `dispose` при размонтировании вызван ровно один раз; `group` у двух графиков даёт общий
  `echarts.connect`. Это и есть отрицательная половина: информер обязан не пересоздавать экземпляр.

Шаг запросов: `step = max(15, ceil(range/240))` секунд (скрейп Prometheus — 15 s), окно `rate` —
5 минут, периоды `1h | 6h | 24h | 7d`, по умолчанию `6h`.

## 4. «Нет данных» не равно нулю

Правило сквозное: и в OTel-видах, и в продуктовых экранах отсутствие данных — это отсутствие данных,
а не измеренный ноль.

- Пустой ответ Prometheus — состояние `empty` и текст «нет данных» / «no data»; число `0` не
  появляется ни в тексте, ни в данных серии. Отдельное состояние — `unavailable` («метрики
  недоступны»): прокси ответил 502/504, произошла сетевая ошибка или тело пришло со `status: error`.
  `empty` и `unavailable` не сливаются: «стек молчит» и «данных нет» — разные утверждения.
- В запросах нет `vector(0)` и `or on()`; пропущенные точки остаются `null` (`connectNulls: false`),
  поэтому линия рвётся, а не падает в ноль.
- Стоимость делится по метке `currency`, суммы разных валют не складываются, подпись — «по данным
  продьюсера, не счёт» / «producer data, not an invoice».
- Ячейка покрытия «рантайм × поле» имеет четыре состояния: `data` (есть точки), `no-data` («нет
  данных»), `not-attributable` («не определяется по рантайму» — у серии нет метки рантайма) и
  `unavailable`; первые три — разные, и только `data` получает значение в теплокарте.
- В продуктовых экранах тот же закон: `null` из `/api/state` рисуется прочерком `—` или пустым
  состоянием, но не `0`; страница переживает блок, заменённый строкой `<volatile>` (как в голдене),
  без `NaN`, `Invalid Date` и `undefined`.

## 5. Прокси `/api/otel/*` и базовые адреса

Браузер не ходит в Prometheus, Tempo и Grafana напрямую: адреса живут в конфигурации сервера, а
страница обращается к одному префиксу `/api/otel/*`.

- `harness/config.py` держит три адреса: `PROMETHEUS_BASE` (по умолчанию `http://127.0.0.1:9090`),
  `TEMPO_BASE` (`http://127.0.0.1:3200`) и `GRAFANA_BASE` (`http://127.0.0.1:3300` — не 3000: порт
  3000 на этой машине занят другим проектом). Каждый переопределяется переменной окружения того же
  имени (`PROMETHEUS_BASE`, `TEMPO_BASE`, `GRAFANA_BASE`), а первые два — ещё и ключами
  `--prometheus-url` / `--tempo-url` на один процесс. `GRAFANA_BASE` ровно одно присваивание в
  `config.py`: константу заводит эта спека, `otel-metrics` её переиспользует.
- Клиент зовёт три фиксированных маршрута: `GET /api/otel/query` (обязательный `query` ≤ 4096
  символов, необязательный `time`), `GET /api/otel/query_range` (`query`, `start`, `end`, `step`;
  числа, `step ≥ 1`, `end ≥ start`, точек не больше 11000) и `GET /api/otel/config` →
  `{"grafanaBase": ...}` без `PROMETHEUS_BASE`. Плохие параметры — 400 с телом
  `{"error": <причина>, "kind": "otel"}`; URL к Prometheus строится заново из `PROMETHEUS_BASE` и
  белого списка параметров, исходная query-строка, заголовки и неизвестные параметры (`match[]`,
  `timeout`, `lookback_delta`) не пересылаются; ответ и статус Prometheus (включая 400 с текстом
  ошибки PromQL) возвращаются как есть. Недоступен — 502 `prometheus-unreachable`, не уложился в
  общий бюджет 10 секунд — 504 `prometheus-timeout`. При любой ошибке прокси `GET /api/state`
  остаётся 200.
- Сервер в этой ветке отвечает и старым префиксом `/api/otel/<upstream>/<rest>`
  (`prometheus`, `tempo`, `grafana`): первый сегмент выбирает апстрим, остальное — его собственный
  путь и query. Ошибки: 502 `upstream_unreachable`, 504 `upstream_timeout` (общий бюджет обмена, а не
  таймаут сокета), 404 `unknown_upstream`, 400 `bad_path` (сегмент `..`), 405 `method_not_allowed`
  (проксируются только `GET` и `HEAD`); тело ошибки — JSON с `error` и `kind: "upstream"`. Три
  фиксированных маршрута выше — контракт Requirement 5 спеки; пока их не отдаёт обработчик, виды
  OTel получат 404, и это граница, а не пустой ответ.

## 6. Каталог серий и `otel-series-probe.py`

`ops/otel/series-map.json` — единственное место, откуда запрос в `web/src` берёт имя метрики; имя,
которого нет в каталоге, — дефект, который обязан падать проверкой, а не молчать видом.

Поля каталога — шесть: `cost`, `toolDuration`, `sessionCount`, `retryCount`, `spanCalls`, `ttft`.
У каждого: `name`, `type` (`counter` | `histogram` | `gauge`), `labels[]` (измеренные метки),
`runtimeLabel` (метка рантайма или `null`), при необходимости `toolLabel`, `note` и `state`:

| `state` | Значение |
|---|---|
| `present` | серия есть в Prometheus; `--live` обязан её найти, отсутствие — код 1 |
| `absent-until-event` | счётчик зарегистрирован, точек нет до события (ретрая); отсутствие точек — код 0 |
| `absent-by-design` | продьюсер этого не шлёт (`name: null`); запрос не строится, сеть не трогается |

Имя гистограммы хранится **без** суффикса (`claude_code_tool_duration_milliseconds`), запросы
дописывают `_bucket`/`_sum`/`_count`. `labels` и `runtimeLabel` заполняет только измерение.

`scripts/otel-series-probe.py` (без сторонних импортов):

| Режим | Что делает | Коды |
|---|---|---|
| `--check` | статически, без сети: каждое непустое имя каталога обязано встречаться в `docs/otel-stack.md` (раздел «Имена, которые плагин реально шлёт», шаблон `_*` покрывает суффикс гистограммы), в `ops/otel/predicates.json` или в списке spanmetrics-коннектора | 0 — согласие, 1 — имя нигде не встречается |
| `--live` | спрашивает Prometheus `GET /api/v1/label/__name__/values` один раз и `GET /api/v1/labels?match[]=<name>` на серию; `present`, которой нет, — код 1; `absent-until-event` без точек — код 0; `absent-by-design` в сеть не ходит | 0/1, 2 — Prometheus недоступен (только здесь) |
| `--live --write` | дописывает измеренные `labels` и `runtimeLabel`, поднимает `measuredAt`; `state` не меняет никогда — проба записывает увиденное, а не заявленное | как `--live` |

Виджет строит запрос только по именам каталога: имя метрики в построенной строке запроса — имя из
`series-map.json` (проверка по строкам запросов, не по исходникам), поэтому опечатка в имени
всплывает в `--check`, а не в тишине графика.
