# Design: otel-metrics

## Обзор

Мы перестаём писать собственные плагины, спулы и разборщики: используем стандарт OpenTelemetry и готовые
компоненты. Три слоя продьюсеров (все стандартные, ни одного нашего парсера), одна точка сбора, **один готовый стек Grafana из четырёх
сервисов в одном compose**, дашборд ссылается в Grafana. Дашборды Grafana лежат в репозитории как JSON.

```
 СЛОЙ 1: native OTLP                 СЛОЙ 2: Orca                      СЛОЙ 3: чужие хранилища
 opencode  (plugin 2.1.0) ──┐        orca-orch.ps1 start/close         kiro-cli messages.jsonl ──┐ filelog (только если слой 1
 codex     ([otel] toml)  ──┤        └─ один OTLP/JSON POST (dispatch)  ┐ hermes state.db (usage) ──┤ не несёт поле, D10) / D8
 claude-code (env, beta)  ──┤                                         │                            │
 hermes (monitoring.export  ┤                                         │                            │
   .otlp: lifecycle spans)  ┤                                         │                            │
 kiro-cli (зонд D10: родной ┤                                         │                            │
   экспортёр, ?8)           ┤                                         │                            │
 kiro IDE  (Enterprise    ──┤                                         │                            │
   daily export, ?9)        │                                         │                            │
                            ▼                                         ▼                            ▼
      ┌──────────────────────────────── compose: ops/otel/compose.yaml (4 сервиса) ────────────────────────────┐
      │  1. otelcol (otelcol-contrib)  127.0.0.1:4318 http / :4317 grpc ; собственные метрики :8888 (внутри сети)│
      │     receivers: otlp, filelog/*                                                                            │
      │     processors: memory_limiter, redact (span/spanevent/log), transform/semconv, transform/currency,      │
      │                 deltatocumulative, transform/dropsession, batch                                           │
      │     connectors: spanmetrics (спаны -> метрики), signaltometrics (логи -> метрики)                         │
      │     exporters: otlp/tempo (traces), otlphttp/prometheus -> /api/v1/otlp (metrics; queue and retries come from the OTLP exporter)                                       │
      │                 │ traces                                   │ metrics (+ scrape otelcol:8888)              │
      │                 ▼                                          ▼                                               │
      │  2. tempo (хранилище трейсов)               3. prometheus (хранилище метрик, remote-write receiver)       │
      │                 └───────────────┬──────────────────────────┘                                               │
      │                                 ▼                                                                          │
      │  4. grafana (единый UI; datasources и дашборды — из файлов ops/grafana/**)  127.0.0.1:3000                  │
      └──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
                                        │ ссылки (GRAFANA_BASE)
                                        ▼
       harness-dashboard: деньги/леджер/orca/evals остаются как есть; панели агентов/эффективности/логов/сессий -> ссылки
       scripts/otel-accept.py (+ scripts/otel_gates.py) читает Prometheus, Tempo и Grafana по HTTP (приёмка, не продукт)
```

## Решения

**D1. Продьюсеры.** Слой 1: `@devtheops/opencode-plugin-otel` ровно `2.1.0` (peer `@opencode/plugin >= 2.0.0`), `[otel]` Codex, встроенный OTel
Claude Code, нативный OTLP-экспортёр Hermes (`monitoring.export.otlp`, жизненный цикл), родной экспортёр kiro-cli, **если** зонд D10 покажет, что он
управляем. Слой 2: dispatch span от Orca (D5). Слой 3: `filelog` для kiro-cli — только для полей, которых нет в родном экспорте — и ступени D8 для usage Hermes.
Наш плагин `harness-spans.js`, спул, читатель, live-проход и словарь событий удаляются.

**D2. Транспорт.** `otelcol-contrib` — единственная точка сбора, первый из четырёх сервисов compose (контейнер, а не Windows-служба). Агентам известен
только `127.0.0.1:4318` (gRPC `:4317` — для рантаймов, у которых он единственный). Смена бэкенда = правка `ops/otel/otelcol.yaml` и
перезапуск контейнера; агенты не трогаются.

**D3. Бэкенд: стек Grafana, четыре сервиса в одном compose** (решение владельца, заменяет прежние «Langfuse + ClickStack»).
- `otelcol-contrib` — точка входа OTLP.
- **Prometheus** — хранилище метрик (`otlphttp/prometheus` из коллектора в его OTLP-приёмник `/api/v1/otlp`; сервер запущен с `--web.enable-otlp-receiver` и `--web.enable-remote-write-receiver`; на пине 0.165.0 у `prometheusremotewrite` нет очереди, и 20 метрик терялись при остановленном Prometheus, тогда как 20 спанов выжили; дополнительно скрейпит собственные метрики коллектора `otelcol:8888`,
  чтобы R1.1 имел проверяемую поверхность). Несёт: счётчики токенов по типам (`input`/`output`/`reasoning`/`cacheRead`/`cacheCreation`), счётчики стоимости, гистограммы
  `*.tool.duration` (процентили), счётчики ретраев, счётчики и гистограммы сессий, а также метрики `spanmetrics` (из спанов) и `signaltometrics` (из логов).
- **Tempo** — хранилище трейсов (`otlp`-экспортёр коллектора): трейс на промпт/диспатч, tool-спаны с длительностями, TTFT там, где рантайм отдаёт его только в трейсе.
- **Grafana** — единый UI; datasources и дашборды подключаются **файлами** (`provisioning`), перестройка без кликов.
Причина решения: Langfuse принимает только трейсы и отбрасывает OTLP-метрики (его документированное ограничение), поэтому прежний D3 требовал второго бэкенда
(ClickStack), то есть семь контейнеров Langfuse плюс ClickStack на одной рабочей станции — эксплуатационная нагрузка, которую владелец явно отверг.
Стек Grafana хранит и метрики, и трейсы, один вендор, четыре контейнера, дашборды — файлы. Хостинг (Grafana Cloud free OTLP) — зафиксированная альтернатива:
наружу ушли бы `host.name`, `os.*`, пути репозиториев/worktree, task key, имена моделей и инструментов (R8.4); не по умолчанию, переход — смена экспортёров
в `otelcol.yaml`.

**D3b. Langfuse — ОТЛОЖЕННЫЙ вариант, не зависимость ни одной задачи.** Что даёт: более приятный UI на уровне промпта. Почему отложен: принимает только трейсы
(метрики отбрасывает), поэтому в одиночку не покрывает контракт; самохостинг — семь контейнеров. Если когда-нибудь понадобится: в пайплайн `traces` добавляется
второй экспортёр `otlphttp/langfuse` (HTTP, Basic Auth, заголовок `x-langfuse-ingestion-version: 4`) и один блок `transform` для атрибутов `langfuse.*`; агенты и
остальные хранилища не меняются. Ни одна задача этой спеки ни от Langfuse, ни от ClickStack не зависит (`rg -n -i -e langfuse -e clickstack ops/ scripts/ harness/` пусто;
в спеке слово допустимо только в этом разделе, разделе отложенных вариантов и в строке исторического обоснования).

**D4. Дашборд.** Панели агентов/эффективности/логов/сессий заменяются ссылками в Grafana (и семью закоммиченными дашбордами). Пересоздавать графики поверх
metrics API в нашем JS — ровно то колесо, которое убираем.

**D5. Корреляция (Orca — единственный, кто знает всё про диспатч).** Orca генерирует W3C trace id на диспатч, инъецирует его воркеру и в конце эмитит dispatch span.
**Эмиссия — один POST OTLP/JSON** (`Invoke-RestMethod -Method Post http://127.0.0.1:4318/v1/traces -ContentType application/json`) из функции `Send-DispatchSpan` в
`orca-orch.ps1` (≤ 40 строк, без библиотеки и без очереди повторов). `otel-cli` из спеки **убран целиком**: на машине его нет. **Реализация формы тела одна — данные, не код:** шаблон
`ops/otel/dispatch-span.template.json` с именованными полями (`{{trace_id}}`, `{{span_id}}`, `{{parent_span_id}}`, `{{runtime}}`, `{{task_key}}` …); `Send-DispatchSpan` и `otel-accept.py --root-span` только подставляют значения
в этот же файл (строки — через JSON-экранирование языка, числа `exit_code`/`duration_ms` — как `intValue`), собственных копий формы тела нет и разойтись они не могут. Форма тела (OTLP/JSON: `traceId` и `spanId` — hex-строки), как она записана в шаблоне:

```json
{"resourceSpans":[{"resource":{"attributes":[
   {"key":"service.name","value":{"stringValue":"orca-orch"}},
   {"key":"harness.runtime","value":{"stringValue":"<rt>"}}, {"key":"harness.task_key","value":{"stringValue":"<key>"}},
   {"key":"harness.dispatch_id","value":{"stringValue":"<id>"}}, {"key":"harness.agent","value":{"stringValue":"<label>"}}]},
 "scopeSpans":[{"scope":{"name":"orca-orch"},"spans":[{
   "traceId":"<32 hex>","spanId":"<16 hex>","parentSpanId":"<16 hex | отсутствует>","name":"<rt>:<agent>:<task_key>","kind":1,
   "startTimeUnixNano":"<ns>","endTimeUnixNano":"<ns>","status":{"code":1},
   "attributes":[ gen_ai.operation.name=invoke_agent, gen_ai.provider.name, gen_ai.request.model, harness.repo,
                  harness.exit_code (int), harness.duration_ms (int), harness.link_kind ]}]}]}]}
```

Ответ не-2xx — диспатч остаётся без спана (`lost-dispatch-span`); повторной отправки нет (R5.3). **`session.id` не пишется ни ресурсным, ни спан-атрибутом** (R4.3, B5).
Один трейс на диспатч — по умолчанию. Параметр `orca-orch.ps1 start -ParentTrace <traceparent>` ставит dispatch span дочерним чужого контекста: так доказательство
задачи 6 кладёт два рантайма (opencode и codex) **в один трейс** под корневой спан задачи; корневой спан — тот же POST, который делает `otel-accept.py --root-span` (для доказательства).

**D6. История.** `spans` (≈ 5,4 тыс. транскриптных + 126 live) заморожена только для чтения и описана; ничего не удаляется
и не переносится. Спул `harness-spans.jsonl` (≈ 152 КБ) переносится в архив (R9.6) и никогда не читается.

**D7. Фактическая fidelity = доказанная.** Матрица в `requirements.md` R3 — ожидаемая; фактическую выпускает
харнесс. До доказательства рантайм на ступень ниже.

**D8. Hermes: два источника, не один.** Факты из установки (Hermes Agent v0.23.1, `%LOCALAPPDATA%\hermes\hermes-agent`):
- *Жизненный цикл и здоровье* — нативный OTLP: `agent/monitoring/otlp_exporter.py` (233 строки), спаны, логи и метрики по OTLP/HTTP через
  необязательное дополнение `hermes-agent[otlp]`; настройка `monitoring.export.otlp` в конфиге Hermes (назначения по умолчанию нет);
  спаны `hermes.<event>` с атрибутами `hermes.<column>` (строки редактируются и ограничиваются самим Hermes), tracer `hermes.monitoring`,
  `event_filter` сужает экспорт до одной плоскости; отдельный `gateway_health_export.py` — счётчики здоровья шлюза.
- Эта плоскость по собственным докстрингам намеренно ограничена: **ни аргументов/результатов инструментов, ни истории сессии, ни usage-аналитики**.
  Поэтому токены и стоимость в OTLP Hermes **нет**.
- *Токены и стоимость* лежат в SQLite `%LOCALAPPDATA%\hermes\state.db` (≈ 2,6 МБ, живая); `hermes_state_usage.py` называет столбцы usage-таблицы:
  `task`, `api_call_count`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `estimated_cost_usd`, `actual_cost_usd`,
  `cost_status`, `cost_source`; режимы учёта — покадровый (delta) и накопительный путь шлюза (cumulative); доступ — `SessionDB(db_path=..., read_only=True)`.
  Имя самой таблицы в спеке **не названо** (в фактах не дано): его снимает задача 21 с `hermes_state_usage.py`.

**Лестница ступеней для usage Hermes (неизменна; каждая следующая — только при отказе предыдущей):**
1. `sqlquery` коллектора — **для SQLite не годится**: по README `sqlqueryreceiver` драйверы — `postgres, mysql, snowflake, sqlserver, azuresql, hdb, oracle, tds,
   clickhouse`; SQLite среди них нет. Ступень считается выбывшей; задача 21 всё равно записывает вывод `otelcol-contrib components` как доказательство.
2. Флаг CLI Hermes `--usage-file PATH`: формат не известен; если это JSON-строки, их читает `filelog` (`filelog/hermes_usage`), коннектор `signaltometrics`
   превращает поля в серии Prometheus — конфигурацией, без кода; число тогда видно **в Grafana**.
3. **Запасной путь: read-only читатель в дашборде** — один модуль `harness/sources/hermes_usage.py`, строго `SELECT` перечисленных столбцов через
   `SessionDB(read_only=True)` или `sqlite3` в режиме `mode=ro`, никакой записи.
   **Цена, названная прямо:** это наш код; число живёт **только в нашем дашборде, а не в Grafana** (в Prometheus/Tempo его нет, и панели токенов/стоимости Hermes
   в Grafana показывают «нет данных»); это ровно «второй источник числа», которого спека избегает. Поэтому, если ступени 1–2 отказали, ячейки usage Hermes
   в матрице помечаются `DD:` (R3) и **не выдаются за единообразные**: подпись «из state.db, не из Grafana» в дашборде обязательна (R11.2a), а харнесс печатает в
   фактической матрице источник `DD` вместо `M`.
   Кастомная сборка коллектора (`ocb` с внешним SQLite-драйвером) отвергнута: это поддержка собственного дистрибутива вместо конфигурации.

Замечание, **не включённое** в лестницу (решение за владельцем): у Grafana есть готовый плагин источника данных SQLite (сторонний, не из коробки, нужно
проверить подпись и политику установки в провиженинге); он читал бы `state.db` read-only без нашего кода и оставил бы число Hermes **внутри Grafana**. Это
не ступень 1–3, а четвёртая возможность; без решения владельца в спеку не вносится.

Правило авторитетной стоимости и режима учёта (одно для всех ступеней):
- Стоимость строки: если `cost_status` и `cost_source` означают «фактическая, от провайдера» → `actual_cost_usd`; иначе `estimated_cost_usd`
  с пометкой `estimate`. Конкретные значения enum **не угадываются**: задача 21 выписывает их из `hermes_state_usage.py`.
- Сессионный итог: delta-строки суммируются; cumulative-строки берутся последним значением и не суммируются. Режим — свойство строки/пути записи.
- Единица — USD; пересчёт и сверка — по таблице провайдеров `money-truth` (R7).
- Отсутствующий столбец или `NULL` — отсутствующее число, не `0` (R5).

**D9. Логов-хранилища нет.** Четыре сервиса — без Loki. Рантаймы, отдающие поля только логом (Codex-события с `input_token_count`/`duration_ms`,
`tool_decision` opencode/claude, `filelog` kiro-cli), проходят через коннектор `signaltometrics` (суммы/гистограммы/счётчики по атрибутам лога → серии
Prometheus); сырая строка лога после коннектора **не сохраняется**. Следствия: (а) то, что коннектором не выражается, — ячейка `—` с причиной «нет хранилища
логов»; (б) поиска по тексту событий в Grafana нет (и не нужен: тексты не собираются, R8); (в) коннектор `signaltometrics` — alpha, поэтому задачи 3 и 8
проверяют его на реальных событиях до снятия `?3`/`?8`. Если окажется, что нужный лог-путь не выразим, добавление Loki — отдельное решение владельца, не
молчаливое расширение (пятый сервис).

**D10. kiro: зонд до решения, принадлежность журнала — не факт.** Измерено на этой машине (`~/.kiro/logs/<timestamp>/kiro.log`; рядом `mcp.log` и `powers.log`): 18 строк
`telemetry.export.destination_resolved` с `endpoint: "https://telemetry.us-east-1.kiro.dev"` для сигналов `metrics` и `traces`, 40 строк `telemetry.export.failed` (`"error":"Request timed out"`)
и 30 строк `telemetry.export.recovered`. **Какой процесс пишет этот каталог — не установлено:** `powers.log` относится к функции Powers (IDE), поэтому журнал может быть CLI, IDE или обоих; прежняя запись
«это журнал kiro-cli» — допущение, а не измерение, и из спеки убрана. Известно лишь, что у какого-то kiro-процесса **есть работающий OTel-экспортёр** (без Enterprise), и по умолчанию он шлёт данные **вендору**, а не нам.
Что он несёт, умеет ли переопределять адрес и принимать `TRACEPARENT`, **неизвестно**. Порядок задачи 8 (останавливаться на первом ответе):
0. **Атрибуция (эмпирически):** снять список каталогов `~/.kiro/logs` и любые другие журналы Kiro (`%APPDATA%\Kiro\logs`, `%LOCALAPPDATA%\Kiro*`); запустить **только** `kiro-cli chat` (IDE закрыт, проверить процессами) → записать
   новый каталог и есть ли в нём строки `telemetry.export.*`; закрыть; запустить **только** IDE (CLI не запущен) → то же. Результат (`каталог → процесс`) записывается в `docs/otel-stack.md` и является входом задачи 9;
   каталог не исключается из зонда IDE и не приписывается CLI до этого шага.
1. Зонд A: запустить один короткий `kiro-cli chat` с `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`,
   `OTEL_RESOURCE_ATTRIBUTES=harness.runtime=kiro-cli,harness.task_key=probe-kiro`, `TRACEPARENT=<тестовый>`; смотреть (i) `kiro.log` **того каталога, который шаг 0 приписал CLI**: `destination_resolved` сменился на 127.0.0.1 либо остался `kiro.dev`;
   (ii) `otelcol_receiver_accepted_*` в Prometheus и `{ resource.harness.runtime = "kiro-cli" }` в Tempo; (iii) родитель первого спана равен тестовому span-id.
2. Зонд B (если A отрицателен): настройка в самом kiro-cli (`kiro-cli settings` / `kiro-cli --help` — ключи, содержащие `telemetry`/`otel`/`endpoint`); та же проверка (i)–(iii). Выводы обеих проб — дословно в `docs/otel-stack.md`.
3. Решение: **экспортёр управляем** → слой 1 для kiro-cli; fidelity по тому, что реально приходит; `filelog/kiro_cli` строится только для поля, которого в родном экспорте нет
   (токены в `usage_summary`, если их нет в OTLP), и это поле имеет **один** источник (R1.7); **неуправляем** → остаётся `filelog` слой 3 (как в прежней редакции) и запись «вендорский экспорт на kiro.dev, не отключаем» (R8.8).
Никакое значение в ячейках kiro-cli (в частности «токенов нет») до зонда фактом не считается: поле `usage_summary.promptTurnSummaries[].usage` может содержать токены — это проверяется чтением реального `messages.jsonl`.

**D11. link_kind только доказанный.** Два файла данных в `ops/otel/`: `runtime-env.json` — какие переменные Orca **пытается** передать рантайму (для проб: opencode/codex/claude/hermes/kiro-cli);
`link-kinds.json` — какая связь **доказана** (`{"opencode":"nested","codex":"attribute", …}`; нет записи = `alone`). Orca инъецирует по первому и эмитит `harness.link_kind` по второму. Таблицу обновляют
задачи 6, 7, 8, 20 после зелёного R4.4. Так панель «sessions» не может показать вложенность, которой не было.

**D12. Машина доказательства.** Всё, что в прежней редакции держалось прозой, исполняется харнессом, но **только то, что не сводится к однострочнику**: `--check-proof` (R9.1; проверяет содержимое трейсов и пересверку, не наличие строк),
`--deletion-baseline`/`--deletion-proof` (R9.3), `--golden-diff` (R9.4; база — тег `pre-otel-delete`, не `HEAD`), `--scenario redaction` (R8.2), `--require-tag` (наличие тега `pre-otel-delete` и его предок — `HEAD`; его вызывают задачи удаления 11, 16, 17, 18 после задачи 24, а `--check-proof` тег не проверяет). Режимы лежат в `scripts/otel_gates.py` (задача 23), чтобы не смешивать с
приёмкой данных (задача 5). Убраны как переизобретение однострочников: `--check-pins` (→ `docker compose config --images` + одно регулярное выражение, R1.6), `--check-currency-map` (→ генератор фрагмента из `PROVIDER_CURRENCY`,
D13), `--volumes` (→ `prometheus_tsdb_storage_blocks_bytes` + `du`, R6.4), `--scenario queue-restart` (→ документированная процедура с записанным выводом, R6.2). Требование к окружению: `rg` (ripgrep) установлен
(`rg --version`); отсутствие команды неотличимо от пустого результата — поэтому харнесс сам проверяет её и возвращает 2.
**Самосовпадение исключено данными:** `ops/otel/deletion-patterns.json` лежит вне `S_repo`; `exclude_paths` (`scripts/otel_gates.py`, `scripts/otel-accept.py`, `scripts/otel-gen-currency.py`, `tests/test_otel_*.py`) — поле того же JSON,
печатается обоими режимами и видно в ревью, а не зашито в код (иначе простые слова вроде `harness-spans` находили бы сам харнесс, и `--deletion-proof` нельзя было бы довести до нуля, не ослабив гейт).
`docs/otel-baseline.md` ведётся **секциями по группам** (`## group: live|plugin|readers|ui`), у каждой свой `sha` и время; режим пишет только свою секцию и не трогает чужие.

**D13. Сверка денег — детерминированная.** Допуски заморожены (R7.1–R7.2), источник счёта назван (R7.6), валюты сравниваются по строкам одной валюты (R7.5), код возврата определён (R7.10). `currency` производит
`transform/currency`, но **таблицу не пишут руками и не разбирают**: `scripts/otel-gen-currency.py` порождает из `harness.domain.currency.PROVIDER_CURRENCY` файл `ops/otel/currency.generated.yaml` (OTTL-операторы
`set(attributes["currency"], "<CUR>") where attributes["<метка провайдера>"] == "<провайдер>"`, имя метки провайдера — константа, записанная задачей 2); коллектор запускается с двумя `--config` (основной и сгенерированный),
актуальность — `py -3 scripts/otel-gen-currency.py --check`. credits kiro-cli проверяют коннектор, не истину (R7.7).

## Контракт traceparent по рантаймам

Формат: `traceparent = 00-<32 hex trace-id>-<16 hex span-id>-01`. `span-id` — идентификатор dispatch span (root, либо дочерний при `-ParentTrace`).
Orca записывает `{trace_id, span_id, started_at}` в запись диспатча в `orca-orch.json` до запуска; `link_kind` **на старте не записывается** (D11).

| Рантайм | Что пытается передать Orca (`runtime-env.json`) | link_kind (ожидаемый; в трейс уходит значение из `link-kinds.json`) | Статус |
|---|---|---|---|
| opencode | `OPENCODE_TRACEPARENT=<traceparent>` (документировано плагином 2.1.0) + `OTEL_RESOURCE_ATTRIBUTES=harness.dispatch_id=<id>,harness.task_key=<key>,harness.runtime=opencode,harness.agent=<label>` | `nested` | не доказано на этой машине; доказывает задача 6 |
| codex | `TRACEPARENT=<traceparent>` и те же `OTEL_RESOURCE_ATTRIBUTES` (`harness.runtime=codex`) | `nested` если Codex принимает; иначе `attribute` если принимает resource attrs; иначе `alone` | **не доказано**, решает задача 6 |
| claude-code | `TRACEPARENT` + `OTEL_RESOURCE_ATTRIBUTES` (при `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1`) | `nested` ?7 / `attribute` | решает задача 7 |
| kiro-cli 3.5.0 | `OTEL_EXPORTER_OTLP_*`, `OTEL_RESOURCE_ATTRIBUTES`, `TRACEPARENT` — **как зонд** (D10); до зонда в `runtime-env.json` пусто, Orca сохраняет только `dispatches.session_id` | `alone` до зонда | решает задача 8 |
| kiro IDE | не диспатчится Orca | — (нет dispatch span) | факт |
| hermes | принимает ли его OTLP-экспортёр `traceparent` или resource-атрибуты — **документация экспортёра об этом не говорит**; Orca передаёт `TRACEPARENT` + `OTEL_RESOURCE_ATTRIBUTES`, результат определяет задача 20 | `alone` (ожидаемый), `nested`/`attribute` только после доказательства | не доказано, решает задача 20; usage из `state.db` в трейс **не вложен** никогда (серия Prometheus либо `DD:`, связь по `task`/session id при чтении) |
| generic | ничего | `alone` | правило по умолчанию |

Правила:
1. Dispatch span эмитится **по окончании** диспатча (любой исход, включая `killed` по watchdog). До этого дочерние спаны рантайма временно «осиротели»
   (родитель ещё не пришёл) — это нормально для OTLP и для Tempo: трейс собирается по `trace-id`, а не по наличию корня. Принято сознательно.
2. Если Orca не смогла эмитить (упал `orca-orch` или POST не-2xx) — диспатч остаётся в `orca-orch.json` без спана; харнесс помечает `lost-dispatch-span` (R5.3).
3. Атрибут `harness.link_kind` обязателен на каждом dispatch span, и его значение — только из `link-kinds.json`; **харнесс-утверждение R4.4 делает несовпадение красным**: `nested` без детей с
   `parent_span_id = dispatch span-id` — красная ячейка; `alone` при наличии таких детей — красная ячейка (таблица устарела). Панель «sessions» разрезается по `harness_link_kind`,
   а `{ span.harness.link_kind = "alone" }` в Tempo находит диспатчи без вложенных детей.
4. **Ключ задачи — `harness.task_key`; `session.id` — только продьюсерский.** `harness.task_key`, `harness.dispatch_id`, `harness.runtime`, `harness.agent` приходят на детей из
   `OTEL_RESOURCE_ATTRIBUTES` (resource) и процессора `transform/semconv`
   (`set(attributes["harness.task_key"], resource.attributes["harness.task_key"])`) — конфигурация, а не код; `resource_to_telemetry_conversion` экспортёра
   Prometheus добавляет их метками. Метка `session_id` в Prometheus — это `session.id` продьюсера (если он его пишет); Orca его не пишет, поэтому диспатчи одной задачи **не склеиваются** в одну серию.
   Приоритет при гипотетическом конфликте: атрибут точки данных > resource; задача 2 проверяет, что множество значений `session_id` не пересекается с множеством `harness_task_key`.
5. Dispatch span не несёт `gen_ai.usage.*` и стоимость, иначе счётчики детей удвоятся.

## Конкретная установка

Версии фиксируются при установке записью в `docs/otel-stack.md` (никаких `latest`; проверка — по строкам `image:`, R1.6). Конфигурация в репозитории — `ops/otel/` и `ops/grafana/`.

| Что | Где лежит | Что в нём |
|---|---|---|
| Compose (4 сервиса) | `ops/otel/compose.yaml` | `otelcol` (`otel/opentelemetry-collector-contrib`, pinned), `prometheus` (`prom/prometheus`, pinned, флаги: `--web.enable-remote-write-receiver --storage.tsdb.retention.time=180d --storage.tsdb.retention.size=12GB`), `tempo` (`grafana/tempo`, pinned), `grafana` (`grafana/grafana`, pinned); все `restart: unless-stopped`; порты только на `127.0.0.1`: `4317`, `4318`, `9090`, `3200`, `3000`; healthcheck'ов нет (проверка — `running`, R6.3) |
| Тома | именованные тома Docker (`otel-prometheus`, `otel-tempo`, `otel-grafana`, `otel-collector`) | не bind-mount с NTFS: TSDB на 9p-монтировании Windows ненадёжна; размеры — `prometheus_tsdb_storage_blocks_bytes` и `docker run --rm -v otel_otel-tempo:/v alpine du -sm /v` (R6.4, процедура задачи 1); бюджет 20 ГБ, предупреждение на 16 ГБ |
| Права тома коллектора | `ops/otel/install.ps1`: разовый `docker run --rm -v otel_otel-collector:/v alpine chown -R 10001:10001 /v` (не сервис compose) | именованный том создаётся root-владельцем; без этого `file_storage` у пользователя 10001 падает с `permission denied`; приёмка — задача 1: в логе коллектора нет `permission denied`, сценарий `queue-restart` проходит |
| Монтирование kiro-cli | `C:\Users\alex4\.kiro\sessions` → `/in/kiro-sessions` (только чтение) в сервисе `otelcol` — **только если** решение D10 оставило `filelog` | единственный bind-mount; `filelog` опрашивает файлы (inotify на 9p не приходит) |
| Коллектор | `ops/otel/otelcol.yaml` + `ops/otel/currency.generated.yaml` (запуск с двумя `--config`) | см. ниже; перед запуском и после каждой правки — `otelcol-contrib validate --config=…` и `otelcol-contrib components` (вывод в `docs/otel-stack.md`): `signaltometrics` с пустым `logs: []` не проходит валидацию, поэтому коннектор и пайплайн `logs` **добавляются вместе с первым правилом** (задача 3), а в задаче 1 их нет |
| Prometheus | `ops/otel/prometheus.yml` | глобальные интервалы; `scrape_configs: job otelcol, targets: [otelcol:8888]`; удалённая запись принимается флагом |
| Tempo | `ops/otel/tempo.yaml` | локальное хранилище, приём OTLP gRPC внутри сети compose, `compactor.compaction.block_retention: 4320h` (180 дней) |
| Grafana datasources | `ops/grafana/provisioning/datasources/datasources.yaml` | `prometheus` (uid `prom`), `tempo` (uid `tempo`) |
| Grafana дашборды | `ops/grafana/provisioning/dashboards/dashboards.yaml` + `ops/grafana/dashboards/*.json` | провайдер `type: file`, `allowUiUpdates: true` (дашборды **рисуются в UI** и экспортируются, а не пишутся вручную: `ops/grafana/export.ps1` вызывает `GET /api/dashboards/uid/<uid>`, убирает `id`/`version` и кладёт файл в `ops/grafana/dashboards/`; источник правды — файл в репозитории) |
| Данные корреляции | `ops/otel/runtime-env.json`, `ops/otel/link-kinds.json`, `ops/otel/dispatch-span.template.json`, `ops/otel/predicates.json` | D5, D11; читаются Orca и харнессом. **Абсолютный путь по умолчанию** `E:\my-projects\harness-dashboard\ops\otel\`, `$env:ORCA_ORCH_OTEL_DIR` переопределяет (Orca запускается и из других репозиториев); нет каталога — Orca печатает `otel-dir-missing`, не инъецирует контекст и не эмитит span, диспатч не падает |
| Шаблоны удаления | `ops/otel/deletion-patterns.json` (вне `S_repo`) | D12; список альтернатив, scope и `exclude_paths` по группам — данные, видимые в ревью |
| Карта валют | `scripts/otel-gen-currency.py` → `ops/otel/currency.generated.yaml` | D13; второй `--config` коллектора |
| Секрет Grafana | `~/.config/opencode/secrets/grafana.key` → `ops/otel/.env` (в `.gitignore`, создаётся `ops/otel/install.ps1`) | `GF_SECURITY_ADMIN_PASSWORD`; анонимный доступ выключен; харнесс читает пароль оттуда же для `/api/ds/query` |
| Автозапуск | Docker Desktop: «Start when you sign in» - **выставляет владелец**; воркер только фиксирует фактическое значение | проверка R6.3 (настройку не меняет) |
| Opencode | `~/.config/opencode/opencode.jsonc`, блок **`plugins`** (ключ именно `plugins`, объект или строки: так написано в README плагина 2.1.0; ключ в 2.3.0 проверяет задача 2) — запись `@devtheops/opencode-plugin-otel@2.1.0` с `options`; после правки `node ~/.config/opencode/scripts/config-check.js` | `OPENCODE_ENABLE_TELEMETRY=true`, `OPENCODE_OTLP_ENDPOINT=http://127.0.0.1:4318`, `OPENCODE_OTLP_PROTOCOL=http/protobuf`, `OPENCODE_METRIC_PREFIX=claude_code.` (паритет с Claude Code, R2.5; отмена — только если задача 2 покажет несовместимость меток) |
| Codex | `~/.codex/config.toml`, новая секция `[otel]` (экспортёры logs/traces/metrics на `http://127.0.0.1:4318`, `log_user_prompt = false`). Существующие `[hooks.state."omo@sisyphuslabs:..."]` не трогать | точные ключи проверяет задача 3 по `codex --help`/docs; нет ключа — ячейка `—` |
| Claude Code | `~/.claude/settings.json`, блок `env`: `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER=otlp`, `OTEL_LOGS_EXPORTER=otlp`, `OTEL_TRACES_EXPORTER=otlp`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`, `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`, `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` | |
| kiro-cli | по результату зонда D10: переменные окружения воркера (через Orca) либо ключ настройки kiro-cli | задача 8 |
| Hermes (жизненный цикл) | `%LOCALAPPDATA%\hermes\config.yaml` (резервная копия `.bak-before-otel`; `.env` и `auth.json` не трогать), ключ `monitoring.export.otlp` → `http://127.0.0.1:4318`; установить `hermes-agent[otlp]` в окружение Hermes | точные имена ключей и `event_filter` снимает задача 20 с `otlp_exporter.py`, не угадываются |
| Hermes (usage) | ступени D8: `ops/otel/otelcol.yaml` (`filelog/hermes_usage`) либо запасной читатель | задача 21 |
| Orca | `~/.config/opencode/scripts/orca-orch.ps1` (`start`, `-ParentTrace`, закрытие диспатча, `Send-DispatchSpan`) | инъекция env по `runtime-env.json`, запись trace/span id в состояние, один POST dispatch span, `link_kind` из `link-kinds.json` |
| Dashboard | `harness/config.py`: `GRAFANA_BASE` (по умолчанию `http://127.0.0.1:3000`) | ссылки |

### `ops/otel/compose.yaml` (форма, не итоговая)

```yaml
name: otel
services:
  otelcol:
    image: otel/opentelemetry-collector-contrib:<pin>
    command: ["--config=/etc/otelcol/otelcol.yaml"]
    ports: ["127.0.0.1:4317:4317", "127.0.0.1:4318:4318"]       # 8888 (метрики коллектора) наружу не публикуется
    volumes:
      - ./otelcol.yaml:/etc/otelcol/otelcol.yaml:ro
      - otel-collector:/var/lib/otelcol                          # chown 10001 делает install.ps1 (см. таблицу)
      # - C:/Users/alex4/.kiro/sessions:/in/kiro-sessions:ro     # только если D10 оставил filelog
    depends_on: [prometheus, tempo]
    restart: unless-stopped
  prometheus:
    image: prom/prometheus:<pin>
    command:
      - --config.file=/etc/prometheus/prometheus.yml
      - --web.enable-remote-write-receiver
      - --storage.tsdb.path=/prometheus
      - --storage.tsdb.retention.time=180d
      - --storage.tsdb.retention.size=12GB
    ports: ["127.0.0.1:9090:9090"]
    volumes: [ "./prometheus.yml:/etc/prometheus/prometheus.yml:ro", "otel-prometheus:/prometheus" ]
    restart: unless-stopped
  tempo:
    image: grafana/tempo:<pin>
    command: ["-config.file=/etc/tempo/tempo.yaml"]
    ports: ["127.0.0.1:3200:3200"]
    volumes: [ "./tempo.yaml:/etc/tempo/tempo.yaml:ro", "otel-tempo:/var/tempo" ]
    restart: unless-stopped
  grafana:
    image: grafana/grafana:<pin>
    env_file: .env
    environment: { GF_AUTH_ANONYMOUS_ENABLED: "false" }
    ports: ["127.0.0.1:3000:3000"]
    volumes:
      - ../grafana/provisioning:/etc/grafana/provisioning:ro
      - ../grafana/dashboards:/var/lib/grafana/dashboards:ro
      - otel-grafana:/var/lib/grafana
    depends_on: [prometheus, tempo]
    restart: unless-stopped
volumes: { otel-collector: {}, otel-prometheus: {}, otel-tempo: {}, otel-grafana: {} }
```

Проверка числа сервисов: `docker compose -f ops/otel/compose.yaml config --services | Measure-Object` = **4**.

### `ops/otel/otelcol.yaml` (форма, не итоговая)

```yaml
receivers:
  otlp:
    protocols:
      http: { endpoint: 0.0.0.0:4318 }     # наружу контейнера публикуется только 127.0.0.1 (compose)
      grpc: { endpoint: 0.0.0.0:4317 }
  # filelog/kiro_cli — ТОЛЬКО если зонд D10 оставил поля, которых нет в родном экспорте kiro-cli:
  # filelog/kiro_cli: { include: ['/in/kiro-sessions/*/sess_*/messages.jsonl'], start_at: end, storage: file_storage, operators: [{ type: json_parser }] }
  # D8 ступень 2 (если --usage-file отдаёт JSON-строки): filelog/hermes_usage с путём, определённым задачей 21.
  # D8 ступень 1 (sqlquery/hermes_usage на SQLite) НЕ активна: драйвера SQLite нет.
processors:
  memory_limiter: { check_interval: 5s, limit_mib: 512 }
  transform/redact:       # один процессор, три уровня: спаны, СОБЫТИЯ спанов, логи (R8.2); ключи — якорное regex
    trace_statements:
      - context: span
        statements: [ 'delete_matching_keys(attributes, "(?i)^(gen_ai\\.(prompt|completion)(\\..*)?|gen_ai\\.tool\\.call\\.(arguments|result)|input\\.value|output\\.value|content|text|message(\\..*)?\\.content|langfuse\\.observation\\.(input|output))$")' ]
      - context: spanevent
        statements: [ 'delete_matching_keys(attributes, "(?i)^(gen_ai\\.(prompt|completion)(\\..*)?|gen_ai\\.tool\\.call\\.(arguments|result)|input\\.value|output\\.value|content|text|message(\\..*)?\\.content|langfuse\\.observation\\.(input|output))$")' ]
    log_statements:
      - context: log
        statements: [ 'delete_matching_keys(attributes, "(?i)^(gen_ai\\.(prompt|completion)(\\..*)?|gen_ai\\.tool\\.call\\.(arguments|result)|input\\.value|output\\.value|content|text|message(\\..*)?\\.content)$")', 'set(body, "")' ]
  transform/semconv:      # единственная таблица переименований продьюсер -> канонические имена R2
    trace_statements: []  # заполняют задачи 2/3/7/20 фактическими именами, не угаданными
  # transform/currency определяется во ВТОРОМ файле ops/otel/currency.generated.yaml (порождается из PROVIDER_CURRENCY, D13), здесь только подключается в пайплайн metrics
  deltatocumulative: {}   # включается в метрики только если продьюсер шлёт delta-temporality (Prometheus требует cumulative)
  transform/dropsession:  # у гистограмм нет меток session_id/dispatch_id: иначе кардинальность x число корзин
    metric_statements: []
  batch: { timeout: 5s }
connectors:
  spanmetrics:            # спаны -> гистограммы/счётчики: процентили инструментов и число сессий для любого рантайма
    histogram: { explicit: { buckets: [50ms, 100ms, 250ms, 500ms, 1s, 2.5s, 5s, 10s, 30s, 120s] } }
    dimensions: [ { name: harness.runtime }, { name: harness.agent }, { name: gen_ai.request.model }, { name: gen_ai.operation.name }, { name: harness.link_kind } ]
  # signaltometrics:      # логи -> метрики (alpha): D9; ДОБАВЛЯЕТСЯ задачей 3 вместе с первым правилом (пустой `logs: []` не проходит validate)
  #   logs: [ { name: codex.tokens.input, sum: { value: ... } } ]   (форма — по закреплённой версии, снимает задача 3)
extensions:
  file_storage: { directory: /var/lib/otelcol }
exporters:
  otlp/tempo:
    endpoint: tempo:4317
    tls: { insecure: true }
    sending_queue: { storage: file_storage, queue_size: 5000 }
  otlphttp/prometheus:
      endpoint: http://prometheus:9090/api/v1/otlp
      sending_queue: { enabled: true, num_consumers: 4, queue_size: 2000 }
      retry_on_failure: { enabled: true }
    endpoint: http://prometheus:9090/api/v1/write
    resource_to_telemetry_conversion: { enabled: true }
    sending_queue: { storage: file_storage }
service:
  extensions: [file_storage]
  telemetry:
    metrics: { level: basic }   # адрес/читатель :8888 по закреплённой версии (синтаксис меняется между версиями) — записывает задача 1
  pipelines:
    traces:  { receivers: [otlp], processors: [memory_limiter, transform/redact, transform/semconv, batch], exporters: [otlp/tempo, spanmetrics] }
    metrics: { receivers: [otlp, spanmetrics], processors: [memory_limiter, transform/currency, deltatocumulative, transform/dropsession, batch], exporters: [otlphttp/prometheus] }   # задача 3 добавляет signaltometrics в receivers
    # logs:  { receivers: [otlp], processors: [memory_limiter, transform/redact, transform/semconv, batch], exporters: [signaltometrics] }   # появляется вместе с signaltometrics (задача 3)
```

`start_at: end` (для любого `filelog`) — иначе при первом запуске всплывут тысячи старых сессий (443 каталога kiro); история остаётся в `spans`.
Остальные SQLite-файлы Hermes (`kanban.db`, `cron/executions.db`, `telemetry/shared_metrics/metrics.sqlite3`) не читаются; `logs/agent.log`
не читается (жизненный цикл Hermes идёт нативным OTLP, `filelog` по нему был бы вторым источником).
OTLP Hermes — тот же приёмник `otlp`: спаны `hermes.<event>` идут в Tempo, метрики — в Prometheus, логи — через коннектор.
В Prometheus метки `resource_to_telemetry_conversion` превращают resource-атрибуты (`harness_runtime`, `harness_task_key`, `harness_dispatch_id`, `service_name`)
в метки серий; `session_id` (продьюсерский) и `harness_dispatch_id` держатся только на счётчиках токенов/стоимости (см. `transform/dropsession`).

### Kiro IDE: суточный Enterprise-экспорт (?9) — зонд обязателен

OTel-экспорт Kiro IDE известен как суточный агрегат уровня Enterprise (вчерашние credits, overage, сообщения, разговоры, вызовы
инструментов, время ответа, по модели и инструменту). Задача 9: ответ владельца о подписке — **не** основание записать `none`. Зонд обязателен:
(a) найти журналы IDE (все каталоги, которые зонд атрибуции D10 шага 0 приписал IDE; **`~/.kiro/logs` не исключается** — принадлежность его не установлена) и поискать в них `telemetry.export`/`otel`/`OTLP`; (b) запустить IDE с `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`,
выполнить одно действие агента и проверить `otelcol_receiver_accepted_*` и `{ resource.service.name =~ "kiro.*" }`; (c) спросить владельца про Enterprise как дополнение. `none` записывается **вместе с выводом (a) и (b)**, датой и
причиной. Если экспорт найден — подключается как слой 1 с fidelity `metadata` (агрегат, не спаны, не вложен в трейс; метрики в Prometheus). Native trace export — открытый запрос (kirodotdev/Kiro#6319); в спеку не закладывается.

## Дашборды Grafana как код (`ops/grafana/dashboards/*.json`)

Семь дашбордов, по одному JSON, провиженятся файлом; **рисуются в UI Grafana (`allowUiUpdates: true`) и экспортируются** скриптом `ops/grafana/export.ps1`, не пишутся вручную. Каждый имеет стабильный `uid`;
переменные `session_id`, `task_key`, `runtime`, `model`; у панелей `fieldConfig.defaults.noValue = "нет данных"`; запросы **без** `vector(0)` и подстановки нулей (R2.2). Имена серий ниже — форма;
точные имена снимаются запросом `/api/v1/label/__name__/values` в задачах 2/3/7 и вносятся в JSON и в `docs/otel-stack.md`.

| Файл / uid | Что показывает (вид, который просил владелец) | Ключевые запросы |
|---|---|---|
| `tokens-by-type.json` / `otel-tokens` | токены по типам `input/output/reasoning/cacheRead/cacheCreation` по сессии/рантайму/модели | `sum by (type) (increase(<token_usage_series>{session_id=~"$session_id", harness_runtime=~"$runtime"}[$__range]))` |
| `cost.json` / `otel-cost` | стоимость по модели/провайдеру/рантайму/**валюте**; подпись «по данным продьюсера, не счёт»; credits kiro-cli отдельной единицей; ряд без метки `currency` — отдельно «валюта неизвестна» | `sum by (model, currency) (increase(<cost_usage_series>{session_id=~"$session_id"}[$__range]))` |
| `tool-latency.json` / `otel-tool-latency` | процентили p50/p95/p99 длительности инструментов по инструменту и рантайму | `histogram_quantile(0.95, sum by (le, tool_name) (rate(<tool_duration_bucket>{harness_runtime=~"$runtime"}[$__rate_interval])))`; для рантаймов без гистограммы — `spanmetrics`: `histogram_quantile(0.95, sum by (le, span_name) (rate(traces_span_metrics_duration_milliseconds_bucket{harness_runtime=~"$runtime"}[$__rate_interval])))` |
| `retries.json` / `otel-retries` | ретраи по рантайму/модели | `sum by (harness_runtime, model) (increase(<retry_count_series>[$__range]))` |
| `ttft.json` / `otel-ttft` | TTFT: гистограмма `codex.turn_ttft` из Prometheus и таблица TraceQL из Tempo там, где TTFT есть только в трейсе | `histogram_quantile(0.5, sum by (le) (rate(<codex_turn_ttft_bucket>[$__rate_interval])))`; Tempo: `{ span.harness.ttft_ms != nil } \| select(span.harness.ttft_ms)` |
| `sessions.json` / `otel-sessions` | сессии (диспатчи) по агенту/рантайму/модели, длительность, `link_kind`, доля `alone` | `sum by (harness_agent, harness_runtime, gen_ai_request_model, harness_link_kind) (increase(traces_span_metrics_calls_total{gen_ai_operation_name="invoke_agent"}[$__range]))`; `<session_count_series>` |
| `coverage.json` / `otel-coverage` | покрытие: рантайм × поле → есть/нет данных за окно (витрина R3/R5, чтобы отсутствие было видно) | `group by (harness_runtime) (<series>)` на каждое поле; пустое = «нет данных» (не ноль) |

Ссылки, которые строит наш дашборд (`GRAFANA_BASE`; точное URL-кодирование проверяет задача 11):
- задача: `{GRAFANA_BASE}/d/otel-sessions/sessions?var-task_key=<task_key>`;
- токены сессии: `{GRAFANA_BASE}/d/otel-tokens/tokens-by-type?var-session_id=<session_id>`;
- трейс диспатча: Explore по Tempo с запросом `{ span.harness.dispatch_id = "<dispatch_id>" }` (или по `trace_id`, записанному Orca в `orca-orch.json`);
- задача целиком (воркер + гейты): Tempo `{ span.harness.task_key = "<task_key>" }`.

## Что происходит с существующим кодом

| Файл / группа | Судьба |
|---|---|
| `harness/telemetry/live.py` | **удалить** (читатель спула) — задача 16 |
| `harness/telemetry_wiring.py::run_live` | **удалить** функцию; `run`/`shipped` остаются (sessions-проход) |
| `tests/test_live_spans.py` | **удалить** (владеющий тест мёртвого читателя) |
| `harness/journal_writer/ingest_target.py` (ветка «live span») | убрать упоминание/ветку live-спана; запись `spans` прекращается (задача 15) |
| `harness/telemetry/ingest.py::_spans` и вызов `write_spans` | запись `spans` **выключается**; `sessions` пишется как раньше |
| `scripts/harness-ingest.py` | **остаётся** (sessions-проход) |
| `~/.config/opencode/scripts/harness-sync.ps1` | остаётся: ledger/money-проход и вызов `harness-ingest.py`; никакой «live»-строки в нём нет и не добавляется |
| `~/.config/opencode/plugins/harness-spans.js` (установленный плагин) | **удалить** после архивирования (R9.6) и `--check-proof` — задача 17 |
| `.opencode/specs/telemetry-plane/opencode-plugin-snippet.js` (снапшот) | **удалить** — задача 17 |
| `~/.config/opencode/state/harness-spans.jsonl` | **перенести** в архив `state/archive/otel-delete-<дата>/`, не читать; плагин пишет в спул до задачи 17, поэтому копия задачи 24 устаревает — задача 17 **перед удалением заново копирует** спул и плагин и записывает SHA-256 (`--check-proof` печатает `WARN archive-stale`); архив удаляется владельцем через 30 дней (R9.6) |
| `scripts/repair-span-session.py`, `tests/test_repair_spans.py` | **удалить**: чинит `spans.session_id`, которых больше не пишем — задача 17 |
| `harness/sources/hermes_usage.py` | **не создаётся**, пока ступени 1–2 D8 не отказали; если создаётся — read-only, один модуль, `rg -n -F state.db harness/` находит только его |
| `scripts/harness-telemetry-check.*`, `harness/sources/telemetry.py` | остаются (сверка адаптера opencode со стором: токены сессий), `spans()` адаптеров не вызывается из ingest |
| `harness/telemetry/{claims,judge,triggers,bundle*}.py`, `harness/sources/{logs,logclass,logfmt}.py` | остаются: аналитик читает замороженные `spans`; новые сессии молчат (записано в «Что мы потеряли») |
| Читатели `spans` в `views`: `efficiency*.py`, `agents*.py`, `session_detail.py`, `logs.py`, блок `efficiency` в `summary.py`, `SectionSpec` `agents`/`efficiency` в `views/sections.py` `_SUMMARY` | выводятся из `summary`/HTTP, затем **удаляются** те, у которых после задачи 11 нет потребителя (задача 18); источник `agents` остаётся, если от него зависит секция `logs` |
| Фронт: `src/views/{agents,effmatrix,logs,session}.js` | **удалить**; `src/main.js` теряет импорты/вкладки (`tab.agents` и т.д.); `dist/` пересобирается |

Что остаётся, не трогаем: `harness/views/{money,spend*,overhead,reconcile,...}`, `harness/sources/{journal,ledger,orca,evals,account,...}`.
Читатели ключей `efficiency` и `agents` в `/api/state`: производят `harness/views/efficiency.py`, `efficiency_matrix.py`, `agents.py`; объявляет `harness/views/sections.py` `_SUMMARY`; скрипты в
`~/.config/opencode/scripts/` их не читают (проверено grep). Удаление ломает только собственные панели дашборда и клиентов, запрашивающих `?sections=`.

## Список удаления и доказательства (после `--check-proof` = 0)

**Порядок: 24 (страховка) → 11, 16 и 17 (параллельно) → 18.** Группа 18 идёт после 11 (читатели `spans` удаляются, когда у них не осталось потребителей в UI); группа 16 и 17 независимы и идут параллельно: у них нет ни общих файлов, ни общих альтернатив (`harness-spans` есть только в `live.py`; в файлах ремонта этого литерала нет, а `repair-span-session.py` импортирует лишь stdlib), поэтому общий барьер волны не создаёт скрытой зависимости. Таблица ниже — **документация** данных из `ops/otel/deletion-patterns.json` (вне `S_repo`); в командную строку её не копировать
(синтаксис Rust regex, `\|` в нём — литеральная «|», альтернативы не склеиваются; в PowerShell эти шаблоны ещё и требуют иного экранирования — их исполняет харнесс).

Правило кода возврата `rg` (в харнессе): **0 = найдено (плохо)**, **1 = ничего не найдено (проходит)**, **2 = ошибка (проверка недоказана — провал)**.
`--deletion-baseline <группа>` снимает счётчик совпадений **по каждой альтернативе** непосредственно перед удалением и пишет в `docs/otel-baseline.md` **свою секцию** `## group: <имя>` (альтернатива, scope, число, `sha`, время),
не затрагивая секций других групп (четыре группы — четыре волны — четыре разных `HEAD`); альтернатива с нулём — `vacuous` (не доказательство); все `vacuous` — код 1. `--deletion-proof <группа>` читает только секцию своей группы,
после удаления требует 0 по каждой не-`vacuous` альтернативе и печатает «было → стало». Тег `pre-otel-delete` `--deletion-baseline` не требует (его требует `--require-tag`).

Границы поиска (scope), общие для `baseline` и `proof` (задаются в JSON, не в командной строке):
- `S_repo` = `harness/`, `scripts/`, `tests/`, `src/`, `serve.py` в корне репозитория; `docs/`, `.opencode/`, `dist/`, `ops/` в область **не** входят (там имена удаляемого законно встречаются: описания, шаблоны удаления, пересобираемый `dist/`).
  **Исключения внутри `S_repo` — данные `exclude_paths` в `deletion-patterns.json`**, не код: `scripts/otel_gates.py`, `scripts/otel-accept.py`, `scripts/otel-gen-currency.py`, `tests/test_otel_*.py` (сам харнесс и его тесты содержат слова-альтернативы).
  Оба режима печатают список исключений перед запуском.
- `S_home` = `$env:USERPROFILE\.config\opencode`, `--hidden --no-ignore`, исключая `state/**`, `*.bak*`, `node_modules/**`, `secrets/**`.

| Группа (задача) | Scope | Альтернативы (по одной на запись) | Файлы, которых не должно быть (`Test-Path` = False) |
|---|---|---|---|
| `ui` (11) | `S_repo` ограничен `src/` | `views/agents` ; `views/effmatrix` ; `views/logs` ; `views/session` ; `\brenderAgents\b` ; `\binitEffMatrix\b` ; `\bbindLogs\b` ; `\brenderSession\b` | `src/views/agents.js`; `src/views/effmatrix.js`; `src/views/logs.js`; `src/views/session.js` |
| `plugin` (17) | `harness-spans`, `repair-span-session`, `repair_spans`: `S_home` для первой; `S_repo` для остальных | `harness-spans` ; `repair-span-session` ; `repair_spans` | `~/.config/opencode/plugins/harness-spans.js`; `.opencode/specs/telemetry-plane/opencode-plugin-snippet.js`; `~/.config/opencode/state/harness-spans.jsonl`; `scripts/repair-span-session.py`; `tests/test_repair_spans.py`; и **есть** ровно один каталог `~/.config/opencode/state/archive/otel-delete-*` |
| `readers` (18) | `S_repo` ограничен `harness/views`, `harness/app` | `\[.spans.\]` (ловит `["spans"]` и `['spans']`) ; `\.get\(.spans.` (ловит `.get('spans')` и `.get("spans")`) ; `(?i)\bfrom\s+spans\b` ; `\bjournal\b.{0,40}\bspans\b` | `harness/views/efficiency.py` и далее весь список «Файлы» задачи 18, у которых после 11 нет потребителя |
| `live` (16) | `S_repo` | `\btelemetry\.live\b` ; `from harness\.telemetry import [^#\n]*\blive\b` ; `from \. import [^#\n]*\blive\b` ; `from \.live import` ; `\bingest_spans\b` ; `\brun_live\b` ; `\bSPOOL_FILE\b` ; `\bEVENT_KINDS\b` | `harness/telemetry/live.py`; `tests/test_live_spans.py` |

Ожидаемые не-`vacuous` альтернативы на сегодня (замеряет baseline, не предположение): `live` — `telemetry.live`, `ingest_spans`, `run_live`, `SPOOL_FILE`, `EVENT_KINDS` (`harness-spans` в эту группу не входит: он живёт в `S_home` и принадлежит группе `plugin`) (в `harness/telemetry/live.py`, `telemetry_wiring.py`,
`tests/test_live_spans.py`). Остальные могут оказаться `vacuous` и остаются как охрана от возврата.

## Режимы отказа и риски

| Отказ / риск | Поведение | Запасной путь |
|---|---|---|
| Контейнер `otelcol` остановлен | SDK рантаймов буферизуют ограниченно и теряют старое; эмиссия dispatch span падает, span остаётся «потерянным» (`lost-dispatch-span`); отдельной очереди повторов мы не заводим — это был бы второй источник числа | `restart: unless-stopped`; харнесс помечает окно потери |
| Prometheus или Tempo недоступны | коллектор держит персистентную очередь (`file_storage`, ≤ 1 GiB); по заполнении — старое отбрасывается и считается (проверено сценарием `queue-restart`, R6.2) | дашборд: «трейсы/метрики недоступны», деньги работают |
| `file_storage` падает на правах тома | коллектор не стартует (`permission denied`) | `install.ps1` делает `chown 10001` разово (таблица установки); приёмка задачи 1 ловит |
| Grafana недоступна | сбор не страдает; нет только UI | перезапуск контейнера; Prometheus/Tempo читаются харнессом напрямую |
| Prometheus отклоняет remote write (out-of-order / delta) | серии теряются, коллектор логирует отказ; харнесс красный по свежести (R6.1) | включить `deltatocumulative`; сверить температуру метрик плагина (задача 2) |
| Кардинальность (`session_id`, `dispatch_id` на счётчиках) | число серий растёт с числом сессий (порядок тысяч за месяц — приемлемо для Prometheus) | `transform/dropsession` убирает метки с гистограмм; потолок 12 ГБ срабатывает по размеру |
| `signaltometrics` (alpha) не выражает нужное поле | ячейка `—` с причиной «нет хранилища логов»; харнесс красный по матрице до решения | решение владельца: Loki (пятый сервис) — не молча |
| Диск стека заполнен | суммарные тома ≥ 16 ГБ (процедура «Объёмы», R6.4) → предупреждение; ≥ 12 ГБ блоков → срабатывает `retention.size` Prometheus; Tempo чистится по сроку | уменьшить retention до 90 дней (`docs/otel-stack.md`) |
| Дрейф версии сообщества-плагина | версия закреплена `2.1.0`; обновление — отдельная задача: сменить пин, `otel-accept.py --runtime opencode` на одной живой сессии, при расхождении матрицы — откат пина | плагин выключается удалением записи из `opencode.jsonc`; dispatch span остаётся |
| Рантайм меняет файл или формат (kiro-cli `filelog`) | `filelog` теряет поле → ячейка `—`; харнесс красный по матрице (R3.3) | dispatch span несёт остальное |
| kiro-процесс (CLI/IDE — принадлежность по зонду D10) экспортирует на `kiro.dev` и не принимает наш endpoint | данные уходят вендору; к нам — только `filelog` (если нужен) и dispatch span | записано (R8.8); решение «не отключаем» за владельцем |
| Hermes обновил схему `state.db` (имя таблицы/столбцов usage) | запрос падает или даёт `NULL` → числа Hermes отсутствуют (не `0`); харнесс красный по матрице | перечитать `hermes_state_usage.py`, поправить запрос/путь D8 |
| `state.db` заблокирована Hermes (WAL, запись) | чтение только `mode=ro`, повтор на следующем интервале; ни один запрос не пишет | пропущенный интервал — пропуск точки, не ноль |
| Ступени 1–2 D8 отказали | число Hermes живёт только в нашем дашборде (`DD:`), в Grafana — «нет данных» | Grafana-плагин SQLite — на решение владельца (вне лестницы) |
| Hermes запущен без `hermes-agent[otlp]` | экспортёр молчит, остаётся только usage и dispatch span; fidelity жизненного цикла падает до `metadata` | установить дополнение (задача 20) |
| Orca упала на эмиссии | диспатч без спана → `lost-dispatch-span` | перезапуск эмиссии из записи диспатча (идемпотентно по `span_id`: тот же POST) |
| Таблица `link-kinds.json` устарела | R4.4 красный (`nested` без детей или `alone` с детьми) | перепроверить связь задачей-доказательством и обновить файл |
| Удаление прошло, а затем нужен откат | git-тег `pre-otel-delete` + архив `state/archive/otel-delete-<дата>/` (30 дней) | `git checkout pre-otel-delete -- <путь>`; плагин — копия из архива |
| Docker Desktop не поднялся после перезагрузки (настройку автозапуска выставляет владелец) | весь стек недоступен; агенты продолжают работать (экспорт молча падает) | вход в сессию Windows; «Start when you sign in» включён |

## Закрытие хвостов

**SSE-рассылка (задача 12).** `harness/app/realtime/watcher.py` держит один общий отпечаток; `changed` потребляет
первый тик первого подписчика (`sse.py` ~стр. 149: `if not state.get("changed")`). Исправление: каждый подписчик хранит
собственный `last_revision`; тик отправляет, если `revision` общего наблюдателя больше его собственной. Владеющий тест:
два подписчика, одно изменение → оба получили ровно одно уведомление.

**`rt-7b` (задачи 13–14).** Ветка `rt-7b` (`518d079`, панель Evals следует за `job`-кадрами, опрос остаётся за `TRANSPORT`).
Решение — **доработать**: панель Evals не агентская телеметрия, Grafana её не заменяет. Блокер 1 — кадр без `output`:
`harness/app/jobs.py` добавляет `output_tail` (ограничение 64 КБ) в терминальный кадр. Блокер 2 — потерянный финальный кадр:
клиент (`src/main.js`, `pollEvalJob`) через 10 с без кадра при `state != done` делает один `GET /api/eval-job/<id>`.
Ветка предварительно перебазируется на текущий `master`.

## Приватность

Промпты не захватываются нигде (R8); коллекторная редакция (спаны, события спанов, логи) — вторая линия защиты, не единственная. Из самохостинга наружу не уходит ничего **от нашего стека**:
все порты compose опубликованы на `127.0.0.1`, исходящих экспортёров в `otelcol.yaml` нет. Отдельный факт, не зависящий от нас: собственный экспорт kiro-cli идёт на `kiro.dev` (D10, R8.8).
При выборе хостинга — см. R8.4.
