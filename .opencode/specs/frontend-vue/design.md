# Design

## Overview

Новый клиент живёт рядом с легаси в `web/` (Vue 3 + TypeScript + Vite + Pinia + Vue Router в режиме хэша + ECharts) и заменяет `src/` одним переключением в конце (Requirement 13). Ключевое архитектурное решение: **продуктовые экраны читают `/api/state`, шесть обзорных видов OTel читают Prometheus через новый read-only прокси бэкенда `/api/otel/*`**; каждый график — один компонент `BaseChart`, опция которого есть `computed` от реактивных данных.

### Решения (явные, не по умолчанию)

**D1. Сборщик: Vite вместо esbuild.** Одна строка причины: `.vue`-файлам нужен официальный компилятор SFC (`@vitejs/plugin-vue`), Vitest делит с Vite один конфиг, а у esbuild нет поддерживаемого плагина SFC; цена — `scripts/build.mjs` остаётся командой и обёрткой над Vite JS API, а контракт `dist/app.js` + `dist/build.json` сохраняется, поэтому `serve.py` меняется только добавлением `/app.css`, а `status.py` — только выбором режима по `entry` (читает он лишь `builtAt`, `entry`, `files[].path|size|mtimeMs`; ключ `esbuild` не читает никто); `static.py` — проверкой 503 на весь бандл (`/app.js` и `/app.css`), сейчас она есть только у `/app.js`. Для `entry` под `web/src/` статус судит только по перечисленным в манифесте файлам, без обхода каталога: манифест хранит модули графа сборки, а `vite-env.d.ts`, `*.test.ts` и файлы вне графа в него не попадают, так что обход давал бы `stale` сразу после каждой сборки. `tests/test_state_parity.py` сборки не касается: он не импортирует `src/` и маскирует `summary.build`; пинят формат только строки `build-status` в `--selftest`, которые остаются прежними.

**D2. Источник данных графиков.** Продуктовые графики (расходы по дням, активность, слитые/починки, нарушения, тренд эффективности, стоимость по периодам) читают `/api/state`: он уже несёт эти числа (`summary.spend`, `summary.activity`, `summary.days/weeks`, `summary.violations`, `summary.efficiency.trend`, `summary.cost`). **Шесть видов OTel — через бэкенд-прокси `/api/otel/*` в Prometheus**, потому что `/api/state` не несёт ни одного из нужных чисел: (а) стоимость продьюсера с разрезом по `currency` (в `/api/state` — рубли из леджера, другая величина); (б) процентили задержки инструментов (есть только p90 минут по задачам `summary.workP90` и `duration_ms` по ходам внутри `sessions.detail`, который удаляет задача 18); (в) `retry.count` провайдера (есть только счётчик строк логов `summary.logs.retries`, не серия продьюсера); (г) TTFT (в payload только состояние `not-captured`/`not-runtime`, числа нет; у продьюсера серии нет); (д) сессии по `agent/runtime/model` (в payload — по origin/repo); (е) покрытие «рантайм × поле». Браузер напрямую в Prometheus не ходит: прокси даёт базовый URL в конфигурации, белый список двух методов, единый формат ошибок и тестируемость на заглушке; прямой путь потребовал бы зашить `127.0.0.1:9090` в JS (запрещено 5.6).

**D3. Путь миграции: интеграционная ветка, окно поломки закрыто границей ветки.** Задачи 1–22 сливаются **только в интеграционную ветку `frontend-vue`** (создаётся от основной до задачи 1); в основную она вливается один раз, закрытием задачи 23, и до того каталога `web/` в основной ветке нет (проверка — Requirement 13.7). Окно поломки открывается **первой сборкой задачи 1 внутри ветки**: `scripts/build.mjs` там собирает уже новый вход, Vite перезаписывает `dist/app.js` и `dist/build.json`, а `index.html` (`<script src="/app.js">`) остаётся легаси-разметкой без `#app` — страница на этой ветке мертва до задачи 23, и собрать легаси на ней второй раз нельзя (вторую сборку esbuild можно сделать вручную `npx esbuild` — зависимость остаётся до задачи 23, — но Orca и `build_status()` её не ведут). Это принятая цена и она нигде, кроме ветки `frontend-vue`, не действует: в основной ветке `node scripts/build.mjs` по-прежнему собирает дерево `src/` через esbuild (его требует приёмка задачи 11 `otel-metrics`), `dist/` в `.gitignore`, а каждая рабочая копия имеет свой `dist/`. Правки основной ветки за время работы (в первую очередь задачи 11 и 18 `otel-metrics` над `src/`) вливаются в `frontend-vue` перед задачей 23; конфликты по уже удалённым легаси-файлам разрешаются удалением. Зафиксированная альтернатива: `build.mjs --legacy` с отдельным `outDir` — отвергнута, потому что вынуждает держать два манифеста и два вердикта `build_status()` на одном пути `dist/`. Замены снятых видов: `views/agents.js` → страница «Агенты» (вид «Сессии» + блок ссылок); `views/effmatrix.js` → нет замены (потеря 11.3a), перенесены две проверки (паритет словарей, бейдж версии в подсказке тренда); `views/logs.js` → нет замены (потеря 11.3c); `views/session.js` → маршрут `#session/<id>` с двумя ссылками (Grafana `otel-tokens`, Tempo Explore). Состав: страницы Overview, Tasks, Money, Projects, Rules, Evals, Review переносятся с тем же поведением.

**D4. Что значит «информер» здесь.** Источник данных — либо ответ прокси `/api/otel/*` (композабл `useRangeQuery`, состояние `loading|ok|empty|unavailable`), либо срез Pinia-стора `/api/state`. Триггеры обновления: смена периода/шага/измерения, таймер 30 секунд (пауза на скрытой вкладке), кадр `invalidate` из `/api/events` (для стора), ручное «Обновить». Результат: `option = computed(() => toOption(data))`, `BaseChart` следит за `option` и зовёт `setOption` на том же экземпляре. Доказательство — тест `BaseChart.test.ts`: идентичность экземпляра (`echarts.getInstanceByDom`), счётчик `setOption` растёт ровно на 1 при смене данных и на 0 при том же `option`, `dispose` не вызван, исчезнувшая серия удалена.

### Что блокирует чистый дизайн (сказано вслух, не обойдено)

- Разделов «Матрица: фактическая» и «Дашборды» в `docs/otel-stack.md` **нет** (их обещает `otel-metrics`, задачи 5 и 19/22); на диске лежит один дашборд `tokens-by-type.json`. Имена серий взяты из раздела «Имена, которые плагин реально шлёт» и из `ops/otel/predicates.json`.
- **Метка рантайма на точках метрик не измерена**: у точки токенов измерены метки `agent, model, session_id, type, project_id, job`, `harness_runtime` измерена только у серий spanmetrics (`traces_span_metrics_calls_total{harness_runtime, harness_link_kind}`). Поэтому вид «Покрытие» опирается на каталог (`runtimeLabel`), который снимает задача 2; ячейка серии без метки рантайма — «не определяется по рантайму».
- TTFT: продьюсер серии не шлёт (документ: «TTFT отсутствует»). Вид TTFT честно пуст в состоянии `absent-by-design`; код пути `present` покрыт тестом на синтетической записи каталога.
- `retry.count`: серии нет, пока не было ретрая; вид показывает «нет данных».
- Задача 18 `otel-metrics` может изменить `summary.efficiency`/`summary.agents`; тренд Overview читает их как необязательные.
- Задача 11 `otel-metrics` правит те же `src/main.js`, `index.html`, `styles.css`, `src/i18n.js`: если она пройдёт раньше, её удаления просто унаследует переход (задача 23); если позже — её Файлы к тому времени не существуют и она закрывается удалением по `--deletion-proof`. Константа `GRAFANA_BASE` в `harness/config.py` принадлежит этой спеке (задача 4: имя, умолчание `http://127.0.0.1:3000`, переопределение `HARNESS_GRAFANA_BASE`); задача 11 `otel-metrics` требует то же имя и **переиспользует** константу, а не заводит вторую; если та задача попала в основную ветку раньше, задача 4 берёт готовое определение и добавляет только `PROMETHEUS_BASE`. Тест `test_otel_handler.py` проверяет, что в `harness/config.py` ровно одно присваивание `GRAFANA_BASE`.

## Architecture

```
web/
  vite.config.ts           # @ -> web/src, @golden, @ops алиасы; IIFE; имена app.js/app.css
  vitest.config.ts         # jsdom; web/**/*.test.ts
  tsconfig.json
  src/
    app/                   # main.ts, router, провайдеры, регистрация i18n (import.meta.glob), layout
    pages/                 # overview tasks money agents projects rules evals review session observability
    widgets/               # otel-cost otel-tool-latency otel-retries otel-ttft otel-sessions otel-coverage
                           # overview-charts money-charts task-panel
    features/              # realtime eval-run lang-switch metric-range
    entities/              # app-state otel grafana-link money task
    shared/
      api/                 # http.ts, state-client.ts, otel-client.ts, events.ts  (единственное место fetch/EventSource)
      ui/chart/            # BaseChart.vue, echarts-setup.ts, EmptyState.vue (единственное место echarts)
      ui/                  # Kpi, Chip, Table ...
      lib/                 # format.ts, usePolling.ts, useRangeQuery.ts
      i18n/                # t.ts, registry.ts, legacy.en.json, legacy.ru.json
      config/              # storage-keys.ts
  tests/
    check-fsd.test.ts
    i18n-parity.test.ts
    fixtures/fsd-*/        # деревья-нарушители для проверки правил
harness/app/handlers/otel.py      # прокси (Requirement 5)
ops/otel/series-map.json          # каталог серий (Requirement 6)
scripts/build.mjs                 # обёртка над Vite
scripts/check-fsd.mjs             # проверка слоёв
scripts/otel-series-probe.py      # измерение и сверка каталога
```

Каждый слайс `pages/<name>` публикует в `index.ts` `route` (`{ path, name, order, labelKey }`) и компонент страницы; `app/router.ts` собирает маршруты и вкладки через `import.meta.glob('../../pages/*/index.ts', { eager: true })`, поэтому добавление страницы не правит общий файл. Старые хэши без слэша (`#tasks/<key>`) нормализуются в `#/tasks/<key>` до установки роутера.

Порядок слоёв снизу вверх: `shared < entities < features < widgets < pages < app`. Слайсы изолированы внутри слоя; общий для двух страниц код живёт в `entities` (слайс-владелец) или `shared`. Страницы регистрируются в роутере через публичный API `pages/<name>`; сообщения i18n слайсов лежат в `<slice>/i18n/{en,ru}.json`, их собирает слой `app` через `import.meta.glob` и передаёт в `shared/i18n` (`registerMessages`), поэтому `shared` не импортирует вверх; словарь легаси лежит в `shared/i18n/legacy.{en,ru}.json` только для чтения.

## Components and Interfaces

Типизированные границы (сигнатуры — контракт задач):

```ts
// shared/ui/chart/BaseChart.vue
interface BaseChartProps {
  option: EChartsOption | null;              // null -> блок состояния, график не создаётся
  state?: 'ok' | 'empty' | 'unavailable' | 'loading';
  emptyText?: string; unavailableText?: string;
  group?: string;                            // echarts.connect
  size?: { width: number; height: number };  // только для тестов; в бою autoresize
  updateOptions?: SetOptionOpts;             // по умолчанию { notMerge: false, replaceMerge: ['series'] }
}
// единственный экземпляр на компонент; expose: getInstance(): ECharts

// shared/api
export interface ApiAnswer<T> { status: number; etag: string | null; json: T | null }
export function fetchState(query?: string, options?: RequestInit): Promise<ApiAnswer<StatePayload>>;
export function forgetTags(): void;
export function openEventStream(onFrame: (f: EventFrame) => void): () => void;   // возвращает close; кадры `job` ещё и рассылаются подписчикам subscribeJobs
export function subscribeJobs(cb: (payload: unknown) => void): () => void;      // фичи eval-run и realtime не импортируют друг друга, стык — здесь
export type EventFrame =
  | { type: 'hello' | 'ping' }
  | { type: 'invalidate'; payload?: { sections?: string[] } }
  | { type: 'reload' }
  | { type: 'job'; payload: unknown };

export interface OtelQueryResult { status: 'success' | 'error'; data?: { resultType: 'vector' | 'matrix'; result: PromSeries[] }; error?: string }
export interface PromSeries { metric: Record<string, string>; value?: [number, string]; values?: [number, string][] }
export function otelQuery(expr: string, time?: number): Promise<OtelQueryResult>;
export function otelQueryRange(expr: string, r: { start: number; end: number; step: number }): Promise<OtelQueryResult>;
export function otelConfig(): Promise<{ grafanaBase: string }>;

// shared/lib
export type QueryState = 'loading' | 'ok' | 'empty' | 'unavailable';
export function useRangeQuery<T>(
  run: (r: Range) => Promise<OtelQueryResult>,
  opts: { range: Ref<Range>; intervalMs?: number /* 30000 */ }
): { state: Ref<QueryState>; data: Ref<T | null>; error: Ref<string | null>; refresh(): void };
// 'empty' <=> status success и result.length === 0; 'unavailable' <=> HTTP 502/504 либо сетевая ошибка либо status error

// entities/otel
export interface SeriesEntry {
  name: string; type: 'counter' | 'histogram' | 'gauge';
  labels: string[]; runtimeLabel: string | null; toolLabel?: string | null;
  state: 'present' | 'absent-by-design' | 'absent-until-event'; note?: string;
}
export type SeriesKey = 'cost' | 'toolDuration' | 'sessionCount' | 'retryCount' | 'spanCalls' | 'ttft';
export interface SeriesMap { measuredAt: string; runtimes: string[]; series: Record<SeriesKey, SeriesEntry> }

export function costQuery(map: SeriesMap, stepSec: number): string;
//   `sum by (currency) (increase(${name}[${stepSec}s]))`
export function toolLatencyQuery(map: SeriesMap, q: 0.5 | 0.95 | 0.99): string;
//   `histogram_quantile(${q}, sum by (le) (rate(${name_bucket}[5m])))`
export function toolLatencyByToolQuery(map: SeriesMap, rangeSec: number): string | null;   // null без toolLabel
//   `topk(10, histogram_quantile(0.95, sum by (le, ${toolLabel}) (rate(${name_bucket}[${rangeSec}s]))))`
export function retriesQuery(map: SeriesMap, stepSec: number): string;
//   `sum(increase(${name}[${stepSec}s]))`
export function ttftQuery(map: SeriesMap, q: number): string | null;   // null при absent-by-design
export function sessionsQuery(map: SeriesMap, dim: 'agent' | 'model' | 'runtime', stepSec: number): string | null;
//   agent|model: `sum by (${label}) (increase(${sessionCount.name}[${stepSec}s]))`
//   runtime:     `sum by (${spanCalls.runtimeLabel}) (increase(${spanCalls.name}{gen_ai_operation_name="invoke_agent"}[${stepSec}s]))`
export function coverageQueries(map: SeriesMap): { field: string; runtime: string; expr: string | null }[];
//   expr: `count by (${runtimeLabel}) (${name})`; null, если runtimeLabel === null (не определяется по рантайму)

// entities/grafana-link
export function exploreUrl(base: string, p: { datasource: 'prom' | 'tempo'; expr: string; from?: string; to?: string }): string;
export function parseExploreUrl(url: string): { datasource: string; expr: string; from: string; to: string };
export function tokensDashboardUrl(base: string, sessionId?: string): string;   // `${base}/d/otel-tokens`, `?var-session_id=...` только при непустом id
export const traceQlByTask = (key: string) => `{ span.harness.task_key = "${key}" }`;
export const traceQlBySession = (id: string) => `{ span.session_id = "${id}" }`;
```

Шаг запросов: `step = max(15, ceil(range/240))` секунд (интервал скрейпа Prometheus — 15 s); окно `rate` 5 минут; периоды `1h | 6h | 24h | 7d`, по умолчанию `6h`.

Бэкенд (`harness/app/handlers/otel.py`, контракт модуля как у остальных обработчиков):

```python
ROUTES_OWNED = ("/api/otel/query", "/api/otel/query_range", "/api/otel/config")
def handles(route): ...                 # route.startswith("/api/otel/")  -> 404 для неизвестного пути
def handle(request, ctx, path): ...     # path = сырой self.path (нужна query-строка)
# ctx.prometheus_base, ctx.grafana_base — новые поля ServerContext, заполняются в cli.py из harness.config
# исходящий вызов: только GET, URL строится заново из prometheus_base и белого списка query/time/start/end/step (исходная query-строка и заголовки не пересылаются).
# ctx.otel_timeout — общий бюджет обмена, а не таймаут сокета: urlopen(timeout=...) ограничивает каждую
# сокетную операцию отдельно, и медленный ответ по кусочкам не ограничил бы — тело читается кусками
# с проверкой дедлайна time.monotonic() + otel_timeout, превышение -> 504.
```

## Data Models

`ops/otel/series-map.json` (начальное содержимое известно из документа; метки и `runtimeLabel` дополняет измерение задачи 2):

```json
{
  "measuredAt": "<ISO>",
  "runtimes": ["opencode", "claude-code", "codex", "kiro-cli", "kiro-ide", "hermes"],
  "series": {
    "cost":         { "name": "claude_code_cost_usage_USD_total", "type": "counter", "labels": ["currency"], "runtimeLabel": null, "state": "present" },
    "toolDuration": { "name": "claude_code_tool_duration_milliseconds", "type": "histogram", "labels": [], "runtimeLabel": null, "toolLabel": null, "state": "present" },
    "sessionCount": { "name": "claude_code_session_count_total", "type": "counter", "labels": [], "runtimeLabel": null, "state": "present" },
    "retryCount":   { "name": "claude_code_retry_count_total", "type": "counter", "labels": [], "runtimeLabel": null, "state": "absent-until-event" },
    "spanCalls":    { "name": "traces_span_metrics_calls_total", "type": "counter", "labels": ["harness_runtime", "harness_link_kind"], "runtimeLabel": "harness_runtime", "state": "present" },
    "ttft":         { "name": null, "type": "histogram", "labels": [], "runtimeLabel": null, "state": "absent-by-design", "note": "TTFT отсутствует: продьюсер шлёт только duration_ms на весь шаг" }
  }
}
```

Значения `labels`, `runtimeLabel`, `toolLabel` — **заполняет только измерение** (`otel-series-probe.py --write`); приведённые выше — минимум, известный из документа (`harness_runtime`, `harness_link_kind` — из конфигурации коллектора и раздела «Корреляция»; `currency` — из `currency.generated.yaml`). Имя гистограммы хранится без суффикса, запросы добавляют `_bucket`.

Состояние ячейки покрытия: `{ field, runtime, state: 'data' | 'no-data' | 'not-attributable' | 'unavailable', series?: number }`; в данных теплокарты ECharts точка существует только для `data`, пустые и неатрибутируемые ячейки не получают значения.

Сообщения i18n новых видов — префикс `obs.`; словарь легаси переносится скриптом механически, значения не редактируются.

## Correctness Properties

### Property 1: Слои направлены вниз

Для любого файла `web/src/**` каждый его импорт указывает на тот же или более низкий слой, а между слайсами одного слоя импортов нет; публичные API слайсов — единственные цели импортов извне. Проверяется `scripts/check-fsd.mjs` на чистом дереве (код 0) и на пяти деревьях-нарушителях (код 1 с названием правила).

**Validates: Requirements 2.2, 2.3, 2.4, 2.6**

### Property 2: Чарты инкапсулированы

`echarts`/`echarts/*` импортируются только в `shared/ui/chart`, `fetch(`/`EventSource` — только в `shared/api`, рукописного SVG нет.

**Validates: Requirements 2.5, 2.7, 3.1**

### Property 3: Информер не пересоздаёт

При смене реактивных данных экземпляр ECharts один и тот же, `setOption` вызван ровно один раз, при неизменной опции — ноль раз, `dispose` вызывается только при размонтировании.

**Validates: Requirements 3.2, 3.3, 3.5**

### Property 4: Исчезнувшая серия исчезает

После перехода от двух серий (валюты `USD`, `RUB`) к одной в `getOption().series` ровно одна серия.

**Validates: Requirements 3.4**

### Property 5: Нет данных — не ноль

Для пустого ответа состояние `empty`, текст «нет данных», в данных графика нет значения `0` на месте отсутствующего; ни один построенный запрос не содержит `vector(0)` и `or on()`; `unavailable` — отдельное состояние с другим текстом.

**Validates: Requirements 7.1, 7.2, 7.3**

### Property 6: Деньги разных валют не складываются

Запрос стоимости всегда содержит `by (currency)`, а опция стеков содержит по серии на каждое значение `currency`; общей суммы нет.

**Validates: Requirements 7.4, 8.1**

### Property 7: Запросы только по каталогу

Любое имя метрики во всех построенных запросах входит в `series-map.json`, а каждое имя каталога входит в документ или предикаты.

**Validates: Requirements 6.2, 6.4**

### Property 8: Прокси только читает и только то, что в списке

Ответы на три маршрута корректны, неизвестный `/api/otel/*` — 404, POST — не 2xx, недоступный Prometheus — 502 без влияния на `/api/state`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.8**

### Property 9: Перенесённое поведение совпадает с легаси

`finiteRub`, `reconciliationLine`, `providerBlockView`, `providerLineView`, `t()` дают те же строки, что тесты легаси; страницы с голденом не падают на `<volatile>` и отсутствующих блоках.

**Validates: Requirements 4.5, 9.1, 9.3, 9.4, 9.7, 12.1**

### Property 10: Статус сборки совместим

Манифест, записанный новой сборкой, читается `build_status()` как `ok` и остаётся `ok` после добавления `*.d.ts` и `*.test.ts` в `web/src/**`; правка перечисленного в манифесте файла даёт `stale`; строки `build-status` в `--selftest` не меняются.

**Validates: Requirements 1.2, 1.5**

## Error Handling

- Ответ `/api/state` не-2xx или сеть упала: баннер `app.loadError` с текстом сервера, прежние данные остаются (как в легаси).
- 304 на любой запрос: данные не трогаются, статус «ok».
- Блок payload отсутствует/`<volatile>`/не того типа: защитные геттеры (`asArray`, `asNumber`) возвращают пустое значение, страница показывает `—` или пустое состояние; исключение внутри одной секции не гасит остальные.
- Прокси: 400 на плохие параметры, 502/504 на недоступность; Prometheus-ошибка PromQL (400) показывается виджету как `unavailable` с текстом ошибки, не как `empty`.
- Каталог серий не загрузился/повреждён: сборка падает на этапе импорта JSON (ошибка сборки, а не пустой график); состояние серии `absent-by-design` — штатный пустой вид с причиной.
- Конфиг Grafana недоступен: блок ссылок показывает «Grafana недоступна», остальное работает.
- Eval-run: потеря финального кадра `job` — резервный опрос через 10 секунд; `allowRun === false` — кнопки нет.
- Скрытая вкладка: SSE закрыт, таймеры остановлены; возврат — переподключение и перечитывание.

## Testing Strategy

Режим `mvp`: один владеющий тест на поведение, перечисление границ, без fuzz и без golden-файлов, кроме уже существующего голдена как входной фикстуры. Допущение режима записано владельцу ниже.

- **Vitest (jsdom), `web/**/*.test.ts`** рядом с кодом: `BaseChart` (Property 3, 4: экземпляр, счётчики, `replaceMerge`, `dispose`, `group`), построители запросов (Property 5–7: строки, отсутствие `vector(0)`, `by (currency)`, имена ∈ каталог), `useRangeQuery` (состояния `empty`/`unavailable` на поддельных ответах и таймере), `state-client` (ETag/304), вливание секций (Property: частичный ответ не стирает остальное), `t()` и паритет словарей (`web/tests/i18n-parity.test.ts`, объединение `import.meta.glob`), страницы с голденом (`@golden` → `tests/fixtures/golden/state.json`), перенос `money-recon` и `spend-providers`, `exploreUrl`/`parseExploreUrl` (круговой разбор).
- **`web/tests/check-fsd.test.ts`**: чистое дерево → 0; пять деревьев-нарушителей (импорт вверх; кросс-слайс; глубокий путь; `echarts` вне `shared/ui/chart`; `fetch(` вне `shared/api`) → 1 с названием правила; неверные аргументы → 2.
- **Python `unittest`**: `tests/test_otel_handler.py` (заглушка Prometheus на `http.server` в потоке теста; недоступный Prometheus — **мёртвый порт**, который тест сам занимает и освобождает; контейнеры не останавливаются и не трогаются), `tests/test_build_vue.py` (синтетический репозиторий с `web/src/...` и манифестом нового формата; `.d.ts` и `*.test.ts` статус не меняют, правка перечисленного файла меняет), `tests/test_static_routes.py` (503 на `/app.js` и `/app.css` при отсутствии файла, 200 при наличии), `tests/test_series_probe.py` (статическая сверка каталога; `--live` — отдельной командой приёмки, не в юнит-тесте).
- **Команды приёмки сквозные**: `npm run build`, `npm test`, `npm run typecheck`, `npm run check:fsd`, `py -3 serve.py --selftest`, `py -3 tests/test_state_parity.py`, `py -3 tests/test_layering.py`, `py -3 tests/test_module_budget.py`.
- **Живая приёмка** (не юнит-тест): `py -3 scripts/otel-series-probe.py --live` при поднятом стеке; код 2 — стек недоступен, воркер останавливается и спрашивает (не поднимает и не останавливает контейнеры сам).

### Допущения

- Режим тестов `mvp` принят вместо вопроса владельцу: постановка требует отрицательной проверки в каждой задаче и теста информера; если владелец хочет `yes` (полное покрытие страниц) или `no`, это правка полей `_Tests:` в `tasks.md`, а не новых задач.
- Экспортные `uid` дашбордов Grafana в приложении не нужны, кроме `otel-tokens` (константа клиента `OTEL_TOKENS_UID`).
- Формат ссылки Explore (`schemaVersion=1&panes=...`) взят для Grafana 13.2.6 из `ops/otel/compose.yaml`; приёмка — круговой разбор в тесте плюс одна ручная проверка в браузере (не критерий).
