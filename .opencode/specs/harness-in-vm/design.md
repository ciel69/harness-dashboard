# Design: harness-in-vm

## Обзор

```
 Windows-хост (доверенная зона)                  VM «harness» (WSL2-дистрибутив по умолчанию, Q1)
 ───────────────────────────────                 ──────────────────────────────────────────────────────────────
 браузер ─ http://127.0.0.1:8787 ──(проброс)──►  ┌─ docker compose, проект `otel`, одна сеть ──────────────────┐
 git-реле, GitHub-токены, Docker Desktop         │  harness   :8787  serve.py: dist/ + /api/* + /api/otel/*    │
 (владельца, стек не использует после перехода)  │     │  читает ro-каталоги состояния, снимки SQLite           │
                                                 │     └─► http://prometheus:9090  (прокси /api/otel/*)         │
                                                 │  otelcol   :4318/:4317 ──► prometheus :9090 / tempo :3200   │
                                                 │  grafana   :3000 → host :3300  (профиль, выкл. по умолч.)    │
                                                 └──────────────────────────────────────────────────────────────┘
                                                   ▲ OTLP на 127.0.0.1:4318 (опубликован на loopback VM)
                                                 агенты (opencode, codex, claude, kiro, hermes) · Orca (pwsh) ·
                                                 писатели: harness-db.py, harness-ingest.py (таймер), плагин opencode
                                                 ──► ~/.config/opencode/state, ~/.local/share/opencode, ~/.kiro/…
                                                     (файловая система VM; контейнер видит её read-only)
```

Три положения, на которых держится конструкция:

1. **Харнесс — читатель, а не сервер с собственным состоянием.** Всё, что он показывает, — это файлы и SQLite, которые пишут агенты и Orca. Контейнеру нужны чужие пути, поэтому каждый путь — явное решение (реестр ниже).
2. **Пути не переводятся.** Контейнер получает те же абсолютные пути, что у агентов (`HOME=/home/orca`, `target == source`). Никакой трансляции `E:\` ↔ `/home/orca`: она бы поселила два источника истины о том, где лежит файл.
3. **Адреса и порты — конфигурация.** Одна таблица в коде, одни имена переменных в compose, один `env.example`; тест держит три копии умолчаний равными.

## Что есть сегодня (измерено по коду)

- `ops/otel/compose.yaml`: проект `name: otel`, сервисы `otelcol` (4317/4318), `prometheus` (9090), `tempo` (3200), `grafana` (хост 3300 → контейнер 3000); порты на `127.0.0.1`; `restart: "no"` (а `docs/otel-stack.md` утверждает `unless-stopped`); Prometheus `--storage.tsdb.retention.time=180d`, `--storage.tsdb.retention.size=12GB`; тома `otel-collector`, `otel-prometheus`, `otel-tempo`, `otel-grafana`.
- Внутрисетевые адреса уже именами: `otlphttp/prometheus` → `http://prometheus:9090/api/v1/otlp`, scrape `otelcol:8888`; datasources Grafana — `http://prometheus:9090`, `http://tempo:3200`.
- Литералы снаружи сети: `scripts/otel-accept.py` (`PROM`, `TEMPO`, `GRAFANA`, `COLLECTOR`: `127.0.0.1:9090/3200/3300/4318`), `scripts/otel_gates.py` (`COLLECTOR`, `TEMPO`), `ops/otel/install.ps1` (4318, 3200, 9090), `ops/grafana/export.ps1` (`3300`), `compose.yaml` (`3300:3000`). После `frontend-vue` добавятся `PROMETHEUS_BASE` (`127.0.0.1:9090`) и `GRAFANA_BASE` (`127.0.0.1:3000`, **порт 3000 — тот самый, который оказался чужим**); эта спека переопределяет умолчание `GRAFANA_BASE` на таблицу портов (3300).
- Харнесс: `serve.py` → `harness/app/cli.py`; `--host` умолчание `127.0.0.1`; `allow_run = (not --no-run) and host in LOOPBACK`; статика из `BASE_DIR` (`index.html`, `dist/app.js`, `styles.css`, `README.md`); маршруты `/`, `/api/state`, `/api/events`, `/health`, `/api/eval-*`.
- Опрос: `harness/app/realtime/watcher.py` — `fingerprint = (MAX(events.id), {name: (mtime_ns, size)})` по `WATCHED_FILES` (`harness-ledger.jsonl`, `harness-overhead.jsonl`, `harness-rules.jsonl`, `harness-credits-pricing.json`, `harness-account.jsonl`, `orca-orch.json`, `harness-evals.jsonl`); `revision` — счётчик в процессе, первый тик всегда «изменение».
- SQLite: `mode=ro` в `sources/journal.py:108`, `sources/transcript.py:88`, `sources/sessions.py:136` и `:250`; писатель — `journal_writer/schema.py:195` (WAL). `tests/test_readonly.py` запрещает `sqlite3.connect` без `mode=ro`-URI и файловые записи/удаления внутри `harness/` вне списка исключений.

## Адреса и порты

Две семьи адресов, которые нельзя смешивать:

| Семья | Кто читает | Пример | Откуда значение |
|---|---|---|---|
| Внутрисетевые | контейнеры друг друга и `harness` | `http://prometheus:9090` | `environment:` в compose; имя сервиса, порт контейнера фиксирован |
| Клиентские (с VM-шелла) | `otel-accept.py`, `stack-accept.py`, `install.ps1`, агенты | `http://127.0.0.1:9090` | `http://${STACK_HOST}:${PROMETHEUS_PORT}` из таблицы |
| Браузерные | страница (через `/api/otel/config`) | `http://127.0.0.1:3300` | `HARNESS_GRAFANA_BASE`, пустая строка → `None` (Grafana не поставляется) |

Таблица в `harness/config.py` (контракт, дословно):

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

Compose публикует так: `"${STACK_BIND_ADDR:-127.0.0.1}:${PROMETHEUS_PORT:-9090}:9090"`; внутренний порт контейнера не конфигурируется (иначе скрейп и datasources тоже стали бы переменными без выигрыша). Литерал «адрес:порт» нигде, кроме внутренних портов контейнеров, не встречается: проверка `rg "127\.0\.0\.1:[0-9]{4}"`.

Параметр `STACK_BIND_ADDR` (куда compose публикует) и `STACK_HOST` (куда клиент ходит) — разные: для WSL2 оба `127.0.0.1`; для полноценной VM `STACK_BIND_ADDR=<ip VM>` и `STACK_HOST=<ip VM>` (Q4).

`/api/otel/*` не требует CORS: браузер говорит с одним origin (`harness`), прокси ходит в Prometheus по `http://prometheus:9090` изнутри сети. Прямого пути браузер → Prometheus нет, и `Access-Control-Allow-Origin` в ответах не появляется (тест в `stack-accept.py`).

## Состав сервисов

| Сервис | Статус | Порт хоста (умолчание) | Примечание |
|---|---|---|---|
| `otelcol` | обязателен | `127.0.0.1:4318`, `:4317` | единственный вход агентов; на loopback VM конфиги агентов не меняются |
| `prometheus` | обязателен | `127.0.0.1:9090` | OTLP-приёмник; прокси харнесса читает по имени |
| `tempo` | обязателен | `127.0.0.1:3200` | трейсы; нужен `otel-accept.py` и спанам диспатча |
| `harness` | обязателен | `127.0.0.1:8787` | `serve.py`, один origin; новый |
| `grafana` | **профиль `grafana`, выкл. по умолчанию (Q2)** | `127.0.0.1:3300` | консоль ad-hoc запросов; графики рисует фронтенд |

Grafana поставляется как профиль, потому что фронтенд (`frontend-vue`) строит продуктовые графики сам по `/api/otel/*`, а Grafana остаётся нужной для приёмки (`otel-accept.py --panel`), дашборда `otel-tokens` и ad-hoc запросов к трейсам. Выключенная по умолчанию, она не тратит 512 МБ; включение — `COMPOSE_PROFILES=grafana` в `.env`. Пока профиль выключен, `GRAFANA_BASE=None`, `GET /api/otel/config` отдаёт `{"grafanaBase": null}`, фронтенд скрывает ссылки (задача 7).

## Реестр монтирований

Это ядро спеки. Харнесс читает ровно перечисленное; всё остальное VM контейнеру не видно. Источник — путь в VM (`<source>`), цель — тот же путь (`target == source`), режим всегда `ro`, вид всегда каталог. Файл не монтируется: монтирование файла привязано к inode, а продюсеры (`harness-ledger.ps1`, Orca) переписывают файлы через временный файл и rename — контейнер увидел бы вечно старый.

| id | Что читается (из кода) | Источник в VM (переменная → умолчание) | Кто пишет | Кто читает в харнессе | Примечания |
|---|---|---|---|---|---|
| `state` | `orca-orch.json`, `harness-ledger.jsonl`, `harness-account.jsonl`, `harness-overhead.jsonl`, `harness-rules.jsonl`, `harness-credits-pricing.json`, `harness-evals.jsonl`, `harness-agents.jsonl`, `harness-reviews/`, `harness-proposals/`, `harness-spans.jsonl` (спул плагина), `harness.db` (+`-wal`) | `STATE_SRC` → `/home/orca/.config/opencode/state` | Orca, `harness-db.py`, `harness-ingest.py`, `harness-ledger.ps1`, плагин opencode | все `sources/*`, `watcher.py`, `telemetry/live.py` | Каталог целиком; `harness.db` — WAL, читается снимком (Requirement 6); спул читается по смещению (`telemetry/live.py`), без блокировок |
| `opencode-data` | `opencode.db` (`session_v2`, `session_message`), `log/opencode.log` | `OPENCODE_DATA_SRC` → `/home/orca/.local/share/opencode` | opencode | `sources/sessions.py`, `transcript.py`, `runtimes/opencode.py`, `sources/logs.py` | WAL, снимок; **в каталоге лежит `auth.json` (ключ провайдера)**: поле `secrets`, харнесс его не открывает (`rg auth\.json harness` пусто); ключ — отдельный ключ VM (`docs/vm-environment.md` 2.6) |
| `kiro-sessions` | `sessions/<hash>/<id>/{session.json,messages.jsonl}` | `KIRO_SESSIONS_SRC` → `/home/orca/.kiro/sessions` | kiro-cli | `runtimes/kiro.py` | Только `sessions`, не весь `~/.kiro`: в нём настройки и токены |
| `kiro-logs` | `logs/*/kiro.log` | `KIRO_LOGS_SRC` → `/home/orca/.kiro/logs` | kiro-cli | `sources/logs.py` | |
| `claude-projects` | `projects/**/*.jsonl` (433 файла, 1.86 ГБ) | `CLAUDE_PROJECTS_SRC` → `/home/orca/.claude/projects` | claude | `ccusage session --json` (`sources/external/ccusage.py`) | Только `projects`, не `.credentials.json`. Адаптер `claude` — заглушка и не читает ничего; монтирование нужно ccusage (вес для разнесения счёта plusvibe) |
| `codex-sessions` | `sessions/**/rollout-*.jsonl.zst` (1.78 ГБ) | `CODEX_SESSIONS_SRC` → `ops/otel/empty/` (пустой каталог) | codex | адаптер `codex` — заглушка | Слот зарезервирован: подключается задачей, которая напишет парсер; сегодня монтировать 1.78 ГБ ради ничего не читающего кода незачем |
| `hermes-state` | `state.db` (usage), опционально JSON usage-файл для `filelog` | `HERMES_STATE_SRC` → `ops/otel/empty/` | Hermes | адаптера в харнессе нет; задача 21 `otel-metrics` (лестница D8) | Слот: монтируется **каталог, содержащий `state.db`**, не весь `HERMES_HOME` (там `config.yaml` и ключи). Реальный путь в VM измеряется при выборе ступени, не угадывается |
| `repos` | `<repo>/.kiro/specs/**`, `<repo>/.opencode/specs/**`, `harness-lab/evals.jsonl`, `build.json` самого репозитория | `VM_SRC_ROOT` → `/home/orca/src` | агенты, git | `sources/specs_on_disk.py`, `views/status.py`, `service.py` (`EVALS_PATH`) | Корни репозиториев приходят из `orca-orch.json` как абсолютные пути; в режиме A (Windows) этих путей в контейнере нет → деградация (Requirement 7.4). Секреты в репозиториях вне политики (в истории `.env`, `*.key`, `*.pem` нет) |
| `orca-workspaces` | ворктри диспатчей (если спека лежит в ворктри) | `ORCA_WORKSPACES_SRC` → `ops/otel/empty/` (цель `/home/orca/orca/workspaces`) | Orca | `sources/specs_on_disk.py` | Слот, подтверждается измерением в VM на задаче 8: если ворктри лежат внутри `VM_SRC_ROOT`, запись удаляется |
| `harness-snapshots` | снимки SQLite | именованный том → `/var/cache/harness` | `harness` | `harness` | **rw, одноразовый**; не tmpfs: tmpfs считается в `mem_limit` контейнера, а снимок `opencode.db` может быть большим |

Не монтируется вообще: `~/.config/opencode/secrets`, `~/.claude/.credentials.json`, `~/.codex/auth.json`, `~/.ssh`, всё вне VM.

Необязательные слоты (`codex-sessions`, `hermes-state`, `orca-workspaces`) по умолчанию указывают на пустой каталог `ops/otel/empty/`, а `target` — путь VM, где источник появится (`/home/orca/.codex/sessions`; `/home/orca/orca/workspaces`; для Hermes до подключения — `/home/orca/.hermes-state`): bind на несуществующий путь Docker молча создал бы пустой каталог от root, а слот должен быть явным. Как только `*_SRC` слота задан реальным путём, он обязан совпасть с `target` (проверяет `check-compose.py`). Обязательные источники (`state`, `opencode-data`, `kiro-*`, `claude-projects`, `repos`) создаёт `provision.sh` (`install -d -o orca`), чтобы Docker не создавал их от root.

`ops/otel/mounts.json` — машиночитаемая копия этой таблицы: `{id, sourceEnv, sourceDefault, target, mode, kind, writers, consumers, secrets, optional}`. `scripts/check-compose.py` разбирает `docker compose config --format json` и сверяет с реестром (generated-pattern, как у `currency.generated.yaml`: два представления, один проверяющий их равенство).

Контейнер `harness`: пользователь `${HARNESS_UID:-1000}:${HARNESS_GID:-1000}` (uid агентов, иначе каталог `0700` не читается), `HOME=/home/orca`, `read_only: true` корневая ФС, `tmpfs: /tmp`, `PYTHONDONTWRITEBYTECODE=1`, команда `serve.py --host 0.0.0.0 --port 8787 --no-run`.

Образ (`ops/harness/Dockerfile`, многоступенчатый): builder `node:22-slim` — `npm ci && npm run build`; runtime `python:3.14-slim` (точный тег фиксируется при сборке по `py -3 --version` разработки) плюс `node` (копией из builder) и `ccusage`, закреплённый версией с хоста. В образе нет `tests/`, `.git`, `.orca`, `ops/otel/.env`, `__pycache__`.

## SQLite: снимок, не `immutable`

Решение: **снимок-копия перед чтением** (`HARNESS_SQLITE_MODE=snapshot` в контейнере). Режима `immutable` нет.

| | `?immutable=1` | снимок-копия |
|---|---|---|
| Что делает | читает основной файл как неизменяемый, **игнорирует `-wal`** | копирует основной файл и `-wal` в каталог снимков, открывает копию `mode=ro` |
| Режим отказа 1 | молча теряет каждый коммит, ещё не сброшенный checkpoint'ом (в WAL это последние минуты работы агентов — ровно то, что дашборд показывает) | копия стоит места (≈ размер базы + `-wal`) и времени (O(размер) при смене основного файла) |
| Режим отказа 2 | если писатель сделает checkpoint во время чтения, результат не определён (битые страницы или строки из разных моментов) без единого сообщения | может быть устаревшей на период между копией и чтением; чинится тем, что ключ перекопирования — штамп источника |
| Режим отказа 3 | — | рваная копия: checkpoint между копией основного файла и копией `-wal` смешивает два момента; обнаруживается сверкой штампа основного файла и 32-байтового заголовка `-wal` до/после |
| Итог | отвергнут: ошибка тихая и неотличимая от верных данных | принят: ошибка громкая (`snapshot-torn`) и самоисцеляется на следующем чтении |

Почему снимок верен и в VM, где монтирование локальное и `mode=ro` напрямую «работал бы»: каталог смонтирован `:ro`, а чтение WAL-базы требует `-shm`; если писатель закрылся, `-shm` и `-wal` исчезают, и открыть WAL-базу read-only на read-only каталоге нельзя. Тот же compose обязан работать против смонтированного каталога Windows-хоста (режим A), где разделяемая память `-shm` через граничную файловую систему ненадёжна. Одна механика на оба режима проще, чем две.

Контракт модуля `harness/sources/sqlite_snapshot.py`:

```python
MODE_ENV = "HARNESS_SQLITE_MODE"            # "direct" | "snapshot"; умолчание "direct"
SNAPSHOT_DIR_ENV = "HARNESS_SNAPSHOT_DIR"   # умолчание <tempfile.gettempdir()>/harness-snapshots

def open_readonly(path, timeout=5.0):
    """sqlite3.Connection к `path` только на чтение.
    direct:   sqlite3.connect("file:<uri-path>?mode=ro", uri=True, timeout=timeout)  # ровно как сегодня
    snapshot: актуальная копия (db + -wal) под SNAPSHOT_DIR, открытая "file:<копия>?mode=ro".
    Отсутствие/недоступность источника -> sqlite3.OperationalError (как сегодня).
    Рваная копия после 3 повторов -> sqlite3.OperationalError("snapshot-torn")."""
```

Алгоритм `snapshot`:

1. `a = stamp(db)` = `(mtime_ns, size)`; `w = stamp(db-wal)` или `None`.
2. Если `a` равен штампу кэшированной копии основного файла — переиспользовать её; иначе скопировать основной файл (`shutil.copyfile`) во временное имя, затем `os.replace` в `<snapdir>/<sha1(path)>/db`.
3. Если есть `-wal` — прочитать первые 32 байта (заголовок, соли), скопировать `-wal` в `<snapdir>/<sha1(path)>/db-wal`; нет `-wal` — удалить старую копию `db-wal`.
4. Сверить: `stamp(db) == a` и первые 32 байта `-wal` совпали с прочитанными в шаге 3. Нет — повторить с шага 1 (до 3 раз), затем `snapshot-torn`.
5. Открыть `file:<snapdir>/<sha1(path)>/db?mode=ro`; `-shm` SQLite создаёт сам в каталоге снимков (он записываемый).
6. Не копируется `-shm`; одновременно хранится одна копия на источник; запись происходит только под `HARNESS_SNAPSHOT_DIR` (функция `_inside(snapdir, p)` — предохранитель, отказывает любую запись вне каталога).

Почему в проверку входит штамп **основного файла**, а не `-wal`: добавление кадров в `-wal` — норма и не рвёт копию (копия `-wal`, сделанная позже основного файла, содержит надмножество кадров); рвёт только checkpoint, а он меняет основной файл и перезапускает `-wal` с новыми солями. Поэтому на живой записи без checkpoint снимок не повторяется впустую.

`tests/test_readonly.py` получает запись для `sources/sqlite_snapshot.py` с причиной «читательская копия: пишет только под `HARNESS_SNAPSHOT_DIR`»; `tests/test_layering.py` — строку слоя `sources` для нового модуля.

## Опрос, а не inotify

Конструкция `watcher.py` остаётся ровно такой, какая есть: тик раз в секунду, `(mtime_ns, size)` на файл и `SELECT MAX(events.id)` журнала, `revision` растёт на 1 при сдвиге отпечатка, `sse.hold` сравнивает `revision` с собственным. Это сознательно: bind mount из Windows в контейнер не доставляет события ФС надёжно, а тот же compose обязан работать против такого каталога в режиме A. Внутри VM inotify работал бы — и всё равно не вводится: два механизма значили бы два пути, из которых проверялся бы один.

Следствия, которые закреплены:

- монтируются каталоги, а не файлы (см. выше) — иначе замена файла rename'ом невидима и опрос;
- тик журнала идёт через `open_readonly`, то есть через снимок: `harness.db` мал, а копия не делается, пока штамп источника не сдвинулся;
- `revision` монотонен только в пределах процесса: после перезапуска контейнера он начинается заново; клиент сравнивает на неравенство, не на порядок (так работает `sse.hold`) — спека этого не меняет.

## VM: допущения и что зависит от гипервизора

| | WSL2-дистрибутив (рекомендация Q1) | Полноценная VM (Hyper-V и т. п.) |
|---|---|---|
| Docker Engine | свой `dockerd` в дистрибутиве, `/etc/wsl.conf`: `[boot] systemd=true` | свой `dockerd`, systemd штатно |
| Автозапуск | `harness-stack.service` внутри дистрибутива; сам дистрибутив стартует по первому `wsl -d harness` или задаче планировщика хоста | загрузка VM |
| Браузер → харнесс | проброс `localhost` WSL2: `127.0.0.1:8787` на хосте (проверяется, не обещается) | `http://<ip VM>:8787`, `STACK_BIND_ADDR`/`STACK_HOST` = адрес VM, правило файрвола на `HARNESS_PORT` (и `GRAFANA_PORT`) |
| DNS наружу | резолвер через хост: **вероятно** наследует его заглушки; проверяет задача 10 | собственный резолвер VM: **возможно** не наследует заглушки; проверяет задача 10 |
| Изоляция | один kernel с остальными WSL-дистрибутивами; `automount=false`, `interop=false` из `docs/vm-environment.md` | отдельное ядро, граница жёстче |
| Диск | `ext4.vhdx` растёт и сам не сжимается; бюджет стека 20 ГБ (`docs/otel-stack.md`) учитывать | диск VM фиксированного размера |
| Монтирование каталога хоста | `/mnt/c` выключен `automount=false` → режим A запускается на Docker Desktop хоста, а не в VM | общая папка гипервизора — отдельный риск, не нужна |

Общие допущения, не зависящие от выбора: Docker Engine принадлежит VM, **не** Docker Desktop (тот принадлежит владельцу и общий для всех ворктри; правило репозитория: исполнитель не останавливает и не перезапускает чужие контейнеры); compose запускает отдельный пользователь `ops`, пользователь агентов `orca` не состоит в группе `docker` (иначе агент, получивший `docker.sock`, остановил бы собственную телеметрию и получил root на VM); контейнеры не получают `privileged` и `docker.sock`.

**Гипотеза H1 (проверяется, не предполагается).** Сегодня `api.anthropic.com` и `api.openai.com` заглушены DNS на хосте. VM со своей сетью, возможно, их достаёт. Если достаёт — это факт для владельца (например, для решения о допустимом egress в `docs/vm-environment.md`, п. 2.3), не разрешение что-либо менять: задача 10 только измеряет и не трогает DNS, `hosts` и маршруты.

**Где работает Orca.** Принято (как в `docs/vm-environment.md` 2.2): `orca-orch.ps1` на `pwsh` внутри VM, потому что он делает `git diff`, пишет брифы, коммитит — локальные файловые операции с ворктри VM. Пути в `orca-orch.json` тогда абсолютные пути VM, и контейнер видит их по тому же адресу (`repos`). Если Orca остаётся на хосте и «водит» VM снаружи, в `orca-orch.json` оказываются `E:\...` пути, а контейнер в режиме A их не видит: спека не делает такие источники рабочими, а превращает в предупреждение источника.

## Время жизни данных

| Что | Где | Статус | Потеря |
|---|---|---|---|
| Метрики | том `otel-prometheus` (180d / 12GB по умолчанию, Q3) | одноразовое | история метрик в окне; ряды восстанавливаются только живым потоком |
| Трейсы | том `otel-tempo` (180d) | одноразовое | история трейсов |
| Очередь коллектора | том `otel-collector` (`file_storage`) | одноразовое | ограниченная потеря недоставленного (≤ `queue_size`) |
| Grafana | том `otel-grafana` | одноразовое | пользовательские правки (дашборды — файлами в `ops/grafana/**`) |
| Снимки SQLite | том `harness-snapshots` | одноразовое | пересоздаются при следующем чтении |
| `harness.db`, `harness-ledger.jsonl`, `orca-orch.json`, `harness-account.jsonl`, спул | ФС VM, каталог `state` | **система записи** | настоящая потеря; выгрузка — `scripts/vm/export.ps1` из `docs/vm-environment.md` |

Compose не имеет ни одного тома для системы записи, и `check-compose.py` это проверяет (Requirement 9.2).

## Переход

| Этап | Где что работает | Режим | Что проверяется |
|---|---|---|---|
| T0 (сегодня) | Docker Desktop: проект `otel` (4 сервиса); `serve.py` на хосте; Orca и агенты на хосте | — | сквозная проверка текущего окружения, предусловие |
| T1 | Тот же Docker Desktop, новый compose с `harness` и профилем; каталоги состояния хоста смонтированы | A (host-mount) | `--dump-state` паритет, снимки SQLite через границу Windows, опрос без inotify |
| T2 | VM создана, свой Docker Engine, compose поднят, агенты и Orca переехали (по `docs/vm-environment.md`) | B (vm-local) | `stack-accept.py`, `egress-probe.sh`, `sudo -u orca docker ps` |
| T3 | Сегодняшний стек Docker Desktop выведен владельцем | B | — |

Что **переезжает**: агенты, Orca, писатели (`harness-db.py`, таймер `harness-ingest.py`, плагин opencode), каталог состояния, compose. Что **остаётся на хосте**: браузер, git-реле и учётные данные GitHub, Docker Desktop владельца, Godot-редактор. Откат любого этапа — вернуться к предыдущему: общего изменяемого состояния у режимов нет (режим A читает хост, режим B читает VM).

Различие режимов — только `ops/otel/.env`: в режиме A `STATE_SRC` и прочие `*_SRC` указывают на пути Docker Desktop (`/run/desktop/mnt/host/c/Users/alex4/...`), `HARNESS_UID`/`HARNESS_GID` — любые читающие, `VM_SRC_ROOT` пуст (слот на пустой каталог). Режим A проверяет собственно границу: SQLite через смонтированный Windows-каталог и опрос.

## Задачи: контракты, которые нельзя оставлять исполнителю

- **Таблица портов и переменных** — раздел «Адреса и порты» дословно.
- **Контракт `open_readonly`** — раздел «SQLite» дословно.
- **`HARNESS_PROJECT_MARKERS`**: строка через запятую, пустая строка трактуется как «не задано».
- **`HARNESS_STATE_DIR`, `HARNESS_EVALS`**: умолчания `--state-dir` и `--evals`; при отсутствии — сегодняшние (`DEFAULT_STATE_DIR`, `DEFAULT_EVALS`).
- **Коды выхода** `stack-accept.py` и `check-compose.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно/неверное использование.
- **Формат строки** `egress-probe.sh`: `<host> <resolved|unresolved|sinkholed> <ip|-> <http-код|none>`; `sinkholed` — разрешилось в `0.0.0.0`, `127.0.0.0/8`, `::1`.

## Риски и границы честности

- Размер `opencode.db` не измерен: Requirement 6.7 задаёт порог 1 секунда на «копия + открытие»; не уложился — стоп-пункт, а не повод ослабить порог.
- Путь Hermes в VM, наличие `ccusage` у владельца и проброс `localhost` WSL2 — не проверены, поэтому записаны как слоты и измерения, а не факты.
- Переопределение умолчания `GRAFANA_BASE` (3000 → таблица портов, 3300) меняет константу, принадлежащую `frontend-vue`: после задачи 1 обязательно прогоняется `py -3 tests/test_otel_handler.py` (если тест фиксирует старое умолчание, правится тест, а не код).
- `ccusage` в образе удваивает размер runtime-слоя (node); альтернатива — вес как файл от таймера VM — меняет код `sources/external/ccusage.py` и не берётся здесь.
- Тот же compose в режиме A на Docker Desktop зависит от того, как Docker Desktop монтирует Windows-каталог (скорость, регистр, права) — режим A проверяется и документируется, но его производительность не гарантируется.
