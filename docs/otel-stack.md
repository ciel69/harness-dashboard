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
  `'prometheusremotewriteexporter.Config' has invalid keys: sending_queue`). Спека в `design.md` содержала
  `sending_queue: { storage: file_storage }` — на этой версии ключ убран; см. «Сценарий очереди» ниже
  и открытый вопрос в `.orca/QUESTIONS.md`.
- `resource_to_telemetry_conversion` помечен deprecated (предупреждение, не ошибка); работает.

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

## Smoke-тест (`install.ps1 -SmokeTest`)

Один OTLP/JSON POST со спанами на `http://127.0.0.1:4318/v1/traces` и метриками на `.../v1/metrics`,
затем ожидание спана в Tempo (`/api/search`) и метрики в Prometheus (`/api/v1/query`).

```
==> Smoke test
==> POST trace traceId=205c004956094c8788f3b48e60a436b8
==> POST metric smoke.metric.value value=11106
==> Waiting up to 60 s for the span in Tempo
==> Waiting up to 90 s for the metric in Prometheus
    span found: 1 trace(s)
    metric found: 1 series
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
120 с найти все 20+20.

```
PS> docker compose -f ops/otel/compose.yaml stop prometheus
 Container otel-prometheus-1  Stopped
# POST 20 спанов на :4318/v1/traces  и 20 метрик на :4318/v1/metrics  (все POST -> 2xx)
PS> docker compose -f ops/otel/compose.yaml restart otelcol
 Container otel-otelcol-1  Started
PS> docker compose -f ops/otel/compose.yaml start prometheus
 Container otel-prometheus-1  Started
```

Результат (воспроизведено дважды, runId `0106c7a3...`):

```
Tempo  /api/search  { span.harness.queue.id = "<runId>" }  -> 20 трейсов   ✅
Prometheus /api/v1/series match[]=queue_metric_value_total{harness_queue_id="<runId>"} -> []   ❌ 0 из 20
```

Лог коллектора (причина потери метрик):

```
otelcol-1 | error  internal/queue_sender.go:57  Exporting failed. Dropping data.
  "otelcol.component.id":"prometheusremotewrite","otelcol.signal":"metrics",
  "error":"Post \"http://prometheus:9090/api/v1/write\": ... Client.Timeout exceeded while awaiting headers",
  "dropped_items": 20
```

**Итог сценария очереди:**

- **Трассы:** очередь `otlp/tempo` персистентна (`sending_queue: { storage: file_storage, queue_size: 5000 }`);
  все 20 спанов переживают рестарт коллектора при недоступном бэкенде. ✅ R6.2 для трейсов.
- **Метрики:** экспортёр `prometheusremotewrite` в `0.165.0` **не имеет персистентной очереди** — при
  недоступном Prometheus все 20 точек **отбрасываются** (`dropped_items: 20`), в секундах после старта
  Prometheus серии нет. ❌ R6.2 для метрик не выполняется конфигурацией; это точка остановки —
  см. `.orca/QUESTIONS.md` (нужно решение: очередь для метрик либо принятие потери окна).

**Окно потери** (R6.2): метрики, отправленные рантаймом, пока `prometheus` недоступен, **теряются** полностью
(коллектор не буферизует их на диск). Трассы на это окно не теряются.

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
- Все четыре сервиса: `restart: unless-stopped`.
- Проверка после перезагрузки: `docker compose -f ops/otel/compose.yaml ps` → 4 сервиса `running`;
  `Test-NetConnection 127.0.0.1 -Port 4318` → `TcpTestSucceeded : True`.
  (Healthcheck'ов в compose нет — «healthy» недостижимо и не требуется.)
