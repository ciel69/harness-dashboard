# Наработка: покрытие данных — научить продюсера отдавать рантайм

Статус: наработка для `architect` (не спека). Автор: harness-boss, 30.11.2026.
Проект: harness-dashboard. Предлагаемый тир: T2 (меняются каталог данных, конвейер и путь запуска сессий; публичный API не меняется).

## Зачем

Блок «Покрытие данных» сейчас показывает смысл ровно в одной колонке из семи: «Вызовы спанов». Остальные шесть (Стоимость, Токены, Задержка инструментов, Сессии, Ретрансляции, TTFT) всегда заштрихованы как «не определяется по рантайму», и это не временное состояние данных, а свойство каталога — то есть блок не починится сам никогда.

Проверено:

- `web/src/entities/otel/model/coverage.ts` (`cellState`): если у поля в каталоге `runtimeLabel === null`, клетка обязана быть `not-attributable` — ответ стека не читается вообще.
- `ops/otel/series-map.json`: `runtimeLabel: "harness_runtime"` есть только у `spanCalls`; у `cost`, `tokens`, `toolDuration`, `sessionCount`, `retryCount`, `ttft` — `null`.
- Живой Prometheus (`/api/v1/series?match[]=claude_code_cost_usage_USD_total`): метки `agent`, `currency`, `job`, `model`, `project_id`, `session_id` — `harness_runtime` нет.
- `agent` — это роль агента (`architect`, `backend`, `conductor`…), а не рантайм; подставлять его нельзя.
- `harness_runtime` существует только на метриках спанов: значения `claude-code`, `claude-code-probe`, `hermes`, `kiro`, `opencode`. И там он есть не у всех серий: часть `traces_span_metrics_calls_total` приходит без `harness_runtime` и `harness_agent`.
- Продюсер метрик стоимости/токенов — плагин `@devtheops/opencode-plugin-otel` 2.1.0 с `metricPrefix: "claude_code."` (`~/.config/opencode/opencode.jsonc`). В его README документирована переменная `OPENCODE_SPAN_ATTRIBUTES` — «comma-separated key=value pairs attached to every emitted span, log event, and metric data point». То есть продюсер уже умеет то, чего нам не хватает; он не настроен.
- `ops/otel/otelcol.yaml` (`connectors.spanmetrics.dimensions`) уже перечисляет `harness.runtime` для спанов, но к обычным метрикам рантайм никто не добавляет.
- `map.runtimes` объявляет `codex`, `kiro-cli`, `kiro-ide`, которых в живых данных нет; строки в матрице появляются пустыми.

## Что должно получиться

1. Метрики стоимости, токенов, сессий и ретраев несут рантайм на уровне точки данных, и это видно в Prometheus: `count by (harness_runtime) (claude_code_cost_usage_USD_total)` возвращает хотя бы `opencode`, а не пусто.
2. Каталог честно объявляет это: у перечисленных полей `runtimeLabel: "harness_runtime"`, и матрица заполняется числами там, где данные есть, оставаясь штриховкой там, где их правда нет.
3. Список рантаймов в каталоге совпадает с тем, что реально приходит (`codex`, `kiro-cli`, `kiro-ide` либо появляются в данных, либо уходят из объявленных).
4. Серии спанов без `harness_runtime` объяснены и, если это наши же сессии, тоже получают метку — иначе один и тот же рантайм будет наполовину атрибутирован.

## Границы изменения

- `ops/otel/series-map.json` — `runtimeLabel` у пяти полей и список `runtimes`.
- `ops/otel/otelcol.yaml` — только если нужен `transform`/`metricstransform` для продюсеров, которые мы не контролируем (экспортёр Claude Code пишет те же имена метрик).
- Путь запуска сессий: `scripts/agent-session.ps1`, `scripts/orca-role.ps1`, `scripts/orca-orch.ps1` (в репозитории) — переменная окружения из п.2 README плагина, чтобы метка ставилась на всех путях, а не только при ручном запуске.
- `docs/otel-stack.md` — таблица метрик и раздел про продюсеров.

## Что решить на проектировании (варианты, все с обоснованием)

- **A.** Продюсер: `OPENCODE_SPAN_ATTRIBUTES=harness_runtime=opencode` в лаунчерах. Плюс: одна переменная, документирована, ставится на всех точках. Минус: конфиг плагина живёт вне репозитория — поэтому переменную надо ставить из наших скриптов.
- **B.** Конвейер: `transform` в `otelcol.yaml` копирует `job`/`service_name` в атрибут `harness_runtime` для метрик, которые приходят от чужих продюсеров. Плюс: работает и для Claude Code. Минус: `job=opencode` сейчас один на всё, различать придётся по `service_name`.
- **C.** Оба: A для наших сессий, B для остальных, с явным правилом приоритета (своя метка не перезаписывается).

## Критерии приёмки

- `curl -s 'http://localhost:9090/api/v1/series?match[]=claude_code_cost_usage_USD_total' | jq -r '.data[].harness_runtime' | sort -u` даёт хотя бы `opencode`.
- После обновления каталога матрица на `#/observability` показывает `data` для стоимости и токенов у атрибутированных рантаймов и не печатает число там, где серии нет.
- Ни одна клетка не превращает отсутствие данных в ноль (инвариант `coverage.ts` не трогаем).
- `npm test`, `npm run typecheck`, `npm run check:fsd`, `npm run build` — зелёные; `scripts/otel-accept.py` не падает.
- Объявленные и наблюдаемые рантаймы совпадают: расхождение ловится тестом на каталоге.

## Не-цели

- Не менять четыре состояния клетки и их форму.
- Не добавлять новые метрики и не чинить `currency=unknown` (это отдельная история денег).
- Не трогать TTFT: колонка уходит из матрицы по спеке `ttft-measured`, задача 2.

## Открытые вопросы владельцу

1. Для v1 достаточно `opencode`, или непременно и `claude-code`/`kiro`? (от этого зависит, нужен ли вариант B и обход чужих продюсеров).
2. Строки `codex`, `kiro-cli`, `kiro-ide` — удалить из каталога или добиться, чтобы данные приходили?
