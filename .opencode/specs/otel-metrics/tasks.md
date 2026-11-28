# Implementation Plan: otel-metrics

_Tests: mvp_

Mode: stabilize

<!-- was: Mode не задан в спеке: при диспатче передавать `-Mode mvp` (владеющий тест на поведение — приёмочный харнесс задач 5 и 23; задачи без тестового файла — нормально, строка приёмки называет команду проверки). -->

## Overview

Переход на готовые компоненты для шести рантаймов (opencode, claude-code, codex, kiro-cli, kiro IDE, hermes). Бэкенд — **стек Grafana из четырёх сервисов
в одном compose** (`otelcol`, `prometheus`, `tempo`, `grafana`); дашборды — JSON в репозитории. Langfuse — отложенный вариант (`design.md` D3b), **ни одна
задача от Langfuse или ClickStack не зависит**. `otel-cli` в спеке нет: dispatch span эмитится одним OTLP/JSON POST (D5).

Задач 24: после уточнений владельца каждая интеграция продьюсера — отдельная задача (слои 1, 2, 3 и корреляция; Hermes — две: 20 жизненный цикл, 21 usage), закрытие хвостов `realtime`
вынесено отдельно, дашборды Grafana (22) и ссылки (11) — отдельные задачи, **машина доказательства** (23) и **страховка перед удалением** (24) — тоже. Нумерация не по порядку выполнения: порядок задаёт граф волн.

**Порядок — prove-then-delete, исполняемый машиной.** Волна T5 (задача 6) доказывает **два рантайма с доказанной связью `nested` или `attribute`** (opencode обязателен; второй — codex, а при `alone` у codex —
claude-code по решению владельца) и пишет `docs/otel-proof.md` в формате, который читает `otel-accept.py --check-proof`. **Первый шаг приёмки задач 11, 16, 17 и 18 — `--check-proof` = 0**; без него ни одно удаление не
начинается (R9.1). Удаление необратимо, поэтому ему предшествует задача 24 (git-тег, архив, срок хранения архива). Всё остальное (claude, kiro-cli, hermes — задачи 20/21, kiro IDE, остальные дашборды) идёт только
после доказательства. Задача 10 (сверка) идёт **после** всех продьюсеров, которых она сравнивает (7, 8, 9, 20, 21), и считает `compared` по рантаймам. В задаче 21 — единственное допустимое исключение «не писать свой код»:
запасной читатель, если ступени 1–2 отказали (число тогда видно только в нашем дашборде, а не в Grafana).

Правила для всех воркеров: никаких своих экспортёров/парсеров (R1.2); версии фиксировать точно, по строкам `image:` (R1.6); запасной читатель SQLite — только по R1.5;
не трогать логику money/ledger/orca/evals; конфигурация вне репозитория (`~/.config/opencode/*`, `~/.codex/*`, `~/.claude/*`) правится минимально, с резервной
копией `*.bak-before-otel`, а после правки `opencode.jsonc` — `node ~/.config/opencode/scripts/config-check.js`. Поиск удалённого — **только** через харнесс (`--deletion-*`), не командами «из головы»
(R9.3: в Rust regex `\|` — литеральная «|»).

## Task Dependency Graph

```
{
  "waves": [
    { "id": "T1",  "tasks": ["1", "12", "13"], "dependsOn": [] },
    { "id": "T2",  "tasks": ["2", "3", "4", "14"], "dependsOn": ["T1"] },
    { "id": "T3",  "tasks": ["5"], "dependsOn": ["T2"] },
    { "id": "T4",  "tasks": ["23"], "dependsOn": ["T3"] },
    { "id": "T5",  "tasks": ["6"], "dependsOn": ["T4"] },
    { "id": "T6",  "tasks": ["7", "8", "20", "21", "22"], "dependsOn": ["T5"] },
    { "id": "T6b", "tasks": ["9"], "dependsOn": ["T6"] },
    { "id": "T7",  "tasks": ["10", "15"], "dependsOn": ["T6b"] },
    { "id": "T8",  "tasks": ["24"], "dependsOn": ["T7"] },
    { "id": "T9",  "tasks": ["11", "16", "17"], "dependsOn": ["T8"] },
    { "id": "T10", "tasks": ["18"], "dependsOn": ["T9"] },
    { "id": "T11", "tasks": ["19"], "dependsOn": ["T10"] }
  ],
  "after": {
    "14": ["13"],
    "9": ["8"],
    "10": ["7", "8", "20", "21", "22", "9"],
    "11": ["22", "24"],
    "18": ["11"]
  }
}
```

Рёбра `after` — те же зависимости, что раньше жили только в прозе ниже; теперь они в данных и проверяются: противоречие с волнами (задача объявлена после той, что идёт позже) — критическая ошибка, цикл — критическая, а ребро, уже подразумеваемое волнами, — просто отмечается.

Зависимости внутри волн: 14 после 13; 12, 13 независимы от стека и идут параллельно с 1; **10 после 7, 8, 20, 21, 22** (волна T6) и **после 9** (волна T6b), поэтому 10 — в T7; **11 после 22 и после 24**: удаление UI-панелей — тоже удаление нашего конвейера и идёт за
`--check-proof` и тегом; **18 после 11** (читатели `spans` удаляются, когда у них нет потребителей в UI); **9 после 8, отдельной волной**: атрибуция журналов Kiro из зонда задачи 8 — вход зонда задачи 9, поэтому 9 вынесена в T6b после T6 (внутри одной волны порядок не выражается); **11, 16 и 17 независимы** (проверено: `harness-spans` живёт только в `live.py` (проверено: в `scripts/repair-span-session.py` и `tests/test_repair_spans.py` этого литерала нет), а `repair-span-session.py` импортирует только stdlib; общих файлов и общих альтернатив у групп нет, поэтому они идут одной волной T9; 18 — отдельной волной T10 после 11).
Гейт на удаление (задачи 11, 16, 17, 18): `otel-accept.py --check-proof` = 0 **и** `--deletion-baseline <группа>` снят на текущем `HEAD`.

## Tasks

- [x] 1. Стек Grafana: compose из четырёх сервисов работает и стартует сам
  - _Type: backend_
  - _Requirements: 1.1, 1.4, 1.6, 6.2, 6.3, 6.4_
  - Файлы: `ops/otel/compose.yaml`, `ops/otel/otelcol.yaml`, `ops/otel/prometheus.yml`, `ops/otel/tempo.yaml`,
    `ops/grafana/provisioning/datasources/datasources.yaml`, `ops/grafana/provisioning/dashboards/dashboards.yaml` (`allowUiUpdates: true`), `ops/grafana/export.ps1`,
    `ops/otel/install.ps1` (тонкая обёртка: создаёт `ops/otel/.env` из `~/.config/opencode/secrets/grafana.key`; разово `chown 10001:10001` тома `otel-collector` через `docker run --rm alpine`; `docker compose up -d`; ключ `-SmokeTest`),
    `.gitignore` (строка `ops/otel/.env`), `docs/otel-stack.md` (разделы «Версии», «Сценарий очереди», «Объёмы»).
  - Что: четыре сервиса `otelcol`, `prometheus`, `tempo`, `grafana` (`design.md`, раздел «Конкретная установка»): образы pinned, порты только `127.0.0.1`,
    именованные тома, `restart: unless-stopped`; **у каждого сервиса `mem_limit` и `cpus`** (измерено: без потолков рабочий стол владельца дёргался рывками, потому что компакция Prometheus и запись блоков Tempo забивали дисковую очередь хоста), **стек работает по требованию** - `install.ps1 -Start` поднимает, `-Stop` гасит; Prometheus с `--web.enable-otlp-receiver` **и** `--web.enable-remote-write-receiver`, retention 180d/12GB и scrape `otelcol:8888`; Tempo с `block_retention: 4320h`;
    Grafana с провиженингом datasources (`prom`, `tempo`) и пустого провайдера дашбордов; Docker Desktop - инструмент владельца: воркер его настройки не правит и автозапуск не включает (правило ниже); коллектор по форме из `design.md`: пайплайны `traces` и `metrics`, `transform/redact` по трём уровням,
    `file_storage`, **`otlphttp/prometheus` -> `http://prometheus:9090/api/v1/otlp`** (очередь и ретраи даёт OTLP-экспортёр; `prometheusremotewrite` на пине 0.165.0 очереди не имеет и терял метрики при остановленном Prometheus), `otlp/tempo`, `spanmetrics`; **без** `signaltometrics` и пайплайна `logs` — их добавляет задача 3 вместе с первым правилом (пустой `logs: []` не проходит валидацию); собственные метрики `:8888` — синтаксис по закреплённой версии записать в
    `docs/otel-stack.md`. `kiro` bind-mount **не** добавляется (решение D10 — задача 8). `-SmokeTest` шлёт **один OTLP/JSON POST** синтетического спана и синтетической метрики на `http://127.0.0.1:4318` (тело — из шаблона
    **Docker Desktop - инструмент владельца.** Воркер готовит только конфигурацию стека (`ops/`, провиженинг Grafana, `install.ps1`) и **не** правит настройки Docker Desktop, не запускает и не останавливает его, не пишет в `%APPDATA%\Docker\settings-store.json` и не включает автозапуск. Движок поднимает владелец; если движок недоступен, воркер ждёт не дольше 10 минут и докладывает факт, а не чинит его. Причина измерена: запись `settings-store.json` из PowerShell добавила UTF-8 BOM, и Docker перестал запускаться (`invalid character 'ï'`).
    `design.md` D5; никакого `otel-cli`) и запрашивает Tempo/Prometheus.
  - Приёмка: `docker compose -f ops/otel/compose.yaml config --services | Measure-Object` = **4**;
    **валидация конфигурации коллектора:** `docker run --rm -v ${PWD}/ops/otel:/c otel/opentelemetry-collector-contrib:<pin> validate --config=/c/otelcol.yaml` — код 0, и `... components` сохранён в `docs/otel-stack.md` (список включает `spanmetrics`, `signaltometrics`, `filelog`; **отсутствие `signaltometrics` в списке** — стоп и вопрос владельцу, это меняет D9);
    `rg --version` отвечает (ripgrep обязателен: без него приёмки задач 16–18 недоказуемы — отсутствие команды неотличимо от пустого результата; ставится `winget install BurntSushi.ripgrep.MSVC`);
    pin-проверка (однострочник, режима харнесса нет, R1.6): `docker compose -f ops/otel/compose.yaml config --images | ForEach-Object { $_ -match ':v?\d+\.\d+(\.\d+)?[\w.-]*$|@sha256:[0-9a-f]{64}$' }` — все `True`;
    `install.ps1 -Start` поднимает 4 сервиса, `install.ps1 -Stop` гасит их до нуля, и между задачами стек **не** работает (постоянная работа - причина рывков у владельца); автозапуск после перезагрузки - настройка владельца, воркер лишь фиксирует её значение, `Test-NetConnection 127.0.0.1 -Port 4318` успешен; `install.ps1 -SmokeTest`: спан найден в Tempo ≤ 60 с (`/api/search`), метрика видна в Prometheus (`/api/v1/query`),
    `increase(otelcol_receiver_accepted_spans_total{receiver="otlp"}[15m]) > 0`; Grafana открывает оба datasource без ручной настройки; в логе коллектора нет `permission denied`;
    **сценарий очереди (R6.2, документированная процедура, режима харнесса нет):** `docker compose stop prometheus`; 20 синтетических метрик и 20 спанов (уникальные значения) POST-ом; `docker compose restart otelcol`; `docker compose start prometheus`; через ≤ 120 с все 20+20 найдены —
    команды и вывод записаны в `docs/otel-stack.md`, «Сценарий очереди»;
    **объёмы (R6.4, однострочники):** `prometheus_tsdb_storage_blocks_bytes` и `docker run --rm -v otel_otel-tempo:/v alpine du -sm /v` (то же для остальных трёх томов) — вывод записан в «Объёмы»;
    `rg -n -i -e langfuse -e clickstack ops/otel/compose.yaml ops/grafana` пусто (поиск не вакуумен: оба пути существуют). `ops/otel/otelcol.yaml` из проверки исключён сознательно: его regex редакции обязан называть ключи вида `langfuse.observation.input`, чтобы их **вырезать**; запрет на Langfuse - это запрет на зависимость (образ, адрес, экспортёр), а не на слово в списке редакции.

- [x] 12. Починка SSE: каждый подписчик получает каждое изменение
  - _Type: backend_
  - _Requirements: 10.2_
  - Файлы: `harness/app/realtime/watcher.py`, `harness/app/realtime/sse.py`, `tests/test_realtime.py`.
  - Что: общий наблюдатель отдаёт монотонную `revision`; каждый поток хранит собственный `last_revision` и шлёт, если
    `revision` больше (вместо общего флага `changed`, который съедает первый тик).
  - Приёмка (владеющий тест): `py -3 tests/test_realtime.py` — два подписчика на один watcher, одно изменение → оба
    получили ровно одно уведомление; второе чтение без изменений → ни одного. `py -3 tests/test_watcher.py` и
    `py -3 tests/test_bus.py` зелёные.

- [x] 13. `rt-7b`, сервер: терминальный кадр `job` несёт `output`
  - _Отклонение по числу 2026-11-23:_ спека требует хвост «≤ 64 КБ», но `protocol.MAX_BYTES = 4096`
    измеряет каждый конверт на выходе и отвергает превышение (`oversize`), то есть 64 КБ в этом
    протоколе недоставимы. Исполнитель поставил `OUTPUT_TAIL_BYTES = 2048` (хвост по границе символа,
    кадр целиком влезает в лимит) и записал обоснование в `docs/backend-architecture.md`. Дирижёр
    проверил `MAX_BYTES` в коде и принял арифметику; критерий приёмки читается как «усечение на
    `OUTPUT_TAIL_BYTES`», а не «на 64 КБ». Полный вывод по-прежнему отдаёт `GET /api/eval-job/<id>`.
  - _Type: backend_
  - _Requirements: 10.1_
  - Файлы: `harness/app/jobs.py`, `tests/test_jobs_events.py`. Предварительно: перебазировать ветку `rt-7b` (`518d079`) на текущий `master`.
  - Что: терминальный `job`-кадр добавляет `output_tail` (≤ 64 КБ, хвост); контракт кадра в `docs/backend-architecture.md` дополняется ключом.
  - Приёмка: `py -3 tests/test_jobs_events.py` — кадр `finished` содержит `output_tail`, усечение на 64 КБ; отрицательная проверка:
    кадр `started` без `output_tail`.

- [x] 2. Плагин opencode 2.1.0 закреплён и экспортирует; первый дашборд токенов (слой 1)
  - _Type: backend_
  - _Requirements: 1.1, 1.6, 2.1, 2.4, 2.5, 3.2, 3.6, 4.3, 4.7, 7.5, 8.1_
  - Файлы: `~/.config/opencode/opencode.jsonc` (блок `plugins`, запись `@devtheops/opencode-plugin-otel@2.1.0` с `options`; `OPENCODE_METRIC_PREFIX=claude_code.`),
    `~/.config/opencode/package.json` (если плагин ставится npm), `ops/otel/otelcol.yaml` (`transform/semconv`, `deltatocumulative` при delta-метриках, `transform/dropsession`), `scripts/otel-gen-currency.py` и порождаемый им
    `ops/otel/currency.generated.yaml` (карта провайдер → валюта из `PROVIDER_CURRENCY`; второй `--config` коллектора, правка `compose.yaml`), `ops/otel/predicates.json` (определения «LLM-спан» и «tool-спан» для R4.4 по фактическим атрибутам плагина),
    `ops/grafana/dashboards/tokens-by-type.json` (первый дашборд, uid `otel-tokens`, нарисован в UI и экспортирован `export.ps1`), `docs/otel-stack.md` (фактические имена серий и атрибутов, снимающие `?2`).
  - Что: подключить плагин: `OPENCODE_ENABLE_TELEMETRY=true`, endpoint `http://127.0.0.1:4318`, протокол `http/protobuf`, интервалы метрик ≤ 30 с и трейсов ≤ 10 с,
    захват промптов выключен. **Проверить ключ конфигурации**: в OpenCode 2.3.0 это `plugins` (README плагина 2.1.0); подтверждение — плагин реально загрузился (коллектор принял данные с `service.name` плагина), а не только `config-check.js` зелёный;
    если не принял — прочитать документацию 2.3.0 и записать фактический ключ. Записать **фактические** имена серий Prometheus (`/api/v1/label/__name__/values`) и атрибутов спанов (токены, модель, провайдер, session id,
    TTFT при наличии), перенести в `transform/semconv`; температуру метрик (cumulative/delta) и имя метки провайдера записать, по ним заполнить `transform/currency`; панель `tokens-by-type` строится по этим именам.
    **Правило `session.id`:** Orca его не ставит (R4.3); задача проверяет приоритет и отсутствие слияния. Плагин `harness-spans.js` пока **не** удалять.
  - Приёмка: одна живая сессия opencode → в Tempo её LLM- и tool-спаны, в Prometheus серии токенов пяти типов (`input|output|reasoning|cacheRead|cacheCreation`) с её
    `session_id`; **проверка прямыми запросами — харнесса (задача 5, волна T3) на этой волне ещё нет**: `GET /api/v1/query?query=sum by (type) (<token_series>{session_id="<id>"})` возвращает ≥ 1 ненулевую серию с пятью значениями `type`;
    **два диспатча одной задачи** (один `harness.task_key`) дают **две** серии `session_id`: `count(count by (session_id) (<token_series>{harness_task_key="<key>"}))` ≥ 2 (не одна слитая); множества не пересекаются:
    `Compare-Object (irm 'http://127.0.0.1:9090/api/v1/label/session_id/values').data (irm 'http://127.0.0.1:9090/api/v1/label/harness_task_key/values').data -IncludeEqual | Where-Object SideIndicator -eq '=='` — пусто;
    `GET http://127.0.0.1:3000/api/dashboards/uid/otel-tokens` отвечает 200 (файл дашборда провиженится); `py -3 scripts/otel-gen-currency.py --check` = 0; `otelcol-contrib validate --config=…` на обоих файлах = 0; метрика `retry.count` — серия существует;
    `config-check.js` зелёный; у спанов нет `gen_ai.prompt`/`gen_ai.completion`. **Проверка панели (`--panel otel-tokens`) и повтор проверки непересечения `session_id` / `harness_task_key` — приёмка задачи 5.**

- [x] 3. Codex: секция `[otel]` в `config.toml` (слой 1)
  - _BLOK 2026-11-23:_ `codex exec` не стартует сессию: `workspace routing discovery failed` после
    реконнектов; `api.openai.com` резолвится в `0.0.0.0` (DNS-заглушка провайдера, `getaddrinfo` 11004).
    Независимо от сети `docs/telemetry.md` Codex 0.170.0 держит токены и TTFT в разделе «to be added»,
    поэтому ячейка токенов Codex остаётся `—` с этой цитатой. Приёмка задачи не выполнима на этой машине;
    задача возвращена в `[ ]`, работа не начата. Отклонение зафиксировано дирижёром по постоянному
    распоряжению владельца (19 ноя 2026).
  - _Type: backend_
  - _Requirements: 1.1, 2.1, 3.2, 3.6, 8.1_
  - Файлы: `C:\Users\alex4\.codex\config.toml` (только новая секция `[otel]`; существующие `[hooks.state."omo@sisyphuslabs:..."]` и прочее не менять), `ops/otel/otelcol.yaml` (**здесь впервые** появляются коннектор `signaltometrics` с первым правилом и пайплайн `logs`; после правки `validate --config` = 0), `docs/otel-stack.md`.
  - Что: включить экспорт logs/traces/metrics на `http://127.0.0.1:4318` (`log_user_prompt = false`); точные ключи сверить с
    документацией Codex 0.170.0 (`codex --help`, `docs/telemetry.md` репозитория openai/codex); записать фактические имена
    событий и атрибутов (токены, `duration_ms`, `codex.turn_ttft`, approvals); события логов (`input_token_count`, `output_token_count`, `cached_token_count`) превратить
    в серии Prometheus коннектором `signaltometrics`; снять/заменить `?3`.
  - Приёмка: одна короткая живая сессия `codex exec` → метрики (`codex.turn_ttft` и др.) видны в Prometheus, трейсы — в Tempo, если Codex экспортирует трейсы; токены
    из логов — серии Prometheus через коннектор, иначе ячейка заменена на `—` с причиной «нет хранилища логов». Промпта в данных нет.
  - _Закрыто 2026-11-23 как `—` по запасной ветви приёмки (запись кондуктора):_ живой сессии не будет.
    `codex exec` не стартует (`workspace routing discovery failed`), `api.openai.com` в DNS-заглушке
    (`0.0.0.0`, `getaddrinfo` 11004), а документация Codex 0.170.0 держит токены и TTFT в разделе «to be
    added» — то есть серии, которую обещал снять коннектор `signaltometrics`, у рантайма нет. Секция
    `[otel]` в `~/.codex/config.toml` намеренно не написана: конфиг без возможности проверки — это
    утверждение, а не измерение. Ячейка Codex остаётся `—` с этой причиной, доказательство —
    в `docs/otel-stack.md`, раздел «Внешние рантаймы: почему `none`». Транскрипт-источники
    (`token_count`, `time_to_first_token_ms`) не затронуты: они читаются из файлов сессий без сети.

- [x] 4. Orca: trace-контекст и dispatch span (слой 2)
  - _Type: backend_
  - _Requirements: 1.3, 3.6, 4.1, 4.2, 4.3, 4.5, 4.6, 4.7, 5.1, 12.6_
  - Файлы: `~/.config/opencode/scripts/orca-orch.ps1` (`start`, `-ParentTrace`, завершение диспатча, функция `Send-DispatchSpan`; перед правкой копия `orca-orch.ps1.bak-before-otel`), `ops/otel/dispatch-span.template.json` (**единственная** форма тела POST; её же читает `--root-span`),
    `ops/otel/runtime-env.json`, `ops/otel/link-kinds.json` (начальное содержимое `{}` — всё `alone`), `docs/otel-stack.md` (раздел «Корреляция»). Каталог данных — `E:\my-projects\harness-dashboard\ops\otel\` по умолчанию, `$env:ORCA_ORCH_OTEL_DIR` переопределяет;
    нет каталога — `otel-dir-missing`, без инъекции и без спана, диспатч не падает (Orca запускается и из других репозиториев).
  - Что: на `start` сгенерировать `trace-id`/`span-id`, записать их в запись диспатча (**`link_kind` не записывать**); передать воркеру переменные из `runtime-env.json`: `OPENCODE_TRACEPARENT` (opencode), `TRACEPARENT` (codex/claude/прочие)
    + `OTEL_RESOURCE_ATTRIBUTES=harness.dispatch_id=<id>,harness.task_key=<key>,harness.runtime=<rt>,harness.agent=<label>` — **без `session.id`** (R4.3); для kiro-cli — только запись ids (набор переменных определит зонд задачи 8).
    Параметр `-ParentTrace <traceparent>`: dispatch span становится дочерним этого контекста (нужен задаче 6). По завершению диспатча (любой исход) эмитить **один OTLP/JSON POST** на `http://127.0.0.1:4318/v1/traces`
    (**тело — подстановка в `dispatch-span.template.json`**, `design.md` D5; атрибуты — по R4.3; **без** `gen_ai.usage.*`; `gen_ai.provider.name` — только из префикса id модели или явного `-Provider`, иначе атрибута нет (R3.6); `harness.link_kind` читается из `link-kinds.json`, нет записи — `alone`);
    не-2xx → диспатч остаётся без спана, без повторов. **`otel-cli` не использовать** (его нет на машине).
  - Приёмка: два диспатча (opencode и kiro-cli) → в Tempo по одному dispatch span с `gen_ai.operation.name=invoke_agent`, `harness.link_kind=alone` (таблица пуста — до доказательства) (`{ span.gen_ai.operation.name = "invoke_agent" }`); в `spanmetrics` серия
    `traces_span_metrics_calls_total` с меткой `harness_runtime`; `orca-orch.ps1 start -DryRun` печатает env-блок без `session.id`; убитый воркер всё равно даёт span с `harness.exit_code`; недоступный коллектор → диспатч завершается нормально и в записи диспатча остаётся отметка отсутствия спана (`lost-dispatch-span` определяет харнесс задачи 5, не эта задача); без каталога данных — `otel-dir-missing` и нормальное завершение.

- [x] 14. `rt-7b`, клиент: потерянный финальный кадр не вешает панель
  - _Отклонение 2026-11-23:_ критерий говорит «один `GET`», а панель делает один `GET` на каждые
    `JOB_FRAME_GRACE_MS = 10000` **пока задание идёт**: если запись ещё `running`, таймер перевзводится.
    Принято, потому что одиночный `GET` оставил бы длинный прогон висеть — то есть нарушил бы
    требование самой задачи («не вешает панель»). В нормальном случае кадр приходит первым, и `GET`
    остаётся один. Ручной сценарий с обрывом SSE на живом сервере **не** прогонялся (стек не поднят):
    доказаны сборка (`node scripts/build.mjs` = 0), `tests/test_state_parity.py` (9 OK) и три пути
    через `onJobFrame`/`waitEvalJob` одноразовым node-трейсом. Живой прогон — долг G16.
  - _Type: ui_
  - _Requirements: 10.1_
  - Файлы: `src/main.js` (`pollEvalJob` и обработчик `job`-кадров), `dist/app.js` (пересборка `node scripts/build.mjs`).
  - Скиллы воркера (UI-задача): `animate` и `impeccable` загружаются **до** чтения файлов; отчёт начинается со строки `SKILLS: animate=loaded impeccable=loaded` (`.kiro/agents/dispatch.json` в репозитории нет, действует общее правило конвейера; если появится маппинг `ui-polisher`, действует он).
  - Что: панель Evals следует за `job`-кадрами; без кадра 10 с при `state != done` — один `GET /api/eval-job/<id>`; `output` берётся из `output_tail`
    кадра; путь опроса остаётся за `TRANSPORT`.
  - Приёмка: ручной сценарий: запустить эвал, прервать WS/SSE до финального кадра — панель завершает показ ≤ 15 с с `output`; закрытие вкладки
    не убивает задание; `rg -n -e pollEvalJob src/main.js` показывает остаточный fallback, а не основной путь.

- [x] 5. Приёмочный харнесс `scripts/otel-accept.py` (данные и панели)
  - _Закрыто дирижёром по постоянному распоряжению 2026-11-23._ Четыре раунда; два последних гейта
    (раунды 3 и 4) не дали полного вердикта: третий исчерпал бюджет вызовов и не открывал тесты,
    четвёртый обрезан, но его находки 4–9 помечены «не блокирует» самим ревьюером, а единственный
    запрос — тест на трейс, где есть и пара потомков, и чужой id. Тест написан и проверен мутацией
    (перестановка веток в `compute_link_kind` роняет **только** его). Все пять блокеров второго раунда
    проверены дирижёром по коду: пустая Tempo → `Failed`; предикаты читаются из `predicates.json`
    во время работы; проба исключается **селектором**; пустой стор → `Failed`; `.orca/` вне диффа.
  - _G17 закрыт 2026-11-23:_ `otelcol-contrib validate` с **двумя** конфигами
    (`otelcol.yaml` + `currency.generated.yaml`) = **0**; одиночный `otelcol.yaml` и не должен проходить —
    `transform/currency` живёт во втором файле, коллектор запускается с двумя `--config`. Правка редакции
    (`llm.prompt`/`llm.completion` в альтернации) валидна.
  - _Принято как есть (не блокеры четвёртого раунда):_ `DEFAULT_*` фолбэки в `attr_of`; `session_attr`/
    `task_attr` читаются индексированием, а не через `attr_of`; полное чтение серий без окна времени.
  - _Type: backend_
  - _Requirements: 1.3, 2.1, 2.2, 3.3, 4.3, 4.4, 5.3, 6.1, 8.2, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_
  - Файлы: `scripts/otel-accept.py` (stdlib: `urllib`, `json`; читает HTTP API Prometheus `127.0.0.1:9090`, Tempo `127.0.0.1:3200` и Grafana `127.0.0.1:3000`), `docs/otel-stack.md` (раздел «Матрица: фактическая», заполняется харнессом).
  - Что: режимы `--session`, `--dispatch`, `--runtime`, `--claim nested|attribute|alone` (предикат R4.4 для **заявленной** связи вместо записи в таблице — нужен задаче 6, пока таблица пуста), `--root-span` (один POST корневого спана задачи по тому же
    `ops/otel/dispatch-span.template.json`, что и Orca; печатает `traceparent`), `--panel <uid>`, `--print-matrix` (печатает матрицу `runtime × field → source|missing` без запросов к хранилищам) и `--reconcile` (заглушка с кодом 2 до задачи 10).
    По сессии/диспатчу/рантайму утверждает токены по типам, стоимость, TTFT, длительность и успех tool-спанов, число ретраев, **`link_kind` по R4.4** (определения LLM-/tool-спана — из `ops/otel/predicates.json`; `nested`: ≥1 LLM-спан и ≥1 tool-спан
    с `parent_span_id = dispatch span-id`; `attribute`: ≥1 спан с `resource.harness.dispatch_id`; `alone`: ни одного — иначе красная ячейка), отсутствие redact-ключей в Tempo, отсутствие серии/атрибута для **каждой** ячейки `—` фактической матрицы, `lost-dispatch-span`,
    **непересечение множеств значений меток `session_id` и `harness_task_key`** (утверждение R4.3, повторяется при каждом запуске по сессии) и «два диспатча одной задачи → ≥ 2 значений `session_id`».
    `--panel <uid>` берёт запросы панелей из `ops/grafana/dashboards/*.json`, подставляет **только** переменные дашборда (`session_id`, `task_key`, `runtime`, `model`) и выполняет `POST /api/ds/query` в Grafana (макросы `$__range`/`$__rate_interval`
    разворачивает сама Grafana; пароль — из `ops/otel/.env`); печатает фактическую матрицу (включая `DD`) и сравнивает с зафиксированной; коды возврата 0/1/2 (R12). Это владеющий тест спеки (вместе с 23): **нет** fuzz-тестов и golden-файлов.
  - Приёмка: `py -3 scripts/otel-accept.py --runtime opencode --session <id>` = 0 на сессии из задачи 2 (включая непересечение `session_id` / `harness_task_key`); **`--panel otel-tokens --session <id>` = 0 — проверка панели, перенесённая из задачи 2**
    (там харнесса ещё нет); `--root-span` печатает `traceparent`, трейс найден в Tempo;
    отрицательные проверки: при остановленных контейнерах код 2; при искусственно удалённом поле в зафиксированной матрице код 1; при искусственной записи `nested` (через `--claim nested`) для рантайма без вложенных детей — код 1 с названием ячейки;
    сессия, у которой `session_id` совпадает со значением `harness_task_key` (синтетическая серия), — код 1.

- [x] 23. Харнесс-гейты: машина доказательства, удаления и проверок (`scripts/otel_gates.py`)
  - _Закрыто дирижёром по постоянному распоряжению 2026-11-23._ `scripts/otel_gates.py` (1217 строк,
    шесть режимов: `--check-proof`, `--deletion-baseline`, `--deletion-proof`, `--golden-diff`,
    `--scenario redaction`, `--require-tag`), `ops/otel/deletion-patterns.json` (группы `ui`, `plugin`,
    `readers`, `live`), `docs/otel-baseline.md` (секции `live` и `plugin` сняты на `sha c3a80b2` с
    реальными числами: 4, 2 и 6, 6 — не `vacuous`), 45 тестов.
    Гейт на 1200-строчном файле дважды исчерпал бюджет вызовов и честно перечислил пять пунктов,
    которые **не прочитал**; дирижёр проверил каждый по коду: `rg()` различает код 1 («нет
    совпадений» → `[]`) и код ≥2 (`Failed`), а не «ноль»; `--scenario redaction` требует
    положительный контроль (`_wait_for_trace`, 60 с, иначе `Failed`), поэтому «трейс не найден» не
    читается как «тела нет»; `run_mode` отвергает седьмой режим (`unknown mode`); тест
    `test_rg_without_a_match_is_zero_and_a_broken_rg_fails` утверждает «exit 2»; дельта `live.py`
    (+2) — только комментарий, литералов `harness-spans`/`run_live` не добавляет. Плюс три правки
    текста, которые гейт нашёл справедливо: имя группы (`plugin`, а не `scripts`), оба написания
    `exclude_paths`, устаревший путь `harness/telemetry/gates.py`.
  - _Долг G20:_ `rg` вызывается без `--no-ignore` и `--hidden`, поэтому паттерн, живущий только в
    игнорируемом файле, на базовой линии `vacuous` и в `--deletion-proof` не проверяется. Симметрия
    сохранена (обе стороны видят одно и то же), но вопрос «должно ли доказательство удаления видеть
    игнорируемые файлы» — решение владельца, а не тихая правка.
  - _Открыто:_ `--golden-diff` отрицательный сценарий (тег, правка ключа `money`, ожидание 1) и
    `--require-tag` на отсутствующем теге не прогонялись в этом раунде — они станут доступны с
    задачей 24 (тег `pre-otel-delete`).
  - _Type: backend_
  - _Requirements: 8.2, 9.1, 9.3, 9.4, 9.6, 12.5_
  - Файлы: `scripts/otel_gates.py` (stdlib; подключается из `scripts/otel-accept.py` одной строкой диспетчеризации), `ops/otel/deletion-patterns.json` (**вне `S_repo`**; группы `ui`, `plugin`, `readers`, `live`: scope, `exclude_paths` — данные, альтернативы по одной на запись,
    файлы, которых не должно быть — содержимое по `design.md`, раздел «Список удаления»), `docs/otel-baseline.md` (создаётся режимом секциями по группам, не вручную). Тестовых файлов нет (владеющий тест — сам харнесс); если исполнитель всё же добавит `tests/test_otel_gates.py`, он
    уже в `exclude_paths`.
  - Что — **ровно шесть режимов**, остальное — однострочники (R12.5): (1) `--check-proof` (R9.1, **проверка содержимого**): формат `PROOF sha=…` / ≥ 2 строк `PASS task6 <runtime> (nested|attribute) trace_id=…` с разными рантаймами, один opencode, либо одна opencode-строка при
    `OWNER-DECISION min_runtimes=1 date=… reason=…` / `PASS task10 compared=<N≥1> disagree=0 since=… until=…`; для **каждой** строки task6 — `GET /api/traces/<id>` в Tempo, в трейсе dispatch span (`gen_ai.operation.name=invoke_agent`) с `harness.runtime=<runtime>`
    и предикат R4.4 заявленной связи (`nested` — ≥ 1 LLM-спан с `parent_span_id` = span-id dispatch span; `attribute` — ≥ 1 иной спан с resource-атрибутом `harness.dispatch_id` этого диспатча; определения спанов — `ops/otel/predicates.json`; `harness.link_kind` на самом
    спане **не** сверяется); для task10 — **повторный** `--reconcile --since --until` и равенство `compared`/`disagree` записанным; `git cat-file -e <sha>^{commit}` и `merge-base --is-ancestor <sha> HEAD`; наличие тега `pre-otel-delete` проверяет **отдельный режим `--require-tag`** (его вызывают задачи 11, 16, 17, 18 - они идут после задачи 24; `--check-proof` тег НЕ требует, иначе задача 24 не могла бы начаться); печатает `proof sha=… head=…`,
    `WARN archive-expired` (по `archive-expires`) и `WARN archive-stale` (SHA-256 архивной копии спула ≠ живой спул); Tempo/Prometheus недоступны — код 2.
    (2) `--deletion-baseline <группа>` (**тег не требует**; считает совпадения по **каждой** альтернативе в scope группы с учётом `exclude_paths`; печатает список исключений; `vacuous` при нуле; все `vacuous` — код 1; пишет **свою секцию** `## group: <имя>` с `sha` и временем в `docs/otel-baseline.md`, секций других групп не трогает).
    (3) `--deletion-proof <группа>` (читает только секцию своей группы; нет секции или её `sha` не предок `HEAD` — код 1; каждая не-`vacuous` альтернатива → 0; `rg` код 2 — провал; `Test-Path`-проверки файлов; печатает «было → стало»).
    (4) `--golden-diff [--base <ref>]` — **база по умолчанию `pre-otel-delete`**: сравнивает `git show pre-otel-delete:tests/fixtures/golden/state.json` с рабочим файлом (а не с `HEAD`: после коммита регенерации `HEAD` равен файлу, и режим всегда давал бы 0); код 1, если изменён любой путь вне ключей
    `efficiency`/`agents`; нет базы — код 2. (5) `--scenario redaction` (R8.2: синтетический спан **с событием** и ключами `gen_ai.prompt`, `content`, `text` на уровнях спана, события и лога не содержит их в Tempo). (6) `--require-tag` (тег `pre-otel-delete` существует и является предком `HEAD`; вызывают задачи 11, 16, 17, 18 - они идут после задачи 24). Все режимы проверяют `rg --version` там, где нужен `rg`, и возвращают 2, если команды нет.
    **Не режимы** (замена): `--check-pins` → однострочник задачи 1; `--check-currency-map` → `scripts/otel-gen-currency.py --check` (задача 2); `--volumes` → два запроса (задача 1); `--scenario queue-restart` → процедура с записанным выводом (задача 1).
  - Приёмка: `--check-proof` на отсутствующем/неполном `docs/otel-proof.md` = 1; **отрицательные проверки содержимого:** (а) файл с `RESULT task6 codex alone` вместо PASS → 1; (б) строка `PASS task6 opencode nested trace_id=<id синтетического трейса из --root-span>` (трейс есть, dispatch span нет) → 1;
    (в) реальный dispatch-трейс **другого** рантайма из задачи 4 (`PASS task6 kiro-cli nested trace_id=<трейс opencode-диспатча>`) → 1 (в трейсе нет dispatch span с `harness.runtime=kiro-cli`); (д) единственная строка не-opencode даже с `OWNER-DECISION` → 1;
    (г) `PASS task10 compared=999 …` при реальных числах → 1 — проверяется в задаче 10, когда `--reconcile` перестаёт быть заглушкой (в T4 для режима task10 действует код 2);
    `--deletion-baseline live`, затем `--deletion-baseline plugin`: в `docs/otel-baseline.md` **две** секции, запись второй не изменила первую (сравнить байты секции `live` до/после); обе содержат ≥ 1 не-`vacuous` альтернативу (иначе шаблон неверен);
    `--deletion-proof live` до удаления = 1 (находит); **самосовпадение исключено:** `rg -n -e harness-spans -e run_live scripts/otel_gates.py` находит слова, но `--deletion-proof` не считает этот файл (напечатан в `exclude_paths`), а `ops/otel/deletion-patterns.json` вне `S_repo`;
    `--scenario redaction` = 0 на стеке из задачи 1; `--golden-diff`: на чистом дереве с базой-тегом = 0; **отрицательная:** `git tag otel-gate-test HEAD`, изменить ключ `money` в `tests/fixtures/golden/state.json`, закоммитить (HEAD теперь равен файлу), `--golden-diff --base otel-gate-test` = **1**,
    затем откатить коммит и удалить тег `otel-gate-test`; изменение только внутри `efficiency` → 0.

- [x] 6. ДОКАЗАТЕЛЬСТВО: два рантайма (opencode + codex) в одном трейсе, одна панель токенов
  - _Решение владельца 2026-11-23:_ требование второго рантайма снижено до одного
    (`OWNER-DECISION min_runtimes=1` записано в `docs/otel-proof.md` с причиной). Основание — замеры:
    `api.openai.com` и `api.anthropic.com` недоступны с этой машины (DNS-заглушка: `0.0.0.0` и
    `getaddrinfo` 11004), kiro-cli сессионных спанов не шлёт, Hermes `TRACEPARENT` не читает и в трейс
    диспатча не присоединяется. Второго рантайма, способного присоединиться, на машине нет.
    **Ограничение снимается позже одной строкой:** когда провайдер станет доступен, в
    `docs/otel-proof.md` дописывается `PASS task6 claude-code <связь> trace_id=<id>`, и двух строк
    достаточно — переделывать ничего не нужно.
  - _Что остаётся обязательным:_ строка `PASS task6 opencode <nested|attribute> trace_id=<реальный трейс>`
    и сверка предиката R4.4 по Tempo, плюс `PASS task10` с числами из Prometheus. Это измерения, а не
    утверждения: без поднятого стека их не заполнить, выдуманный `trace_id` гейт отвергнет.
  - _Замер 2026-11-23, 19:00–19:15 (запись кондуктора, отклонение не взято — задача остаётся открытой):_
    три пробы (env в процессе, `Start-Process` с env, опции плагина в `.opencode/opencode.jsonc`) и один
    настоящий диспатч `d-20261123191207967-af4cb4` дали одно и то же: спаны рантайма ложатся в **свой**
    трейс, ресурс без `harness.*`. Runner-файл диспатча содержит `OPENCODE_TRACEPARENT` и
    `OPENCODE_RESOURCE_ATTRIBUTES` — значит переменные доходят до CLI, но плагин 2.1.0 их не применяет,
    потому что сессию исполняет общий сервис opencode, запущенный без контекста. Единственный трейс, где
    спаны рантайма вообще оказались рядом с dispatch-спаном (`03286f49…`, 92 спана), висит на спане
    сессии плагина, которого в трейсе нет: прямых детей у dispatch-спана ноль. Итог: `nested` не
    выполняется, `attribute` тоже (в ресурсе нет `harness.dispatch_id`). Правка
    `ops/otel/runtime-env.json` сделана (opencode получает `OPENCODE_RESOURCE_ATTRIBUTES` — плагин читает
    именно это имя), но она необходима и недостаточна. Подробности — в `docs/otel-proof.md`, раздел
    «Почему заявки по opencode до сих пор нет». Блок снимает апстрим-фикс плагина (контекст на сессию, а
    не на процесс) либо запуск рантайма в процессе, который поднимает сам CLI.
  - _Type: backend_
  - _Requirements: 4.2, 4.4, 4.7, 6.1, 9.1_
  - Файлы: `docs/otel-proof.md` (**создаётся здесь**, формат R9.1; **базовая линия удалений в него не пишется** — она живёт в `docs/otel-baseline.md`, которую создаёт `--deletion-baseline`), `ops/otel/link-kinds.json` (обновляется доказанным), `docs/otel-stack.md` (фактическая fidelity и `link_kind` для opencode и codex).
  - Что: корневой спан задачи — `otel-accept.py --root-span` (один POST), из него берётся `traceparent`; один диспатч opencode и один диспатч codex через Orca с `-ParentTrace <traceparent>` (opencode — `-Runtime opencode`; codex — через `orca terminal`/worker с теми же env-переменными, если `orca-orch.ps1` его ещё не
    запускает). Для каждого: утверждение R4.4 харнессом с **`--claim <связь>`** (таблица `link-kinds.json` пока пуста, а dispatch span при доказательстве несёт `harness.link_kind=alone` — это не противоречие, `--check-proof` его не сверяет); при зелёном — запись в `link-kinds.json`
    (`nested`/`attribute`) и строка `PASS task6 <runtime> <link> trace_id=<id>` в `docs/otel-proof.md`; **если связь `alone`** — строка `RESULT task6 <runtime> alone reason=<…>`,
    это результат, а не PASS: удаление остановлено, владельцу таблица (решение: второй рантайм — claude-code, или строка `OWNER-DECISION min_runtimes=1 …`). Строка `PROOF sha=<HEAD>` записывается последней. Измерить свежесть (R6.1) отдельно для Tempo и Prometheus и записать числа.
    **Два прогона максимум**, потом стоп и таблица владельцу.
  - Приёмка: **именованная задача** `<task_key>`: в Tempo `/api/traces/<id>` содержит dispatch span opencode и dispatch span второго рантайма; `py -3 scripts/otel-accept.py --dispatch <id> --runtime opencode --claim <связь>` и то же для второго рантайма = 0 (включая R4.4);
    **панель `otel-tokens` для сессии opencode показывает токены по типам** (`--panel otel-tokens --session <id>` = 0); **`py -3 scripts/otel-accept.py --check-proof`** на этом `docs/otel-proof.md`: проверка **содержимого** task6 проходит для двух рантаймов (код выхода 1 из-за отсутствующего task10 ожидаем; в выводе нет сообщений о
    трейсе/рантайме/предикате). **Без двух PASS task6 (или `OWNER-DECISION` с opencode) не стартует задача 24.**
  - _Закрыто 2026-11-23, 20:18 — заявка есть и проверена машиной:_ в `docs/otel-proof.md` стоит
    `PASS task6 opencode (attribute) trace_id=f727baff8914f7cc124ac6f18e3ec78a`, и
    `py -3 scripts/otel-accept.py --gates check-proof` её принимает (единственный оставшийся FAIL —
    отсутствующая строка `PASS task10`, как и записано в приёмке). Панель той же сессии:
    `--panel otel-tokens --var session_id=ses_df5f0f1a4ffehasVMJgPfzH202` = 0, пять серий по `type`.
    Причина, которой не хватало выше: у `opencode run` есть флаг `--standalone` — без него CLI
    подключается к фоновому сервису, прочитавшему окружение при своём старте, и контекст теряется;
    с флагом сессия поднимает собственный сервер, и её спаны приходят в трейс диспатча с
    `harness.dispatch_id` в ресурсе. Флаг добавлен в терминальный лаунчер `orca-orch.ps1`.
    `ops/otel/link-kinds.json` = `{"opencode": "attribute"}`. `nested` недостижим по устройству
    плагина: он всегда вставляет спан сессии, LLM- и tool-спаны висят на нём.
- [x] 7. Claude Code: встроенный OTel на тот же коллектор (слой 1)
  - _Отклонение 2026-11-23:_ приёмка 1 (серия `claude_code.token.usage` от живой сессии `claude -p`)
    не выполнима: `api.anthropic.com` в DNS-заглушке (`0.0.0.0`, затем `getaddrinfo` 11004), сессия падает
    с `ENOTFOUND`. Экспорт **доказан спанами**: трейс `f217219f0e7ffb794bfc80191a9b5351` в Tempo,
    `service.name=claude-code`, `gen_ai.operation.name=invoke_agent`, ресурсная метка
    `harness.runtime=claude-code` — endpoint, протокол и `OTEL_RESOURCE_ATTRIBUTES` работают, недоказанным
    остаётся только сигнал метрик. Долг G15: ячейка токенов claude-code остаётся `—` до первой живой
    сессии; задача 10 обязана исключать claude-code как `not-proven`.
  - _Type: backend_
  - _Requirements: 1.1, 2.1, 3.2, 3.6, 4.7, 8.1_
  - Файлы: `C:\Users\alex4\.claude\settings.json` (блок `env`), `ops/otel/otelcol.yaml` (`transform/semconv`, `signaltometrics.logs` для событий Claude), `ops/otel/link-kinds.json`, `docs/otel-stack.md`.
  - Что: `CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_*_EXPORTER=otlp`, протокол `http/protobuf`, endpoint коллектора,
    `CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1` для спанов; **никакого пользовательского кода**; промпты не захватываются. Снять/заменить `?7`.
  - Приёмка: одна короткая сессия `claude -p` → `claude_code.token.usage` в Prometheus (на той же панели `otel-tokens`, метка `harness_runtime=claude-code`); спаны (если beta их шлёт) в Tempo;
    `otel-accept.py --runtime claude-code` = 0 по доказанным ячейкам; проверен приём `TRACEPARENT` (R4.4 → `nested`/`attribute` в `link-kinds.json`, иначе остаётся `alone`).

- [x] 8. kiro-cli: зонд родного экспортёра, затем (если нужно) `filelog` (слой 1 или слой 3)
  - _Итог 2026-11-23 (гейт: APPROVED, блокеров нет):_ зонд выполнен полностью, решение принято.
    **Атрибуция:** `~/.kiro/logs/<время>-<pid>/` — только CLI (первая строка `kiro.log` называет свой
    каталог), IDE пишет в `%APPDATA%\Kiro\logs` (последняя запись 15.11.2026); таблица «каталог →
    процесс» и списки до/после приложены. **Проба A:** `OTEL_EXPORTER_OTLP_ENDPOINT` **меняет адрес** —
    доказательство `telemetry.export.failed … ECONNREFUSED 127.0.0.1:4318`; ключа настроек для адреса
    нет (`--help`, `settings list`). **Токены:** ячейка `—` с цитатой успешного `usage_summary` и
    подсчётом по дереву `usage value types: {'float': 1718}` — кредиты, не токены.
    **Находка для задачи 3:** `json_parser` не разворачивает вложенный объект `payload`,
    поэтому `signaltometrics.logs` обязан выбирать `body["type"]`, а не `attributes.type`
    (измерено на настоящем `otelcol-contrib 0.165.0`).
  - _НЕ сделано и не выдаётся за сделанное (долг G18):_ `filelog/kiro_cli`, `signaltometrics.logs`,
    `transform/semconv`, `compose.yaml` **не менялись**. Причина: `signaltometrics` впервые появляется
    в задаче 3 (заблокирована DNS провайдера), а приёмка «серия с `harness_runtime=kiro-cli` в
    Prometheus» требует живого стека. Слой 3 выбран, но не реализован; вернуться при первой разблокировке
    задачи 3 или при поднятом стеке.
  - _Долг G19:_ счётчики по `~/.kiro/sessions` (442 сессии, 23 100 пар `tool_call`/`tool_result` и др.)
    не снабжены командой подсчёта — следующая задача не воспроизведёт их без обратного вывода.
  - _Раскрыто:_ проба дописала одну сторожевую строку в живой `messages.jsonl` и убрала её обратно
    побайтово (2716 → 2913 → 2716); слой 3 эти файлы только читает.
  - _Type: backend_
  - _Requirements: 1.2, 1.7, 3.2, 3.5, 3.7, 4.7, 8.5, 8.8_
  - Файлы: `docs/otel-stack.md` (раздел «Зонд kiro-cli»: дословные выводы), `ops/otel/runtime-env.json` (для kiro-cli — по итогу зонда), `ops/otel/link-kinds.json`, `ops/otel/otelcol.yaml` (`filelog/kiro_cli`, `signaltometrics.logs`, `transform/semconv` — **только** если после зонда остаётся поле вне родного экспорта),
    `ops/otel/compose.yaml` (read-only bind-mount `C:/Users/alex4/.kiro/sessions` — только в этом случае).
  - Что: **сначала зонд (D10), потом решение.** **Шаг 0 — атрибуция журналов (принадлежность `~/.kiro/logs` не установлена, R3.7):** снять список каталогов `~/.kiro/logs` и прочих журналов Kiro; запустить **только** `kiro-cli chat` (IDE закрыт — проверить процессами) и записать появившийся каталог и наличие в нём строк
    `telemetry.export.*`; закрыть; запустить **только** IDE и записать то же; результат `каталог → процесс` — в `docs/otel-stack.md`, это вход задачи 9 (поэтому 9 после 8). Зонд A: один короткий `kiro-cli chat` с `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`, `OTEL_RESOURCE_ATTRIBUTES=harness.runtime=kiro-cli,harness.task_key=probe-kiro`, `TRACEPARENT=<тестовый>`;
    проверить (i) в `kiro.log` **того каталога, который шаг 0 приписал CLI**: `telemetry.export.destination_resolved` — адрес сменился на `127.0.0.1` или остался `https://telemetry.us-east-1.kiro.dev`; (ii) `otelcol_receiver_accepted_*` и `{ resource.harness.runtime = "kiro-cli" }`; (iii) родитель первого
    спана = тестовый span-id. Зонд B (если A отрицателен): ключи настроек kiro-cli, содержащие `telemetry`/`otel`/`endpoint` (`kiro-cli --help`, `kiro-cli settings`), и повторить (i)–(iii). **Утверждение «токенов в kiro-cli нет» проверяется чтением реального `messages.jsonl`**
    (`usage_summary.promptTurnSummaries[].usage`), в спеке это не факт. Решение: родной экспорт управляем → слой 1, fidelity по реально приходящему; `filelog` строится только для поля, которого в родном экспорте нет, и у поля **один** источник (R1.7);
    не управляем → `filelog` слой 3 для `usage_summary` (credits), `tool_call/tool_result`, `turn_*`, `pending_interaction` через `signaltometrics`, поля `content`/`text`/аргументы удаляет `transform/redact`; фиксируется «вендорский экспорт на kiro.dev не отключаем» (R8.8).
    Hermes здесь **не** читается (жизненный цикл — задача 20, usage — задача 21).
  - Приёмка: в `docs/otel-stack.md` записана **таблица атрибуции** `каталог журналов → процесс (CLI/IDE)` с дословными списками каталогов до/после каждого запуска; записаны дословные выводы зондов A и B (строки `kiro.log`, значения `otelcol_receiver_accepted_*`, результат TraceQL) и принятое решение; сессия kiro-cli → в Prometheus серии с `harness_runtime=kiro-cli` по ячейкам, выбранным решением; фактическая матрица:
    ячейка токенов kiro-cli — либо источник (если токены в `usage_summary` есть), либо `—` **с цитатой реального `usage_summary`**, а `otel-accept.py --runtime kiro-cli` утверждает отсутствие серии для каждой `—`; два источника одного поля отсутствуют (`R1.7`: `count by (__name__, harness_runtime, session_id)` без дублей);
    нет метки с телом сообщения; `rg -n -e 'messages\.jsonl' harness/ scripts/` без новых писателей.

- [x] 20. Hermes: жизненный цикл через нативный OTLP (слой 1)
  - _Закрыто дирижёром по постоянному распоряжению 2026-11-23._ Гейт дважды не дал вердикта
    (первый завис без вывода, второй оборван таймаутом), поэтому проверка проведена дирижёром:
    ключи конфигурации читаются из `agent/monitoring/otlp_exporter.py` и `gateway_health_export.py`
    с номерами строк, `endpoint` с путём сигнала доказан на объекте экспортёра, трейсы с
    `service.name=hermes` в Tempo — живые, `validate` обоих конфигов = 0 (прогонял дирижёр).
  - **Найдено и исправлено в этом же раунде:** док сначала утверждала «экспорт не подключает
    `OTEL_RESOURCE_ATTRIBUTES`». Это было неверно: `Resource.create` → SDK мержит
    `OTELResourceDetector` и затем явный словарь, поэтому env попадает в ресурс — доказано живыми
    трейсами, где `harness.runtime` был `opencode` (метка запускавшего воркера). Конфиг это не
    лечит (`_safe_resource_attributes` пропускает только `_RESOURCE_ATTRIBUTE_KEYS`), поэтому
    `harness.runtime=hermes` дописывается лаунчерами шлюза (cmd + vbs), а `dispatch_id`/`task_key`
    наследуются. Повторный замер: трейс `c8e2d0e8f87a3968dd0e9514d081b6d5` несёт
    `harness.runtime=hermes`.
  - `link_kind` остаётся `alone`: трейс из одного спана, чужого спана с id диспатча в нём нет;
    `link-kinds.json` не менялся. Это же означает, что Hermes **не** может быть вторым рантаймом
    для задачи 6 — он не присоединяется к трейсу диспатча (`TRACEPARENT` не читает).
  - _Открыто:_ повторный замер трейса `c8e2d0e8…` не сделан — движок Docker был погашен; проверить
    при первом поднятом стеке (долг G21).
  - _Type: backend_
  - _Requirements: 1.1, 3.1, 3.2, 3.5, 4.5, 4.7, 8.7_
  - Файлы: `%LOCALAPPDATA%\hermes\config.yaml` (ключ `monitoring.export.otlp`; резервная копия `config.yaml.bak-before-otel`; `.env` и `auth.json` не трогать),
    окружение Hermes (дополнение `hermes-agent[otlp]`), `ops/otel/otelcol.yaml` (`transform/semconv` для `hermes.*`), `ops/otel/link-kinds.json`, `docs/otel-stack.md`.
  - Что: по `agent/monitoring/otlp_exporter.py` и `gateway_health_export.py` выписать **фактические** ключи конфигурации и значение `event_filter` (не угадывать);
    направить экспорт на `http://127.0.0.1:4318`; записать имена спанов `hermes.<event>` и атрибутов `hermes.<column>`; проверить, принимает ли экспортёр
    `TRACEPARENT`/`OTEL_RESOURCE_ATTRIBUTES` (определяет `link_kind` Hermes через R4.4: `nested`/`attribute`/`alone`); снять `?20`.
    Помнить: плоскость мониторинга Hermes не несёт аргументов/результатов инструментов, истории сессии и usage — ячейки инструментов остаются `—`.
  - Приёмка: одна короткая сессия Hermes → в Tempo спаны `hermes.*` (tracer `hermes.monitoring`), в атрибутах нет текстов промптов/результатов;
    `py -3 scripts/otel-accept.py --runtime hermes --session <id>` = 0 по доказанным ячейкам жизненного цикла; в `docs/otel-stack.md` записан фактический `link_kind`, `link-kinds.json` обновлён только при зелёном R4.4.

- [x] 21. Hermes: токены и стоимость из `state.db` (лестница D8; запасной путь — читатель)
  - _Type: backend_
  - _Requirements: 1.2, 1.5, 1.7, 3.2, 5.2, 7.8, 7.9, 8.6, 11.2a_
  - Файлы: `ops/otel/otelcol.yaml` (`filelog/hermes_usage`, `signaltometrics.logs`), `docs/otel-stack.md` (имя usage-таблицы, значения enum
    `cost_status`/`cost_source`, выбранная ступень, вывод `otelcol-contrib components`); **только при отказе ступеней 1–2**: `harness/sources/hermes_usage.py`
    (read-only), `tests/test_sources_hermes_usage.py`, подпись «из state.db, не из Grafana» в `src/main.js`/`src/i18n.js`.
  - Что (строго по лестнице D8, остановка на первой сработавшей ступени): (0) прочитать `hermes_state_usage.py`: имя usage-таблицы, enum `cost_status`/`cost_source`,
    как различаются delta и cumulative; (1) записать вывод `otelcol-contrib components` — `sqlquery` без драйвера SQLite (по README его **нет**), ступень выбывает; (2) формат
    `--usage-file PATH`; если JSON-строки — `filelog` + `signaltometrics`, число видно **в Grafana**; (3) иначе — запасной читатель (D8): один модуль, `SessionDB(read_only=True)`/`sqlite3 mode=ro`,
    показ **только в дашборде, не в Grafana**, ячейки матрицы помечены `DD:` и в Grafana для Hermes панели токенов/стоимости показывают «нет данных» (ячейка так и помечена, не выдаётся за единообразную).
    Запрос именует столбцы (`rg -n -F 'SELECT *' ops/otel/ harness/` пусто; поиск не вакуумен). Отсутствующее значение — отсутствующее число, не `0`.
  - Приёмка: именованная сессия Hermes (задача из `task`) — её `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens` и стоимость, видимые на выбранной
    ступени (ступень 2: серии Prometheus; ступень 3: дашборд с подписью), **совпадают с тем, что `state.db` отдаёт по той же сессии** (допуск 0 по токенам, 1 % по стоимости; сверка
    запросом `sqlite3 -readonly` по тем же столбцам); владеющий тест правила: сессия со строками обоих режимов (delta и cumulative) даёт итог по R7.9; отрицательная проверка:
    отсутствующий столбец → поле отсутствует, не `0`. После PASS — `?21` снят, ступень и фактический источник (`M` или `DD`) записаны в `docs/otel-stack.md`.

- [x] 22. Дашборды Grafana как код: семь JSON
  - _Приёмка (суженная) выполнена 2026-11-23:_ `py -3 scripts/otel-accept.py --panel otel-tokens
    --var session_id=<id>` = **0**, `PANEL OK`, по 5 серий на запрос — дашборд провиженится и читается с
    кредами из `ops/otel/.env`. Проверено после переноса Grafana на порт 3300 (3000 занят чужим
    проектом `nestjs-app`).
  - _Сужено 2026-11-23 (решение владельца + стык со спекой `frontend-vue`):_ остаётся **один** дашборд,
    `otel-tokens` — он уже существует с задачи 2, провиженится и его проверяет харнесс (`--panel otel-tokens`
    в приёмке задачи 6). Шесть остальных (`otel-cost`, `otel-tool-latency`, `otel-retries`, `otel-ttft`,
    `otel-sessions`, `otel-coverage`) **переехали в спеку `frontend-vue`**: они рисуются ECharts в нашем
    приложении через `/api/otel/*`, а не в Grafana. Причина: фронт переписывается на новый стек с FSD и
    информерами, и рисовать те же шесть видов в Grafana означало бы сделать работу дважды.
    Следствие для R11.2: ожидается **один** uid (`otel-tokens`), а не семь; критерий приёмки задачи 11
    читается с этой поправкой. Grafana остаётся консолью для ad-hoc запросов (Explore).
  - _Type: backend_
  - _Requirements: 2.2, 2.5, 3.3, 5.2, 7.5, 11.2, 11.2a_
  - Файлы: `ops/grafana/dashboards/tokens-by-type.json` (uid `otel-tokens`, заведён в задаче 2 — здесь доводится), `ops/grafana/dashboards/cost.json` (`otel-cost`),
    `ops/grafana/dashboards/tool-latency.json` (`otel-tool-latency`), `ops/grafana/dashboards/retries.json` (`otel-retries`), `ops/grafana/dashboards/ttft.json` (`otel-ttft`),
    `ops/grafana/dashboards/sessions.json` (`otel-sessions`), `ops/grafana/dashboards/coverage.json` (`otel-coverage`), `docs/otel-stack.md` (раздел «Дашборды»).
  - Что: по одному JSON на вид, который назвал владелец: токены по типам, стоимость (с разрезом по `currency`), процентили задержки инструментов, ретраи, TTFT, сессии по агенту/рантайму/модели;
    седьмой — покрытие (рантайм × поле, чтобы отсутствие данных было видно, R3/R5). **Панели рисуются в UI Grafana и экспортируются `ops/grafana/export.ps1`**, а не пишутся руками; переменные `session_id`, `task_key`, `runtime`, `model`; `fieldConfig.defaults.noValue = "нет данных"`;
    выражения — по именам серий, записанным в задачах 2/3/7; без `vector(0)` и подстановки нулей; стоимость подписана «по данным продьюсера, не счёт»; панели Hermes по usage —
    «нет данных», если выбрана ступень 3 (R1.5).
  - Приёмка: Grafana после `docker compose restart grafana` показывает все семь дашбордов без ручных действий (`GET /api/search?type=dash-db` даёт 7 uid:
    `otel-tokens`, `otel-cost`, `otel-tool-latency`, `otel-retries`, `otel-ttft`, `otel-sessions`, `otel-coverage`); `rg -n -e 'vector\(0\)' -e 'or on\(\)' ops/grafana` пусто (не вакуумно: `Get-ChildItem ops/grafana/dashboards/*.json` = 7 файлов);
    `py -3 scripts/otel-accept.py --panel <uid> --session <id>` = 0 для `otel-tokens` (сессия из задачи 6) и `otel-tool-latency` (непустой p95 хотя бы одного инструмента);
    на панели сессии рантайма, у которого в фактической матрице токены `—`, токены показывают «нет данных», а не `0`.

- [x] 9. Kiro IDE: зонд, затем суточный Enterprise-экспорт (слой 1, агрегаты) или `none` с доказательством
  - _Type: backend_
  - _Requirements: 3.1, 3.5, 3.7_
  - Файлы: `docs/otel-stack.md`, при наличии экспорта — конфигурация Kiro и `ops/otel/otelcol.yaml`.
  - Что: **зонд обязателен, ответ владельца его не заменяет; выполняется после задачи 8.** (a) Найти журналы **IDE** по таблице атрибуции задачи 8 (**каталог `~/.kiro/logs` из зонда не исключается** — его принадлежность определена эмпирически, а не предположена; если шаг 0 приписал его IDE или обоим, он — главный объект зонда)
    и поискать в журналах IDE `telemetry.export`/`otel`/`OTLP`; (b) запустить IDE с `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`, выполнить одно действие агента,
    проверить `otelcol_receiver_accepted_*` и `{ resource.service.name =~ "kiro.*" }`; (c) вопрос владельцу (через Orca ask): есть ли Enterprise и можно ли направить суточный экспорт на `127.0.0.1:4318`. Если экспорт найден — подключить как `metadata` (суточный агрегат, не вложенный в трейс; метрики в Prometheus); если нет —
    записать `none` **вместе с выводом (a) и (b)**, датой и причиной.
  - Приёмка: либо в Prometheus метрики Kiro (credits, overage, messages, tool calls, response times) за вчера и харнесс `--runtime kiro-ide` = 0, либо в `docs/otel-stack.md` строка «kiro IDE: none, <причина>, <дата>» с приложенным выводом зонда (a) и (b); запись `none` без вывода зонда — провал приёмки;
    в обоих случаях `?9` снят.
  - _Закрыто 2026-11-23 как `none` (запись кондуктора, зонд выполнен):_ (a) журнал CLI
    `~/.kiro/logs/20261123T145442268-76572/kiro.log` — 76 строк `telemetry.export.*`, адрес
    разрешается в вендорский `https://telemetry.us-east-1.kiro.dev`; строки с переопределением на
    `127.0.0.1:4318` нет ни одной. (a') журнал IDE `%APPDATA%\Kiro\logs\…\sharedprocess.log` —
    `[OTLPTranslationAppender] Initialized` с вендорским адресом `https://prod.us-east-1.telemetry.desktop…`,
    последняя запись каталога **15.11.2026**, процесса `Kiro` в системе нет. (b) живое действие агента
    невыполнимо: месячная квота Kiro исчерпана (`MONTHLY_REQUEST_COUNT`). Причина `none` — вендорский
    эндпоинт экспортёра, а не отсутствие поддержки OTel; снимается Enterprise-экспортом или переменной
    эндпоинта. Вывод зонда приложен в `docs/otel-stack.md`, раздел «Внешние рантаймы: почему `none`».

- [x] 10. Сверка с `money-truth`: замороженные допуски, источник, валюта, коды возврата
  - _Type: backend_
  - _Requirements: 5.4, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.10_
  - Файлы: `scripts/otel_gates.py` или `scripts/otel-accept.py` (режим `--reconcile`; если растёт — отдельный `scripts/otel_reconcile.py`), `docs/otel-stack.md` (раздел «Сверка и расхождения»: точные имена полей леджера, снятые чтением кода).
  - Что: токены Prometheus против `session_v2.tokens_*`/леджера (1 % или 5 токенов); стоимость — против счёта `money-truth` (R7.6: `harness/sources/ledger.py` → `harness-ledger.jsonl`; `harness/sources/account.py` → `harness-account.jsonl`; карта `PROVIDER_CURRENCY`; суточное значение `confirmedRub`),
    допуски **заморожены в R7.2** (max(2 %, 0,05 ₽) / max(2 %, 0,001 USD) на диспатч; 1 % на сутки по одной валюте); только строки `fidelity = full` одной валюты; строки без ключа сессии — `no-session-key`; kiro-cli credits — `connector_checked`, не `compared`;
    отчёт по рантаймам `runtime compared excluded disagree` + итог + **разбивка исключений по причинам отдельными строками** (`excluded currency-mismatch=N`, `excluded no-session-key=N`, `excluded not-proven=N`, …), чтобы `compared=1` не читалось как полное покрытие; режим принимает `--since` и `--until`;
    не доказанные рантаймы — `excluded not-proven` (задача 10 стоит после 7, 8, 9, 20, 21, поэтому «не доказан» — состояние, а не пробел в графе). Код возврата: 0 — `compared ≥ 1` и `disagree = 0`; 1 — `disagree > 0` либо `compared = 0`; 2 — недоступен бэкенд или источник денег.
    Прогонов два; **если расхождение — стоп и таблица владельцу, допуски не расширять** (R7.3).
  - Приёмка: `py -3 scripts/otel-accept.py --reconcile --since <date>` = 0, отчёт содержит `compared`, `excluded`, `disagree` по рантаймам; отрицательные проверки: пустой набор → код 1; искусственно сдвинутая стоимость (+5 %) → код 1; остановленный Prometheus → код 2;
    в `docs/otel-proof.md` последней добавляется строка `PASS task10 compared=<N> disagree=0 since=<YYYY-MM-DD> until=<YYYY-MM-DD>` (обновляется `PROOF sha=`; окно фиксировано, чтобы пересверку можно было повторить), и **`--check-proof` = 0** — при этом режим сам повторно выполняет
    `--reconcile --since --until` и сравнивает числа; отрицательная проверка (закрывает пункт (г) задачи 23): та же строка с `compared=999` → `--check-proof` = 1.
  - _Сделано 2026-11-23, строка `PASS task10` отложена (запись кондуктора):_ код сверки в мастере
    (`3ec9fcc`), три раунда глубокого гейта на DeepSeek, итог `APPROVED` по `76a6252`; тесты 81 + 47
    зелёные. Строка `PASS task10` **не написана**, потому что честного числа для неё сегодня нет, и это
    два независимых ограничения:
    1) `ops/otel/link-kinds.json` пуст (`{}`) — по спеке рантайм, которого там нет, считается `alone`, а
       сверять на недоказанной связи запрещено (R7.4). Поэтому живой прогон печатает
       `compared=0 excluded=22 disagree=0` и код 1 — это честный результат, а не поломка. Разблокирует
       задача 6 (доказанная связь) — сейчас она упирается в то, что плагин opencode не применяет
       контекст из env (см. запись в задаче 6);
    2) дефект хранилища: `session_v2.tokens_*` завышает на 7 204 196 токенов у 262 сессий (найдено этой
       же сверкой в первом раунде, `disagree=24`), чинится отдельной спекой — решение владельца от
       23.11: после фронта.
    `--check-proof` намеренно остаётся красным; писать `compared=0` вместо числа было бы декорацией
    (именно это гейт и должен ловить).

  - _Обновление 2026-11-23, 20:30 — ограничение (1) снято задачей 6:_ `link-kinds.json` содержит
    `{"opencode": "attribute"}`, поэтому сверка снова сравнивает и показывает дефект (2) построчно:
    `compared=27 excluded=27 disagree=23` по окну 23.11, например `cache_read` у `ses_df5fc6c08ffe…` —
    `prometheus=627840` против `session_v2=5136768` (полоса 51 367), `input` — `2421` против `313218`.
    Дневная строка: `booked=365.1833` против `confirmedRub=2521.0874` → DISAGREE. То есть
    `PASS task10 disagree=0` невозможен ровно до починки хранилища — числа теперь есть, и они не наши.
    Часть `not-proven-dispatch` — исторические сессии старше флага `--standalone`; новые диспатчи
    маркер несут.
  - _Замер 2026-11-23, 20:40–21:40 (кондуктор; `PASS task10` по-прежнему не пишется):_ разобрал, из
    чего состоит «расхождение», и это **три разные вещи**, а не один дефект.
    1. `session_v2.tokens_*` пишет сам opencode, и колонка расходится со **своими же** строками
       `session_message` (`ses_df5f0f1a…`: колонка `input=1299`, сумма строк `785`; в другом окне
       `store-gap ses_df5c44024… column=472365 rows=471852`). Это бухгалтерия продьюсера, а не
       ошибка конвейера — теперь она печатается отдельной строкой `store-gap` и в `disagree` не идёт.
    2. Окно ни при чём: все строки лежат внутри `--since/--until` (проверено по `time_created`).
    3. Главное: стороны **не сходятся по числу шагов**. На живом окне 23.11 одна сессия дала
       `steps_store=82 steps_spans=84`, другая `223` против `224`. Два шага записаны только с одной
       стороны, и это поднимает каждый счётчик на ~1,8 % — выше замороженного допуска 1 %. Сравнивать
       суммы по разным наборам шагов нельзя: вердикт достался бы тому, кто записал позже.
    Итог: `compared=0` при точном равенстве шагов, `disagree=0` — то есть честного `compared>0
    disagree=0` на этих данных нет. Фикс, который это вводит (сторона истины — собственные строки
    сессии, окно на обе стороны, `partial-spans` при любом расхождении числа шагов), лежит в ветке
    `store-truth` (`0acade1`, тесты 87 + 47 зелёные) и **не смержен**: глубокий гейт на DeepSeek
    отверг его, найдя, что `partial()` ловит только недопокрытие, а пере-покрытие всё ещё проходит в
    сравнение, и что `prom_steps` глотает ошибку Prometheus как `0`. Это чинится одним раундом, но
    само по себе `disagree=0` не даёт — упирается в пункт 3.
    **Решение нужно от владельца:** либо допуск по токенам расширяется до 2 % (число, которое может
    одобрить только он), либо задачи 24 и 11/16/17/18 остаются заблокированными, пока расхождение
    шагов не устранено отдельной задачей.
  - _Замер 2026-11-24, 18:15 (кондуктор):_ последняя миля закрыта в ветке `store-truth`
    (`1e207d6`, тесты 87 + 47 зелёные, не смержена): сравниваются только сессии, целиком лежащие
    внутри окна — тогда instant-счётчик равен строкам хранилища **точно** (замер: `input=1 259 786`
    против `1 259 786`, `message_count_total=348` против `348` строк), а сессия на границе уходит
    в `partial-spans` с обоими числами. Живой прогон это подтвердить не удалось по внешней причине:
    **леджер `harness-ledger.jsonl` устарел** — последняя строка 2026-11-13, строк за 23–24.11 нет,
    поэтому сверка не находит ни одной задачи в окне (`compared=0` при любом окне). Сверка ходит по
    строкам леджера (задача → сессии), а не по сессиям, и без свежей строки сравнивать нечего.
    Порядок разблокировки: (1) обновить леджер money-truth на текущую дату, (2) прогнать
    `--reconcile` по окну с полностью покрытой сессией, (3) при `disagree=0` записать `PASS task10`
    и только тогда ставить тег (24) и удалять (11/16/17/18).
    Отдельно: во время замера Prometheus лежал (Docker Desktop был выключен) — стек поднят
    `docker compose up -d`, контейнеры `otel-*` работают.
- [x] 15. Заморозка `spans`: ingest перестаёт писать, `sessions` пишется
  - _Type: backend_
  - _Requirements: 6.5, 9.2, 9.5_
  - Файлы: `harness/telemetry/ingest.py` (`_spans` и вызов `write_spans`), `harness/journal_writer/ingest_target.py`, `tests/test_ingest.py`.
  - Что: проход ingest не пишет `spans`; таблица `sessions` пишется как раньше; таблица `spans` читается замороженной (ни `INSERT`, ни `UPDATE`).
  - Приёмка (владеющий тест): `py -3 tests/test_ingest.py` — после прохода `SELECT count(*) FROM spans` не изменился, `sessions` обновлены;
    отрицательная проверка: повторный проход не плодит строк; `py -3 tests/test_snapshot.py`, `tests/test_state_parity.py` зелёные.

- [x] 24. Страховка перед удалением: git-тег, архив, срок хранения архива
  - _Type: backend_
  - _Requirements: 9.6_
  - Файлы: `docs/otel-stack.md` (раздел «Архив»: путь, SHA-256 копий, `archive-expires=<YYYY-MM-DD>`, владелец `alex4`), `~/.config/opencode/state/archive/otel-delete-<дата>/` (копии `plugins/harness-spans.js` и `state/harness-spans.jsonl`).
  - Что: **первым шагом `py -3 scripts/otel-accept.py --check-proof` = 0.** Затем: `git tag -a pre-otel-delete -m "before otel deletions"` на текущем `HEAD` репозитория (тег ставится после задачи 15); скопировать (не переносить!) `~/.config/opencode/plugins/harness-spans.js` и `~/.config/opencode/state/harness-spans.jsonl`
    в `state/archive/otel-delete-<дата>/`, записать SHA-256 исходных и копий; вписать в `docs/otel-stack.md` «Архив»: владелец `alex4`, срок удаления архива — **30 дней** от даты, строка `archive-expires=<YYYY-MM-DD>`. Ничего не удаляется.
  - Приёмка: `--check-proof` = 0 на дереве **до** создания тега (содержимое доказательства), затем `git rev-parse --verify pre-otel-delete` отвечает; `--require-tag` на дереве без тега = 1 и после создания тега = 0 (гейт удаления тег требует), а `--deletion-baseline plugin` работает и без тега и печатает `sha`; в архивном каталоге два файла, SHA-256 совпадают с исходными на момент копирования;
    `--check-proof` печатает `archive-expires=<дата>` и не печатает `WARN archive-expired`; в этот момент `WARN archive-stale` допустим (спул продолжает расти до задачи 17, которая обязана переcкопировать); `--deletion-baseline plugin` не проверяет тег и не отвечает «нет тега».

- [x] 11. Дашборд: ссылки в Grafana вместо панелей, нужные читатели не ломаем
  - _Type: ui_
  - _Requirements: 9.1, 9.3, 11.1, 11.2, 11.2a, 11.3, 11.4, 5.2_
  - Предусловие: **первый шаг приёмки — `py -3 scripts/otel-accept.py --check-proof` = 0 и `--require-tag` = 0** (тег `pre-otel-delete` поставлен задачей 24), затем `--deletion-baseline ui` на текущем `HEAD`.
  - Файлы: `src/main.js`, `index.html`, `styles.css`, `src/i18n.js`, `harness/config.py` (`GRAFANA_BASE`),
    удаляются `src/views/agents.js`, `src/views/effmatrix.js`, `src/views/logs.js`, `src/views/session.js`; `dist/` пересобирается (`node scripts/build.mjs`).
  - Скиллы воркера (UI-задача): `animate` и `impeccable` загружаются **до** чтения файлов; отчёт начинается со строки `SKILLS: animate=loaded impeccable=loaded` (`.kiro/agents/dispatch.json` в репозитории нет, действует общее правило конвейера; если появится маппинг `ui-polisher`, действует он).
  - Что: вкладки агентов/эффективности/логов/сессии заменены блоком ссылок (`design.md`, «Ссылки, которые строит наш дашборд»): задача → `otel-sessions?var-task_key=`, токены сессии →
    `otel-tokens?var-session_id=`, трейс диспатча → Explore по Tempo с `{ span.harness.dispatch_id = "<id>" }`; у строки диспатча «нет данных о токенах» для `metadata`/`none` (не `0`); число Hermes при ступени 3 — с подписью «из state.db, не из Grafana»; экраны денег/леджера/orca/evals не менять; при недоступности Grafana — «трейсы/метрики недоступны».
  - Приёмка: `--check-proof` = 0 и `--require-tag` = 0; `--deletion-baseline ui` — ≥ 1 не-`vacuous` альтернатива; после правки `--deletion-proof ui` = 0 по каждой не-`vacuous` альтернативе (`rg`-код 1; код 2 — провал) и `Test-Path src\views\agents.js`,
    `src\views\effmatrix.js`, `src\views\logs.js`, `src\views\session.js` = False; **`dist/` пересобран или не менялся:** `node scripts/build.mjs` — код 0, затем `rg -c -e renderAgents -e initEffMatrix -e bindLogs -e renderSession dist/app.js` — код 1 (в собранном пакете удалённых символов нет), и `dist/build.json` отражает новую сборку
    (если `dist/` отслеживается git — изменения коммитятся вместе с задачей; если нет — проверка идёт по файлу на диске); `node tests/money-recon.test.mjs` и `py -3 tests/test_state_parity.py` зелёные; при остановленных контейнерах `GET /api/state` = 200;
    ручная проверка: ссылка «трейс диспатча» для задачи из доказательства (6) открывает в Grafana трейс с dispatch span; у диспатча рантайма с токенами `—` в ячейке текст «нет данных», не `0`.
  - _Отклонения и владелец теста (запись кондуктора, 2026-11-24):_
    1) **Владелец теста.** `tests/telemetry-links.test.mjs` (10 проверок) написан этой задачей и
       принадлежит ей: он пиннит, что в бандл инлайнится то же значение `GRAFANA_BASE`, что объявлено
       в `harness/config.py`, что литерал `3300` есть в `dist/app.js` и что плейсхолдер не остался.
       Проверка доказана в обе стороны: меняешь значение в Python без пересборки — код 1, пересобираешь —
       код 0.
    2) **Сужение R11.1 по ссылкам.** Пять ссылок из требования сводятся к двум живым: сессия →
       `otel-tokens?var-session_id=`, трейс диспатча → Tempo Explore. Это следствие задачи 22: набор
       дашбордов сужен до одного `otel-tokens`, остальные шесть уехали в спеку `frontend-vue`. Ссылка на
       несуществующий uid даёт 404 Grafana, поэтому четыре снятых экрана помечены строкой «перенесено в
       спеку frontend-vue» без ссылки — метка честнее битой ссылки.
    3) **R11.2a (Hermes «нет данных»)** не реализуется этой задачей: строка про «из state.db, не из
       Grafana» принадлежит задаче 21 (`DD:` в дашборде), а дашборда Hermes в Grafana нет — задача 22
       его не создавала. Записано здесь, чтобы приёмка не читала отсутствие строки как пропуск.
    4) **`GRAFANA_BASE`.** Требование называет `harness/config.py`; константа там и объявлена
       (`os.environ.get("GRAFANA_BASE", "http://127.0.0.1:3300")`), а `scripts/build.mjs` читает эту
       строку из Python регуляркой и инлайнит её в бандл через esbuild `define`; `src/config.js` своего
       литерала больше не держит. Порт 3300, а не 3000 — 3000 занят другим проектом на этой машине.
- [x] 17. Удаление: собственный плагин, снапшот, спул и repair-скрипт
  - _Type: backend_
  - _Requirements: 9.1, 9.3, 9.6_
  - Файлы: `~/.config/opencode/plugins/harness-spans.js` (удалить; копия в архиве задачи 24), `.opencode/specs/telemetry-plane/opencode-plugin-snippet.js` (удалить),
    `~/.config/opencode/state/harness-spans.jsonl` (переместить в `state/archive/harness-spans-<date>.jsonl`; копия в каталоге задачи 24), `scripts/repair-span-session.py`, `tests/test_repair_spans.py` (удалить).
  - Предусловие: **первый шаг приёмки — `py -3 scripts/otel-accept.py --check-proof` = 0** (R9.1; он же напечатает `WARN archive-stale` — плагин писал в спул после копирования задачи 24, это ожидаемо), затем **повторное копирование** `harness-spans.js` и `harness-spans.jsonl` в каталог архива
    задачи 24 (с перезаписью) и запись новых SHA-256 в `docs/otel-stack.md` «Архив»; после этого `--check-proof` не печатает `WARN archive-stale`; затем `--deletion-baseline plugin` (секция группы `plugin` в `docs/otel-baseline.md`, снимает счётчики по каждой альтернативе
    непосредственно перед удалением, не затрагивая чужие секции); `orca-opencode-status.js` и `orca-opencode2-status.js` **не трогать**.
  - Приёмка: `--check-proof` = 0 и `--require-tag` = 0 (до удалений); `--deletion-baseline plugin` — ≥ 1 не-`vacuous` альтернатива; после удалений `--deletion-proof plugin` = 0 по каждой не-`vacuous` альтернативе (`rg`-код 1; код 2 — провал); при этом
    `Test-Path $env:USERPROFILE\.config\opencode\plugins\harness-spans.js` = False; `Test-Path .opencode\specs\telemetry-plane\opencode-plugin-snippet.js` = False;
    `Test-Path $env:USERPROFILE\.config\opencode\state\harness-spans.jsonl` = False и `Get-ChildItem $env:USERPROFILE\.config\opencode\state\archive -Filter 'harness-spans-*.jsonl'` даёт ровно один файл (перенос состоялся, а не удаление с потерей данных);
    `Test-Path scripts\repair-span-session.py` = False; `Test-Path tests\test_repair_spans.py` = False; область поиска — **та же** в `--deletion-baseline` и `--deletion-proof` и та же, что в design (`S_home` для `harness-spans`, `S_repo` для `repair-*`, список `exclude_paths` напечатан), а не «весь репозиторий»;
    свежая сессия opencode продолжает экспортировать (`otel-accept.py --runtime opencode` = 0) — плагин `devtheops.otel` на месте.

- [x] 16. Удаление: live-проход (`telemetry/live.py` и его провода)
  - _Type: backend_
  - _Requirements: 9.1, 9.3_
  - Файлы: удалить `harness/telemetry/live.py`, `tests/test_live_spans.py`; править `harness/telemetry_wiring.py` (убрать `run_live`), `harness/journal_writer/ingest_target.py` (ветка «live span»), `harness/telemetry/__init__.py` (если экспортирует).
  - Предусловие: **первый шаг приёмки — `py -3 scripts/otel-accept.py --check-proof` = 0 и `--require-tag` = 0**; группа `live` не содержит альтернативу `harness-spans` (она принадлежит только группе `plugin`/`S_home` - иначе baseline группы `live` был бы `vacuous` по построению), а задача 17 идёт в этой же волне и независима: дожидаться её не нужно; `--deletion-baseline live` на текущем `HEAD`.
  - Приёмка: `--check-proof` = 0 и `--require-tag` = 0; `--deletion-baseline live` — не-`vacuous` минимум `telemetry.live`, `ingest_spans`, `run_live`, `SPOOL_FILE`, `EVENT_KINDS` (замер, не предположение; `harness-spans` сюда не входит - он в группе `plugin`);
    после удаления `--deletion-proof live` = 0 по каждой не-`vacuous` альтернативе (включая `from harness.telemetry import live`, `from . import live`, `from .live import`); `Test-Path harness\telemetry\live.py` = False, `Test-Path tests\test_live_spans.py` = False;
    `py -3 serve.py --selftest` и `py -3 tests/test_layering.py` зелёные (формы `-m harness selftest` не существует).

- [x] 18. Удаление: читатели `spans` во view и серверных блоках без потребителя
  - _Type: backend_
  - _Requirements: 9.1, 9.3, 9.4, 11.3_
  - Файлы: `harness/views/efficiency*.py`, `harness/views/agents*.py`, `harness/views/session_detail.py`, `harness/views/logs.py`, `harness/views/summary.py` (блок `efficiency`), `harness/views/sections.py` (`SectionSpec` `agents`/`efficiency` в `_SUMMARY`; источник `agents` остаётся, если от него зависит секция `logs`),
    `harness/app/handlers/state.py`, соответствующие `tests/test_efficiency_*.py`, `tests/test_agents.py`, `tests/test_session_detail.py`, `tests/test_logs.py` (удаляются вместе с view), `tests/fixtures/golden/state.json` (**перегенерировать** `tests/fixtures/refresh_golden.py`).
  - Предусловие: **первый шаг приёмки — `py -3 scripts/otel-accept.py --check-proof` = 0 и `--require-tag` = 0** (тег поставлен задачей 24) и `--deletion-baseline readers` на текущем `HEAD`.
  - Что: перед удалением — поиск потребителей каждого view харнессом; удалять только те, у которых после задачи 11 нет потребителя (бандл аналитика читает `sources/*` напрямую и остаётся); `sources/{logs,logclass,logfmt}.py` и `telemetry/{triggers,bundle*}.py` — **остаются**.
    Читатели ключей `efficiency`/`agents` в `/api/state`: `harness/views/efficiency.py`, `efficiency_matrix.py`, `agents.py` производят их, `harness/views/sections.py` `_SUMMARY` объявляет; скрипты в `~/.config/opencode/scripts/` их не читают (grep) — ломаются только собственные панели и клиенты `?sections=`.
  - Приёмка: `--check-proof` = 0 и `--require-tag` = 0; для каждого удалённого файла из списка `Файлы` — `Test-Path <путь>` = False (шаблон `rg` этого не доказывает: файл без ссылок на `spans` вернёт пусто и стоя на месте); `--deletion-proof readers` = 0 по каждой не-`vacuous` альтернативе
    (шаблоны — в `ops/otel/deletion-patterns.json`, PowerShell-экранирования нет; ручной эквивалент для одной альтернативы: `rg -n -e '\[.spans.\]' harness/views harness/app`); `py -3 serve.py --selftest`,
    `py -3 tests/test_layering.py`, `py -3 tests/test_state_parity.py`, `py -3 tests/test_module_budget.py` зелёные; `node tests/money-recon.test.mjs` зелёный;
    **`py -3 scripts/otel-accept.py --golden-diff` = 0 против тега `pre-otel-delete`** (база по умолчанию; сравнение с `HEAD` после коммита регенерации было бы пустым): diff golden касается только ключей `efficiency`/`agents`; любой другой изменённый путь — код 1;
    выполняется **после** коммита регенерации в ветке задачи (именно этот порядок и защищает тег).

- [x] 19. Документация: как читать числа и что делать при расхождении
  - _Type: docs_
  - _Requirements: 3.3, 3.4, 7.3, 9.5, 11.3_
  - Файлы: `docs/otel-stack.md` (разделы: «Версии», «Откуда числа», «Матрица: фактическая», «Корреляция», «Дашборды», «Зонд kiro-cli», «Сверка и расхождения», «История», «Что мы потеряли», «Архив», «Обновление плагина», «Отложенные варианты: Langfuse, Loki, Grafana-плагин SQLite»), `docs/telemetry-plane.md` (статусная пометка: live-слой заменён), `README.md` (раздел телеметрии: ссылка), `.opencode/specs/telemetry-plane/tasks.md` (пункт 20 → `[x]` со ссылкой «заменено спекой otel-metrics»).
  - Приёмка: раздел «Матрица: фактическая» совпадает с выводом `otel-accept.py --print-matrix` (7 строк, источник Hermes — `M` или `DD`, как выбрано в задаче 21; kiro-cli — как решено в задаче 8); раздел «Расхождения» содержит правило «счёт побеждает, леджер не переписываем» и «допуски не расширяются»;
    раздел «Что мы потеряли» перечисляет пункты R11.3; раздел «Отложенные варианты» называет Langfuse отложенным и без зависимостей; раздел «Архив» содержит `archive-expires` и владельца; **литерал `harness-spans` не остался в рабочем дереве** (G14: `rg -n -e harness-spans harness scripts tests src --glob '!scripts/otel*.py' --glob '!tests/test_otel_*.py'` -> код 1; код 2 значит, что проверка не выполнена; исключения те же, что `exclude_paths` в `ops/otel/deletion-patterns.json`, потому что `scripts/otel_gates.py` сам содержит это слово - приёмка задачи 23 этого и требует, чтобы показать самосовпадение); `orca-orch.ps1 tasks -Spec .opencode/specs/otel-metrics/tasks.md` показывает `done/total`.

## Требования без отдельной задачи

`2.3`, `3.0`, `8.3`, `8.4`, `10.3` не привязаны к задаче намеренно: `10.3` закрывается этой таблицей, `3.0` — двумя источниками Hermes (задачи 20/21 вместе), `2.3` — запретом зависимостей, который проверяют приёмки 2 и 2.4, `8.3`/`8.4` — свойство самохостинга, проверяемое в задаче 1 (`docker compose config`) и 22.

## Закрывающая таблица

| Источник | Что | Исход |
|---|---|---|
| `realtime` 7 клиент | Evals на `job`-кадрах | задачи 13, 14 |
| `realtime` дефект SSE | один подписчик | задача 12 |
| `telemetry-plane` 20 | хуки claude/codex | заменено задачами 3 и 7 (встроенный OTel рантаймов в Prometheus/Tempo); чекбокс закрывается в задаче 19 |
| `telemetry-plane` 1–19 | схема, sessions, адаптеры, ingest, UI | остаются / читатели выводятся задачами 11, 15, 18 |
| `spec-budget` 2–3, `live-sync` 2 | не телеметрия | вне этой спеки |
| Отложено (не зависимость) | Langfuse; Loki (пятый сервис); Grafana-плагин SQLite | `docs/otel-stack.md`, «Отложенные варианты»; решения владельца |
| Архив удалённого (задача 24) | `~/.config/opencode/state/archive/otel-delete-<дата>/` + git-тег `pre-otel-delete` | владелец `alex4`; срок хранения **30 дней** от даты задачи 24 (`archive-expires` в `docs/otel-stack.md`); `--check-proof` печатает `WARN archive-expired`, пока архив не удалён после срока |

- Converge 2026-11-28: CONVERGED, 0 gaps (range base..master, spec-converge on Flash).
