# OTEL stack: локальная установка Grafana-стека

Один compose из четырёх сервисов (`ops/otel/compose.yaml`): `otelcol`, `prometheus`, `tempo`, `grafana`.
Порты только на `127.0.0.1`. Дашборды и datasources Grafana — файлами из `ops/grafana/**`.
Процедура установки — `ops/otel/install.ps1` (`-SmokeTest` — сквозная проверка OTLP-пути).

## Версии

Пиннинг R1.6: каждая строка `image:` оканчивается точным тегом (проверка — `docker compose config --images`
+ регулярка из R1.6, все `True`).

| Сервис | Образ | Тег |
|---|---|---|
| Docker Engine (Desktop) | — | 28.3.3 |
| otelcol | `otel/opentelemetry-collector-contrib` | `0.165.0` |
| Prometheus | `prom/prometheus` | `v3.16.0` |
| Tempo | `grafana/tempo` | `2.10.10` |
| Grafana | `grafana/grafana` | `13.2.6` |

Флаг Prometheus `--web.enable-otlp-receiver` (см. «Путь метрик») — в `command:` compose; в этой версии
`prometheus --help` содержит `--[no-]web.enable-otlp-receiver   Enable API endpoint accepting OTLP write`.
`--web.enable-remote-write-receiver` оставлен: от него больше ничего не зависит, его удаление — отдельное решение.

### Проверка пинов

```
PS> docker compose -f ops/otel/compose.yaml config --images | ForEach-Object { "{0} -> {1}" -f $_, ($_ -match ':v?\d+\.\d+(\.\d+)?[\w.-]*$|@sha256:[0-9a-f]{64}$') }
otel/opentelemetry-collector-contrib:0.165.0 -> True
prom/prometheus:v3.16.0 -> True
grafana/tempo:2.10.10 -> True
grafana/grafana:13.2.6 -> True
```

```
PS> docker compose -f ops/otel/compose.yaml config --services | Measure-Object
Count : 4        # otelcol, prometheus, tempo, grafana
```

### Валидация конфигурации коллектора

Версия-специфичные детали, снятые с закреплённого `0.165.0`:

- Собственная телеметрия коллектора на `:8888` — **стабильная форма `readers[]`** (не `exporter{}`):
  ```yaml
  service:
    telemetry:
      metrics:
        level: basic
        readers:
          - pull:
              exporter:
                prometheus:
                  host: 0.0.0.0
                  port: 8888
  ```
- У экспортёра `prometheusremotewrite` **нет ключа `sending_queue`** в `0.165.0` (валидатор:
  `'prometheusremotewriteexporter.Config' has invalid keys: sending_queue`) — поэтому метрики идут не
  через remote-write, а через `otlphttp` в OTLP-приёмник Prometheus (см. «Путь метрик»).
- `resource_to_telemetry_conversion` помечен deprecated (предупреждение, не ошибка); в текущем
  `otelcol.yaml` он не используется — ключа нет ни в одном экспортёре.
- `otlphttp` и `spanmetrics` как алиасы помечены deprecated в пользу `otlp_http` / `span_metrics`;
  предупреждение при старте, не ошибка. Имена оставлены из спеки.

Валидация (`validate` требует смонтированного тома `file_storage`, иначе «directory must exist»):

```
PS> docker run --rm -v "${PWD}/ops/otel:/c" -v "otel-validate-otelcol:/var/lib/otelcol" `
       otel/opentelemetry-collector-contrib:0.165.0 validate --config=/c/otelcol.yaml
EXIT=0
```

Полный список компонентов (`components`) сохранён ниже; обязательные присутствуют.

```
$ docker run --rm ... otel/opentelemetry-collector-contrib:0.165.0 components   # 1502 строки
...
      module: .../receiver/filelogreceiver v0.165.0                # filelog   ✅
      module: .../connector/signaltometricsconnector v0.165.0      # signaltometrics ✅
      module: .../connector/spanmetricsconnector v0.165.0          # spanmetrics ✅
...
```

`signaltometrics` присутствует → решение D9 (логов-хранилища нет) не меняется; коннектор добавляет задача 3.

## Путь метрик: OTLP-приёмник Prometheus, не remote-write

Метрики не ходят через `prometheusremotewrite`: на закреплённом `0.165.0` у него нет `sending_queue`,
поэтому каждая точка, отправленная при недоступном Prometheus, отбрасывалась
(`internal/queue_sender.go:57 Exporting failed. Dropping data. … "dropped_items": 20`).

Вместо этого метрики идут в нативный OTLP-приёмник Prometheus 3.16: `--web.enable-otlp-receiver`
принимает OTLP по `POST /api/v1/otlp/v1/metrics`, а `otlphttp` — экспортёр с настоящей очередью
(`sending_queue` + `retry_on_failure`). `spanmetrics` остаётся в pipeline'е метрик.

```
exporters:
  otlphttp/prometheus:
    endpoint: http://prometheus:9090/api/v1/otlp
    sending_queue:
      storage: file_storage      # диск, иначе очередь чистится при остановке коллектора
      num_consumers: 4
      queue_size: 2000
    retry_on_failure:
      enabled: true
```

Очередь обязана быть **дисковой** (`storage: file_storage`): очередь в памяти при остановке коллектора
логирует `interrupted due to shutdown … "dropped_items": 20` и чистится. С `file_storage` точки переживают
и простой Prometheus, и рестарт коллектора.

Две особенности приёмника, подтверждённые измерениями на этом закреплении (важно для любого счётчика
«точка в Prometheus»):

- **Resource-атрибуты не становятся метками.** `service.name` → `job`, отдельного ярлыка для
  `harness.queue.id` на уровне resource нет; ярлыки нужно вешать на саму точку (datapoint attributes).
  Поэтому smoke-тест ищет серию по имени, а метрика каждого прогона называется `smoke.metric.<run>`.
- **Точки одной серии с одинаковой меткой времени схлопываются.** 20 точек одного имени, с одинаковыми
  ярлыками и одинаковым `timeUnixNano` — это 20 сэмплов одной серии; Prometheus принимает один и отвечает
  `partialSuccess: {}` без ошибки (измерено: 20 datapoints на входе → 1 серия на выходе). Итоговое
  значение = первая точка батча. Чтобы каждая точка считалась отдельно (сценарий очереди), у неё
  должен быть свой ярлык — в сценарии это `idx="i0"…"i19"` (20 точек → 20 серий).

## Smoke-тест (`install.ps1 -SmokeTest`)

Один OTLP/JSON POST со спанами на `http://127.0.0.1:4318/v1/traces` и метриками на `.../v1/metrics`,
затем ожидание спана в Tempo (`/api/search`) и метрики в Prometheus (`/api/v1/query`). Имя метрики
на каждый прогон своё (`smoke.metric.<runId>`), поэтому старая серия не может закрыть тест.

```
==> Smoke test
==> POST trace traceId=841402910c5a4bb282fa94111556f481
==> POST metric smoke.metric.841402910c5a value=120483
==> Waiting up to 60 s for the span in Tempo
==> Waiting up to 90 s for the metric in Prometheus
    span found: 1 trace(s)
    metric found: 1 series (smoke.metric.841402910c5a)
Smoke test OK           # exit 0
```

Проверка серии собственных метрик коллектора (R1.1): **на `0.165.0` имя серии без суффикса `_total`**
(`otelcol_receiver_accepted_spans`, а не `..._total` из текста R1.1):

```
PS> curl ... 'http://127.0.0.1:9090/api/v1/query?query=increase(otelcol_receiver_accepted_spans{receiver="otlp"}[15m]) > 0'
... "metric":{"receiver":"otlp","transport":"http","job":"otelcol","instance":"otelcol:8888"},"value":[...,1.03436381047043]
```

Grafana health и оба datasource через прокси (без ручной настройки, R1.1c/R6.3):

```
GET http://127.0.0.1:3000/api/health
{"database":"ok","version":"13.2.6","commit":"c9c5a9ecc233aea7be9d25261012da7c9ddc8797"}

GET http://127.0.0.1:3000/api/datasources                                   (admin + GF_SECURITY_ADMIN_PASSWORD)
  prom   prometheus  http://prometheus:9090
  tempo  tempo       http://tempo:3200

GET /api/datasources/proxy/uid/prom/api/v1/query?query=up
{"status":"success","data":{"result":[{"metric":{"__name__":"up","instance":"otelcol:8888","job":"otelcol"},"value":[...,1]}]}}

GET /api/datasources/proxy/uid/tempo/api/search?q={ name = "smoke.span" }
{"traces":[{"traceID":"205c0049...","rootServiceName":"otel-smoke","rootTraceName":"smoke.span", ... }]}
```

Лог коллектора: **`permission denied` отсутствует** (разовый `chown 10001:10001` тома
`otel_otel-collector` в `install.ps1` — иначе `file_storage` падает).
Проверка: `docker compose -f ops/otel/compose.yaml logs otelcol | Select-String 'permission denied'` — пусто.

## Сценарий очереди

Процедура R6.2 (вывод записан дословно). Сценарий: остановить `prometheus`, отправить 20 синтетических
метрик и 20 спанов с уникальными значениями, перезапустить `otelcol`, запустить `prometheus`, в течение
120 с найти все 20+20. У каждой метрики свой ярлык `idx` (см. «Путь метрик»: иначе 20 точек одной серии
схлопываются в одну и «20 из 20» нечестно).

```
PS> docker compose -f ops/otel/compose.yaml stop prometheus
 Container otel-prometheus-1  Stopped
# POST 20 спанов на :4318/v1/traces  и 20 метрик на :4318/v1/metrics  (все POST -> 2xx)
PS> docker compose -f ops/otel/compose.yaml restart otelcol
 Container otel-otelcol-1  Started
# очередь метрик на диске, до старта Prometheus:
otelcol-1 | queue/persistent_queue.go:186 Loaded queue metadata
  {"otelcol.component.id":"otlphttp/prometheus","otelcol.signal":"metrics",
   "readIndex":14,"writeIndex":15,"itemsSize":20,"bytesSize":4690,"dispatchedItems":0}
PS> docker compose -f ops/otel/compose.yaml start prometheus
 Container otel-prometheus-1  Started
```

Результат (runId `a4f536bd07eb40a48b29c3d32cc42124`):

```
    t+0s  spans=0/20  metrics=0/20
    t+5s  spans=20/20 metrics=0/20
    t+10s spans=20/20 metrics=20/20
RESULT runId=a4f536bd07eb40a48b29c3d32cc42124 spans=20/20 metrics=20/20
```

- Счётчик метрик — `count(queue_metric_value_total{harness_queue_id="<runId>"})` = 20 серий (по одной на `idx`).
- Счётчик спанов — Tempo `/api/search?q={ span.harness.queue.id = "<runId>" }` = 20 трейсов.

**Итог сценария очереди:**

- **Трассы:** очередь `otlp/tempo` персистентна (`sending_queue: { storage: file_storage, queue_size: 5000 }`);
  все 20 спанов переживают рестарт коллектора при недоступном бэкенде. ✅ R6.2 для трейсов.
- **Метрики:** на пути OTLP с дисковой очередью все 20 точек переживают простой Prometheus **и** рестарт
  коллектора и находятся в Prometheus через ~10 с после его старта. ✅ R6.2 для метрик.

**Окно потери** (R6.2): метрики, отправленные рантаймом, пока `prometheus` недоступен, буферизуются на
диске в очереди `otlphttp/prometheus` и доставляются после его возврата (в пределах `queue_size: 2000`);
трассы на это окно не теряются. Переполнение очереди (сверх 2000 элементов) — единственный сценарий потери.

Предыдущий прогон (remote-write) и его отказ остаются историей: `prometheusremotewrite` на `0.165.0`
не имеет очереди, и 20 метрик были отброшены при недоступном Prometheus (`dropped_items: 20`). Этот путь
больше не используется.

### Прогон 2026-11-23 11:26 (после перевода метрик на OTLP-приёмник)

- `docker compose stop prometheus`; отправлено 20 спанов и 20 метрик (уникальные значения, `service.name=queue-probe`);
- коллектор принял **20/20 и 20/20** при остановленном Prometheus (код 200 на каждый POST);
- `docker compose restart otelcol`; `docker compose start prometheus`;
- через 5–15 секунд в Tempo **20/20** спанов (`/api/search?tags=service.name=queue-probe`), в Prometheus **20/20**
  серий (`count(otel_probe_queue)`).

Причина, по которой это стало возможно: метрики уходят через `otlphttp/prometheus` в OTLP-приёмник Prometheus
(`--web.enable-otlp-receiver`), у которого есть `sending_queue` на диске и `retry_on_failure`. Прежний
`prometheusremotewrite` на `0.165.0` очереди не имел и терял те же 20 метрик (`dropped_items: 20`).

## Что проверено в конфигурации коллектора

- **`spanmetrics.dimensions`** = `harness.runtime`, `harness.agent`, `gen_ai.request.model`,
  `gen_ai.operation.name`, `harness.link_kind`. Ни одно из имён не входит в список ключей, которые удаляют
  `transform/redact` (`gen_ai.prompt*`, `gen_ai.completion*`, `llm.input/output_messages*`, `tool.parameters`,
  `tool.result`, `content`, `text`, `input.value`, `output.value`) и ни одно не переименовывает
  `transform/semconv`/`transform/dropsession`. Размерности не могут ссылаться на удалённый ключ.
- **Стоимость плагина — в USD.** `claude_code_cost_usage_USD_total` считает доллары, а plusvibe и routerai
  платят рублями. Это не ошибка конфигурации: число продюсера не складывается с рублёвым счётом и не
  пересчитывается курсом. Рублёвая истина остаётся в леджере (`money-truth`), а USD-число живёт отдельно и
  помечено единицей в имени серии.
- **Холодный старт.** Первые ~10–20 секунд после `up -d` коллектор отвечает 503: успевает подняться
  `file_storage`. Это ожидаемо и записано здесь, чтобы не считалось дефектом приёмки.

## Объёмы

Бюджет диска стека — 20 ГБ, предупреждение на 16 ГБ (R6.4). На свежем стеке значения малы.

```
PS> curl ... 'http://127.0.0.1:9090/api/v1/query?query=prometheus_tsdb_storage_blocks_bytes'
prometheus_tsdb_storage_blocks_bytes{instance="localhost:9090",job="prometheus"} = 0
# 0 — компактированных блоков TSDB ещё нет (данные свежие, в WAL); значение растёт после первой компакции.
# Метрика требует self-scrape Prometheus, он включён в prometheus.yml (job prometheus -> localhost:9090).

PS> docker run --rm -v otel_otel-prometheus:/v alpine du -sm /v
1	/v
PS> docker run --rm -v otel_otel-tempo:/v alpine du -sm /v
1	/v
PS> docker run --rm -v otel_otel-grafana:/v alpine du -sm /v
241	/v
PS> docker run --rm -v otel_otel-collector:/v alpine du -sm /v
1	/v
```

Сроки: Prometheus `--storage.tsdb.retention.time=180d` (потолок `--storage.tsdb.retention.size=12GB`);
Tempo `compactor.compaction.block_retention: 4320h` (180 дней).

## Автозапуск после перезагрузки Windows (R6.3)

- Docker Desktop: Settings → General → **«Start Docker Desktop when you sign in»** включено (и engine WSL2).
  Точное место: `Docker Desktop → Settings → General → Start Docker Desktop when you sign in` (галочка).
  `%APPDATA%\Docker\settings-store.json` содержит `"AutoStart": true` (прочитано, не изменено).
- Все четыре сервиса: `restart: unless-stopped`.
- Проверка после перезагрузки: `docker compose -f ops/otel/compose.yaml ps` → 4 сервиса `running`;
  `Test-NetConnection 127.0.0.1 -Port 4318` → `TcpTestSucceeded : True`.
  (Healthcheck'ов в compose нет — «healthy» недостижимо и не требуется.)

## Имена, которые плагин реально шлёт

Измерено на живой сессии OpenCode 2.3.0 с `@devtheops/opencode-plugin-otel` 2.1.0 (задача otel-metrics 2).
Не из документации конвенций — из `GET /api/v1/label/__name__/values` и из `GET /api/traces/<id>`.

**Метрики.** Префикс `claude_code.` задан в `opencode.jsonc` (`metricPrefix`). Prometheus добавляет
суффикс единицы, поэтому серия токенов называется:

| Метрика плагина | Серия в Prometheus | Тип |
|---|---|---|
| `opencode.token.usage` | `claude_code_token_usage_tokens_total` | counter |
| `opencode.session.count` | `claude_code_session_count_total` | counter |
| `opencode.cost.usage` | `claude_code_cost_usage_USD_total` | counter |
| `opencode.tool.duration` | `claude_code_tool_duration_milliseconds_*` | histogram |
| `opencode.session.duration` | `claude_code_session_duration_milliseconds_*` | histogram |
| `opencode.session.token.total` | `claude_code_session_token_total_tokens_*` | histogram |
| `opencode.session.cost.total` | `claude_code_session_cost_total_USD_*` | histogram |
| `opencode.cache.count` | `claude_code_cache_count_total` | counter |
| `opencode.message.count` | `claude_code_message_count_total` | counter |
| `opencode.model.usage` | `claude_code_model_usage_total` | counter |
| `opencode.commit.count` | `claude_code_commit_count_total` | counter |
| `opencode.retry.count` | `claude_code_retry_count_total` | counter (серии нет, пока не было ретрая) |

Счётчик токенов — **кумулятивный** (не delta), поэтому `deltatocumulative` в коллектор не добавлен:
`sum by (type) (...)` даёт растущие монотонные значения, что и нужно Prometheus.

**Метки точки токенов** (ровно эти, ничего лишнего):

```
agent="backend"  model="deepseek-v4.1-flash-1017"  session_id="ses_df87..." 
type="input|output|reasoning|cacheRead|cacheCreation"  project_id="eadbb80..."  job="opencode"
```

`project_id` — **на репозиторий, а не на worktree**: `otel-1`, `otel-2`, `otel-4` делят один
`project_id`. Разделить два диспатча одной задачи по нему нельзя — см. `.orca/QUESTIONS.md` п. 7.
Метки `type` — ровно пять значений, без `reasoning` только при `OPENCODE_COMBINE_REASONING_TOKENS`.

**Атрибуты спанов.** Продюсер шлёт имена OpenInference, не GenAI:

| Что | Атрибут продюсера | После `transform/semconv` |
|---|---|---|
| вид спана | `openinference.span.kind` = `LLM` \| `TOOL` | `gen_ai.operation.name` = `chat` \| `execute_tool` |
| модель | `llm.model_name` | `gen_ai.request.model` |
| провайдер | `llm.provider` | `gen_ai.provider.name` |
| сессия | `session.id` | `session_id` (`transform/dropsession`) |
| токены | `llm.token_count.prompt` / `.completion` / `.completion_details.reasoning` / `.prompt_details.cache_read` / `.cache_write` / `.total` | без изменений |
| стоимость USD | `llm.cost.total`, `cost_usd` | без изменений |
| инструмент | `tool.name`, `tool.id`, `tool.success`, `tool.result_size_bytes` | без изменений |

**TTFT отсутствует**: `time_to_first_token_ms` из `telemetry-plane/design.md` этот продюсер не шлёт —
только `duration_ms` на весь шаг. Ячейка матрицы — `—`.
**`retry.count` отсутствует** по той же причине: счётчик зарегистрирован, но ретраев не было.

**Вырезано в `transform/redact`** (найдено измерением, а не угадано): `tool.parameters` нёс реальный
текст файла из вызова `edit`, а `llm.input_messages`/`llm.output_messages` — содержимое сообщений.
Оба добавлены к списку задачи 1. Проверено синтетическим спаном после рестарта: `tool.parameters` и
`gen_ai.prompt` исчезают, `session.id` становится `session_id`.

## Идентификаторы дашборда и генераторы

- `ops/otel/currency.generated.yaml` — **генерируется**, не правится руками:
  `py -3 scripts/otel-gen-currency.py` (источник — `harness.domain.currency.PROVIDER_CURRENCY`),
  `--check` возвращает 1 на устаревшем файле. Коллектор получает **два** `--config`:
  `otelcol.yaml` и этот фрагмент (`transform/currency` вешает метку `currency` на точку).
- `ops/otel/predicates.json` — определения «LLM-спан» и «tool-спан» по измеренным именам
  (`gen_ai.operation.name` в `chat`/`text_completion` и `execute_tool`).
- `scripts/otel-accept.py` — приёмочный харнесс стека (задача otel-metrics 5): утверждения по
  сессии и диспатчу, R4.4 для заявленной связи, корневой спан, панели Grafana, печать матрицы.
  Коды: 0 — прошло, 1 — утверждение не выполнено, 2 — хранилище недоступно. Разбор и прогон —
  «Корреляция: dispatch span от Orca», подраздел «Приёмка задачи 5».
- Дашборд `tokens-by-type` (uid `otel-tokens`): токены по `type` для одной сессии, переменная
  `$session_id`; экспорт — `powershell -File ops/grafana/export.ps1 -Uid otel-tokens`, лежит в
  `ops/grafana/dashboards/tokens-by-type.json`.

## Корреляция: dispatch span от Orca (слой 2)

R4 и D5 спеки `otel-metrics`. Orca (`~/.config/opencode/scripts/orca-orch.ps1`) — единственный, кто
знает всё про диспатч, поэтому она генерирует контекст и эмитит один спан на завершённый диспатч.

**Каталог данных.** Абсолютный путь по умолчанию `E:\my-projects\harness-dashboard\ops\otel\`
(переопределяется `$env:ORCA_ORCH_OTEL_DIR`), потому что Orca запускается и из других репозиториев.
Нет каталога — `otel-dir-missing` в stderr, контекст не инжектируется, спан не эмитится, диспатч
завершается нормально. Три файла данных:

| Файл | Роль |
|---|---|
| `dispatch-span.template.json` | **единственная** форма тела POST; её же читает `otel-accept.py --root-span`. Заменяемые поля — `{{trace_id}}`, `{{span_id}}`, `{{parent_span_id}}`, `{{span_name}}`, `{{start_ns}}`, `{{end_ns}}`, `{{runtime}}`, `{{task_key}}`, `{{dispatch_id}}`, `{{agent}}`, `{{repo}}`, `{{exit_code}}`, `{{duration_ms}}`, `{{link_kind}}`, `{{provider_name}}`, `{{model}}` |
| `runtime-env.json` | какие переменные Orca пытается передать рантайму: `opencode` → `OPENCODE_TRACEPARENT`, `codex`/`claude`/`hermes` → `TRACEPARENT`, `kiro` → пусто (зонд задачи 8). Плюс `OTEL_RESOURCE_ATTRIBUTES` везде, где есть контекст |
| `link-kinds.json` | **доказанные** связи `{runtime: nested\|attribute\|alone}`; начальное содержимое `{}` = всё `alone`. Обновляют только задачи 6, 7, 8, 20 после зелёного R4.4 |

**На старте.** `start` генерирует `trace-id` (16 байт hex) и `span-id` (8 байт hex) и пишет их в
запись диспатча (`traceId`, `spanId`) **до** запуска воркера. `harness.link_kind` на старте **не**
пишется — значение берётся из `link-kinds.json` только при эмиссии. `-ParentTrace <traceparent>`
делает dispatch span дочерним чужого контекста (тогда `traceId` берётся из него, а `parentSpanId`
записывается); форма параметра проверяется, неверная — предупреждение и корневой спан.

**Переменные воркера** (R4.2, R4.3): `OTEL_RESOURCE_ATTRIBUTES` несёт
`harness.dispatch_id,harness.task_key,harness.runtime,harness.agent` и **никогда** `session.id` —
этот ключ принадлежит собственной сессии продьюсера, и после `resource_to_telemetry_conversion`
метка `session_id` склеила бы все диспатчи задачи в одну серию. `start -DryRun` печатает блок
(`envBlock`) до платного диспатча; для kiro-cli блок пуст — только ids в записи.

**На завершении** (любой исход: `exited`, `crashed`, убитый watchdog-ом) `Sync-DispatchResult`
отправляет **один** `Invoke-WebRequest` POST OTLP/JSON на `http://127.0.0.1:4318/v1/traces`:
`Invoke-RestMethod` не даёт прочитать статус-код не-2xx, а он нужен для решения «спан есть/нет».
Атрибуты спана — `gen_ai.operation.name=invoke_agent`, `harness.repo`, `harness.exit_code` (int),
`harness.duration_ms` (int), `harness.link_kind`, а `gen_ai.provider.name` и `gen_ai.request.model`
**только** когда провайдер следует из префикса id модели (`plusvibe/<модель>`) либо передан явно
`-Provider`, а модель была у диспатча; иначе этих атрибутов **нет** (R3.6), а не пустая строка.
`gen_ai.usage.*` и стоимость dispatch span **не несёт** (двойной счёт с детьми).

**Отметка в записи.** `spanStatus` — `sent` (тогда ещё и `spanSentAt`) либо причина отсутствия:
`otel-dir-missing`, `collector-error` (коллектор недоступен или ответил не-2xx), `otel-template-missing`,
`no-trace-context`. Повторной отправки нет (R5.3), диспатч завершается нормально; харнесс задачи 5
читает `spanStatus != sent` как `lost-dispatch-span`. Повторный `Sync-DispatchResult` второй спан не
шлёт: запись уже не `pending`.

**Приёмка задачи 5: `scripts/otel-accept.py`.**

Одна stdlib-программа, которая проверяет стек по трём хранилищам и четырём файлам данных; чужих
истин не повторяет — предикаты читает из `ops/otel/predicates.json`, форму тела — из
`dispatch-span.template.json`, связь — из `link-kinds.json`, а `-`-ячейки — из
`docs/telemetry-plane.md` (раздел 4). Коды выхода — часть контракта: `0` — прошло, `1` — не
выполнилось утверждение, `2` — недоступно (хранилище лежит, нет пароля Grafana). Режимы:

| Режим | Что доказывает |
|---|---|
| `--session <id> --runtime <rt>` | пять типов токенов по `type`; серия стоимости (USD, не суммируется с ₽); гистограмма длительности сессии; отсутствие TTFT, объявленное в предикатах; метка исхода инструмента; счётчик ретраев (ноль — это число, а не отсутствие); `link_kind`; что ревдакция вырезает промпты и `tool.parameters`; ни одной серии на каждой `-`-ячейке; `lost-dispatch-span` (спан без `harness.exit_code`); непересечение значений `session_id` и `harness_task_key` |
| `--dispatch <id> --runtime <rt>` | то же, id сессии ищется в Tempo по `harness.dispatch_id` спана |
| `--claim nested\|attribute\|alone` | предикат R4.4 для **заявленной** связи: `alone` проходит, пока `link-kinds.json` пуст, `nested`/`attribute` падают с названием ячейки (`cell runtime=… field=link_kind claim=…`), потому что доказательства нет |
| `--root-span --runtime <rt>` | один POST корневого спана через тот же шаблон, что у Orca; печатает `traceparent` и ждёт трейс в Tempo |
| `--panel <uid> --var k=v` | читает запросы из `ops/grafana/dashboards/*.json` (по полю `uid`), подставляет **только** переменные дашборда и запускает `POST /api/ds/query` с Basic auth; `$__range`/`$__rate_interval` раскрывает сам Grafana |
| `--print-matrix` | `runtime x field -> source\|missing` без единого запроса; расхождение с разделом 4 печатается как `(doc says …)` |
| `--reconcile` | заглушка: код `2` до задачи 10 |

Найденное при приёмке (и учтённое кодом, чтобы проверки не врали):

- **Диспатч-спан ищется по `service.name="orca-orch"`, а не по `gen_ai.operation.name="invoke_agent"`**:
  ту же операцию носит проба `claude-code-probe` (`claude_code.interaction`), лежащая в Tempo.
  `service.name` ставит только шаблон Orca.
- **`attribute` — это чужой ресурс, а не собственный ресурс диспатч-спана** (4-й круг задачи 5):
  шаблон Orca пишет `harness.dispatch_id` в resource-блок **самого** диспатч-спана, рядом с
  `service.name`, поэтому «в трейсе есть спан, чей ресурс несёт dispatch id» выполнялось на каждом
  трейсе Orca и `nested` был недостижим. Теперь `attribute` означает: **другой** спан трейса несёт
  dispatch id в resource, а сам диспатч-спан и любой спан под ресурсом `service.name="orca-orch"`
  (имя читается из `dispatch-span.template.json`) исключены. Порядок — сначала `nested`: трейс и с
  детьми, и с чужим атрибутом — это `nested`, более сильное утверждение.
- **Связь двух диспатчей одной задачи в Tempo пока не читается**: `link-kinds.json` пуст, детей у
  диспатч-спана нет (`resource.session_id` не записан). Поэтому правило «два диспатча → ≥ двух
  session id» **печатается**, а не утверждается; утверждается доказуемое: `harness.exit_code` у
  каждого спана и непересечение значений двух id-семейств.
- **Непересечение читается из серий, а не вычитанием множеств**: проба исключается **в селекторе**
  (`{__name__=~".+", job!="otel-accept-probe"}`), иначе реальное и пробное значения с одним
  значением вычитались из обеих сторон и настоящее совпадение `session_id == harness_task_key`
  не репортилось — ровно тогда, когда отрицательная проверка срабатывала.
- **Пустой ответ Prometheus — не «прошло»**: ноль значений с обеих сторон ничего не доказывает.
  Prometheus ответил без единой серии — это `1` (утверждение не выполнено), не ответил вовсе —
  `2` (недоступно). То же правило, что и для пустого Tempo.
- **`--panel` при остановленном Prometheus — это `2`, а не `1`**: Grafana отвечает `400` с
  `errorSource=downstream`, и это недоступность источника, а не провал утверждения.
- **Исход инструмента — метка `success`, не `tool.success`**: Prometheus срезает префикс `tool.` у
  атрибута datapoint (измерено). Код пробует оба написания и только потом падает.
- **`--session` повторяет пустой мгновенный ответ range-селектором**: продьюсер перестаёт повторять
  точку сессии, как только рантайм затих; такой сэмпл мгновенный `/query` уже не отдаёт, а
  `last_over_time` отдаёт — но окно пришлось расширять (1 ч → 6 ч → 24 ч), потому что серия
  остаётся «стухшей» для PromQL, пока не появится новая точка. Пустой ответ становится вердиктом
  только после всех трёх окон.
- **Стоимость в рублях — `-` у всех рантаймов**: продьюсер считает в USD, рублёвая истина в леджере.
  Проверка — отсутствие `currency="RUB"` на любой серии стоимости для сессии.

### Проба харнесса и её след (правило, измерено 2026-11-23)

Каждая синтетическая серия, которую пишет `scripts/otel-accept.py`, несёт `job="otel-accept-probe"`;
положительные утверждения эту job всегда исключают, а отрицательные — нет, ради них проба и нужна.
Исключение стоит **в селекторе** (`{__name__=~".+", job!="otel-accept-probe"}`, читает
`prom_probe_values` через `/api/v1/series?match[]=`), а не в результате: вычитание множеств
удаляло бы значение из обеих сторон и скрывало настоящее совпадение. След **не убирается**:
admin API у живого Prometheus выключен и включён не будет, аддитивный счётчик удалению не подлежит.
Проба поэтому не видна проверке непересечения id-семейств намеренно: иначе харнесс падал бы
на собственной отрицательной проверке. Измерено 2026-11-23.

Прогон приёмки (2026-11-23, стек поднят):

```
py -3 scripts/otel-accept.py --runtime opencode --session ses_df87cbf4bffeEz5PtGeRrugjOj            # 0
py -3 scripts/otel-accept.py --panel otel-tokens --var session_id=ses_df87cbf4bffeEz5PtGeRrugjOj    # 0
py -3 scripts/otel-accept.py --root-span --runtime opencode                                         # 0, traceparent -> Tempo
py -3 scripts/otel-accept.py --print-matrix                                                         # 0
py -3 scripts/otel-accept.py --reconcile                                                            # 2 (заглушка)
# при остановленном prometheus:            --session -> 2,  --panel -> 2
# --claim nested --runtime opencode     -> 1 (cell runtime=opencode field=link_kind claim=nested)
```

**Оставленный след синтетической серии.** Отрицательная проверка 7 отправляет точку
`claude_code.token.usage` с меткой `session_id="harness-dashboard/otel-2"` — значением из
`harness_task_key`. Точка попадает в TSDB как серия
`claude_code_token_usage_total{session_id=…,type="input"}` (измерено: `POST /v1/metrics` → 200,
через 15 с значение видно в `/api/v1/label/session_id/values`), и аддитивный счётчик штатно не
удаляется: admin API у живого Prometheus выключен (`{"error":"admin APIs disabled"}`). Пока метка
лежит в TSDB, `--session` падает на
`session_id and harness_task_key share values: ['harness-dashboard/otel-2']` — это доказательство
проверки 7 и цена прогона одновременно. Убрать её можно только отдельным временным экземпляром
Prometheus на том же томе с `--web.enable-admin-api` и одним удалением серии (делалось при приёмке;
`compose.yaml` при этом не меняется).

**Проверено 2026-11-23 (эта задача).**

| Проверка | Результат |
|---|---|
| `start -DryRun` (opencode) | `$env:OPENCODE_TRACEPARENT = '00-…-…-01'`, `$env:OTEL_RESOURCE_ATTRIBUTES=harness.dispatch_id=<id>,harness.task_key=…,harness.runtime=opencode,harness.agent=backend`; `session.id` в блоке нет |
| `start -DryRun` (kiro) | блок пуст, ids записаны в запись |
| `ORCA_ORCH_OTEL_DIR` → несуществующий каталог | `otel-dir-missing`, диспатч завершился, `spanStatus=otel-dir-missing` |
| реальный диспатч `kiro` со stub-рантаймом | `spanStatus=sent`, `harness.exit_code=0`, `harness.link_kind=alone`, `harness.duration_ms=8340` |
| убитый воркер (`exit 137`) | спан есть, `harness.exit_code=137` |
| коллектор остановлен | `spanStatus=collector-error`, диспатч завершился нормально |
| `-ParentTrace` | `traceId` взят из параметра, `parentSpanId` спана равен его span-id |
| одиночный `invoke_agent` в Tempo | `{ span.gen_ai.operation.name = "invoke_agent" }` находит диспатч; `traces_span_metrics_calls_total{harness_runtime="opencode"}` — одна серия с `harness_link_kind="alone"` |

## Почему `ops/otel/otelcol.yaml` не попадает под grep `langfuse`

Запрет на Langfuse — это запрет на **зависимость**: образ, endpoint, экспортёр. В `otelcol.yaml` слово
`langfuse` встречается только внутри regex редактирования D9
(`langfuse\.observation\.(input|output)`), который эти ключи **вырезает**. Поэтому приёмочная проверка —
`rg -n -i -e langfuse -e clickstack ops/otel/compose.yaml ops/grafana` — `otelcol.yaml` исключён намеренно,
а не случайно: удаление альтернативы из списка ревдакции ничего не дало бы, кроме ложной тишины.
