# Design: harness-in-vm

## Обзор

```
 ┌───────────────────────────── VM «harness» (WSL2-дистрибутив по умолчанию, Q1) ─────────────────────────────┐
 │  агенты (opencode, codex, claude, kiro, hermes) · Orca (pwsh) · писатели: harness-db.py, harness-ingest.py  │
 │      │ OTLP 127.0.0.1:4318                          │ git, файлы состояния: ~/.config/opencode/state     │
 │      ▼                                              │                                                     │
 │  ┌─ docker compose, проект `harness`, одна сеть ────┼──────────────────────────────────────────────────┐  │
 │  │ профиль observability:  otelcol :4318/:4317 ─► prometheus :9090 / tempo :3200, grafana :3000      │  │
 │  │ (без профиля):          harness :8787  serve.py: dist/ + /api/* + /api/otel/* + /api/ingest/*     │  │
 │  │                            │ читает ro-каталоги состояния; том harness-store — СВОЯ база журнала   │  │
 │  │                            └─► http://prometheus:9090 (прокси /api/otel/*)                        │  │
 │  └───────────────────────────────────────────────────────────────────────────────────────────────────┘  │
 │                                                                                                            │
 │  harness-watchdog.ps1 (timer, 10 мин):  orca terminal list --json ──POST /api/ingest/presence──►            │
 │                                         журнал  ──────────────── POST /api/ingest/events (spool) ──►       │
 │  браузер: http://127.0.0.1:8787 (проброс localhost WSL2; проверяется, не обещается)                        │
 └────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
   Windows-хост: браузер, git-реле, GitHub-токены, Docker Desktop владельца (стеком не используется после перехода)
```

Четыре положения, на которых держится конструкция:

1. **Харнесс — читатель, а не владелец фактов о работе.** Всё, что он показывает, — это файлы и SQLite, которые пишут агенты и Orca. Исключение ровно одно и оно осознанное: **база журнала принадлежит контейнеру** (R6), потому что WAL-файл, открытый с двух машин через bind mount, — это повреждение без сообщения.
2. **Пути не переводятся.** Контейнер получает те же абсолютные пути, что у агентов (`HOME=/home/orca`, `target == source`). Никакой трансляции `E:\` ↔ `/home/orca`.
3. **Присутствие приходит снаружи.** Контейнер не запускает `orca`, `pwsh` и не видит `docker.sock`; то, что знает Orca, ему **присылают** по HTTP с токеном. Без свежего снимка страница говорит «не подтверждено», а не «никого нет» (R4.3).
4. **Адреса и порты — конфигурация.** Одна таблица в `harness/config.py`, числа в `ops/harness/compose.yaml` сверяются с ней `scripts/check-compose.py`, `env.example` держит переменные.

## Что есть сегодня (измерено по коду)

- `ops/otel/compose.yaml` удаляет `harness-compose` (задача 7, W4): после неё единственный compose — `ops/harness/compose.yaml`, проект `harness`, профили `observability` (`otelcol`, `prometheus`, `tempo`, `grafana`) и `budget` (`litellm`, `litellm-db`), тома `harness-collector|prometheus|tempo|grafana|litellm-pgdata`, порты литералами `"127.0.0.1:<хост>:<контейнер>"` (`harness-compose` R2.1). **Эта спека добавляет в тот же файл седьмой сервис `harness` без профиля** и правила его монтирований; перекрытие по файлам и по контракту объявлено в `tasks.md`.
- Харнесс: `serve.py` → `harness/app/cli.py`; `DashboardServer(ThreadingHTTPServer)`, `harness/app/server.py:135`; роутинг — цепочка `if/elif` в `DashboardHandler._route` (`:289-300`), а `ROUTES` (`:60-63`) — только список для 404. `GET /api/state` и `GET /api/events` **удалены** (`server.py:22-27`): страница живёт на блок-сокете `GET /api/live` (`handlers/live.py`), кадр блока несёт `revision` (`app/realtime/live_protocol.py:130`).
- Тело запроса читает `DashboardHandler.read_body` (`server.py:233-242`) по `Content-Length` и **без предела**; `POST /api/eval-run` разбирает его `_payload` (`handlers/eval_runs.py:120-133`), ответы — `send_json` (`server.py:215-218`).
- **Аутентификации запросов в харнессе нет ни одной** (`rg -i "authorization|x-harness|hmac|compare_digest"` по `harness/` → 0 совпадений). Ingest вводит первый токен, и он не должен изменить поведение остальных маршрутов (R4.4).
- Присутствие: `harness/journal_writer/terminals.py` — единственное место, где приложение запускает внешнюю команду (`TERMINAL_COMMAND = ("orca", "terminal", "list", "--json")`, `:26`; `subprocess.run` в `:59`). Он возвращает **список `title`** либо `None` («ответ нечитаем»), и `None` — не то же, что `[]` (`:15-18`, `:31-48`). Правило связи: «диспатч жив, если его id стоит внутри `title` терминала» (`:5-7`).
- `scripts/harness-watchdog.ps1` живёт **вне git** (`C:\Users\alex4\.config\opencode\scripts\`, review-копия — `.opencode/specs/proxy-budgets/producer-watchdog.ps1`). Терминалы он **не перечисляет**: у него `Invoke-OrcaCli @('terminal','close','--terminal',$handle)` (`:178`) и чтение журнала через `py -3 scripts/harness-db.py ... query --sql` (`:131-135`), запись — `event`/`dispatch` (`:211`, `:215`). `$DbPath` по умолчанию — `state/harness.db`, путь CLI — литерал `E:\my-projects\harness-dashboard\scripts\harness-db.py` (`:65`).
- SQLite: `mode=ro` в `sources/journal.py`, `sources/transcript.py`, `sources/sessions.py` (два места); писатель — `journal_writer/schema.py` (WAL). `tests/test_readonly.py` запрещает `sqlite3.connect` без `mode=ro`-URI и файловые записи внутри `harness/` вне списка исключений; `tests/test_layering.py` держит слои (сегодня `subprocess` разрешён только `app/jobs.py`, `sources/external/` и `journal_writer/terminals.py`).
- `harness/config.py:35-36` содержит литерал `E:\my-projects\harness-lab\...` — он и есть причина, по которой таблица путей и переменных существует (задача 1).

## Канал ingest — контракт

Три маршрута, один заголовок, один токен. Все три отвечают `application/json` через `send_json` и **не** меняют поведение остальных маршрутов.

| Маршрут | Метод | Семантика отказа | Код успеха |
|---|---|---|---|
| `/api/ingest/presence` | POST | устаревший снимок **отбрасывается** (следующий тик исправит) | `202` |
| `/api/ingest/events` | POST | устаревший батч **нельзя** отбрасывать (это история) — отправитель держит spool | `202` |
| `/api/ingest/queries/sessions` | GET | недоступная база — `503`, вызывающий деградирует | `200` |

Коды отказа — общие для всех трёх: `401` (нет или не тот токен), `404` (ingest выключен), `411` (нет `Content-Length`), `413` (тело больше предела), `503` (база не пишется/не читается), `400` (тело не JSON-объект или не соответствует форме), `409` (только presence: снимок устарел). `500` на этих маршрутах запрещён: отправитель обязан различать «повтори позже» и «мой запрос плох».

Точные формы (контракт, дословно):

```jsonc
// POST /api/ingest/presence
{ "pushedAt": "2026-12-02T09:15:00Z",          // ISO-8601 UTC, обязателен
  "source":   "harness-watchdog",              // обязателен, ≤64 символа, [A-Za-z0-9_.-]
  "terminals": [                               // может быть пустым, если orca ответил "ноль"
    { "handle": "t-17",                        // обязателен
      "title":  "backend · harness-dashboard/dd-2-1",  // обязателен, непустой
      "status": "running",                     // необязателен
      "lastOutputAt": "2026-12-02T09:14:31Z",  // необязателен, ISO-8601, может быть null
      "dispatchId": "d-20261202T0900-ab12"     // необязателен; связь проверяется по журналу
    } ] }
// 202 {"accepted": 3, "pushedAt": "2026-12-02T09:15:00Z"}
// 409 {"stale": true}                 // принятый снимок строже присланного; строк не меняется

// POST /api/ingest/events
{ "source": "harness-watchdog",
  "events": [ { "id": "<sha1 или uuid, назначает отправитель>", "kind": "killed",
                "at": "2026-12-02T09:15:00Z", "payload": { } } ] }   // ≤500 за запрос
// 202 {"accepted": 2, "duplicate": 1, "cursor": "<id последнего вставленного>"}

// GET /api/ingest/queries/sessions?dispatchId=<id>
// 200 {"sessions": [{"dispatchId": "...", "turns": 41, "tokens": 812034}]}
```

Заголовки запроса: `X-Harness-Token: <секрет>` (обязателен), `Content-Type: application/json`. Токен сравнивается `hmac.compare_digest` с `HARNESS_INGEST_TOKEN`; в ответах и логах его нет никогда — `401` отвечает `{"error": "unauthorized"}` без подробностей, а причина (нет заголовка / не совпало / токен не настроен) пишется в лог **один раз за N секунд** без значения.

**Почему снимок, а не поток.** Поток требует живого соединения и висящего писателя; любая пауза на стороне хоста (сон, перезагрузка, `docker compose stop` владельцем) рвёт его и оставляет страницу на неопределённом состоянии. Снимок с TTL переживает обе стороны: строка жива **только пока её присылают заново**, а «не присылают» — это факт, который страница умеет показать словом.

**TTL и «не подтверждено».** Момент записи снимка — `received_at` (UTC, монотонно растущий: снимок с `pushedAt` не строже принятого отбрасывается `409`). Терминал подтверждён, если `now - received_at ≤ HARNESS_PRESENCE_TTL_SECONDS` (умолчание 900). Блок `agents.presence` отдаёт на строку:

| Поле | Значение |
|---|---|
| `handle`, `title`, `status`, `lastOutputAt`, `source` | из снимка |
| `receivedAt`, `ageSeconds` | из базы, `ageSeconds` считается при чтении |
| `confirmed` | `ageSeconds <= TTL` |
| `dispatchId`, `dispatchKnown` | связь по правилу «id внутри `title`», сверенная с журналом; `false` — терминал показан без диспатча |

Когда снимка нет вовсе или он старше TTL, `live_terminal_titles()` возвращает `None`, а **не** `[]`. Это то же правило, что сегодня действует для провала `orca` (`terminals.py:15-18`): reconcile не имеет права закрыть живого воркера на основании отсутствия ответа, и с TTL ничего не меняется — «старо» означает «не читал», а не «никого нет».

**Idempotency.** `events.id` назначает отправитель (sha1 от `kind|at|payload` или uuid, если sha1 недоступен); вставка — `INSERT ... ON CONFLICT(id) DO NOTHING`, ответ считает `accepted` и `duplicate`. Поэтому повтор всего батча после таймаута безопасен, и spool можно чистить по факту `2xx`, а не по логике «сколько успело дойти».

**Предел тела.** `HARNESS_INGEST_MAX_BODY_BYTES` (умолчание 262144) проверяется **до** чтения: `Content-Length` больше предела → `413` и закрыть соединение, не читая. Сегодняшний `read_body` предела не знает, и менять его для всех маршрутов нельзя: предел вводится в ingest-обработчике (иначе `/api/eval-run` теряет своё сегодняшнее поведение, которого касается `tests/test_http.py`).

## Хранилище: что переезжает и что читает вместо файла

| Что | Сегодня | После |
|---|---|---|
| `harness.db` (+`-wal`) | файл `state/harness.db`, пишут хост-процессы, читает `serve.py` на хосте | база в томе `harness-store` → `/var/lib/harness/harness.db`, **пишет только** процесс `harness` (ingest-обработчик через `journal_writer/schema.py`), читает он же в режиме `direct` |
| События с хоста | `harness-db.py event/dispatch` открывает файл | `harness-db.py --push` кладёт событие в spool; pusher отправляет батчем `POST /api/ingest/events` |
| Чтение журнала с хоста | `harness-db.py query --sql`, `harness-watchdog.ps1:131-135` | `GET /api/ingest/queries/sessions` (только watchdog) ; произвольный SQL с хоста — вне границ |
| `state/*.jsonl` (леджер, аккаунт, overhead, правила, спул плагина) | файлы | файлы же, bind `ro`; они не WAL и в том не переезжают (R12.2) |
| Снимки SQLite | — | том `harness-snapshots` (rw), только для **чужих** баз (R9.1) |

Почему база переезжает именно в контейнер, а не «в том, смонтированный и туда, и туда»: SQLite в WAL-режиме держит `-shm` и ожидает, что его блокировки разделяются ядром. Две машины (Windows-хост + VM, или VM-хост + контейнер через bind) не разделяют ни `flock`, ни отображение памяти, и повреждение наступает **без сообщения**: первый же `checkpoint` писателя даёт читающей стороне «database disk image is malformed» или тихо устаревшие страницы. Поэтому писатель и читатель базы журнала — один процесс, а другой машине остаётся HTTP.

`HARNESS_SQLITE_MODE` перестаёт быть глобальным. Режим — **параметр вызова**:

```python
MODE_ENV = "HARNESS_SQLITE_MODE"            # "direct" | "snapshot"; значение по умолчанию
SNAPSHOT_DIR_ENV = "HARNESS_SNAPSHOT_DIR"   # умолчание <tempfile.gettempdir()>/harness-snapshots

def open_readonly(path, timeout=5.0, mode=None):
    """sqlite3.Connection к `path` только на чтение.
    mode=None  -> MODE_ENV, а при её отсутствии "direct"
    direct     -> sqlite3.connect("file:<uri-path>?mode=ro", uri=True, timeout=timeout)
    snapshot   -> актуальная копия (db + -wal) под SNAPSHOT_DIR, открытая "file:<копия>?mode=ro"
    Отсутствие/недоступность источника -> sqlite3.OperationalError (как сегодня).
    Рваная копия после 3 повторов -> sqlite3.OperationalError("snapshot-torn")."""
```

Вызывающие: `sources/journal.py:open_db` → `mode="direct"` явно (своя база, писатель — этот же процесс); `sources/transcript.py` и два места в `sources/sessions.py` (`opencode.db`) → `mode="snapshot"` в контейнере, значение по умолчанию из `HARNESS_SQLITE_MODE=snapshot` (compose). Явный аргумент у журнала — не косметика: он не даст будущей правке compose сломать инвариант «своя база не копируется».

Алгоритм `snapshot` (без изменений по существу): штамп `(mtime_ns, size)` основного файла; переиспользовать копию при неизменном штампе; копия `-wal` **после** основного файла; сверка штампа основного файла и первых 32 байт `-wal` до/после; до 3 повторов, затем `snapshot-torn`; `-shm` не копируется, SQLite создаёт его сам в записываемом каталоге снимков; любая запись только под `HARNESS_SNAPSHOT_DIR` (предохранитель `_inside`).

**Отказ от `immutable=1`** остаётся в силе и по той же причине: `?immutable=1` игнорирует `-wal`, то есть молча теряет каждый ещё не сброшенный коммит — ровно то, что дашборд показывает. Тест обязан показать это рядом (R9.6).

## Команда ingest и маршрутизация в `server.py`

Сегодняшняя цепочка (`server.py:289-300`) расширяется **одной ветвью перед `otel_handler`**: `ingest_handler.handles(route)` → `ingest_handler.handle(self, ctx, route, method=method)`. Новый модуль `harness/app/handlers/ingest.py` владеет тремя маршрутами, проверкой токена, пределом тела, записью через `journal_writer/schema.py` и публикацией в хаб блоков (`app/blocks/hub.py:publish` / `Session.push`). `ROUTES` получает три имени, чтобы 404 по-прежнему перечислял всё, что сервер отвечает.

Порядок проверок внутри обработчика закреплён — от него зависят коды: (1) ingest настроен? нет → `404`; (2) метод и `Content-Length` → `411`; (3) предел тела → `413`; (4) токен → `401`; (5) JSON и форма → `400`; (6) база → `503`; (7) семантика (`409` только у presence); (8) запись и `publish`.

Отдельный контекст: `ServerContext` (`server.py:66-126`) получает `ingest` (токен, предел, TTL, путь базы) вместо чтения `os.environ` в обработчике — тот же принцип, что уже применён к `paths`/`allow_run`: второй сервер в том же процессе (это нужно `stack-accept.py --probe-ingest`) не должен делить секрет с первым.

**Схема журнала.** Таблица `presence` (`handle`, `title`, `status`, `last_output_at`, `dispatch_id`, `received_at`, `source`, `dispatch_known`) пишется снимком при каждом принятом push'е: строки с `handle`, которых нет в новом снимке, не удаляются, а получают старший `received_at` — возраст несёт информацию, которую нельзя терять. Таблица `events` **не меняет тип ключа**: `id` остаётся `INTEGER PRIMARY KEY AUTOINCREMENT`, а идентификатор отправителя живёт в новой колонке `external_id TEXT UNIQUE`, поэтому вставка — `INSERT ... ON CONFLICT(external_id) DO NOTHING` и ни один существующий читатель `events` (`sources/journal.py`) не меняется. Миграция — `ALTER TABLE events ADD COLUMN external_id TEXT` + `CREATE UNIQUE INDEX`, выполняется `journal_writer/schema.py` при открытии и идемпотентна.

## Отправитель: `harness-watchdog.ps1`

Один цикл, четыре шага, ни одного нового процесса:

1. **Сбор присутствия.** `Invoke-OrcaCli @('terminal','list','--json')` (тот же помощник, что уже закрывает терминалы на `:178`), разбор `result.terminals`. Успех → снимок; не-ноль, не-JSON, `result.truncated` → **не отправлять ничего** и записать `presence: not collected (<причина>)`.
2. **Отправка присутствия.** `POST /api/ingest/presence`, таймаут 5 с. Любой исход, кроме `202`, — одна строка `presence: not delivered (<код|причина>)`, код выхода 0. Очереди нет: следующий тик и есть повтор, устаревший снимок бесполезен.
3. **Spool событий.** По одному файлу на производителя: `state/harness-ingest-spool-<source>.jsonl`, только дописывание. Pusher помнит смещение в `state/harness-ingest-spool-<source>.cursor`, отправляет с этого места батчами по 500 до первого не-2xx и двигает курсор только после `2xx`. Перезаписи файла нет: производитель, дописавший строку между чтением и перезаписью, потерял бы её молча, а три производителя на одном файле (watchdog, `harness-db.py`, `harness-ingest.py`) гарантировали бы это. Уплотнение — только когда курсор на конце файла и производитель молчит три тика (mtime старше 30 минут): файл переименовывается и удаляется, а неудача переименования не считается потерей. Предел `HARNESS_INGEST_SPOOL_MAX_EVENTS` (20000 На файл) отбрасывает старейшие и печатает об этом одну строку.
4. **Чтение бюджета.** `GET /api/ingest/queries/sessions?dispatchId=` вместо `py -3 harness-db.py query --sql`; `503`/таймаут → сегодняшняя деградация «судим только по минутам» (`:13`), а не падение тика.

Токен: `HARNESS_INGEST_TOKEN` → иначе `/etc/harness/ingest.env` (`ИМЯ=значение`, 0640 root:orca) → иначе `ingest: no token, skipped` и код 0. В режиме A — `%USERPROFILE%\.config\opencode\secrets\harness-ingest.token`. Порт — из `scripts/harness-env.ps1` (единственная точка, где PowerShell знает умолчания; его же использует `install.ps1`).

Порядок шагов не случаен: присутствие отправляется **до** чтения бюджета, потому что страница важнее решения об убийстве, а spool — до присутствия, потому что история невосстановима, а присутствие восстановится на следующем тике само.

## Реестр монтирований

Ядро спеки. Харнесс читает ровно перечисленное; всё остальное VM контейнеру не видно. Источник — путь в VM (`<source>`), цель — тот же путь (`target == source`), режим всегда `ro`, вид всегда каталог (файл привязан к inode, а продюсеры переписывают файлы через rename).

| id | Что читается | Источник в VM (переменная → умолчание) | Кто пишет | Кто читает в харнессе | Примечания |
|---|---|---|---|---|---|
| `state` | `orca-orch.json`, `harness-ledger.jsonl`, `harness-account.jsonl`, `harness-overhead.jsonl`, `harness-rules.jsonl`, `harness-credits-pricing.json`, `harness-evals.jsonl`, `harness-agents.jsonl`, `harness-reviews/`, `harness-proposals/`, `harness-spans.jsonl` | `STATE_SRC` → `/home/orca/.config/opencode/state` | Orca, `harness-ledger.ps1`, плагин opencode | все `sources/*`, `app/blocks/reads.py`, `telemetry/live.py` | `harness.db` в этом каталоге **больше не читается** (R6.1): том `harness-store` |
| `opencode-data` | `opencode.db` (`session_v2`, `session_message`), `log/opencode.log` | `OPENCODE_DATA_SRC` → `/home/orca/.local/share/opencode` | opencode | `sources/sessions.py`, `transcript.py`, `runtimes/opencode.py`, `sources/logs.py` | WAL, снимок; **в каталоге `auth.json`**: поле `secrets`, харнесс его не открывает |
| `kiro-sessions` | `sessions/<hash>/<id>/{session.json,messages.jsonl}` | `KIRO_SESSIONS_SRC` → `/home/orca/.kiro/sessions` | kiro-cli | `runtimes/kiro.py` | Только `sessions`, не весь `~/.kiro` |
| `kiro-logs` | `logs/*/kiro.log` | `KIRO_LOGS_SRC` → `/home/orca/.kiro/logs` | kiro-cli | `sources/logs.py` | |
| `claude-projects` | `projects/**/*.jsonl` | `CLAUDE_PROJECTS_SRC` → `/home/orca/.claude/projects` | claude | `ccusage session --json` | Только `projects`, не `.credentials.json` |
| `codex-sessions` | `sessions/**/rollout-*.jsonl.zst` | `CODEX_SESSIONS_SRC` → `ops/harness/empty/` | codex | адаптер — заглушка | Слот: подключается задачей, которая напишет парсер |
| `hermes-state` | `state.db` (usage) | `HERMES_STATE_SRC` → `ops/harness/empty/` | Hermes | адаптера нет (лестница D8, задача 21 `otel-metrics`) | Монтируется каталог, содержащий `state.db`, не весь `HERMES_HOME` |
| `repos` | `<repo>/.kiro/specs/**`, `<repo>/.opencode/specs/**`, `harness-lab/evals.jsonl`, `build.json` | `VM_SRC_ROOT` → `/home/orca/src` | агенты, git | `sources/specs_on_disk.py`, `views/status.py`, `service.py` (`EVALS_PATH`) | Абсолютные пути из `orca-orch.json`; в режиме A их нет → деградация (R10.4) |
| `orca-workspaces` | ворктри диспатчей | `ORCA_WORKSPACES_SRC` → `ops/harness/empty/` (цель `/home/orca/orca/workspaces`) | Orca | `sources/specs_on_disk.py` | Слот; подтверждается измерением в VM (задача 14): если ворктри лежат внутри `VM_SRC_ROOT`, запись удаляется |
| `harness-snapshots` | снимки чужих SQLite | именованный том → `/var/cache/harness` | `harness` | `harness` | **rw, одноразовый** |
| `harness-store` | `harness.db` (+`-wal`) | именованный том → `/var/lib/harness` | `harness` | `harness` | **rw, система записи** (R12.2), не одноразовый |

Не монтируется вообще: `~/.config/opencode/secrets`, `~/.claude/.credentials.json`, `~/.codex/auth.json`, `~/.ssh`, `/etc/harness`, всё вне VM.

Необязательные слоты (`codex-sessions`, `hermes-state`, `orca-workspaces`) по умолчанию указывают на `ops/harness/empty/`, а `target` — путь VM, где источник появится: bind на несуществующий путь Docker молча создал бы каталог от root. `ops/harness/mounts.json` — машиночитаемая копия этой таблицы (`{id, sourceEnv, sourceDefault, target, mode, kind, writers, consumers, secrets, optional}`); `scripts/check-compose.py` разбирает `docker compose config --format json` и сверяет с реестром.

Контейнер `harness`: `${HARNESS_UID:-1000}:${HARNESS_GID:-1000}`, `HOME=/home/orca`, `read_only: true` корневой ФС, `tmpfs: /tmp`, `PYTHONDONTWRITEBYTECODE=1`, команда `serve.py --host 0.0.0.0 --port 8787 --no-run`, `HARNESS_SQLITE_MODE=snapshot`, `HARNESS_SNAPSHOT_DIR=/var/cache/harness`, `HARNESS_INGEST_TOKEN` из `${HARNESS_INGEST_TOKEN:?...}` (без умолчания — compose не поднимется с пустым секретом), `HARNESS_PRESENCE_TTL_SECONDS`, `HARNESS_INGEST_MAX_BODY_BYTES`, `HARNESS_STATE_DIR=/home/orca/.config/opencode/state`, `HARNESS_PROJECT_MARKERS=/my-projects/,/orca/workspaces/,/src/`.

Образ (`ops/harness/Dockerfile`, многоступенчатый): builder `node:22-slim` — `npm ci && npm run build`; runtime `python:3.14-slim` плюс `node` (копией из builder) и `ccusage`, закреплённый версией с хоста. В образе нет `tests/`, `.git`, `.orca`, `ops/harness/.env`, `/etc/harness`, `__pycache__`.

## Адреса и порты

| Семья | Кто читает | Пример | Откуда значение |
|---|---|---|---|
| Внутрисетевые | контейнеры друг друга и `harness` | `http://prometheus:9090` | `environment:` в compose; имя сервиса, порт контейнера фиксирован |
| Клиентские (с VM-шелла) | `otel-accept.py`, `stack-accept.py`, `install.ps1`, агенты, watchdog | `http://127.0.0.1:9090` | `http://${STACK_HOST}:${PROMETHEUS_PORT}` из таблицы |
| Браузерные | страница (через `/api/otel/config`) | `http://127.0.0.1:3300` | `HARNESS_GRAFANA_BASE`, пустая строка → `None` |

Таблица в `harness/config.py` (контракт, дословно — та же, что в предыдущей редакции; меняется только место сверки):

```python
STACK_PORTS = {"otlp_http": 4318, "otlp_grpc": 4317, "prometheus": 9090,
               "tempo": 3200, "grafana": 3300, "harness": 8787}
STACK_PORT_ENV = {"otlp_http": "OTLP_HTTP_PORT", "otlp_grpc": "OTLP_GRPC_PORT",
                  "prometheus": "PROMETHEUS_PORT", "tempo": "TEMPO_PORT",
                  "grafana": "GRAFANA_PORT", "harness": "HARNESS_PORT"}
STACK_HOST = os.environ.get("STACK_HOST", "127.0.0.1")

def stack_port(name):   # int: env из STACK_PORT_ENV, иначе STACK_PORTS[name]; не число -> ValueError
def stack_base(name):   # "http://%s:%d" % (STACK_HOST, stack_port(name))

PROMETHEUS_BASE = os.environ.get("HARNESS_PROMETHEUS_BASE") or stack_base("prometheus")
TEMPO_BASE      = os.environ.get("HARNESS_TEMPO_BASE")      or stack_base("tempo")
COLLECTOR_BASE  = os.environ.get("HARNESS_COLLECTOR_BASE")  or stack_base("otlp_http")
# Ровно одно присваивание (условие frontend-vue). "" -> None: Grafana не поставляется.
GRAFANA_BASE    = (os.environ["HARNESS_GRAFANA_BASE"] or None) if "HARNESS_GRAFANA_BASE" in os.environ else stack_base("grafana")
```

**Почему в compose остаются литералы, а не `${VAR}`.** `harness-compose` R2.1 закрепила форму `"127.0.0.1:<хост>:<контейнер>"` и проверяет её регуляркой в `tests/test_compose_manifest.py`; интерполяция сломала бы и требование, и тест, а выигрыш — тот же. Поэтому источник истины для **номеров** — таблица в `config.py`, сверка — `check-compose.py` (три копии: `config.py`, compose, `env.example`), а переменные `*_PORT` управляют только адресами, которые строит **код** (`stack_base`), и адресами клиентских скриптов. Для полноценной VM (Q1/Q4 не по умолчанию) адрес публикации правится одним токеном в каждой строке `ports:`; это зафиксировано как решение, а не как забытая переменная.

## Опрос, а не inotify

Механизм сегодняшнего кода остаётся прежним по существу и цитируется точно: `revision` блока — **хеш его содержимого** (`harness/app/blocks/revision.py:133`), а не счётчик; ключи отпечатков — `(mtime_ns, size)` файла и `MAX(events.id)` журнала (`harness/app/blocks/reads.py:7-10`); опрос ведёт `harness/app/blocks/scheduler.py:47-48` с шагом 0.05 с при открытом сокете и 1 с в простое; страница получает кадры блока по `/api/live`. Предыдущая редакция этой спеки ссылалась на `app/realtime/watcher.py` с «revision-счётчиком раз в секунду» — такого файла в дереве нет, и цитата исправлена (гейт 02.12.2026, блокер QB-04).

Почему не inotify: bind mount из Windows не доставляет события ФС надёжно, а тот же compose обязан работать против такого каталога в режиме A. Внутри VM inotify работал бы — и всё равно не вводится: два механизма значили бы два пути, из которых проверялся бы один.

Новое следствие ingest: `MAX(events.id)` теперь растёт **от вставки через HTTP**, а не только от файловых писателей (R4.9). Блок объявляет в `needs` метку `journal` (ключ `MAX(events.id)`) и метку `presence` (ключ `MAX(presence.received_at)`), поэтому присутствие и события попадают на страницу тем же путём, что и файловые изменения, — без нового механизма. Литеральный список `needs` в `tests/test_blocks_complete.py` обновляется вместе с блоком, иначе тест запретит новую метку.

## VM: допущения и что зависит от гипервизора

| | WSL2-дистрибутив (рекомендация Q1) | Полноценная VM (Hyper-V и т. п.) |
|---|---|---|
| Docker Engine | свой `dockerd`, `/etc/wsl.conf`: `[boot] systemd=true` | свой `dockerd`, systemd штатно |
| Автозапуск | `harness-stack.service` + `harness-presence.timer` внутри дистрибутива; дистрибутив стартует по первому `wsl -d harness` или задаче планировщика хоста | загрузка VM |
| Браузер → харнесс | проброс `localhost` WSL2: `127.0.0.1:8787` (проверяется, не обещается) | `http://<ip VM>:8787`, адрес в `ports:` и `STACK_HOST`, правило файрвола на `HARNESS_PORT` |
| DNS наружу | резолвер через хост: **вероятно** наследует заглушки; проверяет задача 14 | собственный резолвер: **возможно** не наследует; проверяет задача 14 |
| Изоляция | один kernel с остальными WSL-дистрибутивами; `automount=false`, `interop=false` | отдельное ядро, граница жёстче |
| Диск | `ext4.vhdx` растёт и сам не сжимается; бюджет стека 20 ГБ учитывать | диск фиксированного размера |
| Монтирование каталога хоста | `/mnt/c` выключен → режим A запускается на Docker Desktop хоста, а не в VM | общая папка гипервизора — отдельный риск, не нужна |

Общие допущения: Docker Engine принадлежит VM, **не** Docker Desktop (тот принадлежит владельцу, правило репозитория: исполнитель не останавливает и не перезапускает чужие контейнеры); compose запускает пользователь `ops`; пользователь агентов `orca` не в группе `docker`; контейнеры не получают `privileged` и `docker.sock`.

Юниты (задача 11): `harness-stack.service` — `Type=oneshot`, `RemainAfterExit=yes`, `User=ops`, `ExecStart=docker compose -f ops/harness/compose.yaml --profile observability up -d`; `harness-stack.timer` — `OnBootSec=1min`, `OnUnitActiveSec=10min`, тот же `up -d` (идемпотентно; остановленный контейнер он поднимает, работающий не трогает) — именно так заявленное в R11.3 восстановление становится настоящим, потому что `Type=oneshot` не принимает `Restart=` и systemd отклоняет такую комбинацию целиком; `harness-presence.timer` — `OnUnitActiveSec=10min`, `EnvironmentFile=/etc/harness/ingest.env`, `User=orca`, `ExecStart=pwsh -NoProfile -File .../harness-watchdog.ps1`. Политика `restart:` контейнеров остаётся `harness-compose` (`"no"` у ядра наблюдаемости), и в доке R11.3 прямо сказано, что перезапуск — дело таймера, а не контейнера.

**Гипотеза H1 (проверяется, не предполагается).** Сегодня `api.anthropic.com` и `api.openai.com` заглушены DNS на хосте. VM со своей сетью, возможно, их достаёт. Если достаёт — это факт для владельца, не разрешение что-либо менять: задача 14 только измеряет.

**Где работает Orca.** Внутри VM на `pwsh`, потому что он делает `git diff`, пишет брифы, коммитит — локальные файловые операции с ворктри VM. Пути в `orca-orch.json` тогда абсолютные пути VM, и контейнер видит их по тому же адресу (`repos`). Если Orca остаётся на хосте, в `orca-orch.json` оказываются `E:\...`, и спека превращает такие источники в предупреждение источника, а не в трансляцию.

## Время жизни данных

| Что | Где | Статус | Потеря |
|---|---|---|---|
| Метрики | том `harness-prometheus` (180d / 12GB, Q3) | одноразовое | история метрик в окне |
| Трейсы | том `harness-tempo` | одноразовое | история трейсов |
| Очередь коллектора | том `harness-collector` | одноразовое | ≤ `queue_size` недоставленного |
| Grafana | том `harness-grafana` | одноразовое | правки (дашборды — файлами в `ops/grafana/**`) |
| Снимки SQLite | том `harness-snapshots` | одноразовое | пересоздаются при следующем чтении |
| `litellm-pgdata` | том | одноразовое для **этой** спеки; владелец — `harness-compose` | бюджетный учёт LiteLLM — вне границ |
| `harness.db` (+`-wal`) | том `harness-store` | **система записи** | журнал диспатчей, гейтов, событий; копия — `sqlite3 .backup` |
| леджер, `orca-orch.json`, `harness-account.jsonl`, спул | ФС VM, каталог `state` | **система записи** | выгрузка — `scripts/vm/export.ps1` |
| `state/harness-ingest-spool.jsonl` | ФС VM | очередь | не история: не выгружается |

Копия журнала снимается **только** `.backup`, `VACUUM INTO` или `Connection.backup`, никогда `copy` файла: WAL-база, скопированная постранично, не содержит последних коммитов и может быть неконсистентна. Последние два способа доступны без бинарника `sqlite3` — в образе `python:3.14-slim` его нет (задача 6 ничего не доустанавливает), поэтому `scripts/vm/export.ps1` вызывает модуль Python, а каталог выгрузки монтирует явно:

```powershell
docker compose -f ops/harness/compose.yaml run --rm `
  -v "${ExportDir}:/export" --entrypoint python3 harness -c `
  "import sqlite3; s=sqlite3.connect('/var/lib/harness/harness.db'); d=sqlite3.connect('/export/harness.db'); s.backup(d); d.close(); s.close()"
```

Сервис `harness` уже несёт том `harness-store`, поэтому `run --rm` его видит; `/export` появляется только из этого `-v`. Предыдущая редакция обещала `--entrypoint sqlite3` — команда была неисполнима, и это исправлено (гейт 02.12.2026, блокер QB-07).

**Права на томах.** Именованный том инициализируется `root:root`, а контейнер идёт под `${HARNESS_UID:-1000}` — первый `harness.db` в таком томе не создастся. Поэтому образ (задача 6) создаёт `/var/lib/harness` и `/var/cache/harness` в слое через `install -d -o <uid> -g <gid>` с `ARG HARNESS_UID`/`ARG HARNESS_GID`, а compose передаёт их в `build.args` из тех же переменных, что и `user:`. Проверка — R14.2 (первый push создаёт базу, а не отвечает `503`).

## Переход

| Этап | Где что работает | Режим | Что проверяется |
|---|---|---|---|
| T0 (сегодня) | Docker Desktop + `serve.py` на хосте + `orca terminal list` внутри приложения | — | предусловия |
| T1 | `ops/harness/compose.yaml` на Docker Desktop, каталог состояния хоста смонтирован, ingest включён | A (host-mount) | `--dump-state` паритет на **одной** базе, снимок `opencode.db` через границу Windows, присутствие push'ем, опрос без inotify |
| T2 | VM создана, свой Docker Engine, стек поднят, агенты, Orca и timer в VM | B (vm-local) | `stack-accept.py`, `egress-probe.sh`, `sudo -u orca docker ps` |
| T3 | Сегодняшний стек выведен владельцем | B | — |

Переезжает: агенты, Orca, писатели, каталог состояния, compose, база журнала (в том). Остаётся: браузер, git-реле и учётные данные GitHub, Docker Desktop владельца, Godot-редактор. Откат — вернуться к предыдущему этапу; общего изменяемого состояния ровно одно (база журнала), и её копия снимается `.backup` перед переключением.

## Задачи: контракты, которые нельзя оставлять исполнителю

- **Формы ingest** — раздел «Канал ingest», таблица и три блока JSON дословно.
- **Порядок проверок и коды** — раздел «Команда ingest», пункты 1–8 дословно.
- **Правило связи присутствия с диспатчем** — «id внутри `title`»; ни одно другое правило не принимается.
- **`open_readonly(path, timeout=5.0, mode=None)`** — раздел «Хранилище» дословно.
- **Таблица портов** и запрет `${VAR}` в `ports:` с причиной.
- **`HARNESS_PROJECT_MARKERS`**: строка через запятую, пустая строка = «не задано».
- **Коды выхода** `stack-accept.py` и `check-compose.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно/неверное использование.
- **Формат строки** `egress-probe.sh`: `<host> <resolved|unresolved|sinkholed> <ip|-> <http-код|none>`; `sinkholed` — `0.0.0.0`, `127.0.0.0/8`, `::1`.
- **Порядок тика pusher'а**: spool → presence → бюджет; при недоступном харнессе — исход `presence: not delivered`, код 0.

## Риски и границы честности

- Размер `opencode.db` не измерен: R9.7 задаёт порог 1 секунда на «копия + открытие»; не уложился — стоп-пункт, не повод ослабить порог.
- Переезд базы журнала в том — **необратимо меняет** ответ на вопрос «где истина»: до этой спеки `harness.db` лежал в `state/` на ФС, после — в томе. Выгрузка обязана стать частью принимаемого состояния, иначе потеря тома теряет журнал.
- `harness-watchdog.ps1` живёт вне git: правка существует только на машине, review-копия — единственное, что видит гейт. Задача 13 обязана обновить обе копии одним содержимым, иначе ревью судит не то, что работает.
- Произвольный SQL с хоста (`harness-db.py query --sql`) после переезда базы недоступен: маршрут `queries/sessions` покрывает единственного известного читателя (watchdog). Если найдётся второй, это отдельная задача, а не повод открыть SQL по HTTP.
- `ccusage` в образе удваивает размер runtime-слоя (node); альтернатива — вес как файл от таймера VM — меняет `sources/external/ccusage.py` и не берётся здесь.
- Режим A на Docker Desktop зависит от того, как Docker Desktop монтирует Windows-каталог (скорость, регистр, права): проверяется и документируется, производительность не гарантируется.
- Токен ingest — первый секрет, который приложение вообще знает. Если он утечёт в лог или в кадр `/api/live`, это дефект, а не удобство: R4.5 запрещает, и `stack-accept.py --probe-ingest` проверяет отсутствие токена в телах ответов.
