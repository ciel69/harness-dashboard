# Requirements: otel-metrics

Scope: переход с самодельного конвейера телеметрии агентов на готовые компоненты (OpenTelemetry, OTLP,
`otelcol-contrib`, Prometheus, Tempo, Grafana — один стек из четырёх сервисов; Langfuse — отложенный вариант, ни от чего не зависит) для **шести рантаймов**: opencode, claude-code, codex, kiro-cli,
kiro IDE, hermes (и общий случай «любой другой»). Закрывает открытые хвосты `telemetry-plane` и `realtime`.

_Tests: mvp_ (один владеющий тест на поведение, перечисление границ, без fuzz и golden-файлов;
владеющий тест — приёмочный харнесс из задач 5 и 23).

## Цель

Одним трейсом отвечать на вопрос «эта задача стоила X, прогнала N инструментов, потратила M токенов, шла T секунд,
агентом A на модели M» — для любого рантайма, запущенного через Orca, и **честно показывать «данных нет»**
там, где рантайм ничего не отдаёт.

Основание: за два дня собран свой конвейер (плагин → JSONL-спул → читатель со смещением → таблица
событий → live-проход → таблица `spans`). Стоимость ≈ 130 ₽ диспатчей и 4 раунда гейта на одну задачу; он
не работает сквозным образом; продьюсер и потребитель разошлись дважды за день (словарь инструментов,
словарь interaction). Решение владельца: **не изобретать колёса**, взять готовые компоненты и закрыть
все открытые задачи в одной спеке. Вторая переписка не по карману.

## Границы изменений

Входит: три слоя продьюсеров (см. R1), коллектор, бэкенды, инъекция trace-контекста в Orca, ссылки в дашборде
вместо собственных панелей агентов/эффективности/логов/сессий, заморозка таблицы `spans`, удаление
собственного плагина/спула/live-прохода (за машинной проверкой доказательства, R9), закрытие `realtime` 7 (клиентская половина),
починка SSE-рассылки, документация чтения чисел.

Не входит (нецели, чтобы их не придумали позже):

1. Свой metrics API, интеграция графических библиотек, второе хранилище «про запас», самописный экспортёр.
   Единственная исходящая отправка наших данных — один POST фиксированного OTLP/JSON dispatch span из Orca (D5), не библиотека экспорта.
2. Свой парсер логов рантайма. Если поле нельзя отобразить конфигурацией коллектора (`filelog` + `transform`),
   ячейка матрицы — «не предоставляется», а не код.
3. Спул «на всякий случай» как параллельный источник и **два источника одного числа**: у каждой ячейки матрицы один источник записи (R3.6).
4. Логика money/ledger/orca/evals (остаётся как есть; `money-truth` — источник правды о деньгах).
5. Покадровая миграция истории `spans` в новый бэкенд.
6. Перехват текстов промптов и ответов (запрещено, см. R8).
7. `spec-budget` п. 2–3 и `live-sync` п. 2 — не про телеметрию, в эту спеку не входят (см. закрывающую таблицу R10).
8. Утилита `otel-cli` и любой другой внешний эмиттер: на машине её нет, спека от неё не зависит.

## Словарь

- **Слой 1 (native OTLP)**: рантайм сам экспортирует OTLP (opencode, codex, claude-code, hermes — жизненный цикл; kiro-cli — **не установлено**, см. R3.7). **Слой 2 (dispatch span)**:
  Orca эмитит один спан на диспатч в любом рантайме. **Слой 3 (коллектор читает чужие хранилища без кода)**: `filelog` для файлов
  (kiro-cli, только если слой 1 не покрывает поле) и `sqlquery` для SQLite-базы (`state.db` Hermes — токены и стоимость; см. design D8 и предупреждение о драйвере).
- **fidelity**: `full` — рантайм шлёт OTLP с детализацией по шагам; `metadata` — рантайм отдаёт агрегаты или
  файлы, остальное несёт dispatch span; `none` — рантайм не отдаёт ничего полезного.
- **link_kind** (атрибут dispatch span): `nested` — спаны рантайма вложены под наш span-id; `attribute` — связь через resource-атрибут `harness.dispatch_id`; `alone` — dispatch span
  существует один. Значение берётся **только** из таблицы «доказанных» связей `ops/otel/link-kinds.json` (R4.7); по умолчанию `alone`.
- `?N` в ячейке матрицы: источник назван по документации/докладу продьюсера, но **не доказан** (продьюсер не запускался на этой машине или не проверен задачей N);
  пока задача N не доказала его, ячейка считается `—`. Угадывать значения запрещено.

### Requirement 1: Три слоя продьюсеров, один коллектор

#### Acceptance Criteria

1. WHEN рантайм имеет встроенный OTLP (opencode, codex, claude-code, hermes) THE он SHALL экспортировать на единый адрес коллектора `http://127.0.0.1:4318` (OTLP/HTTP protobuf).
   Проверяемая поверхность (debug-экспортёра нет): (a) `Test-NetConnection 127.0.0.1 -Port 4318`; (b) собственные метрики коллектора в Prometheus —
   `increase(otelcol_receiver_accepted_spans_total{receiver="otlp"}[15m]) > 0` (и `_metric_points_`, `_log_records_` для соответствующих сигналов); (c) по рантайму — запрос
   Tempo `{ resource.harness.runtime = "<runtime>" }` или Prometheus `count by (harness_runtime) (<series>)` возвращает ≥ 1 после тестовой сессии. Один «лог коллектора» поверхностью не считается.
2. WHEN рантайм не имеет OTLP, пригодного для нас, THE коллектор SHALL читать его файлы приёмником `filelog`
   и отображать поля процессорами `transform`/`attributes`; WHEN данные рантайма лежат в SQLite (токены и стоимость Hermes, `state.db`)
   THE коллектор SHALL читать их приёмником `sqlquery` (только именованные столбцы, никогда `SELECT *`). В репозитории SHALL NOT появляться
   код разбора этих источников (`rg -n -e 'messages\.jsonl' -e 'state\.db' harness/ scripts/` не находит новых читателей), **за единственным
   исключением** — запасным путём из критерия 5.
3. WHEN диспатчится любой рантайм через Orca THE Orca SHALL эмитить ровно один dispatch span
   (`gen_ai.operation.name = invoke_agent`); проверка — харнесс: число завершённых диспатчей в
   `orca-orch.json` за окно = число dispatch span в Tempo за то же окно (допуск 0).
4. WHEN меняется бэкенд THE агенты SHALL NOT перенастраиваться: они знают только адрес коллектора
   (проверка: единственная строка с бэкенд-хостом лежит в `ops/otel/otelcol.yaml`).
5. WHEN приёмник `sqlquery` недоступен для SQLite в выбранной сборке коллектора THE спека SHALL переключиться на **запасной путь**:
   read-only читатель использования Hermes в дашборде (`SessionDB(db_path=..., read_only=True)` либо `sqlite3` в режиме `mode=ro`),
   ограниченный одним модулем и одним рантаймом, без записи и без второго хранилища; переключение — решение, записанное в `docs/otel-stack.md`
   вместе с выводом команды, показавшей отсутствие драйвера (`otelcol-contrib components`). Запасной путь **не по умолчанию**: это наш код, и число
   тогда живёт вне бэкенда: **это единственное место, где число Hermes видно, — наш дашборд, а не Grafana**; ячейка матрицы помечается `DD:` и не выдаётся
   за единообразную (в Grafana для Hermes в этом случае только жизненный цикл и dispatch span, панели токенов/стоимости Hermes показывают «нет данных»;
   дашборд рядом подписывает, откуда число). Сегодня README `sqlqueryreceiver` перечисляет драйверы
   `postgres, mysql, snowflake, sqlserver, azuresql, hdb, oracle, tds, clickhouse` — **SQLite среди них нет**, поэтому задача 21 начинается
   с этой проверки, и запасной путь — вероятный исход, а не экзотика. Прежде запасного пути задача 21 проверяет флаг CLI `--usage-file PATH`
   (формат файла не известен; если это JSON-строки, его читает `filelog` — конфигурацией).
6. WHEN собираются версии THE все продьюсеры и бэкенды SHALL быть закреплены точной версией. Проверка — по строкам `image:` в `ops/otel/compose.yaml`: каждая обязана оканчиваться
   точным тегом (`:<major>.<minor>[.<patch>][-suffix]`) или `@sha256:<64 hex>`; `latest` и тег без номера запрещены. Плагин: запись `@devtheops/opencode-plugin-otel@2.1.0`
   в `opencode.jsonc`. Поиск `latest|^|~` по файлам целиком **не** используется (в них законно встречается `~/.config`). Отдельного режима харнесса для этого нет — это однострочник:
   `docker compose -f ops/otel/compose.yaml config --images` и каждая выведенная строка обязана соответствовать регулярному выражению `:v?\d+\.\d+(\.\d+)?[\w.-]*$|@sha256:[0-9a-f]{64}$` (задача 1).
7. WHEN у поля есть два возможных источника THE в матрице SHALL быть назван один источник записи, а второй — выключен конфигурацией (R3.6); дубль числа в Prometheus
   с двух путей SHALL NOT существовать (проверка: `count by (__name__, harness_runtime, session_id) (<series>)` не показывает двух серий с одним значением из разных `job`/`receiver`).

### Requirement 2: Контракт полей

Нужные поля, единица, каноническое имя в бэкенде. Продьюсеры именуют по-разному; приведение имён —
одна таблица в `ops/otel/otelcol.yaml` (процессор `transform`), а не код.

Поверхность чтения — две: **серии Prometheus** (счётчики, гистограммы) и **TraceQL-запросы Tempo** (трейсы, спаны). Имена серий Prometheus
получаются из OTLP-имён автоматической нормализацией (точки → `_`, суффиксы единицы и `_total`); точные имена каждой серии снимает задача 2/3/7 запросом
`/api/v1/label/__name__/values` и записывает в `docs/otel-stack.md` (в спеке они **не угадываются**: ниже OTLP-имя + форма запроса).

| Поле | Единица | Prometheus (метрика → серия) | Tempo (атрибут спана / TraceQL) |
|---|---|---|---|
| tokens по типам | токены | `<prefix>.token.usage{type=input\|output\|reasoning\|cacheRead\|cacheCreation}` → `sum by (type) (…)` | `span.gen_ai.usage.input_tokens`, `span.gen_ai.usage.output_tokens` на LLM-спанах (НЕ на dispatch span: двойной счёт) |
| cost + currency | сумма + код валюты | `<prefix>.cost.usage` (единица метрики **не доверяется**, R7); метка `currency` ставится процессором `transform/currency` по таблице провайдеров (R7.5) | `span.harness.cost.currency` при наличии |
| TTFT | мс | `codex.turn_ttft` (гистограмма) | `span.harness.ttft_ms` либо событие первого токена на LLM-спане (если продьюсер отдаёт; иначе `—`) |
| per-turn latency | мс | гистограмма `spanmetrics` по LLM-спанам; нативные `duration_ms` | длительность LLM-спана: `{ span.gen_ai.operation.name = "chat" } \| select(duration)` |
| tool name / duration / success | —/мс/bool | `*.tool.duration` (гистограмма, `histogram_quantile`); `spanmetrics` по tool-спанам с `status_code` | tool-спан: имя, `duration`, `status` |
| retries | шт. | `<prefix>.retry.count` | `span.harness.retry.count` при наличии |
| model / provider | строка | метки `model`/`provider` метрик и `spanmetrics` | `span.gen_ai.request.model`, `span.gen_ai.provider.name` |
| sessions per agent/runtime/model | шт./мс | `<prefix>.session.count`, `spanmetrics` по dispatch span: `by (harness_agent, harness_runtime, gen_ai_request_model)` | `{ span.gen_ai.operation.name = "invoke_agent" }` |
| agent label | строка | метка `harness_agent` (из resource-атрибута / dispatch span) | `span.harness.agent` |
| session id / subagent link | строка | метка `session_id` — **только собственный `session.id` продьюсера** (Orca его не ставит, R4.3); на счётчиках токенов и стоимости, не на гистограммах — кардинальность | `span.session.id` (продьюсера); `span.harness.parent_session_id` или вложенность |
| task key | строка | метка `harness_task_key` (resource-атрибут от Orca) на счётчиках токенов/стоимости | `span.harness.task_key` |
| permission decision | enum | счётчик `harness.permission.decisions{decision}` из логов коннектором `signaltometrics` | `span.harness.permission.decision` при наличии |

Таблица описывает **поверхности чтения**; источник записи для каждой ячейки по рантаймам — один, он назван в матрице R3 (R3.6).

Логов-хранилища в стеке **нет** (D3: четыре сервиса, без Loki). Поля, которые продьюсер отдаёт только логом или файлом (`LG:`/`F:`), коннектор коллектора
(`signaltometrics`, конфигурация) превращает в серии Prometheus; сырая строка лога **не хранится**. Поле, которое коннектором не выразить, —
ячейка `—` с причиной «нет хранилища логов».

#### Acceptance Criteria

1. WHEN харнесс (задача 5) читает Prometheus (`/api/v1/query`) и Tempo (`/api/search?q=<TraceQL>`, `/api/traces/<id>`) по сессии с `fidelity = full`
   THE значения токенов, времени LLM-шагов и tool-спанов SHALL быть найдены под названными выше именами; отсутствие любого — красный тест.
2. WHEN в фактической матрице ячейка `—` THE харнесс SHALL утверждать, что соответствующая серия/атрибут для данных этого рантайма **отсутствует**, а не `0`
   (это общее правило по всем `—`-ячейкам, не привязанное к одному рантайму); в `ops/grafana/dashboards/` нет `vector(0)` и `or on()`-подстановки нулей
   (`rg -n -e 'vector\(0\)' -e 'or on\(\)' ops/grafana` пусто; этот поиск не вакуумен, потому что `ops/grafana/dashboards/*.json` существует и непуст — проверяется `Get-ChildItem`).
3. WHEN спека опирается на GenAI semantic conventions THE она SHALL опираться только на: `gen_ai.operation.name`,
   `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`,
   `gen_ai.usage.output_tokens`, `error.type` (статус *Development*, поэтому они сведены в одну таблицу
   переименований). Спека SHALL NOT опираться на метрики `gen_ai.client.operation.duration`,
   `gen_ai.server.time_to_first_token`, `gen_ai.server.time_per_output_token`, `gen_ai.invoke_agent.*`,
   `gen_ai.execute_tool.duration` как *обязательные*: рантаймы их не обязаны экспортировать, длительности берутся из спанов (`spanmetrics`) и нативных
   гистограмм продьюсера; если продьюсер такую метрику экспортирует, она просто доезжает до Prometheus.
4. WHEN агенты экспортируют THE протокол SHALL быть OTLP/HTTP protobuf на `http://127.0.0.1:4318` (`OPENCODE_OTLP_PROTOCOL = http/protobuf`);
   gRPC (`127.0.0.1:4317`) допускается для рантаймов, у которых он единственный (Codex ?3); внутри compose коллектор → Prometheus —
   `otlphttp/prometheus` (Prometheus принимает OTLP на `/api/v1/otlp`), коллектор → Tempo — `otlp` gRPC.
5. WHEN метрики opencode и Claude Code рисуются одной панелью THE `OPENCODE_METRIC_PREFIX` SHALL быть `claude_code.` (паритет имён и значений метки `type`:
   `input|output|cacheRead|cacheCreation`, у opencode дополнительно `reasoning`); различие рантайма — метка `harness_runtime` из `OTEL_RESOURCE_ATTRIBUTES`.

### Requirement 3: Матрица покрытия

Строки — рантаймы, ячейка = **один источник записи** + пометка `?N`, если не доказан. Теги источника: `T:` атрибут/спан нативного OTLP-трейса (→ Tempo); `M:` нативная метрика (→ Prometheus); `LG:` нативный OTLP-лог → коннектор коллектора → серия
Prometheus (сырой лог не хранится); `F:` файл рантайма через `filelog` → коннектор → серия Prometheus; `DB:` строки SQLite — см. R1.5: либо через
`--usage-file` + `filelog` + коннектор (→ Prometheus), либо `DD:` (запасной путь: число видно **только в нашем дашборде, не в Grafana**; ячейка так и помечается);
`D:` атрибут dispatch span от Orca (→ Tempo и серии `spanmetrics`), **только для того, что Orca знает на самом деле**: ключ задачи, агент, рантайм, длительность и код выхода диспатча; модель — только если диспатч получил явный `-Model`;
провайдер — только если он однозначно следует из префикса id модели (`plusvibe/<модель>`) либо передан явным `-Provider` (но не токены, не стоимость, не per-turn метрики); `—` не предоставляется. Ячейка `D:` для провайдера без такого основания — нарушение R3.6.
Хранилищ два: Prometheus и Tempo. Логов-хранилища нет (D3), поэтому `LG:`/`F:` существуют только в виде серий, которые коннектор успел вывести из логов.
В таблицах `opencode.*` — исходные имена метрик плагина; при `OPENCODE_METRIC_PREFIX=claude_code.` (R2.5) в Prometheus это серии `claude_code_*`.
Плагин opencode 2.1.0, `[otel]` Codex, встроенный OTel Claude Code и OTLP Hermes **ни разу не запускались на этой машине**, поэтому все их ячейки, кроме тех, что берёт Orca (`D:`), помечены `?N` своей задачи.

**Таблица A: токены, деньги, модель**

| Рантайм | fidelity | input / output tokens | cache read / write | reasoning | cost | model | provider |
|---|---|---|---|---|---|---|---|
| opencode (плагин 2.1.0) | `full` ?2 | `M:opencode.token.usage{type=input\|output}` ?2 | `M:opencode.token.usage{type=cacheRead\|cacheCreation}` ?2 | `M:opencode.token.usage{type=reasoning}` ?2 | `M:opencode.cost.usage` ?2 (единица не доверяется, R7) | `T:` атрибут модели LLM-спана ?2 | `D:gen_ai.provider.name` (из префикса id модели диспатча, напр. `plusvibe/…`) |
| claude-code | `full` ?7 | `M:claude_code.token.usage{type=input\|output}` ?7 | `M:claude_code.token.usage{type=cacheRead\|cacheCreation}` ?7 | — | `M:claude_code.cost.usage` ?7 | `M:` метка `model` ?7 | — |
| codex 0.170.0 | `full` ?3 | `LG:` `input_token_count`, `output_token_count` ?3 | `LG:` `cached_token_count` ?3 | `LG:` reasoning-счётчик ?3 | — (в событиях Codex денег нет; dispatch span стоимости не несёт) | `LG:` модель ?3 | — |
| kiro-cli 3.5.0 | `metadata` (нижняя граница, **не установлено**, R3.7) | `F:` `usage_summary.promptTurnSummaries[].usage` ?8 (в нём могут быть токены; «отсутствуют» — утверждение для проверки, а не факт) | `F:` то же ?8 | `F:` то же ?8 | `F:` `usage_summary`/`creditSplit` (единица **credits**, не рубли) ?8 | `D:gen_ai.request.model` (при явном `-Model`) | — |
| kiro IDE 1.4.178 | `none` ?9 (до зонда задачи 9) | — | — | — | суточный агрегат Enterprise ?9, если зонд его подтвердит | — | — |
| hermes 0.23.1 | `full` для жизненного цикла ?20; usage — `metadata` до PASS задачи 21 | `DB:` `state.db` usage-таблица ?21 — **либо** `--usage-file`→`filelog`→Prometheus, **либо `DD:`** (только наш дашборд, не Grafana) | `DB:`/`DD:` `cache_read_tokens`/`cache_write_tokens` ?21 | — (столбца нет) | `DB:`/`DD:` `estimated_cost_usd` / `actual_cost_usd`, авторитетный по `cost_status`/`cost_source` ?21; единица **USD** | `D:gen_ai.request.model` (при явном `-Model`; в usage-таблице столбца модели нет, R8.6) | — |
| generic (любой другой) | `metadata` | — | — | — | — | `D:` (при явном `-Model`) | — |

**Таблица B: время, инструменты, ретраи**

| Рантайм | TTFT | per-turn latency | tool name | tool duration | tool success | retries |
|---|---|---|---|---|---|---|
| opencode | — (событие `session.step.first-token` в OpenCode есть, плагин 2.1.0 его в метрику не выводит; ячейка `—`, пока задача 2 не найдёт обратное) | `T:` длительность per-step LLM-спана ?2 | `M:opencode.tool.duration{tool}` ?2 | `M:opencode.tool.duration` ?2 | `T:` статус tool-спана ?2 | `M:opencode.retry.count` ?2 |
| claude-code | — | `T:` бета-спан ?7 | `LG:claude_code.tool_result` ?7 | `LG:` `duration_ms` ?7 | `LG:` ?7 | — |
| codex | `M:codex.turn_ttft` ?3 | `M:` `duration_ms` per turn ?3 | `LG:` tool call ?3 | `LG:` `duration_ms` ?3 | `LG:` ?3 | — |
| kiro-cli | — | `F:` `turn_start`→`turn_end` ?8 | `F:` `tool_call.toolName` ?8 | `F:` `tool_result.durationMs` ?8 | `F:` `tool_result.success` ?8 | — |
| kiro IDE | — | — | — | — | — | — |
| hermes | — | `T:hermes.<event>` длительность спана ?20 | — (плоскость мониторинга Hermes не несёт аргументов и результатов инструментов) | — | — | — |
| generic | — | — | — | — | — | — |

**Таблица C: идентичность и привязка**

| Рантайм | agent label | session id | subagent link | permission decision | link_kind (ожидаемый; фактический — только из `link-kinds.json`) |
|---|---|---|---|---|---|
| opencode | `D:harness.agent` | `M:` метка `session.id` продьюсера ?2 | `LG:subtask_invoked` ?2 | `LG:tool_decision` ?2 | `nested` ?2 (`OPENCODE_TRACEPARENT`) |
| claude-code | `D:harness.agent` | `M:` метка `session.id` ?7 | — | `LG:claude_code.tool_decision` ?7 | `nested` ?7 / `attribute` |
| codex | `D:harness.agent` | `LG:` conversation id ?3 | — | `LG:` approvals ?3 | `nested` ?6 / `attribute` / `alone` |
| kiro-cli | `D:harness.agent` | `F:` `sess_<id>` из пути ?8 | — | `F:pending_interaction` ?8 | `alone` до зонда (R3.7) |
| kiro IDE | — | — | — | — | нет dispatch span: не диспатчится Orca |
| hermes | `D:harness.agent` | `T:hermes.<column>` атрибут сессии ?20 (usage: `DB:` столбец `task` ?21 — другой идентификатор, связь по нему) | — | — | `alone` (принимает ли Hermes `traceparent` — не известно, определяет задача 20) |
| generic | `D:harness.agent` | — | — | — | `alone` |

#### Acceptance Criteria

0. WHEN у Hermes есть два источника THE они SHALL быть различены и не смешаны: **жизненный цикл/здоровье** — нативный OTLP
   (`agent/monitoring/otlp_exporter.py`, дополнение `hermes-agent[otlp]`, `monitoring.export.otlp`, спаны `hermes.<event>`, атрибуты
   `hermes.<column>`, tracer `hermes.monitoring`, `event_filter`; отдельный `gateway_health_export.py` — счётчики шлюза); **токены и стоимость** —
   `state.db` (`hermes_state_usage.py`; доступ `SessionDB(db_path=..., read_only=True)`), потому что OTLP-плоскость Hermes usage не несёт.
1. WHEN спека принята THE матрица SHALL содержать ровно **7 строк** (6 рантаймов + `generic`); добавление
   рантайма SHALL быть строкой матрицы + строкой конфигурации, не кодом.
2. WHEN задача, закрепляющая источник (`?2`, `?3`, `?6`, `?7`, `?8`, `?9`, `?20`, `?21`), закрыта THE `?N` SHALL быть снято (источник
   доказан харнессом) либо ячейка заменена на `—` с записью причины в `docs/otel-stack.md`.
3. WHEN харнесс запускается THE он SHALL выводить фактическую матрицу (`runtime × field → source|missing`) и
   сравнивать с зафиксированной в `docs/otel-stack.md`; расхождение — красный код возврата.
4. WHEN fidelity рантайма доказан THE он SHALL записываться в `docs/otel-stack.md` как фактический, и до доказательства
   рантайм считается на ступень ниже ожидаемого (`full` → `metadata`).
5. WHEN рантайм помечен `none` THE причина SHALL быть названа **вместе с записанным выводом зонда** (R3.7). Сейчас `none` только **kiro IDE**, и только предварительно (`?9`):
   OTel-экспорт Kiro IDE известен как суточный агрегат тарифа Enterprise (наличие у владельца не подтверждено), без спанов по взаимодействиям (kirodotdev/Kiro#6319),
   и IDE не диспатчится Orca, поэтому dispatch span отсутствует; окончательное `none` — только после зонда задачи 9. **Hermes** — `full`: жизненный цикл через собственный OTLP-экспортёр
   `monitoring.export.otlp`, usage через `state.db`; плоскость мониторинга Hermes по собственным докстрингам не несёт аргументов и результатов инструментов, историю сессии и usage-аналитику —
   отсюда `—` для инструментов Hermes и отдельный источник `state.db` для токенов и стоимости.
6. WHEN ячейка матрицы называет источник THE он SHALL быть единственным источником записи этого числа; альтернативный путь, дающий то же число, SHALL быть выключен конфигурацией
   (R1.7). Источник `D:` допустим только для перечисленного в начале раздела.
7. WHEN речь о kiro-cli (и о kiro IDE) THE их fidelity SHALL считаться **не установленной** до задач 8 и 9. Измерено только следующее: в каталогах `~/.kiro/logs/<timestamp>/` (файлы `kiro.log`, `mcp.log`, `powers.log`)
   в `kiro.log` есть строки `telemetry.export.destination_resolved {"signal":"metrics"|"traces","endpoint":"https://telemetry.us-east-1.kiro.dev"}` (18), `telemetry.export.failed {…"error":"Request timed out"}`
   (40) и `telemetry.export.recovered` (30). **Каталог и процесс, который его пишет, — НЕ УСТАНОВЛЕНЫ**: рядом с `kiro.log` лежит `powers.log` (функция Powers относится к IDE), поэтому журнал может принадлежать
   kiro-cli, IDE или обоим; прежнее утверждение «это журнал kiro-cli» фактом не является. Принадлежность определяет **эмпирически зонд A задачи 8**: снять список каталогов; запустить **только** kiro-cli и
   записать появившийся каталог; закрыть; запустить **только** IDE и записать появившийся каталог; записать, в каком из них есть строки `telemetry.export.*`. До этого вывод «у kiro-cli работающий экспортёр» —
   гипотеза: экспортёр есть у **какого-то** kiro-процесса, по умолчанию шлёт метрики и трейсы **вендору** (`kiro.dev`), без подписки Enterprise и **не на наш коллектор**. Дальше задача 8 выясняет, уважает ли он
   `OTEL_EXPORTER_OTLP_*`/`TRACEPARENT`/`OTEL_RESOURCE_ATTRIBUTES`; вывод записывается; только после этого решается, нужен ли `filelog`-слой для kiro-cli вообще. Слой `filelog` для поля допустим лишь если
   нативный экспорт его не несёт (R1.7). Каталог `~/.kiro/logs` **не исключается** ни из одного зонда.

### Requirement 4: Корреляция (dispatch span и trace id)

#### Acceptance Criteria

1. WHEN Orca запускает диспатч THE она SHALL сгенерировать W3C `trace-id` (16 байт, hex) и `span-id` (8 байт, hex)
   и записать их в состояние диспатча (`orca-orch.json`) **до** запуска воркера.
2. WHEN рантаймам доступна передача контекста THE Orca SHALL передать `traceparent = 00-<trace-id>-<span-id>-01`:
   opencode — `OPENCODE_TRACEPARENT`; codex и claude-code — стандартная переменная `TRACEPARENT`; набор переменных на рантайм — данные в `ops/otel/runtime-env.json`
   (то, что принимает SDK, доказывает задача 6/7; не принял — связь `attribute` через `OTEL_RESOURCE_ATTRIBUTES=harness.dispatch_id=<id>,harness.task_key=<key>,harness.runtime=<rt>,harness.agent=<label>`).
   Orca SHALL NOT ставить `session.id`.
3. WHEN диспатч завершился (любой исход: `done`, `failed`, `killed`) THE Orca SHALL эмитить dispatch span с
   теми же `trace-id`/`span-id` и атрибутами: `gen_ai.operation.name=invoke_agent`, `gen_ai.provider.name`,
   `gen_ai.request.model`, `harness.task_key`, `harness.dispatch_id`, `harness.repo`, `harness.agent`,
   `harness.runtime`, `harness.exit_code`, `harness.duration_ms`, `harness.link_kind`. **Ключ задачи живёт только в `harness.task_key`; `session.id` — только собственный идентификатор
   сессии продьюсера** (Orca его не ставит ни ресурсным, ни спан-атрибутом: иначе после `resource_to_telemetry_conversion` метка `session_id` склеивает все диспатчи задачи в одну серию).
   Проверка (харнесс, задача 2): множество значений метки `session_id` не пересекается с множеством значений `harness_task_key`. Правило приоритета на случай, если продьюсер сам пишет `session.id`
   в resource: приоритет у атрибута точки данных/спана над resource; Orca этот ключ не пишет, поэтому конфликта нет и правило лишь проверяется.
   Dispatch span SHALL NOT нести `gen_ai.usage.*` и стоимость (чтобы не удваивать счётчики детей).
   Дополнительно: WHEN Orca вызвана с `-ParentTrace <traceparent>` THE dispatch span SHALL быть дочерним этого контекста (одна задача, два рантайма в **одном** трейсе);
   без параметра — трейс на диспатч (по умолчанию).
4. WHEN в `link-kinds.json` рантайм записан как `nested` THE харнесс SHALL утверждать: ≥ 1 LLM-спан и ≥ 1 tool-спан этого рантайма с `parent_span_id = <dispatch span-id>`; при `attribute` —
   ≥ 1 спан рантайма с resource-атрибутом `harness.dispatch_id = <id>`; при `alone` — **ни одного** такого дочернего/связанного спана. Нарушение любого из трёх делает ячейку красной
   (код возврата 1: таблица «доказанных» связей устарела или неверна).
5. WHEN рантайм не принимает traceparent (hermes — до доказательства задачи 20; kiro-cli — до зонда задачи 8) THE `harness.link_kind` SHALL быть `alone`,
   и представление в бэкенде SHALL показывать это (фильтр по `harness.link_kind`); дашборд SHALL NOT рисовать
   вложенность, которой нет.
6. WHEN один и тот же `task_key` имеет несколько диспатчей THE они SHALL находиться одним запросом
   `{ span.harness.task_key = "<key>" }` в Tempo и одной меткой `harness_task_key` в `spanmetrics` (вопрос «сколько стоила задача» — запрос по ключу задачи;
   отдельного понятия «сессия» у Tempo нет, и спека его не имитирует).
7. WHEN dispatch span эмитится THE `harness.link_kind` SHALL читаться **только** из `link-kinds.json` (как и `runtime-env.json`, `dispatch-span.template.json`, `predicates.json` — каталог данных `ops/otel/`; **абсолютный путь по умолчанию**
   `E:\my-projects\harness-dashboard\ops\otel\`, переопределение — `$env:ORCA_ORCH_OTEL_DIR`, потому что Orca запускается и из других репозиториев; нет каталога — Orca не инъецирует контекст, не эмитит span и печатает
   `otel-dir-missing`, диспатч не падает; определение «LLM-спан» и «tool-спан» для R4.4 — данные в `predicates.json`, их записывает задача 2); таблица доказанных связей `{runtime: nested|attribute|alone}`; runtime, которого в таблице нет, —
   `alone`. На старте диспатча значение **не** записывается. Обновляют таблицу только задачи, доказавшие связь: 6 (opencode, codex), 7 (claude-code), 8 (kiro-cli), 20 (hermes), и только после зелёного
   утверждения R4.4.

### Requirement 5: Деградация (пропущенное ≠ ноль)

#### Acceptance Criteria

1. WHEN рантайм имеет fidelity `metadata` или `none` THE диспатч SHALL всё равно давать dispatch span с
   длительностью, кодом возврата и ключом задачи.
2. WHEN токенов нет THE дашборд SHALL показывать «нет данных о токенах»; значение `0` и «—» вместо числа
   SHALL NOT использоваться для отсутствующих полей. Проверка: тест экрана с диспатчем рантайма, у которого в **фактической** матрице токены `—`
   (kiro-cli, если зонд задачи 8 так покажет; иначе синтетический dispatch span `harness.runtime=generic`, отправленный тем же POST, что эмитит Orca), ищет текст
   «нет данных» и не находит `0` в ячейке токенов.
3. WHEN диспатч не имеет dispatch span (Orca не успела) THE харнесс SHALL помечать его как `lost-dispatch-span`, а не
   пропускать.
4. WHEN сверка с деньгами сравнивает числа THE строки fidelity `metadata`/`none` SHALL исключаться из сравнения
   с указанной причиной «рантайм не отдаёт токены/стоимость» (R7).

### Requirement 6: Свежесть, хранение, перезапуск

#### Acceptance Criteria

1. WHEN завершается шаг LLM рантайма с fidelity `full` THE спан SHALL быть найден в Tempo не позже **60 с** (пакетная отправка коллектора ≤ 5 с,
   интервалы плагина ≤ 10 с), метрики шага — в Prometheus не позже **90 с** (интервал экспорта метрик плагина ≤ 30 с + remote write ≤ 5 с; scrape не нужен);
   dispatch span — не позже 30 с после завершения диспатча. Измеряется в задаче 6 (метка конца − метка появления) отдельно для Tempo и Prometheus.
2. WHEN коллектор перезапущен THE очередь экспорта SHALL быть персистентной (`file_storage`, ≤ 1 GiB; именованный том Docker `otel-collector`) и пережить
   рестарт. **Сценарий — документированная процедура с записанным выводом** (режима харнесса для неё нет, задача 1): остановить `prometheus`; отправить N=20 синтетических
   метрик с уникальным значением и 20 спанов; `docker compose restart otelcol`; запустить `prometheus`; через ≤ 120 с все 20+20 присутствуют в Prometheus/Tempo. Команды и вывод — в `docs/otel-stack.md`, «Сценарий очереди».
   Окно потери — то, что рантайм не успел отправить, пока коллектор был недоступен (SDK буферизует ограниченно), и оно названо в `docs/otel-stack.md`.
3. WHEN стек запущен по требованию THE все четыре сервиса compose поднимаются (`restart: unless-stopped`) при условии, что автозапуск Docker Desktop включён **владельцем**; воркер настройку не меняет и фиксирует её фактическое значение
   SHALL подняться без действий владельца; проверка: после перезагрузки `docker compose -f ops/otel/compose.yaml ps` показывает `4` сервиса в состоянии `running`
   (healthcheck'ов в compose нет, поэтому «healthy» недостижимо и не требуется) и `Test-NetConnection 127.0.0.1 -Port 4318` успешен. Windows-службы коллектора нет (коллектор — контейнер).
4. WHEN хранится история THE **Prometheus** SHALL хранить метрики **180 дней** (`--storage.tsdb.retention.time=180d`, потолок `--storage.tsdb.retention.size=12GB`),
   **Tempo** — трейсы **180 дней** (`compactor.compaction.block_retention: 4320h`); суммарный бюджет диска стека — **20 ГБ** с предупреждением на 80 %.
   Проверка — два запроса, не режим харнесса (задача 1, вывод записывается в `docs/otel-stack.md`, «Объёмы»): размер блоков Prometheus — `prometheus_tsdb_storage_blocks_bytes`; размер томов —
   `docker run --rm -v otel_otel-tempo:/v alpine du -sm /v` (и так же для `otel-prometheus`, `otel-grafana`, `otel-collector`). Предупреждение при сумме > 16 ГБ. Сроки именно по хранилищам, не общий.
5. WHEN хранится прошлое THE таблица `spans` (≈ 5 400 транскриптных + 126 live) SHALL оставаться в `harness.db`
   только для чтения бессрочно; в неё SHALL NOT появляться новые строки (R9).

### Requirement 7: Сверка чисел с деньгами

Единица `cost` в метриках OpenCode не доверяется: OpenCode помечает провайдерскую стоимость `$`, а PlusVibe
отдаёт рубли. Валюту определяет таблица провайдеров `money-truth`, а не метка серии Prometheus; Grafana-панель стоимости подписана «по данным продьюсера, не счёт» и деньгами не считается.

Допуски ниже — **замороженные числа спеки**, а не значения «по умолчанию». Если измерение расходится с ними, это **точка остановки для владельца** (таблица с числами ему на стол),
а не число, которое подгоняется (правило конвейера: допуск не расширяют ради зелёного).

#### Acceptance Criteria

1. WHEN харнесс сверяет сессию fidelity `full` THE токены Prometheus SHALL совпадать с материализованными `session_v2.tokens_*`/леджером в пределах **1 %** или **5 токенов** (что больше);
   токены — первичная сверка и валюты не требуют.
2. WHEN у диспатча есть стоимость в бэкенде THE она SHALL совпадать со счётом `money-truth` в пределах **max(2 %, 0,05 ₽)** для строк в рублях и **max(2 %, 0,001 USD)** для строк в долларах;
   по суткам — **1 %** по всем строкам fidelity `full` одной валюты за день. Числа заморожены.
3. WHEN числа расходятся сверх допуска THE правдой SHALL считаться счёт (`money-truth`); строка SHALL получать `reconcile=disagree` с обеими цифрами; леджер и `money-truth` SHALL NOT
   переписываться из телеметрии; расхождение SHALL заводиться записью в `docs/otel-stack.md` раздел «Расхождения» с датой и диспатчем; харнесс возвращает код 1, спека не принимает «расширим допуск».
4. WHEN строка fidelity `metadata` или `none`, либо у неё нет ключа сессии THE она SHALL исключаться из сравнения с записанной причиной (`fidelity=<tier>` | `no-session-key` | `currency-mismatch` | `currency-unknown` |
   `no-independent-source` | `not-proven`); отчёт — **по рантаймам**: `runtime compared excluded disagree`, итоговая строка `compared=N excluded=M disagree=K` **и разбивка исключений по причинам**: `excluded currency-mismatch=N`, `excluded no-session-key=N`,
   `excluded not-proven=N`, … по каждой причине отдельной строкой (чтобы `compared=1` не читалось как полное покрытие).
5. WHEN сравниваются деньги THE сравнивать SHALL только строки **одной валюты**: рублёвый леджер сравнивается со строками, у которых `currency=RUB`; строка в USD без курса в самой записи сверки
   исключается как `currency-mismatch` (пересчёта по курсу в сверке нет). Метка `currency` — **её сегодня никто не производит**: её ставит процессор `transform/currency` коллектора по таблице
   провайдер → валюта; таблица **не пишется руками и не разбирается**: фрагмент конфигурации `ops/otel/currency.generated.yaml` порождает `scripts/otel-gen-currency.py` из
   `harness.domain.currency.PROVIDER_CURRENCY` (источник правды — Python-карта), коллектор запускается с двумя `--config` (основной и сгенерированный); актуальность проверяет `py -3 scripts/otel-gen-currency.py --check`
   (регенерация во временный файл и сравнение; расхождение — код 1; задача 2). Провайдер без записи → метка `currency` отсутствует → строка исключается как `currency-unknown` (на панели стоимости такой ряд показывается отдельным «валюта неизвестна»).
6. WHEN названо «счёт `money-truth`» THE источник SHALL быть таким: построчно — `harness-ledger.jsonl` через `harness/sources/ledger.py` (имя поля стоимости и валюты строки снимает задача 10 чтением
   `harness/sources/ledger.py` и `harness/domain/money.py`, в спеке оно не угадывается); по провайдерскому счёту и по суткам — `harness-account.jsonl` через `harness/sources/account.py` и
   карта провайдеров `PROVIDER_CURRENCY` (`harness/domain/currency.py`, реэкспорт в `harness/domain/money.py`); суточное подтверждённое значение — ключ `confirmedRub` (сегодня **31 631,67 ₽**; значение
   ориентир, записывается в отчёт, но не является утверждением: оно движется).
7. WHEN стоимость kiro-cli измеряется в credits THE она сравнивается только с `credits` в леджере; **это сравнение credits с credits, прочитанными из того же `messages.jsonl`, проверяет коннектор, а не истину**
   (независимого источника credits у нас нет): такие строки идут в отчёт отдельным счётчиком `connector_checked=N` и **не входят** в `compared` по деньгам (`excluded: no-independent-source`).
8. WHEN стоимость Hermes читается из `state.db` THE единица SHALL быть USD (столбцы `*_usd`); авторитетный столбец — `actual_cost_usd`
   при значениях `cost_status`/`cost_source`, подтверждающих факт, иначе `estimated_cost_usd` с пометкой `estimate`; точные значения enum
   снимаются в задаче 21 с `hermes_state_usage.py`, не угадываются. До PASS задачи 21 строки Hermes исключаются из сравнения (`not-proven`).
9. WHEN usage Hermes ведётся двумя путями (покадровый «delta» и накопительный «cumulative» путь шлюза) THE сессионный итог SHALL считаться так:
   delta-строки суммируются, cumulative-строки берутся последним значением и НИКОГДА не суммируются (иначе двойной счёт); режим берётся из самой строки/
   пути записи, а не выводится. Владеющий тест (задача 21): сессия со строками обоих режимов даёт итог, равный значению `state.db` по этому правилу.
10. WHEN выполняется `otel-accept.py --reconcile` THE код возврата SHALL быть: **0** — `compared ≥ 1` и `disagree = 0`; **1** — `disagree > 0` либо `compared = 0` (пустое сравнение не считается успехом);
    **2** — бэкенд или источник денег недоступен. Строка со связью `alone` в сравнении не участвует иначе, чем остальные: сверка идёт по **ключу сессии продьюсера**
    (`session_id`, для диспатча — `dispatches.session_id` из `orca-orch.json`), а не по связи в трейсе; нет ключа — `no-session-key`.

### Requirement 8: Приватность

#### Acceptance Criteria

1. WHEN включается телеметрия THE тексты промптов и ответов SHALL NOT экспортироваться: у плагина opencode
   не включается захват промптов; в Codex `[otel] log_user_prompt = false` ?3; в Claude Code переменные захвата промптов не заданы.
2. WHEN данные проходят коллектор THE процессоры редакции SHALL удалять ключи (регулярное выражение, якорное): `gen_ai.prompt`, `gen_ai.completion` (включая под-ключи `gen_ai.prompt.*`),
   `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, `input.value`, `output.value`, `content`, `text`, `message.content`, `langfuse.observation.input|output`
   — на **трёх** уровнях: атрибуты спана, **атрибуты событий спана** и атрибуты записей лога. Проверка (`otel-accept.py --scenario redaction`, задача 23): синтетический спан с событием, у которых есть эти ключи,
   отправляется в коллектор и в Tempo ни спан, ни событие их не содержат; плюс ни у одного реального спана `{ span.gen_ai.prompt != nil }` и остальные ключи → 0 результатов.
3. WHEN выбран самохостинг THE наружу SHALL NOT уходить ничего (проверка: `docker compose config` не содержит
   внешних экспортёров; исходящих OTLP-назначений в `otelcol.yaml` нет, кроме внутренних имён сервисов compose).
4. WHEN рассматривается хостинг (Grafana Cloud free OTLP — зафиксированная альтернатива) THE наружу ушли бы:
   `host.name`, `os.*`, пути репозиториев и worktree, `harness.task_key`, имена моделей, имена инструментов. Поэтому
   по умолчанию он не выбран (см. design D3); Langfuse в списке хостинга не рассматривается и не является зависимостью.
5. WHEN `filelog` читает файлы kiro-cli (если слой нужен, R3.7) THE поля `content`/`text` и аргументы SHALL удаляться тем же редактором
   до экспорта (проверка в задаче 8: в Prometheus нет серий с текстовыми метками тела сообщений, а сырой лог нигде не хранится).
6. WHEN `sqlquery` (или запасной читатель) читает `state.db` THE запрос SHALL выбирать только столбцы usage (`task`, `api_call_count`, `input_tokens`,
   `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `estimated_cost_usd`, `actual_cost_usd`, `cost_status`, `cost_source`), без истории сообщений
   и текстов (проверка: `rg -n -F 'SELECT *' ops/otel/ harness/` пусто, поиск не вакуумен: `ops/otel/` и `harness/` существуют и непусты).
7. WHEN Hermes экспортирует спаны THE его собственное усечение и редакция строк SHALL считаться дополнительной защитой, не заменяющей коллекторную.
8. WHEN kiro-процесс (CLI, IDE или оба — принадлежность устанавливает зонд A задачи 8, R3.7) по умолчанию экспортирует телеметрию на `https://telemetry.us-east-1.kiro.dev` THE это SHALL быть зафиксировано в `docs/otel-stack.md` как поведение вендора, о котором владелец
   знает; перенаправление на наш коллектор (если зонд задачи 8 его обнаружит) — осознанное решение, а не побочный эффект.

### Requirement 9: Заморозка истории и удаление (prove-then-delete)

#### Acceptance Criteria

1. WHEN удаляется любой файл нашего конвейера THE до этого `py -3 scripts/otel-accept.py --check-proof` SHALL вернуть 0 — это **первый шаг приёмки задач 11 (удаление UI-панелей), 16, 17 и 18**, не оценка прозой.
   Режим читает `docs/otel-proof.md` и возвращает 0 **только если** файл содержит строки точно такого вида:
   ```
   PROOF sha=<40 hex>
   PASS task6 <runtime> (nested|attribute) trace_id=<32 hex>        # минимум две строки с разными <runtime>, одна из них opencode
   PASS task10 compared=<N> disagree=0 since=<YYYY-MM-DD> until=<YYYY-MM-DD>     # N ≥ 1; окно фиксировано, чтобы сверку можно было повторить
   OWNER-DECISION min_runtimes=1 date=<YYYY-MM-DD> reason=<текст>   # необязательная строка, см. ниже
   ```
   Что задача 6 считает PASS: **два разных рантайма с доказанной связью `nested` или `attribute`** (opencode обязателен; второй — codex, а при `alone` у codex — claude-code по решению владельца).
   Результат `alone` записывается строкой `RESULT task6 <runtime> alone reason=<…>` и PASS **не** является: `--check-proof` возвращает 1, удаления стоят, владельцу — таблица. Единственный способ принять **один**
   рантайм — строка `OWNER-DECISION min_runtimes=1 date=… reason=…` (непустая причина, дата не позже сегодняшней) **и** наличие строки `PASS task6 opencode …`; без неё, либо если единственный PASS — не opencode,
   нужны два рантайма. **Режим проверяет содержимое, а не наличие** (строка, текст которой правдоподобен, но трейс не тот, должна давать код 1):
   (1) для **каждой** строки `PASS task6 <runtime> <link> trace_id=<id>` — запрос `GET /api/traces/<id>` в Tempo; в трейсе должен быть dispatch span (`gen_ai.operation.name = invoke_agent`) с `harness.runtime = <runtime>`
   (атрибут спана или ресурса) — синтетический или чужой `trace_id` его не содержит и даёт код 1; (2) для заявленной связи — предикат R4.4: `nested` — ≥ 1 LLM-спан с `parent_span_id` = `span_id` этого dispatch span;
   `attribute` — ≥ 1 спан, отличный от dispatch span, с resource-атрибутом `harness.dispatch_id` = `harness.dispatch_id` этого dispatch span; значение `harness.link_kind` **на самом dispatch span не сверяется**
   (в момент доказательства таблица `link-kinds.json` ещё пуста, и спан несёт `alone`); (3) для `PASS task10` — **текст не принимается на веру**: режим повторно выполняет
   `--reconcile --since <since> --until <until>` и требует `compared` и `disagree`, равные записанным (расхождение — код 1: доказательство устарело, задача 10 выполняется заново); (4) `git cat-file -e <sha>^{commit}` и
   `<sha>` — предок `HEAD`; печатает `proof sha=<sha> head=<sha>`; недоступность Tempo/Prometheus — код 2 (удаление при остановленном стеке не проходит). Нарушение порядка — дефект планирования.
2. WHEN `spans` замораживается THE `ingest` SHALL перестать писать `spans`, при этом таблица `sessions`
   (origin, привязка к диспатчу, `cost_rub`, перегрузка/overhead) SHALL по-прежнему писаться: от неё зависят
   `money-truth`, `overhead`, `harness-ledger`. Владеющий тест: проход ingest не меняет `SELECT count(*) FROM spans`.
3. WHEN выполняется удаление группы файлов THE доказательство SHALL быть машинным и невакуумным: (a) шаблоны — это **список альтернатив** в `ops/otel/deletion-patterns.json` (по одной альтернативе на запись,
   синтаксис Rust regex; `\|` в Rust regex — это литеральная «|», поэтому альтернативы **не** склеиваются через `\|` и таблицу из design нельзя копировать в командную строку: исполняет их харнесс). Файл лежит в `ops/otel/`,
   **вне** области поиска `S_repo`, чтобы шаблоны не находили сами себя; (b) явные границы поиска (scope) группы — те же в `--deletion-baseline` и `--deletion-proof`, а не «где-то в репозитории»: `docs/` и `.opencode/` в область кода
   не входят (там имена удаляемого законно встречаются в описаниях), а `~/.config/opencode` сканируется явно с исключениями `state/**`, `*.bak*`, `node_modules/**`, `secrets/**`; **исключения — данные в том же JSON** (`exclude_paths`:
   `scripts/otel_gates.py`, `scripts/otel-accept.py`, `scripts/otel-gen-currency.py`, `tests/test_otel_*.py`), а не спрятаны в коде: список исключений виден в ревью и печатается обоими режимами (альтернативы — простые слова
   `harness-spans`, `repair_spans`, `ingest_spans`, `run_live`, `SPOOL_FILE`, `EVENT_KINDS` — иначе находили бы сам харнесс, и `--deletion-proof` нельзя было бы довести до нуля, не ослабив гейт); (c) правило кода возврата `rg`:
   **0 = найдено (плохо), 1 = ничего не найдено (проходит), 2 = ошибка (проверка недоказана, это провал)**; (d) **базовая линия по каждой альтернативе**, снятая непосредственно перед удалением
   (`--deletion-baseline <группа>` → `docs/otel-baseline.md`: **отдельная секция на группу** `## group: <имя>` со своим `sha` и временем; запись одной группы **не перезаписывает** секции других — четыре группы идут в разные волны на
   разных `HEAD`): альтернатива с нулём совпадений до удаления помечается `vacuous` и доказательством не считается;
   если все альтернативы группы `vacuous` — код 1 (шаблон неверен, а не код чист); после удаления каждая не-`vacuous` альтернатива обязана дать 0 (`--deletion-proof <группа>` читает **только секцию своей группы**; нет секции или её `sha` не предок `HEAD` — код 1);
   (e) `Test-Path`-проверки «файл удалён» — часть той же группы; (f) команда самопроверки — `py -3 serve.py --selftest` (формы `-m harness selftest` не существует) и `py -3 tests/test_layering.py` зелёные.
4. WHEN удаляются читатели `spans` THE экраны денег/леджера/orca/evals SHALL остаться неизменны: харнесс
   `py -3 tests/test_state_parity.py` и `node tests/money-recon.test.mjs` зелёные до и после; перегенерация golden меняет **только** ключи `efficiency`/`agents`
   (`otel-accept.py --golden-diff`, код 1 при любом другом изменённом пути). База сравнения — **git-тег `pre-otel-delete`** (`git show pre-otel-delete:tests/fixtures/golden/state.json`), а не `HEAD`: после коммита регенерации `HEAD`
   равен файлу, и сравнение с ним всегда было бы пустым (режим всегда возвращал бы 0); параметр `--base <ref>` по умолчанию `pre-otel-delete`, отсутствие базы — код 2. Читатели этих ключей `/api/state`: `harness/views/efficiency.py`, `efficiency_matrix.py`, `agents.py` (производят),
   `harness/views/sections.py` `_SUMMARY` (объявляет); скрипты в `~/.config/opencode/scripts/` их не читают (проверено grep) — удаление ломает только собственные панели дашборда и клиентов, запрашивающих `?sections=`.
5. WHEN история описывается THE `docs/otel-stack.md` SHALL содержать раздел «История»: `spans` заморожены, откуда
   взяты, что читается ими (`bundle`/`triggers` аналитика читают замороженные строки; для новых сессий они молчат).
6. WHEN удаление необратимо THE до первого удаления (задача 24) SHALL быть: (a) git-тег `pre-otel-delete` на текущем `HEAD` репозитория (его наличие требует **только** `--require-tag` (а `--check-proof` тег не проверяет - иначе задача 24, ставящая тег, не могла бы начаться), то есть гейт удаления;
   `--deletion-baseline` тега не требует и работает до него); (b) копии `~/.config/opencode/plugins/harness-spans.js` и `~/.config/opencode/state/harness-spans.jsonl` в `~/.config/opencode/state/archive/otel-delete-<дата>/`
   с записанными SHA-256; (c) запись в `docs/otel-stack.md` «Архив»: владелец — `alex4`, срок удаления архива — **30 дней** от даты (`archive-expires=<YYYY-MM-DD>`); `otel-accept.py --check-proof` печатает `WARN archive-expired`,
   если срок прошёл, а архив на месте, и `WARN archive-stale`, если SHA-256 архивной копии спула не совпадает с живым спулом (плагин пишет в него до задачи 17); задача 17 **перед удалением заново копирует** спул и плагин в архив
   и записывает новые SHA-256.

### Requirement 10: Закрытие открытых задач

#### Acceptance Criteria

1. WHEN закрывается `realtime` 7 (клиентская половина) THE решение SHALL быть **«доработать»**, а не «удалить»:
   панель Evals — не агентская телеметрия и в Grafana не переезжает; обоснование записано в задаче 13/14.
   Два блокера ветки `rt-7b` (`518d079`): кадр `job` не несёт `output`; потерянный финальный кадр вешает панель — оба закрываются.
2. WHEN два подписчика SSE получают одно изменение THE каждый SHALL получить ровно одно уведомление (тест задачи 12).
3. WHEN сверяется закрывающая таблица THE каждая строка SHALL иметь исход:

| Источник | Что | Исход |
|---|---|---|
| `realtime` 7 (клиент) | панель Evals на `job`-кадрах | задачи 13–14 |
| `realtime` (дефект вне спеки) | SSE будит одного подписчика | задача 12 |
| `telemetry-plane` 20 (P2, отложено) | хуки claude/codex | **заменено**: встроенный OTel Claude Code (задача 7) и `[otel]` Codex (задача 3); закрыть чекбокс ссылкой на эту спеку |
| `telemetry-plane` 1–19 | схема v2, sessions, адаптеры, ingest, efficiency v2, агенты, drill-down, логи, bundle, аналитик | остаются; `sessions`/ingest-проход остаётся, `spans`-запись выключается (задача 15), UI-панели вынимаются (задача 11), читатели без потребителей удаляются (задача 18) |
| `spec-budget` 2–3, `live-sync` 2 | не телеметрия | **вне этой спеки**, не забыты, остаются открытыми в своих спеках |
| Архив удалённого (задача 24) | `state/archive/otel-delete-<дата>/` | владелец `alex4`, срок 30 дней, `archive-expires` в `docs/otel-stack.md` |

### Requirement 11: Дашборд (что теряем)

#### Acceptance Criteria

1. WHEN панели «Агенты», «Матрица эффективности», «Логи провайдера», «Сессия (drill-down)» заменяются ссылками THE
   они SHALL вести в Grafana: на закоммиченные дашборды (`ops/grafana/dashboards/*.json`, фильтры `var-session_id`, `var-task_key`, `var-runtime`) и в Explore по Tempo
   (TraceQL по `harness.dispatch_id`/`harness.task_key`); деньги/леджер/orca/evals SHALL остаться.
2. WHEN ссылки строятся THE базовый URL SHALL браться из конфигурации (`GRAFANA_BASE`, по умолчанию `http://127.0.0.1:3000`) в `harness/config.py`, а не
   зашиваться в JS; uid дашбордов — константы, лежащие в самих JSON (проверка: `rg -n -o '"uid":\s*"otel-[a-z-]+"' ops/grafana/dashboards` даёт 7 уникальных значений).
2a. WHEN число Hermes доступно только запасным путём (R1.5) THE дашборд SHALL показывать его с подписью «из state.db, не из Grafana», а Grafana-панели Hermes —
   «нет данных»; никакой попытки выдать число за единообразное.
3. WHEN эти панели удалены THE безвозвратно теряются (записано в `docs/otel-stack.md`, раздел «Что мы потеряли»):
   (a) KPI агентов по рубрике и матрица эффективности (`efficiency_v2`), считавшиеся из замороженных `spans` — для
   новых сессий их нет и не будет; (b) единый экран «деньги + трейс» на одной странице (теперь два окна); (c) классификация
   логов провайдера (`logclass`) в дашборде — остаётся только в бандле аналитика; (d) offline-режим: без Docker
   нет и деталей агентов (деньги — есть).
4. WHEN бэкенд недоступен THE дашборд SHALL оставаться пригодным: денежные экраны работают, блок ссылок показывает «трейсы недоступны»
   (проверка: остановить контейнеры, `GET /api/state` = 200).

### Requirement 12: Приёмочный харнесс

#### Acceptance Criteria

1. WHEN запускается `py -3 scripts/otel-accept.py --session <id|task_key> [--dispatch <id>] [--runtime <name>]` THE он SHALL читать
   HTTP API Prometheus (`/api/v1/query`) и Tempo (`/api/search`, `/api/traces/<id>`) и утверждать: токены по типам (если `full`), выражение Grafana-панели
   `tokens-by-type` при подстановке сессии, один трейс с двумя рантаймами (задача 6),
   стоимость (если есть), TTFT (если заявлен), длительность и успех tool-спанов, число ретраев, привязку (`link_kind`, R4.4),
   отсутствие `input/output`, отсутствие нулей в отсутствующих полях.
2. WHEN утверждение нарушено THE код возврата SHALL быть 1, и строка SHALL называть поле, рантайм и ожидаемый источник.
3. WHEN харнесс запускается без бэкенда THE код возврата SHALL быть 2 («бэкенд недоступен»), не 0.
4. WHEN добавляется рантайм THE харнесс SHALL читать его ожидание из зафиксированной матрицы (R3), без правки кода.
5. WHEN харнесс запускается THE он SHALL предоставлять режимы: `--session/--dispatch/--runtime`, `--panel <uid>` (через `POST /api/ds/query` Grafana с запросами из JSON панели; подставляются только
   переменные дашборда `session_id`/`task_key`/`runtime`/`model`, макросы `$__range`/`$__rate_interval` разворачивает сама Grafana), `--print-matrix`, `--reconcile`, `--check-proof`, `--require-tag`
   `--root-span` (один POST корневого спана задачи для доказательства, по тому же шаблону `ops/otel/dispatch-span.template.json`, что и Orca), `--claim nested|attribute|alone` (предикат R4.4 для **заявленной**, а не записанной в таблице связи — для
   задачи 6), `--deletion-baseline <группа>`, `--deletion-proof <группа>` (группы `ui`, `plugin`, `readers`, `live`), `--golden-diff [--base <ref>]`, `--scenario redaction`. Режимы доказательства (`--check-proof`,
   `--deletion-*`, `--golden-diff`, `--scenario redaction`) живут в `scripts/otel_gates.py` (задача 23), основной CLI — `scripts/otel-accept.py` (задача 5).
   **Режимов нет** (и не добавляются, это однострочники): проверка закрепления версий (R1.6), карта валют (R7.5, генератор `scripts/otel-gen-currency.py --check`), объёмы томов (R6.4), сценарий очереди (R6.2).
6. WHEN эмитируется dispatch span THE тело запроса SHALL порождаться **одним шаблоном данных** `ops/otel/dispatch-span.template.json` (подстановка именованных полей); `Send-DispatchSpan` в `orca-orch.ps1` и `--root-span` в
   `otel-accept.py` читают один и тот же файл, собственных копий формы тела нет (иначе две реализации разойдутся).

## Известные пробелы

Записанные долги: спека принимается **с ними**, они названы, чтобы не всплывать как сюрпризы. Раунд правок закрыт; пункт отсюда превращается в задачу только решением владельца.

| № | Пробел | Почему не закрыт сейчас | Что будет, если он сработает |
|---|---|---|---|
| G1 | Ни один из продьюсеров слоя 1 (opencode-плагин 2.1.0, Codex `[otel]`, Claude Code OTel, OTLP Hermes) не запускался на этой машине; все их ячейки матрицы — ожидания с пометкой `?N` | Доказывается только живым запуском (задачи 2, 3, 7, 20); спека не может его заменить | Fidelity в таблицах — нижняя оценка; ячейка может стать `—`, и поля пропадут, а не будут нулями |
| G2 | Коннектор `signaltometrics` — alpha; неизвестно, выразит ли он события Codex/Claude и поля `kiro` (D9) | Проверяется в задачах 3, 7, 8 на реальных событиях | Поле остаётся `—` «нет хранилища логов»; добавление Loki (пятый сервис) — решение владельца |
| G3 | Вероятный исход для usage Hermes — запасной путь (`DD:`): `sqlquery` не знает SQLite (README), формат `--usage-file` неизвестен | Решает задача 21 после чтения кода Hermes | Число Hermes видно только в нашем дашборде, не в Grafana; Grafana-плагин SQLite — вне лестницы, решение владельца |
| G4 | Владелец и поведение `~/.kiro/logs` (CLI, IDE или оба) и родной экспортёр kiro не установлены (R3.7); по умолчанию данные уходят на `kiro.dev` | Зонд A/B задач 8 и 9 | Fidelity kiro-cli остаётся `metadata`, IDE — `none`; вендорский экспорт продолжается (R8.8) |
| G5 | Точные имена серий Prometheus, меток (`provider`, `session_id`, `currency`), полей леджера и значений enum Hermes в спеке **не названы** (не угадываются) | Снимаются при установке (задачи 2, 3, 7, 10, 21) | Формы запросов в дашбордах — шаблоны до первых данных; первые панели правятся по фактическим именам |
| G6 | Свежесть (60 с / 90 с), допуски сверки (R7) и бюджет диска 20 ГБ — целевые числа, не измеренные на этой машине; Docker Desktop (vhdx WSL2) растёт вне именованных томов | Измеряются в задачах 6, 10 и процедурой объёмов (задача 1) | Допуски по правилу R7.3 не расширяются, расхождение — остановка владельцу; диск — решение владельца |
| G7 | Orca (`~/.config/opencode/scripts/orca-orch.ps1`) живёт вне этого репозитория и вне его diff-гейта; правка шаблона и инъекция env делаются там | Скрипт общий для всех проектов машины | Откат — `*.bak-before-otel`; при остановленном стеке dispatch span теряется (`lost-dispatch-span`, R5.3), очереди повторов нет сознательно |
| G8 | `link-kinds.json` описывает рантайм, а не его версию; R4.4 выполняется только когда запущен харнесс (расписания нет) | Расписание — отдельная работа | Обновление opencode/codex может молча сломать вложенность до следующего прогона `otel-accept.py --dispatch …` |
| G9 | `PASS task10` проверяется повторной сверкой по зафиксированному окну: запаздывающие строки леджера могут изменить `compared`/`disagree`, и доказательство «покраснеет» | Иной способ (хэш артефакта) оставлен на выбор исполнителя задачи 23 | Задача 10 выполняется заново, удаления стоят до зелёного `--check-proof` |
| G10 | Ограничение размера модуля 400 строк (`tests/test_module_budget.py`) покрывает `harness/`, а не `scripts/`; `otel_gates.py` может вырасти | Не вводилось новое правило | При росте исполнитель делит модуль; решение не регламентировано |
| G11 | Названия ключей `/api/state` (`efficiency`, `agents`) и состав golden-файла взяты из `views/sections.py`, структура golden не читалась | Задача 18 читает фактический файл | `--golden-diff` может потребовать уточнить, что считать «путём» ключа |
| G12 | UI-задачи 11 и 14: в репозитории нет `.kiro/agents/dispatch.json`; требование скиллов `animate`/`impeccable` взято из общего правила конвейера | Маппинг не создавался | При появлении маппинга действует он |
| G14 | После снятия альтернативы `harness-spans` из группы `live` ни одна группа не проверяет, что литерал не остался в `S_repo`; закрывается однострочником `rg -n harness-spans` в приёмке задачи 19 (она идёт после 16 и 17). |
| G13 | Полный текст неблокирующих замечаний гейта второго раунда архитектору был доступен обрезанным; перечисленное здесь — то, что известно | Остальное нельзя ни подтвердить, ни закрыть | Пункты, не вошедшие в эту таблицу, должны быть переданы владельцем отдельным списком; они не блокируют утверждение |
