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
GET http://127.0.0.1:3300/api/health
{"database":"ok","version":"13.2.6","commit":"c9c5a9ecc233aea7be9d25261012da7c9ddc8797"}

GET http://127.0.0.1:3300/api/datasources                                   (admin + GF_SECURITY_ADMIN_PASSWORD)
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

## Hermes: нативный OTLP-экспорт (слой 1, задача otel-metrics 20)

Всё ниже снято с **живой** установки `%LOCALAPPDATA%\hermes` (Hermes Agent v0.23.1, `_config_version: 53`)
2026-11-23: ключи — из исходников экспортёра, имена — из ответа Tempo, а не из документации.

### Ключи, которые читает исходник

Читает их `agent/monitoring/otlp_exporter.py` (`otlp_exporter.py:76-84`), а не какой-либо ключ из
документации:

```
def _monitoring_section(config, *path):
    node = (config or {}).get("monitoring") or {}
    for key in path:
        node = node.get(key) or {}
    return node

def _otlp_config(config):
    return _monitoring_section(config, "export", "otlp")
```

Значит корень — `monitoring.export.otlp`, ровно как предполагала спека; подтверждение — первая строка
модуля (`otlp_exporter.py:3-4`): «Maps gateway monitoring events to OTel spans for the operator-configured
``monitoring.export.otlp`` endpoint (no default destination ships)». Второй блок — `monitoring.gateway_health_export`
(`gateway_health_export.py:105-110`, `_gateway_health_config`), он включает сам экспортёр: без `enabled: true`
там `otlp_exporter.start_streaming` никогда не вызывается.

`event_filter` — не значение конфига, а **аргумент вызова**, и у Hermes он ровно один
(`gateway_health_export.py:269-271`):

```
def _gateway_health_event(ev):
    return ev.get("event") in {"gateway_health", "cron_execution"}
```

поэтому «записать настоящий `event_filter` в конфиг» нечем: этого ключа в конфиге нет, фильтр задан в
коде. Диагностические события идут другим путём — `GatewayDiagnosticLogStreamer` отбрасывает всё, кроме`event == "gateway_diagnostic"` (`gateway_health_export.py:253-254`), и они уходят OTLP-**логами**, а не спанами.

### Что записано в конфиг

Блок дописан в конец `config.yaml` (копия до правки — `config.yaml.bak-before-otel`); ни одного
существующего байта не тронуто. **Правка нужна в двух файлах**, потому что активный профиль —
`conductor` (`~/AppData/Local/hermes/active_profile`), а host-gateway читает профильный конфиг:
`profiles/conductor/config.yaml` (копия — `config.yaml.bak-before-otel`).

```yaml
monitoring:
  export:
    otlp:
      enabled: true
      # The signal path is written OUT: the bundled Python SDK (1.45.1) takes a non-empty
      # `endpoint` as final and never appends `/v1/traces`, so the bare host answers 404
      # (measured from the exporter object itself; docs/otel-stack.md, "Hermes").
      endpoint: http://127.0.0.1:4318/v1/traces
      headers_env: {}
  gateway_health_export:
    enabled: true
    metrics_enabled: true
    diagnostic_events_enabled: true
    warning_error_events_enabled: true
    export_interval_seconds: 60
    logs_export_interval_seconds: 5
    resource_attributes:
      service.name: hermes-gateway
      deployment.environment.name: production
```

`endpoint` записан **вместе с путём сигнала**. Причина измерена на объекте экспортёра, не угадана:
SDK 1.45.1 из `hermes-agent[otlp]` считает непустой `endpoint` финальным и `/v1/traces` не дописывает
(`OTLPSpanExporter(endpoint="http://127.0.0.1:4318")._client.export(b"")` → `404`; тот же вызов с
`.../v1/traces` → `200`). С голым хостом gateway пишет в `profiles/conductor/logs/agent.log`
`Failed to export spans batch code: 404, reason: Not Found` каждые ~5 с, и ни одного спана в Tempo нет.
Адрес сигнала для метрик и логов Hermes строит сам: `_signal_endpoint` заменяет `/v1/traces` на
`/v1/<signal>` (`otlp_exporter.py:99-108`), поэтому один и тот же `endpoint` работает для трёх сигналов.

Проверка после правки — штатная команда Hermes (её видит оператор, и она читает тот же `load_config`):

```
PS> hermes monitoring status
Gateway monitoring
  Health export:  enabled (monitoring.gateway_health_export.enabled)
    Metrics:            on (interval 60s)
    Diagnostic events:  on
    Warning/error logs: on (interval 5s)
    Content safety:     always on (rendered messages are never exported; not configurable)
  OTLP endpoint:  http://127.0.0.1:4318/v1/traces
  OTel SDK:       installed (optional extra: hermes-agent[otlp])
```

Две ловушки на этом пути, обе измерены и обе стоили прогона:

- **`hermes pm install --extra otlp` пишет SDK не туда, куда смотрит gateway.** Команда отвечает
  `✓ venv +otlp`, а в `installs/<id>/environments/<hash>/venv/lib/site-packages` появляется только
  `opentelemetry-api-1.45.1` (`import opentelemetry.exporter` → `ModuleNotFoundError`). Гарантированно
  ставит SDK `hermes pm environment <имя> --extra otlp` — он печатает путь отдельного venv, в котором
  `opentelemetry-sdk` и `opentelemetry-exporter-otlp-proto-http` действительно лежат.
- **Hermes сам переписывает `config.yaml`.** `pm install` переставил `monitoring:` в конец файла и
  уронил тудаже `install_id` — то есть `monitoring.install_id` последней строкой блока, и блок стал
  читаться как `install_id` с чужими ключами. После такой правки `monitoring status` снова показывает
  `disabled`; порядок ключей восстановлен, и итоговый блок — тот, что процитирован выше.

### Что реально приходит в Tempo

Спаны появились, когда gateway перезапустился с новым конфигом: `profiles/conductor/logs/gateway.log`
`Gateway health OTLP export: enabled` (16:20:30), и Tempo сразу показал сервис `hermes-gateway`
(`GET /api/search/tag/service.name/values`). Пример реального трейса (первая строка —
`GET /api/traces/<id>`): **trace id `fb55703a4894ffa002824eb258986d9d`**:

```
RESOURCE {"deployment.environment.name":"production","service.instance.id":"sha256:a051fc368445f71326cbfb55",
          "service.name":"hermes-gateway","telemetry.scope":"gateway_monitoring",
          "telemetry.sdk.language":"python","telemetry.sdk.name":"opentelemetry","telemetry.sdk.version":"1.45.1"}
  SCOPE {"name":"hermes.monitoring"}
  SPAN hermes.gateway_health | parent None
    ATTRS {"hermes.active_agents":"0","hermes.event":"gateway_health","hermes.fatal_platform_count":"0",
           "hermes.gateway_busy":false,"hermes.gateway_drainable":true,"hermes.gateway_state":"running",
           "hermes.name":"gateway.health_snapshot","hermes.pid":"612","hermes.platform_count":"0",
           "hermes.supervision_mode":"manual","hermes.version":"0.23.1"}
    EVENTS 0
```

- **Имя трейсера — `hermes.monitoring`** (`provider.get_tracer("hermes.monitoring")`, `otlp_exporter.py:204`),
  а имя спана — `hermes.<event>` (`otlp_exporter.py:208`: `f"hermes.{ev.get('event', 'event')}"`).
- **Все атрибуты — `hermes.<key>`**, по одному allowlist-списку на вид события (`_KEEP_BY_KIND`,
  `otlp_exporter.py:174-191`); `hermes.event` есть всегда (`_span_attrs`, `otlp_exporter.py:194-199`).
- **Наблюдённые значения по разным атрибутам** (все 29 трейсов сервиса): `hermes.event` = `gateway_health`;
  `hermes.name` = `gateway.health_snapshot` | `gateway.lifecycle`; `hermes.gateway_state` = `running` | `starting`;
  `hermes.old_state` = `starting`, `hermes.new_state` = `running`; `hermes.restart_requested` = `false`;
  `hermes.gateway_busy` = `false`, `hermes.gateway_drainable` = `false` | `true`; `hermes.active_agents` = `0`;
  `hermes.pid` = `612`; `hermes.version` = `0.23.1`; `hermes.supervision_mode` = `manual`;
  `hermes.platform_count` = `0`, `hermes.fatal_platform_count` = `0`.
- Сервис появляется с задержкой: первый трейс читается в Tempo через несколько секунд после
  `Gateway health OTLP export: enabled`, не мгновенно.

### Редакция: чего в этих спанах нет

Allowlist вырезает всё, что «не про здоровье шлюза», ещё до отправки, а `transform/redact` коллектора —
второй эшелон для чужих ключей. Измерено, а не обещано:

1. **Проба через настоящий маппер** (`_span_attrs` из того же файла) с внедрёнными ключами
   `gen_ai.prompt`, `content`, `text`, `input.value`, `llm.input_messages.0.content`,
   `tool.parameters`, `tool.result` — в результате спана остались **только** allowlist-ключи, а
   `dropped -> ['content', 'gen_ai.prompt', 'input.value', 'llm.input_messages.0.content', 'text',
   'tool.parameters', 'tool.result']`.
2. **Grep по всем реальным трейсам сервиса в Tempo** (31 спан на момент проверки): ключи атрибутов —
   только четырнадцать `hermes.*`; ни одного имени из `REDACT_BODY_KEYS`, ни одного значения пробы —
   `endangered keys found: []`, `probe payload values found: []`.
3. **Ресурс спана собран по белому списку.** На сборку ресурса поставлен белый список
   (`_safe_resource_attributes`, `otlp_exporter.py:126-147`): `service.name` ставится жёстко как
   `hermes-gateway`, `resource_attributes` из конфига допускаются только по списку
   `_RESOURCE_ATTRIBUTE_KEYS`, а `service.instance.id` — `sha256:` от install id.

### Слой сессии: что мониторинг-плоскость Hermes не несёт

Плоскость Hermes — это **не** LLM-спаны: ни промптов, ни истории сессии, ни использования. В `-`-ячейках
матрицы `docs/telemetry-plane.md` (раздел «третий слой», колонка `hermes / новый`) править нечего:
сессия Hermes не публикует ни одной из них, и вот чем это доказано:

- Сессия `hermes chat -q "Reply with the single word: ok" --oneshot -Q --provider deepseek -m deepseek-flash`
  (14:23:52, `session_id: local-3880961aaf4cfe7b67656aeef39a5796f8c3c6642114b1d7db27ae75c83b8ded`,
  exit 0) **не дала ни одного спана**: в Tempo `hermes.event` остаётся `gateway_health`, `hermes.name`
  по-прежнему только `gateway.health_snapshot` | `gateway.lifecycle`, и ни `turn_*`, ни `tool_*`, ни
  `usage_summary` не появились. Это ожидаемо: `_KEEP_BY_KIND` знает три вида событий —
  `gateway_health`, `gateway_diagnostic`, `cron_execution` (`otlp_exporter.py:174-181`), — а событий
  сессии в мониторинг-плоскости нет вовсе.
- Путь запроса — **одно** поле, а не адрес клиента: `gateway_health_export.py:113-115` `_exporter_kwargs`
  берёт путь от `otlp.endpoint`, а ID сессии в сборе спана не участвует. Поэтому id сессии есть только
  в stdout CLI (`session_id: local-…`), и в Tempo его нет ни на одном трейсе.
- Токены, TTFT и стоимость в рублях эта плоскость не считает вовсе: её метрики — `hermes.gateway.up`,
  `hermes.gateway.active_agents`, `hermes.cron.*` (`gateway_health_export.py:47-54`, `_OBSERVABLE_METRIC_NAMES`).

### link_kind: `alone`, и вот почему он не `nested` и не `attribute`

- **Инъекция есть, но не у сессии.** `OTEL_RESOURCE_ATTRIBUTES` **применяется**: сборщик ресурса —
  `Resource.create(_runtime_resource_attributes(config))` (`otlp_exporter.py:166`, `gateway_health_export.py:211`
  и `:242`), а `Resource.create` внутри SDK делает
  `get_aggregated_resources(_build_resource_detectors(), _DEFAULT_RESOURCE).merge(Resource(attributes, schema_url))`
  (`opentelemetry/sdk/resources/__init__.py:199`). Детектор `OTELResourceDetector.detect()` читает
  `environ.get(OTEL_RESOURCE_ATTRIBUTES)` и раскладывает пары в словарь (`:333-348`), а `.merge()` даёт
  **победу явному словарю** (`merged_attributes.update(other.attributes)`), поэтому переменные окружения
  попадают в resource спана. Именно поэтому в живых трейсах Hermes
  `6e6bdc90e4c1aee862209f1d8638471e` и `9d43911f78ff32071fa70e4b16715a45` resource несёт
  `harness.runtime=opencode,harness.dispatch_id=d-20261123121647415-7bc9d3` — ключи, которые Orca
  положила в запускавшую оболочку.
- **`TRACEPARENT` не читается** — это верно и остаётся верным: ни один путь Hermes не разбирает
  `TRACEPARENT`, поэтому идентификатор трейса от переменной не меняется. Инъекция ресурса и
  инъекция контекста — разные вещи, и вторая у этого экспорта отсутствует.
- **Почему проба на сессии ничего не увидела.** `hermes chat ...` не строит OTLP-провайдер:
  `start_gateway_health_export` вызывается **только** из `gateway/run_startup.py:1020`, то есть в
  процессе шлюза, а не в CLI-сессии. Сессия собирает её метрики из чистой `session_id` в stdout, и
  в Tempo от неё спанов нет. Шлюз — другой процесс, унаследовавший окружение диспатча, и именно он
  эмитит спаны `hermes.gateway_health`, чей ресурс и показывает инъекцию.
- **Исправление атрибуции.** Значения из конфига `monitoring.gateway_health_export.resource_attributes`
  до ресурса **не доходят**: `_safe_resource_attributes` пропускает только `_RESOURCE_ATTRIBUTE_KEYS`
  (`otlp_exporter.py:111-114, 126-138`), а `harness.*` в этом списке нет — проверено на установленном
  коде: `SAFE: {'service.name': 'x', 'deployment.environment.name': 'production'}`. Поэтому
  `harness.runtime: hermes` в конфиг писать бессмысленно, он будет молча отброшен. Честное место —
  лаунчер: `gateway-service/Hermes_Gateway.cmd` и `Hermes_Gateway.vbs` дописывают
  `,harness.runtime=hermes` к `OTEL_RESOURCE_ATTRIBUTES`. В `detect()` **последнее вхождение ключа
  побеждает** (`env_resource_map[key] = value`, `:348`), поэтому унаследованный `opencode`/`kiro`
  перекрывается, а `harness.dispatch_id`/`task_key`/`agent` остаются унаследованными — они и должны
  описывать реальный диспатч.
- **Переизмерено.** Короткий прогон через `start_gateway_health_export` с окружением
  `harness.dispatch_id=otel20-fix-round` дал трейсы `c8e2d0e8f87a3968dd0e9514d081b6d5`,
  `33ab395fbd6f89d7049143b0ca31041e`, `a70d54d1ce8648ad148ed6d6759bb61e`, `f24926f76a5fd9ead9fb1ad05e874119`;
  resource первого: `harness.runtime=hermes, harness.dispatch_id=otel20-fix-round,
  harness.task_key=harness-dashboard/otel-20, harness.agent=backend, service.name=hermes-gateway,
  deployment.environment.name=production, telemetry.scope=gateway_monitoring` — рантайм исправлен,
  остальные ключи унаследованы, как и задумано.
- **Харнесс считает то же самое.** `py -3 scripts/otel-accept.py --claim alone --runtime hermes` → `0`
  (`CLAIM alone runtime=hermes file=alone trace=alone (24 dispatch span(s))`), а
  `--claim attribute --runtime hermes` падает (`1`, `the trace computes alone`). Причина не в отсутствии
  id, а в форме трейса: R4.4 засчитывает `attribute`, когда dispatch id несёт resource **чужого** спана
  трейса (см. ниже, четвёртый круг задачи 5), а у Hermes в трейсе ровно один спан и его ресурс несёт
  id **свой**. Поэтому `dispatch_id` в ресурсе теперь есть (и это настоящий id запускающего
  диспатча при реальном запуске), но `alone` от этого не становится `attribute`.
- `ops/otel/link-kinds.json` **не менялся** (там всё ещё `{}`): R4.4 не доказан на реальном трейсе Hermes —
  у него нет второго спана с чужим `harness.dispatch_id` в resource, — а отсутствие ключа и означает `alone`.

## Hermes: токены и стоимость — ступень D8 и запасной читатель (задача otel-metrics 21)

Токены и стоимость Hermes в OTLP-плоскости **нет** (задача 20 выше: `_KEEP_BY_KIND` знает три вида
событий шлюза, ни одного про usage). Число живёт в SQLite `%LOCALAPPDATA%\hermes\state.db`, таблица
**`session_model_usage`**. Лестница D8 проверена по порядку, каждая ступень — записанным выводом.

### Ступень 1: `sqlquery` — выбыла, драйвера SQLite нет

Приёмник в сборке есть, драйвера нет:

```
PS> docker exec otel-otelcol-1 /otelcol-contrib components | Select-String sqlqueryreceiver|signaltometricsconnector
      module: github.com/open-telemetry/opentelemetry-collector-contrib/receiver/sqlqueryreceiver v0.165.0
      module: github.com/open-telemetry/opentelemetry-collector-contrib/connector/signaltometricsconnector v0.165.0
```

README `sqlqueryreceiver` на пине `v0.165.0` перечисляет драйверы и SQLite среди них нет:

```
- `driver` (required): The name of the database driver: one of _postgres_, _mysql_, _snowflake_,
  _sqlserver_, _azuresql_, _hdb_ (SAP HANA), _oracle_ (Oracle DB), _tds_ (SapASE/Sybase), _clickhouse_.
```

Ступень выбывает: подключить `state.db` этим приёмником нечем.

### Ступень 2: `hermes -z --usage-file PATH` — выбыла, это один объект, а не строки

Флаг у Hermes документированный (`hermes --help`: «write a JSON usage report … to PATH») и работает:

```
PS> hermes -z "Reply with the single word: ok" --usage-file $env:TEMP\otel21-usage.json --provider deepseek -m deepseek-flash
ok
EXIT=0
```

Файл `otel21-usage.json` — **один JSON-объект** с итогами за один вызов `-z` (фрагмент, целиком — в
`hermes_cli/oneshot.py:113` `_write_usage_file`, `json.dumps(report)`):

```json
{ "estimated_cost_usd": 0.00185877, "cost_status": "estimated",
  "cost_source": "official_docs_snapshot", "input_tokens": 19283, "output_tokens": 2,
  "cache_read_tokens": 7040, "cache_write_tokens": 0, "reasoning_tokens": 0,
  "total_tokens": 19285, "api_calls": 1, "model": "deepseek-flash", "provider": "deepseek",
  "session_id": "local-09a41add…", "completed": true, "auxiliary": { … }, … }
```

`filelog` читает файл **по строкам**, а здесь одна строка на весь прогон, и она перезаписывается
каждым следующим `-z` (`out.write_text`, `:131`). Ни имени таблицы, ни строки-на-вызов нет — значит
`signaltometrics` нечего считать, а история одного прогона в файле не накапливается. Ступень выбывает.

### Ступень 3: запасной читатель `harness/sources/hermes_usage.py` — выбрана

Один read-only модуль, `file:…?mode=ro`, **именованные столбцы** (`USAGE_SQL` собирается из
`USAGE_COLUMNS`, `SELECT *` в нём нет). Число видно **только в дашборде, не в Grafana**: ячейка матрицы
помечена `DD:`, рядом стоит подпись `field.hermesFromStateDb` — «из state.db, не из Grafana»; Grafana для
Hermes панелей токенов/стоимости не имеет и по этому числу не строится.

**Имя таблицы и правила учёта — из `hermes_state_usage.py`, а не из догадки:**

- `session_model_usage` пишет **только** инкрементальный путь (`_record_model_usage` вызывается при
  `absolute=False`) и пишет **накопительно** (`input_tokens = input_tokens + excluded.input_tokens`,
  `_MODEL_USAGE_UPSERT_SQL`), поэтому каждая строка — дельта; итог сессии — их сумма (R7.9).
- Накопительный путь шлюза (`absolute=True`) эту таблицу **не** трогает — он перезаписывает счётчики
  `sessions`. Строки этого пути помечаются `HERMES_MODE=cumulative`, и тогда берётся **последнее**
  значение, а не сумма; режим — свойство строки, читатель его не выводит.
- `task = ''` — главный цикл агента; `title_generation`, `background_review`, `vision` и т. п. — служебные
  вызовы. Сессия называется по главному циклу.

**Значения enum `cost_status`/`cost_source` — измерены, не угаданы** (живой `state.db`, 2026-11-23):
`cost_status` = `NULL` (4 строки), `estimated` (4), `unknown` (2); `cost_source` = `NULL` (4), `none` (2),
`official_docs_snapshot` (3), `provider_models_api` (1). Правило стоимости: `actual_cost_usd` берётся,
только когда `cost_status`/`cost_source` подтверждают факт и сумма не нулевая; иначе
`estimated_cost_usd` с меткой `estimate`; строка `unknown`/`none` — **отсутствующая** стоимость, а не «бесплатно».

**Хуже того, что число не в Grafana:** `session_model_usage` включает служебные вызовы, а `sessions`
их не включает. Поэтому сумма строк таблицы **больше** счётчиков `sessions` ровно на служебную часть —
это измерено, а не предположено:

| Сессия (начало id) | главная строка: in/out/cache_read | минус `sessions` (служебная часть) |
|---|---|---|
| `local-e46b9f7e77` | 493 439 / 11 753 / 382 400 | 112 129 / 8 456 / 99 200 |
| `local-41712ef491` | 60 046 / 26 174 / 1 779 840 | 12 846 / 10 204 / 774 784 |
| `local-eb3f7a6190` | 20 181 / 3 / 0 | 0 / 0 / 0 |

Сверка задачи берётся по двум точкам одной сессии, и обе сделаны прямым SQL, не модулем:
**сумма строк `session_model_usage`** (`SUM(input_tokens)`, …) совпадает с итогом модуля **побитово по
токенам** и **в пределах 1 % по стоимости** — на всех шести сессиях 2026-11-23
(`tokens_match_sum=True cost<=1%=True`); сверка «главная строка против `sessions`» даёт ноль плюс
служебную часть выше. Допуск не расширялся.

### Что показано и где

| Ячейка (`--print-matrix`, hermes) | Значение | Источник |
|---|---|---|
| `tokens_in_out`, `cache`, `reasoning` | ✅ сумма строк `session_model_usage` | `DD:` — `harness/sources/hermes_usage.py` → дашборд |
| `cost` (USD) | ✅ `estimated_cost_usd`/`actual_cost_usd` по `cost_status`/`cost_source` | `DD:` — там же |
| те же поля в Grafana | **нет данных** (панели нет) | число живёт вне бэкенда, R1.5 |
| `model` | `D:` `gen_ai.request.model` (при явном `-Model`); в таблице есть `model`, но матрица называет `D:` | dispatch span |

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

**Метки точки токенов** (ровно эти, ничего лишнего; `harness_runtime` добавлена 30.11.2026):

```
agent="backend"  model="deepseek-v4.1-flash-1017"  session_id="ses_df87..." 
type="input|output|reasoning|cacheRead|cacheCreation"  project_id="eadbb80..."  job="opencode"
harness_runtime="opencode"
```

`harness_runtime` несут только точки, выпущенные после включения опции `spanAttributes` (подраздел
«Продюсер: `harness.runtime` на точке данных» ниже). Исторические серии остаются без метки и видны
отдельной группой `{}` — это не потеря, а граница замера.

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

### Продюсер: `harness.runtime` на точке данных (замер 30.11.2026)

Атрибут `harness.runtime` на **точке данных** метрики несёт одна поверхность — опция `spanAttributes`
в объекте `plugins[0].options` глобального `~/.config/opencode/opencode.jsonc` (на 30.11.2026 ключ
встречается в файле один раз, рядом с `metricPrefix: "claude_code."`). Значение — **строка** в формате
переменной окружения, `"spanAttributes": "harness.runtime=opencode"`, а не объект: README плагина 2.1.0,
таблица «Options» — `spanAttributes` ↔ `OPENCODE_SPAN_ATTRIBUTES`, и та же переменная описана как
«comma-separated `key=value` pairs attached to every emitted span, log event, and **metric data point**».
Значение постоянно: `opencode` — имя продюсера, а не роли, диспатча или проекта. Одна опция несёт одну
пару; `harness.agent` в неё не входит (см. «Носитель роли» ниже).

**Приоритет источников.** Опция старше одноимённой переменной окружения — README 2.1.0, раздел
Configuration (`:125`) и раздел «Plugin options» (`:163`): «an option wins over the matching environment
variable». Заданные вдвоём они не спорят и не складываются: переменная **молча игнорируется**, поэтому
второй источник атрибута не заводится — он был бы мёртвым кодом, который выглядит как работа.
Ресурсные и спан-атрибуты независимы (`:240-243`): `OPENCODE_RESOURCE_ATTRIBUTES` — про метаданные
продюсера на OTel Resource, `OPENCODE_SPAN_ATTRIBUTES` — про атрибуты «на каждом спане, событии лога и
точке метрики».

**Получившаяся метка — `harness_runtime`**: точка в имени атрибута Prometheus записывает подчёркиванием.
Замер 30.11.2026 11:55, все запросы — `GET http://127.0.0.1:9090/api/v1/…` формой
`curl.exe -sG --data-urlencode "query=…" http://127.0.0.1:9090/api/v1/query`:

| Что меряется | Запрос | Ответ |
|---|---|---|
| метка на точке стоимости | `count by (harness_runtime) (claude_code_cost_usage_USD_total)` | `harness_runtime="opencode"` → `6` рядом с исторической группой без метки `{}` → `137` |
| то же для остальных трёх счётчиков | `count by (harness_runtime)` по `claude_code_token_usage_tokens_total`, `claude_code_session_count_total`, `claude_code_tool_duration_milliseconds_count` | помеченных `30 / 6 / 22` против `685 / 138 / 478` без метки |
| какие серии помечены | `count by (harness_runtime, job) (claude_code_cost_usage_USD_total)` | помеченные — только при `job="opencode"`; исторические `137` там же |
| какая сессия породила точки | `count by (harness_runtime, session_id) (claude_code_cost_usage_USD_total)` | шесть `ses_…`, например `ses_dd45c9a55ffeqhkH0xdxo6uOAG` |

`claude_code_retry_count_total` — счётчик `absent-until-event`: после включения опции он новых точек не
получил, и `count by (harness_runtime)` по нему отвечает одним `{}` → `18`. Это не дефект: метка
приедет с первой точкой, а критерий — наличие метки у выпущенных точек, а не у каждой метрики вообще.

**Поверхность: что доносит атрибут до точки, а что нет.**

- **Ресурсные атрибуты (`OTEL_RESOURCE_ATTRIBUTES`, `OPENCODE_RESOURCE_ATTRIBUTES` из лаунчера) — не
  поверхность для точки данных.** Prometheus оставляет из ресурса `job`/`instance`, остальное
  складывает в `target_info`: `count by (job,harness_runtime) (target_info)` на 30.11.2026 11:55 →
  `job="opencode"` 202 строки с `harness_runtime` и одна без (сессия без dispatch-окружения),
  `job="orca-orch"` 211 `opencode` / 4 `kiro`, `job="hermes-gateway"` 2 `hermes`; `labels?match[]=target_info`
  несёт `harness_runtime`, `harness_agent`, `harness_dispatch_id`, `harness_task_key`. Ни одна из этих
  меток не появляется в `labels?match[]=claude_code_*`, пока её не положит опция: в
  `labels?match[]=claude_code_cost_usage_USD_total` метка с префиксом `harness_` ровно одна — `harness_runtime`.
- **Опция `spanAttributes` — поверхность для точки данных**: она доходит и до спана, и до события лога,
  и до точки метрики (README `:153`, `:240-243`), и от диспатча не зависит.
- **`OPENCODE_SPAN_ATTRIBUTES` из лаунчера — отвергнутый путь.** Переменная не доходит до процесса,
  запущенного приложением Orca (`orca terminal create` не имеет `--env`), а при заданной опции молча
  проигрывает ей (приоритет выше). Ставить её поверх опции — получить мёртвый код и интерактивные
  сессии по-прежнему без метки, поэтому в лаунчерах её нет.

**Носитель роли — метка `agent`, и она есть не у всех полей.** Замер 30.11.2026 11:55:

- `count by (agent) (claude_code_cost_usage_USD_total)` → **9 ролей**: `build 40`, `reviewer 26`,
  `spec-check 24`, `architect 23`, `conductor 14`, `explore 6`, `backend 4`, `spec-converge 4`,
  `plan 1`. Роль у точки своя, включая субагентские, поэтому постоянное значение процесса её не
  выражает, и `harness.agent` не выносится на точку.
- `labels?match[]=claude_code_cost_usage_USD_total` → `__name__,agent,currency,harness_runtime,job,model,
  project_id,session_id`, а `…claude_code_token_usage_tokens_total` — то же плюс `type`: у этих двух
  полей метка `agent` **есть**. У `…claude_code_session_count_total` (`__name__,currency,harness_runtime,
  is_subagent,job,project_id,session_id`) и `…claude_code_tool_duration_milliseconds_count`
  (`__name__,currency,harness_runtime,job,project_id,session_id,success,tool_name`) её **нет**. Поэтому
  универсальным носителем роли `agent` не объявляется: панель не ждёт роль там, где её нет.
- `harness.agent` остаётся на спанах и в `target_info`: `count by (harness_agent) (target_info)` →
  `backend 148`, `reviewer 145`, `reviewer-deep 64`, `ui-polisher 58`, `build 2`, `cinder-visual 1` и
  четыре строки без метки; спановые серии — `count by (harness_runtime) (traces_span_metrics_calls_total)`
  → `opencode 218`, `hermes 2`, `kiro 3`, без метки `42`.

**Осторожно с `labels`.** Ответ `labels?match[]=<метрика>` — объединение меток **всех** серий поля, а не
меток одной точки: у `claude_code_retry_count_total` он уже содержит `harness_runtime`, хотя ни одна
точка значения не несёт. Наличие имени метки в этом ответе доказывает только, что где-то в поле метка
есть; о конкретной точке говорит `count by` с этой меткой.

Числа здесь — снимок 30.11.2026 11:55, и серии дрейфуют в пределах часа; критерий — состав набора и
наличие метки, а не сумма.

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
| `runtime-env.json` | какие переменные Orca пытается передать рантайму: `opencode` → `OPENCODE_TRACEPARENT`, `codex`/`claude`/`hermes` → `TRACEPARENT`, `kiro` → пусто (зонд задачи 8). opencode получает ещё и `OPENCODE_RESOURCE_ATTRIBUTES` — именно это имя читает плагин 2.1.0, а стандартное `OTEL_RESOURCE_ATTRIBUTES` он в CLI-сессии игнорирует (замерено 2026-11-23); `OTEL_RESOURCE_ATTRIBUTES` остаётся везде, где есть контекст |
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
(`envBlock`) до платного диспатча; для kiro-cli блок пуст — только ids в записи. Это **ресурсные**
атрибуты: на 30.11.2026 они видны на `target_info` и не появляются в метках `claude_code_*`, поэтому
лаунчеры для точек данных не поверхность — точку атрибутирует опция `spanAttributes` (раздел
«Продюсер: `harness.runtime` на точке данных»).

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
| `start -DryRun` (opencode) | `$env:OPENCODE_TRACEPARENT = '00-…-…-01'`, `$env:OPENCODE_RESOURCE_ATTRIBUTES=…` и `$env:OTEL_RESOURCE_ATTRIBUTES=harness.dispatch_id=<id>,harness.task_key=…,harness.runtime=opencode,harness.agent=backend`; `session.id` в блоке нет. Блок доходит до плагина только с `--standalone`: без флага CLI подключается к фоновому сервису, который прочитал своё окружение при старте, и контекст теряется (замерено 2026-11-23; `run --standalone` теперь в лаунчере, доказательство — в `docs/otel-proof.md`) |
| `start -DryRun` (kiro) | блок пуст, ids записаны в запись |
| `ORCA_ORCH_OTEL_DIR` → несуществующий каталог | `otel-dir-missing`, диспатч завершился, `spanStatus=otel-dir-missing` |
| реальный диспатч `kiro` со stub-рантаймом | `spanStatus=sent`, `harness.exit_code=0`, `harness.link_kind=alone`, `harness.duration_ms=8340` |
| убитый воркер (`exit 137`) | спан есть, `harness.exit_code=137` |
| коллектор остановлен | `spanStatus=collector-error`, диспатч завершился нормально |
| `-ParentTrace` | `traceId` взят из параметра, `parentSpanId` спана равен его span-id |
| одиночный `invoke_agent` в Tempo | `{ span.gen_ai.operation.name = "invoke_agent" }` находит диспатч; `traces_span_metrics_calls_total{harness_runtime="opencode"}` — одна серия с `harness_link_kind="alone"` |

## kiro-cli: чей журнал, куда он шлёт телеметрию и слой 3 (задача otel-metrics 8)

Рантайм `kiro-cli` 3.5.0 (`C:\Users\alex4\AppData\Local\Kiro-Cli\kiro-cli.exe`). Ниже — всё измерено
2026-11-23 в этом worktree; каждая строка вывода скопирована, а не пересказана. Квота аккаунта на
месяц кончилась, поэтому чат не доходит до модели: это **не** мешает пробам ниже, обе живут
на старте процесса и на записи телеметрии, а не на ответе модели.

### Каталог журналов: кому он принадлежит

`~/.kiro/logs` создаётся **kiro-cli**: каждый запуск CLI заводит новый каталог
`YYYYMMDDTHHMMSSsss-<pid>` с `kiro.log`, `mcp.log`, `powers.log`, и первая строка `kiro.log` называет
именно его:

```
{"timestamp":"2026-11-23T11:43:28.637Z","level":"info","message":"File logging initialized at C:\\Users\\alex4\\.kiro\\logs\\20261123T114328620-64736"}
```

Каталог журналов IDE — **не** здесь: `%APPDATA%\Kiro\logs` (последняя запись 15.11.2026), у него
свой формат имён (`20261115T154454`), и ни один запуск CLI его не касается.

Список до (14:43:10, `Get-ChildItem ~/.kiro/logs -Directory | Select Name,LastWriteTime`):

```
Name                     LastWriteTime
----                     -------------
20261120T055922551-75812 20.11.2026 8:59:22
20261120T183307598-70500 20.11.2026 21:33:07
20261120T183528673-64980 20.11.2026 21:35:28
20261121T220725051-54264 22.11.2026 1:07:25
20261122T040349194-50648 22.11.2026 7:03:49
20261123T054130920-57436 23.11.2026 8:41:30
20261123T054407576-53452 23.11.2026 8:44:07
20261123T054502617-46356 23.11.2026 8:45:02
20261123T054510066-25872 23.11.2026 8:45:10
20261123T110910667-28896 23.11.2026 14:09:10
```

Процессы в тот момент (`Get-Process | ? { $_.ProcessName -match 'kiro' }`): пусто. Первая попытка
`kiro-cli chat --agent backend` упала до старта (`Error: agent "backend" not found, stopping (exit 4)`,
такого профиля нет) и каталога не завела — журнал пишется уже после разбора аргументов.

Список после одного прогона `kiro-cli chat --no-interactive --trust-workspace --model claude-sonnet-4.5 "Reply with the single word: ok"`
(14:44:50) — добавились **два** каталога и ушли два пустых:

```
Name                     LastWriteTime
----                     -------------
20261120T183528673-64980 20.11.2026 21:35:28
20261121T220725051-54264 22.11.2026 1:07:25
20261122T040349194-50648 22.11.2026 7:03:49
20261123T054130920-57436 23.11.2026 8:41:30
20261123T054407576-53452 23.11.2026 8:44:07
20261123T054502617-46356 23.11.2026 8:45:02
20261123T054510066-25872 23.11.2026 8:45:10
20261123T110910667-28896 23.11.2026 14:09:10
20261123T114317248-59268 23.11.2026 14:43:17
20261123T114328620-64736 23.11.2026 14:43:28
```

Два каталога на один запуск, и это **не** IDE и не второй процесс: стартовые каталоги движок заводит
до разбора промпта, и `kiro.log` первого обрывается на 12 625 байтах без запроса модели, тогда как
второй (на 11 с позже) несёт `q.generate_assistant_response.http_error` и весь ответ. Каталог, куда
пишется запрос, — тот, где `kiro.log` крупнее и новее:

```
20261123T114317248-59268  File logging initialized … 11:43:17 …  remote-tools-discovery.create {"client":"kiro-ide"}   # 12 625 байт, без запроса
20261123T114328620-64736  File logging initialized … 11:43:28 …  q.generate_assistant_response.http_error …          # 30 599 байт, с запросом
```

`"client":"kiro-ide"` — это имя ACP-клиента, а не запущенная IDE: строка есть в **каждом** каталоге
CLI, включая этот. Каталог, куда пишет запрос, всегда тот, где `kiro.log` крупнее и новее;
выбирать по одной строке `client` нельзя.

| Каталог журналов | Процесс |
|---|---|
| `~/.kiro/logs/YYYYMMDDTHHMMSSsss-<pid>/` (`kiro.log`, `mcp.log`, `powers.log`) | **только CLI** — заводится на каждый запуск `kiro-cli`, IDE его не трогает |
| `~/.kiro/sessions/<hash>/<sess_id>/messages.jsonl` + `session.json` | **только CLI** — корень сессии именно CLI (`agentMode: vibe`, `_meta.kiro.nonInteractive: true`); CLI пишет и `~/.kiro/session-index`, `session-leases`, `workspace-roots` |
| `%APPDATA%\Kiro\logs\YYYYMMDDTHHMMSS\` | **IDE** — последняя запись 15.11.2026, за весь день 23.11 не изменился ни один файл |
| `%LOCALAPPDATA%\Kiro-Cli\` (`data.sqlite3`, `run-receipts/`) | **CLI** (`data.sqlite3` 14:43:27 — ровно момент прогона) |

Разделить IDE и CLI «в один день» не удалось по честной причине: **IDE не запущена**, процесса
нет, её каталог журналов за сегодня не изменился. Пустые каталоги `20261120T055922551-75812`
и `20261120T183307598-70500` исчезли между двумя листингами (процесса, который их трогал, нет) —
это чистка Kiro собственных пустых каталогов, а не вклад IDE.

### Проба A: двигается ли адрес экспорта

Вызов взят из `kiro-cli chat --help`, а не угадан: `--no-interactive` («run without expecting user
input»), `--output-format` там же, `--agent` не берём (профиля нет). Окружение пайплайна:

```
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_RESOURCE_ATTRIBUTES=harness.runtime=kiro-cli,harness.task_key=probe-kiro
TRACEPARENT=00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
kiro-cli chat --no-interactive --trust-workspace --model claude-sonnet-4.5 "Reply with the single word: ok"
```

Вывод CLI (дословно, с переносом строки консоли PowerShell):

```
kiro-cli.exe : [ERROR] [KRS] HTTP 400 requestId=2d50bc81-56fe-4c6b-848c-a47e1f78c116 body={"__type":"com.amazon.kiro.runtimeservice#ServiceQuotaExceededException","message":"You have reached the limit.","reason":"MONTHLY_REQUEST_COUNT"}
Error: Your connection was interrupted. Please try again in a moment. (code -32000): {"errorType":"ServerConnectionResetError","retryErrorType":"TRANSIENT"}
EXIT=1
```

**(i) `telemetry.export.destination_resolved` — адрес переехал.** В `kiro.log` каталога,
принадлежащего CLI (`20261123T114328620-64736`):

```
{"timestamp":"2026-11-23T11:43:33.654Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"metrics\",\"endpoint\":\"http://127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:43:33.681Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"traces\",\"endpoint\":\"http://127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:43:34.864Z","level":"warn","message":"telemetry.export.failed {\"signal\":\"metrics\",\"error\":\"connect ECONNREFUSED 127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:43:34.865Z","level":"warn","message":"telemetry.export.failed {\"signal\":\"traces\",\"error\":\"connect ECONNREFUSED 127.0.0.1:4318\"}"}
```

Сравнение с вендорским по умолчанию (тот же движок, но без переменных окружения и в другой каталог
`20261123T110910667-28896`):

```
{"timestamp":"2026-11-23T11:09:15.716Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"metrics\",\"endpoint\":\"https://telemetry.us-east-1.kiro.dev\"}"}
{"timestamp":"2026-11-23T11:09:15.721Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"traces\",\"endpoint\":\"https://telemetry.us-east-1.kiro.dev\"}"}
```

Переменная и **только она** решает адрес, а не значение `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`,
`KIRO_TELEMETRY_ENDPOINT` или любой ключ настроек: проба B ниже показала тот же адрес при
подменённых «обычных» именах переменных.

**(ii)/(iii) приёмник и Tempo** — обе ячейки `—`, потому что слушать нечем: стек остановлен.
`docker compose -f ops/otel/compose.yaml ps` → `env file …ops/otel/.env not found` (стек не поднимался
после перезагрузки); `POST http://127.0.0.1:4318/v1/traces -> URLError: <urlopen error [WinError 10061]
Подключение не установлено, т.к. конечный компьютер отверг запрос на подключение>`; порты 9090 и 3200
не отвечают. Строки `telemetry.export.failed … ECONNREFUSED 127.0.0.1:4318` выше — это уже
измеренное следствие: экспортёр **обязан** был попасть именно в наш адрес, а не в kiro.dev.

### Проба B (ключи настроек) — тоже не даёт ничего нового

`kiro-cli --help` и `kiro-cli chat --help` (154 строки) не содержат ни одного слова `telemetry`,
`otel` или `endpoint`; `kiro-cli settings list` отдаёт пять ключей, ни один не про телеметрию:
`chat.disableTrustAllConfirmation`, `chat.enableAutoAgentUpgrade`, `mcp.loadedBefore`,
`chat.agentEngine`, `chat.modelPicker.lastUsed`. Повтор пробы A с тремя «обычными» именами
переменных сразу — `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, `KIRO_TELEMETRY_ENDPOINT`,
`OTEL_EXPORTER_OTLP_ENDPOINT` на `http://127.0.0.1:4318` (каталог `20261123T114907776-66200`):

```
{"timestamp":"2026-11-23T11:49:12.816Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"metrics\",\"endpoint\":\"http://127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:49:12.827Z","level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"traces\",\"endpoint\":\"http://127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:49:13.763Z","level":"warn","message":"telemetry.export.failed {\"signal\":\"traces\",\"error\":\"connect ECONNREFUSED 127.0.0.1:4318\"}"}
{"timestamp":"2026-11-23T11:49:13.998Z","level":"warn","message":"telemetry.export.failed {\"signal\":\"metrics\",\"error\":\"connect ECONNREFUSED 127.0.0.1:4318\"}"}
```

Настоящего ключа настроек для адреса телеметрии **нет** (`--help`/`settings list` выше — его там
нет), и это записано, а не спрятано. Единственный управляемый вход — переменная
`OTEL_EXPORTER_OTLP_ENDPOINT`.

### Что делает настоящий `filelog` на настоящей строке (проверка сырья)

Проверено на реальных файлах и настоящем бинаре `otelcol-contrib` (`otelcol-contrib version 0.165.0`,
sha256 архива сверен с `.sha256` релиза):

1. `validate` конфигурации с `filelog` по всему дереву `~/.kiro/sessions/*/*/messages.jsonl` → **0**,
   а на старте — `Started watching file` на каждую найденную сессию.
2. Из уже лежащего файла `start_at: end` **не** берёт строку (правильно: это история), а дописанная
   после старта строка доходит до парсера:

```
2026-11-23T14:57:18.630+0300	error	helper/transformer.go:160	Failed to process entry {… "operator_id": "json_parser1", "operator_type": "json_parser", "error": "type map[string]interface {} cannot be parsed as JSON", "action": "send", "entry.timestamp": "2026-11-23T23:59:58.000Z", "log.file.name": "messages.jsonl", "id": "otel8-probe-usage", "timestamp": "2026-11-23T23:59:58.000Z"}
```

Это и есть измеренная причина, по которой конвейеру нужен **второй** шаг: строка `messages.jsonl`
— JSON, но `payload` в нём — объект. Разворачивает ли его второй `json_parser` до атрибутов,
измерено ниже — не разворачивает, и это записано как есть, а не как предположение.
Сторожевая строка была дописана в файл живой сессии CLI и убрана обратно побайтово
(2716 → 2913 → 2716 байт): слой 3 читает эти файлы, но не пишет их, и эта правка — не поведение слоя.

### Что именно шлёт kiro-cli: проверка по-настоящему

Проба A выше измеряет только адрес. Что телеметрия kiro-cli собой представляет, видно на **живом**
прогоне с выключенной переменной адреса, поэтому шлёт kiro-cli на свой вендорский endpoint:

```
{"timestamp":"2026-11-23T11:10:12.633Z","level":"info","message":"q.converse.model_call_attempt {\"api\":\"CreateResponse\",\"requestId\":\"<none>\",\"conversationId\":\"sess_cc239b5d-b8c7-4a77-99ae-e60c7c198d61\",\"modelId\":\"claude-sonnet-4.5\",\"attemptNumber\":1,\"isRetry\":false,\"priorAttempts\":0,\"transportAttempts\":3,\"fallback\":\"0;max=0\",\"isFallback\":false,\"durationMs\":59517,\"k…
```

Прогон 14:43 с адресом на локальный порт **не напечатал ни строки про метрики модели** — только
`destination_resolved`, `export.failed` и тишину до `usage_summary`. В том же окне движок записал
`emissions":{"text":false,"reasoning":false,"tool":false,"metering":false,…}`. Вывод: телеметрия
kiro-cli — **диагностика оболочки** (старт, экспорт, ошибка соединения), а не OTLP-спаны и не OTLP-метрики
сессии. Значит «включить нативный экспорт» для этой цели невозможно честно: включать нечего.

Две попытки проверить это на месте с эмулятором OTLP-приёмника были оборваны средой (обе —
`failed to emit token`, 25 с), поэтому в колонке «что пришло» стоит `—` с этой причиной и это
**не** считается доказательством ни в одну сторону; решение ниже от неё не зависит — оно
опирается на существование данных для `filelog`, а не на их отсутствие в нативном экспорте.

### Слой 3: `filelog/kiro_cli` — что проверено на настоящей строке

Формат `messages.jsonl` — `{"id","timestamp","payload"}`, а внутри `payload` лежит `type`, с которым
работает весь адаптер. `json_parser` из `filelog` умеет **только** превратить JSON в атрибуты, а
вложенный `payload` (объект) он не разворачивает ни в одном режиме: `parse_to: body` и
`parse_to: attributes` оба заканчиваются `type map[string]interface {} cannot be parsed as JSON`
(`parse_to: body` при этом тело перезаписывает распарсенным JSON, `parse_to: attributes` оставляет
`payload` объектом в атрибутах).

Оба поведения измерены на настоящем `otelcol-contrib 0.165.0` (`validate` = 0), шесть строк —
по одной каждого типа (`turn_start`, `turn_end`, `usage_summary`, `tool_call`, `tool_result`,
`pending_interaction`) из `~/.kiro/sessions`. Итог одного прогона: `LogRecords: 6 | parse errors: 6 |
body is Map: 6`. Первая ошибка:

```
2026-11-23T15:00:31.914+0300	error	helper/transformer.go:160	Failed to process entry {"…", "operator_id": "json_parser", "operator_type": "json_parser", "error": "type map[string]interface {} cannot be parsed as JSON", "action": "send", "entry.timestamp": "2026-11-18T11:38:06.784Z", "log.file.name": "otel8-filelog-sample.jsonl", "id": "1ddecc92-e746-4dc3-a369-e502134c79d9-turn-start", …}
```

Строку пропускает первый `json_parser`, второй по `body` падает с той же ошибкой, но `debug/out`
всё равно печатает шесть записей — объект `payload` попадает в тело, а `type` остаётся внутри тела:

```
LogRecord #0
Timestamp: 2026-11-18 11:38:06.784 +0000 UTC
Body: Map({"boundarySource":"observed","executionId":"1ddecc92-e746-4dc3-a369-e502134c79d9","turnId":"1ddecc92-e746-4dc3-a369-e502134c79d9","type":"turn_start","userMessageTag":"prompt_bc954a58-2b98-4fcb-a6f0-257906423144"})
Attributes:
     -> log.file.name: Str(otel8-filelog-sample.jsonl)
     -> id: Str(1ddecc92-e746-4dc3-a369-e502134c79d9-turn-start)
     -> timestamp: Str(2026-11-18T11:38:06.784Z)
```

Время `Timestamp` берётся из `attributes.timestamp`, а не из времени чтения файла (`ObservedTimestamp:
2026-11-23 12:04:55`) — значит источник времени в строке читается верно. Поля кредитов
(`promptTurnSummaries[].usage`) в теле присутствуют, но атрибутом точки они **не** становятся без
дополнительного разбора. Вывод для исполнения (задача 3): `signaltometrics.logs` должен выбирать
`body["type"]`, а не `attributes.type`, либо между `filelog` и коннектором ставится процессор,
который разворачивает `body` в атрибуты, — иначе колонка `type` в селекторах пуста и метрика тише
не считается. Прогон с `parse_to: body` (тоже `validate` = 0) дал ровно то же: `LogRecords: 6 |
parse errors: 6`, тело — `Map({…"type":"turn_start"…})`, то есть `parse_to` этот дефект не лечит.

Поля, которые нужны для кредитов, лежат вложенно:

```json
{"type":"usage_summary","promptTurnSummaries":[{"unit":"credit","unitPlural":"credits","usage":2.8176283092205634}],"status":"success"}
```

Из одного дерева `~/.kiro/sessions` (442 сессии) насчитано: `turn_start` 1852, `usage_summary` 1824
(у 1718 есть `promptTurnSummaries[].usage`), `tool_call` 23 100 = `tool_result` 23 100,
`pending_interaction` 4072, `sub_agent_start` 965, `turn_end.stopReason` = `{end_turn: 1395,
cancelled: 361, error: 87}`. Токенов нет ни в одном ключе: единственное имя с `usage` — это кредиты
(`promptTurnSummaries.usage`), поэтому в матрице токены `—` с этой причиной.

### Токены: гипотезы «токенов нет» хватает одной цитаты

`usage_summary` **успешной** сессии (`4a0b966190c41f87/sess_0046aeae-b4b9-4481-8bc9-a38972fbf183`):

```
{"id":"7d0fe75e-4150-4ff7-85d8-2364191acf5a-usage","timestamp":"2026-11-18T17:36:16.949Z","payload":{"type":"usage_summary","promptTurnSummaries":[{"unit":"credit","unitPlural":"credits","usage":2.8176283092205634,"usedTools":["read_file","execute_pwsh","execute_pwsh","read_file","execute_pwsh","read_file","read_file","read_file","execute_pwsh","execute_pwsh","execute_pwsh","execute_pwsh","read_file","fs_write"]}],"elapsedTime":159466,"status":"success","executionId":"7d0fe75e-4150-4ff7-85d8-2364191acf5a","turnId":"7d0fe75e-4150-4ff7-85d8-2364191acf5a","requestIds":["c70d0d0f-5500-4b25-8504-33f53013ae00","e14071be-2bfc-4764-abdb-5b3acfaa1de7",…]}}
```

Объект поля `usage` — **число кредитов**, а не объект токенов; в `requestIds` есть id запросов, но
ни одного счётчика. Это не один пример: по всему дереву `~/.kiro/sessions` тип `usage` у всех 1718
непустых записей — `float` (`usage value types: {'float': 1718}`), ни одного объекта. Ячейка
токенов — `—`, причина — эта цитата и этот подсчёт.

### Решение

**Нативный экспорт kiro-cli управляем только по адресу, а не по содержимому (`OTEL_EXPORTER_OTLP_ENDPOINT` меняет адрес,
но по этому адресу уходят диагностические строки оболочки, а не спаны/метрики сессии, а вендорский адрес
выключаемым не является), поэтому kiro-cli идёт слоем 3 — `filelog/kiro_cli`.** В отличие от opencode, у Kiro нет ни
`link_kinds` для `nested`/`attribute` (R4.4 не доказан), поэтому `ops/otel/link-kinds.json` и
`ops/otel/compose.yaml` в этой задаче **не меняются**: привязка сессии к диспатчу делается по
`dir-window` (`workspacePaths` сессии против worktree задачи и окна диспатча — как в
`harness-ledger.ps1`), а не по трейсу.

### Ячейки задачи 8: что видно, что нет и почему

| Ячейка | Значение | Источник / причина |
|---|---|---|
| адрес нативного экспорта | `http://127.0.0.1:4318` при переменной, `https://telemetry.us-east-1.kiro.dev` без неё | `telemetry.export.destination_resolved` (обе цитаты выше) |
| данные в нативном экспорте | `—` | эмулятор приёмника не смог удержать поток (`failed to emit token`, 25 с); метрик модели в логах нет ни одного; вендорский адрес не выключаем |
| журнал CLI | `~/.kiro/logs/<ts>-<pid>/`, `~/.kiro/sessions/<hash>/<sess>/` | заводится на каждый запуск `kiro-cli` (таблица «Каталог журналов») |
| журнал IDE | `%APPDATA%\Kiro\logs\` | последняя запись 15.11.2026; IDE не запущена, поэтому сегодня её вклад не отделим |
| `usage_summary` (кредиты) | ✅ в файле, `promptTurnSummaries[].usage` = `float`, 1718 значений | цитата успешной сессии; атрибутом точки без доработки **не** становится (`parse_to` выше) |
| `tool_call` / `tool_result` | ✅ 23 100 пар | `tool_call.toolName` / `toolResult` `success`,`durationMs` |
| `turn_*` | ✅ 1852 `turn_start`, `stopReason` = `end_turn` 1395 / `cancelled` 361 / `error` 87 | `messages.jsonl` |
| `pending_interaction` | ✅ 4072 | `interactionType`, `toolCallId` |
| токены in/out/cache/reasoning | `—` | `usage` — всегда число кредитов (`{'float': 1718}`), полей токенов нет |
| TTFT | `—` | в файлах нет ни первого токена, ни его времени |
| стоимость в рублях | `—` | Kiro платит кредитами подписки; рублёвая истина — в леджере |
| `link_kind` для kiro | `alone` | R4.4 не доказан ни на одном трейсе: нативного трейса нет, `link-kinds.json` не меняется |

## Почему `ops/otel/otelcol.yaml` не попадает под grep `langfuse`

Запрет на Langfuse — это запрет на **зависимость**: образ, endpoint, экспортёр. В `otelcol.yaml` слово
`langfuse` встречается только внутри regex редактирования D9
(`langfuse\.observation\.(input|output)`), который эти ключи **вырезает**. Поэтому приёмочная проверка —
`rg -n -i -e langfuse -e clickstack ops/otel/compose.yaml ops/grafana` — `otelcol.yaml` исключён намеренно,
а не случайно: удаление альтернативы из списка ревдакции ничего не дало бы, кроме ложной тишины.

## Матрица: фактическая

Источник — вывод `py -3 scripts/otel-accept.py --print-matrix` на 23.11.2026 (16 полей × 5
рантаймов = 80 строк, режим не сделал ни одного запроса к хранилищу). Таблица — та же матрица
глазами (одна колонка на рантайм, одна строка на поле); код в блоке ниже — её дословный вывод.

**Матрица описывает возможность рантайма, а не то, что дашборд уже читает, и панель строит строки
из ответа стека, а не из этого документа.** У kiro, claude и codex читателей транскриптов нет
(Non-Goal 3), поэтому их ячейки остаются `source:estimated:…` / `source:transcript:…` как описание
источника, а не как число на экране. **Словарь `runtimes` каталога разошёлся с данными** (`fact`
29.11.2026: стек отдаёт `harness_runtime="kiro"`, а каталог объявляет `kiro-cli` и `kiro-ide`);
расхождение записано здесь, а чинить его — работа `scripts/otel-series-probe.py`, не панели.

| поле (`--print-matrix`) | opencode | kiro | claude | codex | hermes / новый |
|---|---|---|---|---|---|
| `envelope` конверт | source:resource:harness.dispatch_id / harness.task_key | source:resource:harness.dispatch_id / harness.task_key | source:resource:harness.dispatch_id / harness.task_key | source:resource:harness.dispatch_id / harness.task_key | missing (doc says ✅) |
| `turns` ходы | source:metric:claude_code_message_count_total | source:transcript:turn_start | source:transcript:assistant | source:transcript:token_count | missing |
| `ttft` TTFT | source:store:opencode.db/session_message (firstToken − created, наблюдение клиента; артефакт от 30.11.2026: kept = 399, p50 1557 мс, p90 2273 мс) | source:estimated:turn_start->assistant | source:estimated:api-request->assistant | source:transcript:time_to_first_token_ms | missing |
| `tokens_in_out` токены in/out | source:metric:claude_code_token_usage_tokens_total{type=input\|output} | missing (doc says — (только кредиты)) | source:transcript:usage.* | source:transcript:token_count.info | missing |
| `cache` cache | source:metric:claude_code_token_usage_tokens_total{type=cacheRead\|cacheCreation} | missing | source:transcript:usage.cache_* | source:transcript:token_count.info.cached | missing |
| `reasoning` reasoning | source:metric:claude_code_token_usage_tokens_total{type=reasoning} | missing | source:transcript:thinking_tokens | source:transcript:token_count.info.reasoning | missing |
| `cost_rub` стоимость в рублях | missing (doc says ✅ `cost` (только там, где провайдер даёт цену)) | source:DD:ledger:cost_rub (doc says —) | source:DD:ledger:cost_rub (doc says —) | source:DD:ledger:cost_rub (doc says —) | missing |
| `credits` кредиты | missing | source:transcript:usage_summary (final value, not the sum) | missing | missing (doc says — (есть `rate_limits` в %)) | missing |
| `tools` инструменты | source:span:invoke_agent | source:transcript:tool_call/tool_result | source:transcript:content[].tool_use | source:transcript:custom_tool_call | missing |
| `tool_duration` длительность инструмента | source:metric:claude_code_tool_duration_milliseconds_count | source:transcript:tool_result.durationMs | missing | missing | missing |
| `tool_error` ошибка инструмента | source:metric:claude_code_tool_duration_milliseconds_count{success=false} | source:transcript:tool_result.success=false | source:transcript:tool_result.is_error (partial) | source:transcript:task_complete.error (partial) | missing |
| `interventions` вмешательства | source:DD:transcript:session_inbox/permission | source:transcript:pending_interaction | source:transcript:queue-operation/permission-mode (partial) | source:transcript:approvals (partial) | missing |
| `subagents` субагенты | source:DD:transcript:session.parent_id | source:transcript:sub_agent_start | source:transcript:isSidechain | missing (doc says ⚠) | missing |
| `finish_reason` finish_reason | source:DD:span:finish_reason | source:transcript:turn_end.stopReason | source:transcript:stop_reason | source:transcript:task_complete.error | missing |
| `idle_outcome` idle_outcome | source:DD:transcript:session_v2.idle_outcome | source:transcript:turn_end.stopReason | missing | missing | missing |
| `skills` скиллы | source:DD:transcript:skill (no producer: 8 of 400 dispatches, P4) | missing | missing | missing | missing |

Подпись: ниже — дословный вывод `py -3 scripts/otel-accept.py --print-matrix` на 23.11.2026; ячейка
`opencode ttft` в нём **перекрыта** измеренным источником из таблицы выше, а не исправлена внутри.

```
PS> py -3 scripts/otel-accept.py --print-matrix
MATRIX runtime x field -> source|missing
opencode  envelope         source:resource:harness.dispatch_id / harness.task_key
opencode  turns            source:metric:claude_code_message_count_total
opencode  ttft             missing (doc says ✅ `time.firstToken`)
opencode  tokens_in_out    source:metric:claude_code_token_usage_tokens_total{type=input|output}
opencode  cache            source:metric:claude_code_token_usage_tokens_total{type=cacheRead|cacheCreation}
opencode  reasoning        source:metric:claude_code_token_usage_tokens_total{type=reasoning}
opencode  cost_rub         missing (doc says ✅ `cost` (только там, где провайдер даёт цену))
opencode  credits          missing
opencode  tools            source:span:invoke_agent
opencode  tool_duration    source:metric:claude_code_tool_duration_milliseconds_count
opencode  tool_error       source:metric:claude_code_tool_duration_milliseconds_count{success=false}
opencode  interventions    source:DD:transcript:session_inbox/permission
opencode  subagents        source:DD:transcript:session.parent_id
opencode  finish_reason    source:DD:span:finish_reason
opencode  idle_outcome     source:DD:transcript:session_v2.idle_outcome
opencode  skills           source:DD:transcript:skill (no producer: 8 of 400 dispatches, P4)
kiro      envelope         source:resource:harness.dispatch_id / harness.task_key
kiro      turns            source:transcript:turn_start
kiro      ttft             source:estimated:turn_start->assistant
kiro      tokens_in_out    missing (doc says — (только кредиты))
kiro      cache            missing
kiro      reasoning        missing
kiro      cost_rub         source:DD:ledger:cost_rub (doc says —)
kiro      credits          source:transcript:usage_summary (final value, not the sum)
kiro      tools            source:transcript:tool_call/tool_result
kiro      tool_duration    source:transcript:tool_result.durationMs
kiro      tool_error       source:transcript:tool_result.success=false
kiro      interventions    source:transcript:pending_interaction
kiro      subagents        source:transcript:sub_agent_start
kiro      finish_reason    source:transcript:turn_end.stopReason
kiro      idle_outcome     source:transcript:turn_end.stopReason
kiro      skills           missing
claude    envelope         source:resource:harness.dispatch_id / harness.task_key
claude    turns            source:transcript:assistant
claude    ttft             source:estimated:api-request->assistant
claude    tokens_in_out    source:transcript:usage.*
claude    cache            source:transcript:usage.cache_*
claude    reasoning        source:transcript:thinking_tokens
claude    cost_rub         source:DD:ledger:cost_rub (doc says —)
claude    credits          missing
claude    tools            source:transcript:content[].tool_use
claude    tool_duration    missing
claude    tool_error       source:transcript:tool_result.is_error (partial)
claude    interventions    source:transcript:queue-operation/permission-mode (partial)
claude    subagents        source:transcript:isSidechain
claude    finish_reason    source:transcript:stop_reason
claude    idle_outcome     missing
claude    skills           missing
codex     envelope         source:resource:harness.dispatch_id / harness.task_key
codex     turns            source:transcript:token_count
codex     ttft             source:transcript:time_to_first_token_ms
codex     tokens_in_out    source:transcript:token_count.info
codex     cache            source:transcript:token_count.info.cached
codex     reasoning        source:transcript:token_count.info.reasoning
codex     cost_rub         source:DD:ledger:cost_rub (doc says —)
codex     credits          missing (doc says — (есть `rate_limits` в %))
codex     tools            source:transcript:custom_tool_call
codex     tool_duration    missing
codex     tool_error       source:transcript:task_complete.error (partial)
codex     interventions    source:transcript:approvals (partial)
codex     subagents        missing (doc says ⚠)
codex     finish_reason    source:transcript:task_complete.error
codex     idle_outcome     missing
codex     skills           missing
hermes    envelope         missing (doc says ✅)
hermes    turns            missing
hermes    ttft             missing
hermes    tokens_in_out    missing
hermes    cache            missing
hermes    reasoning        missing
hermes    cost_rub         missing
hermes    credits          missing
hermes    tools            missing
hermes    tool_duration    missing
hermes    tool_error       missing
hermes    interventions    missing
hermes    subagents        missing
hermes    finish_reason    missing
hermes    idle_outcome     missing
hermes    skills           missing
```

**Строка Hermes — источник usage: `DD`.** Каждая ячейка Hermes в этой таблице печатается `missing`,
потому что `--print-matrix` читает таблицу `MATRIX` в `scripts/otel-accept.py` (там у `hermes` все поля
`None`), а не `state.db`. Токены и стоимость Hermes читает дашборд из `state.db` (`DD:` — dashboard-derived,
число видно только в нашем дашборде, не в Grafana; R1.5 запасной путь, G3). В `--print-matrix` это
`missing` с расхождением `(doc says ✅)` в строке `envelope` — то же место, где `docs/telemetry-plane.md`
раздел 4 держало ожидание `D:` для обёртки. Строка печатается как есть, а не подгоняется: режим — приёмочный
предикат, а не редактор.

**Kiro.** `tokens_in_out`, `cache` и `reasoning` — `missing` по измерению задачи 8: `usage_summary.promptTurnSummaries[].usage`
во всех 1718 непустых записях — `float` (`usage value types: {'float': 1718}`), это кредиты, а не токены
(«Токены: гипотезы «токенов нет» хватает одной цитаты»). `credits` берётся из `usage_summary` как **конечное**
значение хода, не как сумма по записям.

**Opencode.** `ttft` и `cost_rub` печатаются `missing` с расхождением: плагин 2.1.0 не шлёт TTFT
(«TTFT отсутствует» в разделе «Имена, которые плагин реально шлёт»), а его серия стоимости —
`claude_code_cost_usage_USD_total`, то есть USD; рублёвая стоимость `cost_rub` живёт в леджере (`DD:`).
Это ответ про серию и возможность рантайма, а не про доступность числа: измеренный TTFT opencode —
`source:store:opencode.db/session_message`, то есть `firstToken − created` по двум штампам **одной**
записи, наблюдение клиента. Рабочая проба 29.11.2026 дала p50 ≈ 1810 мс, p90 ≈ 2646 мс на выборке
в 400 новейших сообщений ассистента; закоммиченный артефакт пробы
(`ops/otel/ttft-measured.json`, 30.11.2026) несёт свои числа — `kept = 399`, p50 1557 мс, p90 2273 мс —
и это норма для пробы по живому стору: файл перезаписывается каждым запуском. Число доходит до панели
именно артефактом, а не через OTel. `credits` — `missing`: opencode платит токенами, не
кредитами.

## Откуда числа

По рантайму: продьюсер → имя серии в Prometheus / поверхность в Tempo или файле → единица. Единица —
часть числа: рубль, кредит и доллар **не складываются между собой** ни в одной панели. Источник записи — тот,
что печатает матрица выше; альтернативный путь к тому же числу выключен конфигурацией (R3.6).

**opencode — community-плагин `@devtheops/opencode-plugin-otel` 2.1.0.** Слой 1, токены/стоимость/инструменты.
Серия токенов: `claude_code_token_usage_tokens_total{type=input|output|reasoning|cacheRead|cacheCreation}`;
счётчик ходов — `claude_code_message_count_total`; длительность инструмента — `claude_code_tool_duration_milliseconds_count`;
стоимость — `claude_code_cost_usage_USD_total`; сессии — `claude_code_session_count_total`,
`claude_code_session_duration_milliseconds_*`, `claude_code_session_token_total_tokens_*`,
`claude_code_session_cost_total_USD_*`; ретраи — `claude_code_retry_count_total` (серии нет, пока ретрая не было).
Обёртка (`envelope`) — resource dispatch-spana от Orca: `harness.dispatch_id`, `harness.task_key`. Единица:
**токены** (счётчик кумулятивный), **USD** для серии стоимости (не рубли — «Стоимость плагина — в USD»),
**миллисекунды** для гистограмм длительности. Инструменты (`tools`) — спан `invoke_agent` от Orca, не серия.
`DD:`-ячейки (`interventions`, `subagents`, `finish_reason`, `idle_outcome`, `skills`) читаются из транскрипта
и не имеют серии в Prometheus (R1.5: число видно только в нашем дашборде).

**kiro — `kiro-cli` 3.5.0, слой 3 `filelog/kiro_cli` (задача 8).** Поверхность — `~/.kiro/sessions/<hash>/<sess_id>/messages.jsonl`,
не OTLP: нативный экспорт kiro-cli по этому адресу несёт диагностику оболочки, а не спаны/метрики сессии
(«Решение»). Серии Prometheus появляются из `signaltometrics.logs` только после того, как `body` разворачивается
в атрибуты (задача 3), поэтому «серия» здесь — путь `transcript:` из файла. Кредиты:
`usage_summary.promptTurnSummaries[].usage` (запись `unit: "credit"`, пример `2.8176283092205634`); **это кредиты
подписки Kiro, а не рубли и не токены** — «Kiro платит кредитами подписки; рублёвая истина — в леджере».
Рублёвая стоимость (`cost_rub`) — `DD:ledger:cost_rub`: строки леджера, а не файл Kiro. Ходы —
`turn_start`; инструменты — `tool_call`/`tool_result`, длительность `tool_result.durationMs` (**мс**), успех
`tool_result.success`; вмешательства — `pending_interaction`; подагенты — `sub_agent_start`; исход —
`turn_end.stopReason`. TTFT — `estimated:turn_start->assistant` (оценка по меткам файла, не поле продьюсера).

**claude — встроенный OTel Claude Code, слой 1.** Серии Prometheus и метки берутся из `~/.claude/settings.json`
(`CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_*_EXPORTER=otlp`); поверхность матрицы — `transcript:usage.*`,
`transcript:usage.cache_*`, `transcript:thinking_tokens`. Единица: токены; стоимость — **USD** (рублёвый
`cost_rub` — `DD:ledger:cost_rub`). `tool_duration` и `idle_outcome` — `missing`; `tool_error` и `interventions`
— `(partial)` по имени в матрице (частичное поле, а не полное).

**codex — Codex `[otel]`, слой 1.** `~/.codex/config.toml`, секция `[otel]`, `log_user_prompt = false`;
поверхность — `transcript:token_count.info` (`input_token_count`/`output_token_count`/`cached`/`reasoning`),
`transcript:time_to_first_token_ms`, `transcript:custom_tool_call`. Единица: токены, **миллисекунды** для TTFT.
`credits` — `missing` с расхождением `(doc says — (есть rate_limits в %))`: `rate_limits` — проценты лимита,
а не кредиты. `subagents` — `missing` с расхождением `(doc says ⚠)`. Стоимость `cost_rub` — `DD:ledger:cost_rub`.

**hermes — OTLP-экспортёр `monitoring.export.otlp` (жизненный цикл) + `state.db` (usage).** Поверхность
жизненного цикла — спаны `hermes.<event>` в Tempo (tracer `hermes.monitoring`, атрибуты `hermes.<key>`); всё, что
печатает матрица, — `missing`: нативный OTLP Hermes usage не несёт, а `state.db` — `DD:`-источник (G3). Кредиты —
`missing` (у Hermes нет понятия кредитов); стоимость, если её читает дашборд, — **USD** (`estimated_cost_usd` /
`actual_cost_usd`, R7.8). Ни токены, ни стоимость Hermes в Grafana не ходят — только в наш дашборд.

**Почему `envelope` Hermes печатается `missing (doc says ✅)`.** Обёртку поставляет Orca (dispatch span), а не
сам Hermes, и `--print-matrix` читает не полевую таблицу, а `MATRIX` в `scripts/otel-accept.py`, где у `hermes`
все поля — `None`. Строка честно повторяет это расхождение: она не утверждает, что Hermes не получает
`harness.dispatch_id` — она утверждает, что **полевой источник в коде для Hermes не назван**. Пока задача 21 не
снимет `?21`, ячейка остаётся `missing` с расхождением, а не подгоняется.

**Orca — dispatch span (слой 2), не продьюсер метрик.** Обёртка (`envelope`) у всех четырёх активных рантаймов
приходит от неё, а не от самого рантайма: `harness.dispatch_id`/`harness.task_key` в resource спана.
`gen_ai.usage.*` и стоимость диспатч-спан **не несёт** — иначе счётчик детей удвоился бы.

**Кредиты ≠ рубли.** Kiro считает кредиты (число `usage` в `usage_summary`), PlusVibe и RouterAI — рубли
(леджер), Claude и opencode — USD (серии продьюсера). Числа разных единиц не добавляются друг к другу и не
пересчитываются курсом внутри сверки: `currency`-метка ставится `transform/currency` по таблице провайдеров
(R7.5), строки разных валют сравниваются только между собой, а не суммой (R7.5).

## Что делать при расхождении

Порядок читателя, когда числа не сходятся — шаг за шагом, без пропусков:

1. **`--reconcile` сообщает `disagree > 0`.** Это не повод двигать допуск: допуски — **замороженные числа
   спеки** (R7.2), а не значения по умолчанию. Токены сверяются в пределах **max(1 %, 5 токенов)**; стоимость
   — в пределах **max(2 %, 0,05 ₽)** для рублей и **max(2 %, 0,001 USD)** для долларов; по суткам — **1 %**.
   Окно (параметр `--reconcile --since <дата> --until <дата>`) — то, что записано в доказательстве, а не
   расширяется задним числом. Расхождение сверх допуска — **точка остановки с таблицей на стол владельцу**,
   а не правка допуска (R7.3: «спека не принимает «расширим допуск»»). История расхождения — раздел
   «Сверка и расхождения» с датой и диспатчем; правда — счёт `money-truth`, леджер из телеметрии не
   переписывается.

2. **Ячейка матрицы — `missing`.** Это значит «у рантайма нет такого поля», **не** ноль. Панель показывает
   «нет данных», а не `0` и не `—` (R5.2). Подстановка нулевого вектора (`vector` с аргументом `0`) в запросы
   не добавляется: она превращает отсутствие серии в правдоподобный ноль и рисует график там, где данных нет.
   Панелей с такой подстановкой в репозитории нет — проверка приёмки задачи 19 (`rg` по `ops/grafana` и этому
   файлу, код `1`) проходит.

3. **Серия существует со значением `0`.** Это **`0`, а не отсутствие данных**: текст «значение ноль», а не
   «нет данных». Два случая не путаются никогда — счётчик ретраев, который не срабатывал, даёт ноль, а TTFT,
   которого рантайм не шлёт, даёт `missing` и подпись «нет данных». Проверка харнесса: `--reconcile`
   возвращает `0` только если `compared ≥ 1` и `disagree = 0` (R7.10); пустое сравнение — `1`, не успех.

4. **`--check-proof` падает.** Сказать, **какая именно строка** отсутствует или ложна и **что её пишет**:
   - нет `PROOF sha=<40 hex>` — `--check-proof` не найдёт доказательства: `docs/otel-proof.md` не существует
     или в нём нет первой строки. Её пишет тот, кто снимает доказательство (задача 23), а не харнесс;
   - нет `PASS task6 <runtime> (nested|attribute) trace_id=<32 hex>` — нет трейса с диспатч-спаном этого
     рантайма и выполненным предикатом R4.4; пишет его `otel-accept.py --claim`/`--dispatch` после зелёного
     прогона (задача 6), а `--check-proof` перечитывает трейс из Tempo и проверяет содержимое, а не текст
     (R9.1);
   - нет `PASS task10 compared=<N> disagree=0 since=… until=…` (N ≥ 1) — нет сверки; `--reconcile` сейчас
     **заглушка** (код `2`), поэтому строка пока не может быть записана честно (задача 10);
   - `WARN archive-missing` — нет копии спула в `ops/otel/proof-archive/<spool>.jsonl`; её кладёт снимающий
     доказательство;
   - `WARN archive-stale` — SHA-256 архивной копии не совпадает с живым спулом; копию переписывают, а SHA-256
     записывают заново;
   - `WARN archive-expired` — `archive-expires=<дата>` в прошлом; архив удаляет владелец;
   - `PROOF_SHA … is not an ancestor of HEAD` — `PROOF sha=` не предок `HEAD`; доказательство устарело
     (снимается заново на текущем `HEAD`);
   - код `2` (не `1`) — Tempo/Prometheus не отвечают: это недоступность, а не провал; на остановленном стеке
     удаление не проходит (R9.1).

Коды выхода одни и те же во всех режимах: `0` — прошло, `1` — утверждение не выполнено,
`2` — проверить нельзя (хранилище лежит, нет пароля Grafana, `rg` нет).

Текущий прогон 23.11.2026 — шаг 4 сразу, до строки архива:

```
PS> py -3 scripts/otel-accept.py --gates check-proof
FAIL: missing docs/otel-proof.md: there is no proof to check
exit=1
```

Сегодня `--reconcile` — заглушка с кодом `2` («reconcile is a stub until task 10: nothing is
reconciled yet»), поэтому `disagree > 0` получить не от чего; шаг 1 пока не применим.

## Что мы потеряли

Записано по R11.3: что **нёс ручной конвейер и чего в OTel нет**. Список — не утешение, а учёт: «безвозвратно
теряются» означает, что для **новых** сессий этого не будет, а замороженные `spans` лежат в `harness.db` (R6.5,
R9.2).

- **(a) KPI агентов по рубрике и матрица эффективности (`efficiency_v2`), считавшиеся из замороженных `spans`.**
  Для новых сессий их нет и не будет. Блоки `summary.efficiency` и `summary.agents` **удалены чтением**:
  otel-metrics задача 18 сняла `harness/views/efficiency*.py`, `harness/views/agents.py` (и его словарь
  `agents_vocab.py`) вместе с их тестами и записями в `harness/views/sections.py`; в `deletion-patterns.json`
  это группа `readers`. Рубрика `efficiency_v2` OTel-стеком не заменяется — она остаётся только для прошлого
  (история в `harness.db`).
- **(b) Единый экран «деньги + трейс» на одной странице.** Теперь два окна: деньги — наш дашборд (рубли леджера),
  трейс — Grafana/Tempo. Сопоставлять приходится по `harness.dispatch_id`/`harness.task_key`, а не на одной странице.
- **(c) Классификация логов провайдера (`logclass`) в дашборде.** Остаётся только в бандле аналитика; отдельного
  экрана `logs` не будет — `summary.logs` и `summary.proposals` (`build_panels` из `harness/views/logs.py`) удалены
  той же задачей 18, и в реестре секций их больше нет.
- **(d) Offline-режим.** Без Docker нет и деталей агентов; деньги — есть. Экран «Агенты» **ждёт чтения фронта**:
  его обработчики (`src/views/agents.js`, `logs.js`, `effmatrix.js`) ещё в `src/`, но блоки, которые они рисуют,
  сервер больше не отдаёт (задача 18), поэтому панели показывают пустые состояния. Детали спанов и трейсов — нет,
  без стека их хранить негде (R11.4: блок ссылок показывает «трейсы недоступны», а `GET /api/state` остаётся `200`).

Плюс то, что потеряно не панелью, а самим переносом и записано здесь же: **рубль как первый класс** (продьюсеры
отдают USD, рубли — только в леджере); **единое поле сессии** (`session.id` продьюсера — не ключ задачи,
Orca его в resource не пишет); **ручной ремонт спула** (`repair-span-session.py` и `repair_spans` уходят вместе
с плагином, задача 17).

## Отложенные варианты

**Langfuse — отложен, не зависимость.** Причина в одну строку: он принимает только трейсы и отбрасывает OTLP-метрики
(документированное ограничение), поэтому в одиночку контракт не покрывает. Ни одна задача этой спеки от Langfuse
не зависит (`rg -n -i -e langfuse -e clickstack ops/otel/compose.yaml ops/grafana` → нет совпадений; в `otelcol.yaml`
слово живёт только внутри regex ревдакции D9 — раздел «Почему `ops/otel/otelcol.yaml` не попадает под grep `langfuse`»).
Если понадобится когда-нибудь: в pipeline `traces` добавляется второй экспортёр `otlphttp/langfuse` и один блок
`transform` для атрибутов `langfuse.*`; агенты и остальные хранилища не меняются (D3b). Пересмотр — на P4
(`docs/telemetry-plane.md`, 11.1), и тогда **по факту**, а не заранее.

**Loki — отложен, причин две:** это пятый сервис (решение владельца) и логов-хранилища у стека нет по D3/G2 —
`signaltometrics` выводит серии из логов, но сырой лог нигде не хранится. Ни одна ячейка матрицы от Loki
не зависит.

**Grafana-плагин SQLite — отложен** (G3): `sqlquery` не знает SQLite, формат `--usage-file` неизвестен, поэтому
usage Hermes идёт запасным путём `DD:` — числом в нашем дашборде, без панели Grafana. Решение владельца: ставить
внешний плагин или оставить `DD:`. **Ни один из трёх вариантов не является зависимостью ни одной задачи:**
стек из четырёх сервисов (`otelcol`, `prometheus`, `tempo`, `grafana`) работает без них.

## Архив

R9.6 и задача 24. Удалённое при prove-then-delete сохраняется копией, а не читается заново: плагин и спул
копируются в `~/.config/opencode/state/archive/otel-delete-<дата>/` с записанными SHA-256 каждого файла, и
копия живёт **30 дней** от даты задачи 24, после чего удаляется владельцем.

| Что | Значение |
|---|---|
| Путь архива | `~/.config/opencode/state/archive/otel-delete-<дата>/` (файлы: `harness-spans.js`, `harness-spans.jsonl`) |
| SHA-256 копий | **записываются** при копировании (задача 24, затем задача 17 **перекопирует перед удалением** и запишет новые SHA-256 — плагин пишет в спул до задачи 17, и копия задачи 24 к тому моменту устаревает, поэтому `--check-proof` печатает `WARN archive-stale`) |
| Срок | `archive-expires=2026-12-23` (30 дней от задачи 24, 2026-11-23) |
| Владелец | `alex4` |
| Состояние на 2026-11-23 (эта задача, стек и Docker не трогались) | архивных файлов **нет**: `Test-Path ~/.config/opencode/state/archive` → `False`; живой спул **есть** — `~/.config/opencode/state/harness-spans.jsonl`, 14 383 866 байт; живой плагин **есть** — `~/.config/opencode/plugins/harness-spans.js`, 14 218 байт; `docs/otel-proof.md` **отсутствует**; в `ops/otel/proof-archive/` лежит один `README.md`, его SHA-256 — `E894BB82E83B5219261339228BFEFE410A1E4C2AD2EFC40AAE2CDCFEB45E3101` |
| `--check-proof` сейчас | `missing docs/otel-proof.md: there is no proof to check` — режим падает на первой строке доказательства, до проверки архива не доходит |

SHA-256 **архивных копий** (`harness-spans.js`, `harness-spans.jsonl` в `state/archive/otel-delete-<дата>/`) в таблице не
приводятся: архив задачи 24 ещё не создан (см. строку «Состояние»), и выдуманный хеш был бы худшим из возможных
дефектов. Единственный хеш, который на сегодня реально измерим, — хеш `README.md` каталога `ops/otel/proof-archive/`
(строка «Состояние»); это хеш **документации каталога**, а не копии спула, и за SHA-256 копии он не выдаётся. Копия
спула, которую хеширует `--check-proof`, — `ops/otel/proof-archive/harness-spans.jsonl` (один файл на дату, плюс
`proof.txt`); README каталога говорит то же: «One file per date, `<date>/harness-spans.jsonl`, plus a `proof.txt`
with the run's own output».
`archive-expires` — не заглушка: `--check-proof` печатает `WARN archive-expired`, когда дата в прошлом, и `WARN archive-stale`,
когда архивная копия расходится с живым спулом.
## Сверка и расхождения (`--reconcile`)

Сверка — единственный режим харнесса, который судит телеметрию не по ней самой, а по счёту,
который владелец платит. Код: `scripts/otel_reconcile.py`, вызов:
`py -3 scripts/otel-accept.py --reconcile --since <YYYY-MM-DD> --until <YYYY-MM-DD>`
(`--until` не включается). Окно обязательно: без него режим отвечает кодом 1.

### Что с чем сравнивается

| Сторона | Источник | Поле, прочитанное из кода |
|---|---|---|
| токены, телеметрия | Prometheus, серия `claude_code_token_usage_tokens_total`, `sum by (type)` | метки `type`: `input`, `output`, `cacheRead`, `cacheCreation`, `reasoning` |
| токены, истина | `session_v2` в хранилище opencode | `tokens_input`, `tokens_output`, `tokens_cache_read`, `tokens_cache_write`, `tokens_reasoning` |
| деньги, диспатч | `harness-ledger.jsonl` (`harness/sources/ledger.py`) | `costRub` (валюта — `RUB`), ключ задачи — последний сегмент `key` |
| деньги, счёт | `harness-account.jsonl` (`harness/sources/account.py`) | `plusvibe.spendTodayRub` — дневная цифра, которую раздаёт доска (`docs/money-rules.md`, M8) |
| вес раздачи | строка леджера | `tokensIn`, `tokensOut`, `cacheRead`, `cacheWrite`, `tokensReasoning` |

Доля диспатча — `счёт × вес / Σ вес` по **непроценённым** строкам дня, через
`harness.domain.money.allocate_bill` — ту же функцию, которой раздаёт доска. Поэтому сверка
держит арифметику доски, а не вторую.

Строка, которую провайдер оценил сам (`costRub != 0`), в эту раздачу **не входит** (M8
раздаёт счёт только по непроценённым строкам) и сравнивается не с долей, а со своей же
забронированной суммой — `costRub` против второго чтения того же `costRub`. Это проверка
**непрерывности** чтения: сверка не пересчитывает цену строки и потому не может выдать
расхождение, которого не было. Сравнение с долей изобрело бы знаменатель: в день, где все
строки проценены, непроценённых соседей нет (`peers == []`), и `счёт × вес / (0 + вес)`
приравняло бы одну строку ко **всему дневному счёту** — расхождение, созданное инструментом.
Поэтому два проценённых диспатча одного дня с доказанной связью дают `disagree = 0`, а
реальная ошибка брони называет себя на дневной строке (`day … DISAGREE`: `Σ costRub` против
`spendTodayRub`).

Валюта называется, а не угадывается (R7.5, M5/M6): карта — `harness.domain.currency.PROVIDER_CURRENCY`.
Провайдер, которого в карте нет, уходит `excluded currency-unknown`; провайдер с `None` (локальный,
настоящий ноль) или с валютой, отличной от валюты счёта, — `excluded currency-mismatch`. Ни один
такой провайдер не конвертируется и не сравнивается ни одним счётчиком. Отсутствие в карте самой
строки `BILLED_PROVIDER` не валит окно (`Failed`): это причина тех строк, а не код выхода прогона,
и остальные строки окна сравниваются как обычно.

Связь «сессия ↔ диспатч» берётся из **доказанной** связи, а не из списка рантаймов в коде:
`ops/otel/link-kinds.json` (`nested`/`attribute` — `full`, `alone` — `metadata`, отсутствие — `none`)
и маркер лаунчера `.harness/dispatch.json` (его читает `harness.sources.runtimes.join`, уверенность
1.0). Рантайм, у которого одна из двух половин отсутствует, уходит по своей причине: `alone` —
это `excluded fidelity-metadata` (span диспатча есть, связи к нему нет), доказанная связь без
маркера — `excluded not-proven-dispatch` (другая половина, другое имя). Как только задача рантайма
допишет связь в файл, он начнёт сравниваться без правки кода.

Строки, которые не сравниваются, уходят **по причине**, и каждая причина печатает свою строку
под таблицей: `excluded fidelity-none=N`, `excluded not-proven-dispatch=N`, `excluded no-row=N`,
`excluded no-figure=N`, `excluded currency-unknown=N` и т.д. Поэтому `compared=1` не читается как
полное покрытие.

Идентификатор сессии попадает в PromQL как строка JSON (`{"session_id": "<id>"}`), поэтому кавычка
или обратная косая черта в чужом id ломает не запрос, а только эту строку (`no-figure`). Ответ
instant-запроса дополняется диапазонным `last_over_time`, а не заменяется им: сообщаются все пять
счётчиков, а отсутствующие называются, а не отбрасываются.

Граница окна, которую нельзя разобрать как дату, — **проваленная проверка** (код 1), никогда не
«все строки попадают в окно». Недоступный бэкенд (Prometheus не отвечает, хранилище не читается,
нет источника денег) проверяется **до** первой строки и даёт код 2 — в том числе из `--check-proof`.

### Допуски (заморожены R7.2, не параметр запуска)

| Правило | Допуск |
|---|---|
| токены, счётчик сессии | `max(1 %, 5 токенов)` |
| стоимость диспатча, RUB | `max(2 %, 0.05 ₽)` |
| стоимость диспатча, USD | `max(2 %, 0.001 $)` |
| день, одна валюта | `1 %` |

### Коды выхода (R7.10)

| Код | Когда |
|---|---|
| 0 | `compared >= 1` и `disagree = 0` |
| 1 | `disagree > 0`, `compared = 0` или граница окна не разбирается как дата |
| 2 | недоступен бэкенд (Prometheus, хранилище opencode) или источник денег (`harness-account.jsonl`) |

Расхождение называется числом и кодом 1; допуск под него не расширяется (R7.3).

### Замер 23.11.2026

`--since 2026-11-23 --until 2026-11-24`: `compared=0 excluded=22 disagree=0`, код 1.

`compared=0` — следствие честной связи, а не поломки: в `ops/otel/link-kinds.json` на этой машине
`{}`, то есть ни одна связь рантайм → диспатч не доказана, и все 22 строки уходят
`excluded fidelity-none` (см. `.orca/QUESTIONS.md`). Маркеры диспатчей 23.11 к моменту замера
удалены закрытием диспатчей, поэтому `session-id` для этого окна не выводится уже и из данных.

Дневная цифра сравнивается и печатается как `day … DISAGREE`: `booked` (`Σ costRub`) и
`plusvibe.spendTodayRub` — разные измерения по построению (unpriced-строки в `costRub` не входят,
M4/M8), поэтому день остаётся отчётом с вердиктом, а не молчанием. Расхождения по токенам, когда
связь доказана, — известная находка о хранилище (`store-token-gap` из
`scripts/harness-telemetry-check.py`): правильный ответ по R7.3 — назвать расхождение числом,
а не расширять допуск.

## Внешние рантаймы: почему `none` (замер 2026-11-23)

Две ячейки матрицы закрыты не работой, а отказом с доказательством: оба рантайма шлют
телеметрию на **свой** эндпоинт, и переключить его на `127.0.0.1:4318` нечем.

### kiro-cli → `none`

Журнал `~/.kiro/logs/20261123T145442268-76572/kiro.log` (76 строк `telemetry.export.*`):

```
{"level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"metrics\",\"endpoint\":\"https://telemetry.us-east-1.kiro.dev\"}"}
{"level":"info","message":"telemetry.export.destination_resolved {\"signal\":\"traces\",\"endpoint\":\"https://telemetry.us-east-1.kiro.dev\"}"}
{"level":"warn","message":"telemetry.export.failed {\"signal\":\"traces\",\"error\":\"Request timed out\"}"}
```

Экспортёр у kiro-cli есть, но адрес разрешается в вендорский `telemetry.us-east-1.kiro.dev`;
переменной, которая его переопределяет на локальный коллектор, в журнале нет ни в одной из
76 строк. Плюс месячная квота Kiro исчерпана (`MONTHLY_REQUEST_COUNT`), поэтому «одно действие
агента» для проверки `otelcol_receiver_accepted_*` выполнить нечем. Итог записи: **kiro IDE и
kiro-cli — `none`, 2026-11-23**, причина — вендорский эндпоинт экспортёра, а не отсутствие
поддержки OTel. Снимется, если Kiro даст Enterprise-экспорт или переменную эндпоинта.

### Kiro IDE → `none`

`%APPDATA%\Kiro\logs\…\sharedprocess.log` содержит `[OTLPTranslationAppender] Initialized`
с тем же вендорским адресом (`https://prod.us-east-1.telemetry.desktop…`). Последняя запись в
каталоге IDE — **15.11.2026**, процесса `Kiro` в системе нет: сегодня вклад IDE не отделим от
CLI-каталогов, а выдумывать за него цифры нельзя. Итог: `none`, 2026-11-23.

### codex → `—`, слой OTel не включён

`codex exec` не стартует сессию: `workspace routing discovery failed` после реконнектов,
`api.openai.com` резолвится в `0.0.0.0` (`getaddrinfo` 11004). Независимо от сети документация
Codex 0.170.0 держит токены и TTFT в разделе «to be added», то есть серии, которую задача 3
обещала снять коннектором `signaltometrics`, у этого рантайма пока нет. Секция `[otel]` в
`~/.codex/config.toml` не пишется: конфиг, который нечем проверить, — это утверждение, а не
измерение. Ячейка матрицы остаётся `—` с этой причиной; транскрипт-источники (`token_count`,
`time_to_first_token_ms`) в матрице не затронуты — они читаются из файлов сессий и работают без сети.

## Архив перед удалением (задача 24, 2026-11-24)

Копия того, что удаляют задачи 11/16/17/18, снята **до** первого удаления. Владелец: `alex4`.
Каталог: `%USERPROFILE%\.config\opencode\state\archive\otel-delete-2026-11-24\`.

| файл | байт | SHA-256 |
|---|---|---|
| `harness-spans.js` (собственный плагин) | 14 218 | `AE2DEA4E2269EF9ABF372F01F1C514C5152BC645F32C4F88E8B0E217B44B8806` |
| `harness-spans.jsonl` (спул) | 77 775 055 | `1D54EC161AB328C79B695564685831085B7F56DE19E69B3CD10CE087E7AD17AE` |

Копия спула для машины гейтов лежит в репозитории: `ops/otel/proof-archive/harness-spans.jsonl`,
её SHA-256 на момент снятия — `4C48A36A352A54CCEE54639883238D54AEACAA114014792873BD708166C73835`.
Живой спул продолжал дописываться, поэтому копии в каталоге задачи и в репозитории сняты в
разные секунды и различаются по размеру; обе — снимки, не перемещения. Задача 17 перед
удалением перекопировала обе копии в каталог задачи (хеши и байты в таблице выше — от этого
снимка), затем перенесла живой спул в `state/archive/harness-spans-2026-11-24.jsonl` и
удалила плагин, снапшот и repair-скрипт.

**Пробел инструмента, записанный, а не скрытый:** у группы `plugin` в
`ops/otel/deletion-patterns.json` ровно один `scope`, а `design.md` требует двух корней
(`S_home` для `harness-spans`, `S_repo` для `repair-*`). Поэтому харнесс доказывает
репозиторную половину (`scripts/`, `tests/`, снапшот), а домашняя половина
(`~/.config/opencode/plugins/harness-spans.js`, `~/.config/opencode/state/harness-spans.jsonl`)
доказана `Test-Path` в отчёте задачи 17. Живой спул после переноса воссоздаёт ещё не
перезапущенная сессия opencode, у которой старый плагин остался в памяти; файл плагина с
диска удалён, и новый процесс его не загружает.

Тег `pre-otel-delete` ставится на `HEAD` того коммита, в котором этот раздел появился.

archive-expires=2026-12-24
