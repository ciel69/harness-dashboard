# Implementation Plan: harness-in-vm

_Tests: mvp_

Mode: stabilize


## Overview

Целевое состояние: один docker compose (`ops/harness/compose.yaml`, проект `harness`) в одной VM; сервис `harness` без профиля, наблюдаемость — профиль `observability`; присутствие агентов приходит в харнесс **push'ем** по HTTP с токеном, а база журнала принадлежит контейнеру. Спека исполняется **после** `harness-compose` (её задача 7 удалила `ops/otel/compose.yaml`) и после слияния `frontend-vue`.

**Тесты: `mvp`.** Механика одобрена владельцем в `docs/vm-environment.md`; тест нужен там, где поведение легко сломать молча: таблица портов (`config.py`), снимок SQLite (потеря WAL-коммитов — тихая ошибка), атрибуция проекта по маркерам, сверка compose с реестром, **приём и отказ ingest** (токен, TTL, предел тела, идемпотентность) и читатель присутствия. Один тест — один владелец поведения, без fuzz и голден-файлов. Задачи, чья суть — файл конфигурации, образ, юнит, скрипт измерения или документ, помечены `_Tests: no`: их проверяет команда приёмки.

**Правила исполнения (репозиторий).** Docker Desktop принадлежит владельцу: ни одна задача не выполняет `docker stop|down|rm|restart|kill` и не трогает чужие проекты. Приёмка «хранилище недоступно» моделируется мёртвым портом или вторым голым процессом, а не остановкой контейнера. `docker compose ... config` ничего не запускает и безопасно; поднимает стек владелец.

**Решения владельца (не исполнителя)** — Q1…Q6 в `requirements.md`: гипервизор (WSL2), Grafana профилем, потолки Prometheus, адрес браузера, судьба томов, TTL присутствия. Рекомендованные значения заложены в задачи; смена ответа правит только `.env` или помеченные в Q-таблице места.

**Секрет ingest.** `HARNESS_INGEST_TOKEN` живёт в `/etc/harness/ingest.env` (0640 root:orca), НЕ в `ops/harness/.env` (тот по контракту `harness-compose` содержит ровно девять бюджетных переменных) и никогда не попадает в git, в отчёт, в кадр `/api/live` и в тело ответа.

## Tasks

- [x] 1. Таблица портов и путей в `harness/config.py`, умолчания `--state-dir` и `--evals`
  - _Type: backend_
  - _Requirements: 2.1, 2.4, 2.5, 10.2, 10.5_
  - _Tests: mvp_
  - Файлы: `harness/config.py`, `harness/app/cli.py`, `tests/test_config_stack.py` (новый).
  - Что: в `harness/config.py` добавить **дословно** контракт из `design.md`, «Адреса и порты»: `STACK_PORTS`, `STACK_PORT_ENV`, `STACK_HOST`, `stack_port(name)`, `stack_base(name)`, `PROMETHEUS_BASE`, `TEMPO_BASE`, `COLLECTOR_BASE`, `GRAFANA_BASE`. `stack_port` читает переменную из `STACK_PORT_ENV`, при нечисловом значении бросает `ValueError`. `GRAFANA_BASE`: переменная `HARNESS_GRAFANA_BASE` задана пустой строкой → `None`; не задана → `stack_base("grafana")`; присваивание `GRAFANA_BASE` в файле **ровно одно** (если `frontend-vue` уже завела его с умолчанием `http://127.0.0.1:3000`, переопределить умолчание на таблицу, не заводя второе присваивание; `PROMETHEUS_BASE` аналогично). Литерал `E:\my-projects\harness-lab\...` (`config.py:35-36`) заменить на переменную с сегодняшним значением как умолчанием (`HARNESS_EVALS`, `HARNESS_STATE_DIR`) — путь Windows-хоста не живёт в коде, исполняемом в VM. `cli.py`: умолчание `--state-dir` — `os.environ.get("HARNESS_STATE_DIR") or DEFAULT_STATE_DIR`, умолчание `--evals` — `os.environ.get("HARNESS_EVALS") or DEFAULT_EVALS`; при незаданных переменных вывод `--dump-state` не меняется. Серии и контракт `/api/otel/*` не менять.
  - Приёмка: `py -3 tests/test_config_stack.py` — код 0 (владелец поведения: таблица и приоритет переменных; случаи: умолчания; `PROMETHEUS_PORT=9191` меняет `stack_base("prometheus")`; `HARNESS_PROMETHEUS_BASE` побеждает порт; `HARNESS_GRAFANA_BASE=""` даёт `None`; **отрицательный**: `PROMETHEUS_PORT=abc` → `ValueError`, а не молчаливое умолчание); `py -3 tests/test_otel_handler.py` — код 0 (если тест фиксирует старое умолчание `3000`, правится тест); `py -3 tests/test_state_parity.py` — код 0; `rg -c "^GRAFANA_BASE\s*=" harness/config.py` печатает `1`; `rg -n "E:\\\\" harness/config.py` — код 1.

- [x] 2. Снимок SQLite: модуль `sqlite_snapshot` с режимом на вызов и четыре читателя
  - _Type: backend_
  - _Requirements: 6.2, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8_
  - _Tests: mvp_
  - Файлы: `harness/sources/sqlite_snapshot.py` (новый), `harness/sources/journal.py`, `harness/sources/transcript.py`, `harness/sources/sessions.py` (только два места `sqlite3.connect`), `tests/test_sqlite_snapshot.py` (новый), `tests/test_readonly.py`, `tests/test_layering.py`.
  - Что: контракт **дословно** из `design.md`, «Хранилище»: `open_readonly(path, timeout=5.0, mode=None)`, `MODE_ENV = "HARNESS_SQLITE_MODE"`, `SNAPSHOT_DIR_ENV = "HARNESS_SNAPSHOT_DIR"`. Режим — **параметр вызова**: `None` → переменная → `"direct"`; `direct` — сегодняшний `file:<путь>?mode=ro`; `snapshot` — копия базы и `-wal` под `SNAPSHOT_DIR`, открытая `mode=ro`. Алгоритм `snapshot` — шесть шагов из `design.md`: штамп `(mtime_ns, size)` основного файла; копия основного файла только при сдвиге штампа; копия `-wal` **после** основного файла; сверка штампа основного файла и первых 32 байт `-wal` до/после; до 3 повторов, затем `sqlite3.OperationalError("snapshot-torn")`; `-shm` не копируется; запись только под `HARNESS_SNAPSHOT_DIR` (`_inside`). Режима `immutable` не добавлять. `journal.py:open_db` вызывает `open_readonly(..., mode="direct")` **явно** (своя база, писатель — тот же процесс): снимок своей базы запрещён R6.2. `transcript.py` и два места в `sessions.py` (`opencode.db`) — `mode="snapshot"` в контейнере, умолчание из переменной. Сохранить кодирование пути (`replace("?", "%3f")`, `db_uri`) и тип ошибки `sqlite3.OperationalError`. Соединение писателя `journal_writer/schema.py` не менять. `test_readonly.py`: запись исключения для нового модуля с причиной «читательская копия: пишет только под HARNESS_SNAPSHOT_DIR»; `test_layering.py`: строка слоя `sources`. Если на реальной `opencode.db` время «копия + открытие» ≥ 1 с — **остановиться и сообщить размер и время владельцу**, порог не расширять (9.7).
  - Приёмка: `py -3 tests/test_sqlite_snapshot.py` — код 0 (владелец поведения: видимость WAL-коммита и выбор режима; случаи: база в WAL-режиме с незакоммиченным в основной файл коммитом — снимок его **видит**; **отрицательный (доказательство отказа от `immutable`)**: `sqlite3.connect("file:<путь>?immutable=1", uri=True)` его **не видит**; `mode="direct"` на той же базе не создаёт файлов в `SNAPSHOT_DIR` (своя база не копируется); рваная копия — подмена штампа три раза подряд даёт `OperationalError("snapshot-torn")`; отсутствующий файл даёт `OperationalError`; неизменный штамп — основной файл не копируется повторно (счётчик копий); запись вне `HARNESS_SNAPSHOT_DIR` отказывает); `py -3 tests/test_readonly.py`, `py -3 tests/test_layering.py`, `py -3 tests/test_state_parity.py`, `py -3 serve.py --selftest` — все код 0; `rg -n -i "inotify|pyinotify|watchdog|fanotify|ReadDirectoryChanges" harness` — код 1; `rg -n "immutable" harness/sources/journal.py harness/sources/transcript.py harness/sources/sessions.py` — код 1.

- [x] 3. Реестр монтирований, пример окружения и пустой слот
  - _Type: backend_
  - _Requirements: 7.1, 7.4, 7.6, 12.2, 13.1_
  - _Tests: no_
  - Файлы: `ops/harness/mounts.json` (новый), `ops/harness/env.example` (новый), `ops/harness/empty/.gitkeep` (новый), `.gitignore` (только если `ops/harness/.env` ещё не перечислен — не менять иначе).
  - Что: `mounts.json` — машиночитаемая копия таблицы «Реестр монтирований» из `design.md`, **без пропусков строк**: девять читаемых слотов (`state`, `opencode-data`, `kiro-sessions`, `kiro-logs`, `claude-projects`, `codex-sessions`, `hermes-state`, `repos`, `orca-workspaces`) и два тома (`harness-snapshots` rw одноразовый, `harness-store` rw система записи); поля `{id, sourceEnv, sourceDefault, target, mode, kind, writers, consumers, optional, secrets}`; `kind` всегда `dir`, `target == sourceDefault` для обязательных путей VM, у `optional: true` слотов `sourceDefault` — `ops/harness/empty`, а `target` — путь VM; `secrets` у `opencode-data` называет `auth.json`. `env.example` — все переменные с умолчаниями и однострочным комментарием: `STACK_HOST=127.0.0.1`, `OTLP_HTTP_PORT=4318`, `OTLP_GRPC_PORT=4317`, `PROMETHEUS_PORT=9090`, `TEMPO_PORT=3200`, `GRAFANA_PORT=3300`, `HARNESS_PORT=8787`, `PROMETHEUS_RETENTION_TIME=180d`, `PROMETHEUS_RETENTION_SIZE=12GB`, `COMPOSE_PROFILES=`, `HARNESS_UID=1000`, `HARNESS_GID=1000`, `HARNESS_SQLITE_MODE=snapshot`, `HARNESS_SNAPSHOT_DIR=/var/cache/harness`, `HARNESS_PRESENCE_TTL_SECONDS=900`, `HARNESS_INGEST_MAX_BODY_BYTES=262144`, `HARNESS_INGEST_SPOOL_MAX_EVENTS=20000`, `HARNESS_PROJECT_MARKERS=/my-projects/,/orca/workspaces/,/src/`, `HARNESS_GRAFANA_BASE=` (пусто = Grafana не поставляется), все `*_SRC` из реестра, и строка-комментарий, что `HARNESS_INGEST_TOKEN` здесь **не живёт** (`/etc/harness/ingest.env`). Секретов в файле нет.
  - Приёмка: `node -e "const m=JSON.parse(require('fs').readFileSync('ops/harness/mounts.json','utf8'));const a=m.mounts||m;process.exit(a.length===11&&a.every(x=>x.id&&x.target&&x.kind==='dir')?0:1)"` — код 0; `node -e "const t=require('fs').readFileSync('ops/harness/env.example','utf8');process.exit(['STACK_HOST','PROMETHEUS_PORT','GRAFANA_PORT','HARNESS_PORT','PROMETHEUS_RETENTION_SIZE','HARNESS_SQLITE_MODE','HARNESS_PRESENCE_TTL_SECONDS','HARNESS_INGEST_MAX_BODY_BYTES'].every(k=>t.includes(k+'='))?0:1)"` — код 0; **отрицательный**: `rg -n -i "password|secret|token=|api[_-]?key" ops/harness/env.example` — код 1.

- [x] 4. Атрибуция проекта по маркерам из конфигурации
  - _Type: backend_
  - _Requirements: 10.3, 10.4_
  - _Tests: mvp_
  - Файлы: `harness/sources/sessions.py` (только `PROJECT_MARKERS` и `project_of`), `tests/test_sessions_origin.py`.
  - Что: `PROJECT_MARKERS` строится из `HARNESS_PROJECT_MARKERS` (список через запятую, пробелы вокруг элементов отбрасываются, пустая строка и незаданная переменная = `("/my-projects/", "/orca/workspaces/")`). Контракт `project_of(directory)` не меняется: маркер называет каталог сразу после себя; всё остальное — `(unattributed)`. Источники, зависящие от несуществующих в окружении путей (`E:\...` из `orca-orch.json` в контейнере), сообщают проблему источника и не роняют ни `/health`, ни блок-сокет; транслировать пути нельзя.
  - Приёмка: `py -3 tests/test_sessions_origin.py` — код 0 (случаи: без переменной `/home/orca/src/harness-dashboard` → `(unattributed)`; с `/my-projects/,/orca/workspaces/,/src/` → проект `harness-dashboard`; `/my-projects/x` по-прежнему `x`; **отрицательный**: путь `E:\my-projects\x` при незаданной переменной не ломает чтение; блок/`/health` по `orca-orch.json` с несуществующими путями — рабочие и с проблемой источника); `py -3 tests/test_state_parity.py` — код 0.

- [x] 5. Адреса стека в скриптах — из конфигурации, не литералами
  - _Type: backend_
  - _Requirements: 1.4, 2.3, 3.4_
  - _Tests: no_
  - Файлы: `scripts/otel-accept.py`, `scripts/otel_gates.py`, `ops/otel/install.ps1`, `ops/grafana/export.ps1`.
  - Что: `otel-accept.py` и `otel_gates.py` берут `PROM`, `TEMPO`, `GRAFANA`, `COLLECTOR` из `harness.config` (`PROMETHEUS_BASE`, `TEMPO_BASE`, `GRAFANA_BASE`, `COLLECTOR_BASE`); `GRAFANA_BASE is None` — `--panel` завершается **кодом 2**, не 1. `install.ps1` и `export.ps1` порты читают через `scripts/harness-env.ps1`, при его отсутствии — из строк `<ИМЯ>=<число>` файла `ops/harness/env.example` (единственное документированное место умолчаний вне `config.py`; равенство трёх копий держит задача 14). Литералов «127.0.0.1:число» не остаётся; коды выхода `otel-accept.py` (0/1/2) не меняются.
  - Приёмка: `rg -n "127\.0\.0\.1:[0-9]{4}" harness scripts/otel-accept.py scripts/otel_gates.py ops/otel/install.ps1 ops/grafana/export.ps1` — код 1 (область — именно этот список, а не весь `scripts`: R2.3 и Non-Goals называют два чужих файла); `py -3 scripts/otel-accept.py --print-matrix` — код 0 (режим без сети); `py -3 tests/test_otel_accept.py` и `py -3 tests/test_otel_gates.py` — код 0; **отрицательный**: `$env:HARNESS_GRAFANA_BASE=''; py -3 scripts/otel-accept.py --panel otel-tokens` — код 2, а не 1.

- [x] 6. Образ `harness`: многоступенчатая сборка без лишнего
  - _Type: backend_
  - _Requirements: 1.4, 1.5, 7.2_
  - _Tests: no_
  - Файлы: `ops/harness/Dockerfile` (новый), `.dockerignore` (новый или дополнение).
  - Что: builder `node:22-slim` — `npm ci` и `npm run build`; runtime `python:3.14-slim` (точный тег по `py -3 --version` разработки) — копирует `harness/`, `serve.py`, `index.html`, `styles.css`, `README.md`, `dist/` и собранный `web/dist`; `ccusage` — в runtime-слой вместе с `node`, версия закреплена. **Каталоги томов создаются здесь**: `ARG HARNESS_UID=1000`, `ARG HARNESS_GID=1000` и `RUN install -d -o "$HARNESS_UID" -g "$HARNESS_GID" /var/lib/harness /var/cache/harness` — иначе именованный том инициализируется `root:root`, а контейнер идёт под uid 1000 и первый `harness.db` не создастся (R6.1, гейт QB-05). Ни `tests/`, ни `.git`, ни `.orca`, ни `ops/harness/.env`, ни `/etc/harness`, ни `__pycache__`, ни `node_modules`. `ENTRYPOINT ["python3","serve.py"]`, `CMD ["--host","0.0.0.0","--port","8787","--no-run"]`, `ENV PYTHONDONTWRITEBYTECODE=1`; пользователь не root (uid задаёт compose). Образ **собирается и не запускается** здесь (`docker build` разрешён, `run`/`up` — нет).
  - Приёмка: `docker build -f ops/harness/Dockerfile -t harness-dashboard:vm-check .` — код 0; **отрицательный**: `docker run --rm --entrypoint sh harness-dashboard:vm-check -c "test ! -e tests && test ! -e .git && test ! -e ops/harness/.env"` — код 0; `docker run --rm --entrypoint sh harness-dashboard:vm-check -c "ls -ldn /var/lib/harness /var/cache/harness | grep -c ':1000:'"` — печатает `2` (оба каталога принадлежат uid 1000); `rg -n "127\.0\.0\.1:[0-9]{4}" dist/app.js` — код 1 или файл отсутствует (сначала `npm run build`).

- [x] 7. `ops/harness/compose.yaml`: сервис `harness`, тома, переменные, регулярка манифеста
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.5, 1.6, 2.2, 2.6, 3.1, 3.2, 3.3, 3.5, 7.2, 10.1, 12.2, 12.4_
  - _Tests: no_
  - Файлы: `ops/harness/compose.yaml`, `tests/test_compose_manifest.py` (`harness-compose`, задача 4 — перекрытие объявлено), `ops/otel/prometheus.yml` (только флаги retention при Q3).
  - Что: `name: harness` сохранить; шесть сервисов `harness-compose` не трогать по существу; добавить седьмой сервис `harness` **без профиля** (`build: {context: ../.., dockerfile: ops/harness/Dockerfile, args: {HARNESS_UID: "${HARNESS_UID:-1000}", HARNESS_GID: "${HARNESS_GID:-1000}"}}`, `user: "${HARNESS_UID:-1000}:${HARNESS_GID:-1000}"`, `read_only: true`, `tmpfs: [/tmp]`, `depends_on: [prometheus]`, публикация `${HARNESS_PORT}` только на `127.0.0.1` литералом — форма R2.1). `environment`: `HOME=/home/orca`, `HARNESS_PROMETHEUS_BASE=http://prometheus:9090`, `HARNESS_TEMPO_BASE=http://tempo:3200`, `HARNESS_COLLECTOR_BASE=http://otelcol:4318`, `HARNESS_GRAFANA_BASE=${HARNESS_GRAFANA_BASE-}`, `HARNESS_SQLITE_MODE=${HARNESS_SQLITE_MODE:-snapshot}`, `HARNESS_SNAPSHOT_DIR=/var/cache/harness`, `HARNESS_STATE_DIR=/home/orca/.config/opencode/state`, `HARNESS_PROJECT_MARKERS`, `HARNESS_PRESENCE_TTL_SECONDS`, `HARNESS_INGEST_MAX_BODY_BYTES`, `HARNESS_INGEST_TOKEN=${HARNESS_INGEST_TOKEN:?HARNESS_INGEST_TOKEN must be set (see /etc/harness/ingest.env)}`. Grafana получает `GF_AUTH_ANONYMOUS_ENABLED: "false"` (R3.3); учётных данных администратора эта задача не вводит. Монтирования — **только** строки реестра `mounts.json` (bind, `read_only: true`, `target` = источник) плюс тома `harness-snapshots` → `/var/cache/harness` и `harness-store` → `/var/lib/harness`. Томов с леджером и `orca-orch.json` нет; `harness.db` в бинд-каталоге не читается. `tests/test_compose_manifest.py`: множество сервисов становится семью (шесть `harness-compose` + `harness`), «сервисов без профиля нет» заменяется на «единственный сервис без профиля — `harness`», множество портов хоста дополняется `8787`, набор томов — `harness-snapshots` и `harness-store`; остальные утверждения теста не меняются. Q3: флаги retention `--storage.tsdb.retention.time=${PROMETHEUS_RETENTION_TIME:-180d}` / `.size=${PROMETHEUS_RETENTION_SIZE:-12GB}`; если `harness-compose` оставила их литералами, переносятся здесь. Контейнеры не запускать и не останавливать.
  - Приёмка: `docker compose -f ops/harness/compose.yaml config --services` — код 0, ровно `harness`; `--profile observability` — пять (`otelcol, prometheus, tempo, grafana, harness`); `--profile observability --profile budget` — семь; `py -3 -m pytest tests/test_compose_manifest.py -q` — код 0; **отрицательный**: `docker compose -f ops/harness/compose.yaml --profile observability config --format json | node -e "const c=JSON.parse(require('fs').readFileSync(0,'utf8'));const b=Object.values(c.services.harness.volumes||[]).filter(v=>v.type==='bind'&&!v.read_only);process.exit(b.length===0?0:1)"` — код 0; `rg -n "GF_AUTH_ANONYMOUS_ENABLED" ops/harness/compose.yaml` — строка со значением `"false"`; `rg -n "\"0\.0\.0\.0:|\"localhost:" ops/harness/compose.yaml` — код 1; `HARNESS_INGEST_TOKEN= docker compose -f ops/harness/compose.yaml config --services` — ненулевой код и в выводе `HARNESS_INGEST_TOKEN`.

- [x] 8. Ingest: три маршрута, токен, предел тела, запись в журнал
  - _Type: backend_
  - _Requirements: 4.1, 4.2, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 6.1, 6.7, 8.5_
  - _Tests: mvp_
  - Файлы: `harness/app/handlers/ingest.py` (новый), `harness/app/server.py` (ветвь роутера, `ROUTES`, `ServerContext.ingest`), `harness/journal_writer/schema.py` (таблицы `presence` и `events.external_id` + идемпотентная вставка), `harness/app/blocks/collectors/agents.py` (метки `needs` блока `agents.presence`), `tests/test_blocks_complete.py` (литеральный список `needs`), `tests/test_ingest.py` (новый), `tests/test_readonly.py`.
  - Что: формы, коды и **порядок проверок 1–8** — дословно из `design.md`, «Канал ingest» и «Команда ingest». Один обработчик владеет `/api/ingest/presence`, `/api/ingest/events`, `/api/ingest/queries/sessions`; ветвь в `_route` стоит **перед** `otel_handler`; три имени добавлены в `ROUTES`. Конфигурация (токен, предел тела, TTL, путь базы) приходит через `ServerContext.ingest`, а не читается из `os.environ` в обработчике: `stack-accept.py --probe-ingest` поднимает второй процесс с другим токеном. Сравнение токена — `hmac.compare_digest`; `401` не называет причину; значения токена нет ни в одном логе, кадре и ответе. Предел тела проверяется по `Content-Length` **до** чтения; `read_body` для остальных маршрутов не меняется. Presence: `pushedAt` строго новее принятого, иначе `409 {"stale": true}` и ни одной записи; `title` обязателен и непустой; `dispatch_known` вычисляется по журналу правилом «id внутри `title`». Events: `events.id` остаётся `INTEGER AUTOINCREMENT`, отправительский `id` — колонка `external_id TEXT UNIQUE` (миграция `ALTER TABLE ... ADD COLUMN` + `CREATE UNIQUE INDEX`, идемпотентна), вставка `ON CONFLICT(external_id) DO NOTHING`, ответ считает `accepted`/`duplicate`/`cursor`; больше 500 событий — `400`. `queries/sessions` отвечает `{sessions:[{dispatchId,turns,tokens}]}` и `503` при недоступной базе. Блок `agents.presence` объявляет в `needs` метки `journal` и `presence` (ключи `MAX(events.id)` и `MAX(presence.received_at)`), поэтому вставка двигает `revision` не позже 2 секунд; `tests/test_blocks_complete.py` получает эти метки в свой список. `tests/test_readonly.py`: исключение называет путь под `/var/lib/harness`.
  - Приёмка: `py -3 tests/test_ingest.py` — код 0 (случаи: валидный presence → 202 и строка в базе; повтор того же тела → 409 и база не меняется; events дважды → `accepted`/`duplicate` и одна строка; `id` события остаётся целым, `external_id` уникален; **отрицательные**: без токена → 401 и база не меняется; чужой токен → 401; тело больше предела → 413 и база не меняется; без `Content-Length` → 411; `GET /api/ingest/presence` → 405 с `Allow`; ingest выключен → 404 на всех трёх маршрутах; не-JSON → 400; `dispatchId` вне журнала → 202 и `dispatchKnown:false`; база недоступна → 503, а не 500; токен не встречается в телах всех ответов); `py -3 tests/test_http.py`, `py -3 tests/test_readonly.py`, `py -3 tests/test_blocks_complete.py`, `py -3 serve.py --selftest` — код 0; `rg -n "HARNESS_INGEST_TOKEN" harness/app/handlers/ingest.py` — только чтение из контекста, литерала нет.

- [x] 9. Журнал принадлежит контейнеру: `--push` у писателей, чтение через маршрут
  - _Type: backend_
  - _Requirements: 6.1, 6.2, 6.3, 6.6, 6.8, 12.5_
  - _Tests: mvp_
  - Файлы: `scripts/harness-db.py`, `scripts/harness-ingest.py`, `tests/test_harness_db_push.py` (новый).
  - Что: `harness-db.py` получает `--push` (умолчание в VM) и `--direct` (режим A и тесты): при `--push` подкоманды `event`, `dispatch`, `killed`-события **не открывают** файл базы, а дописывают строку события с назначенным `id` в **свой** файл `state/harness-ingest-spool-<source>.jsonl` (`source` = `harness-db` или `harness-ingest`), только дописыванием; `query` при `--push` идёт в `GET /api/ingest/queries/sessions`. `harness-ingest.py`: тот же режим, один файл на себя, одна строка отчёта на тик. Прямое открытие `harness.db` остаётся только за `--direct`. Ни один скрипт не пишет в том `harness-store` (он в контейнере), и ни один не перезаписывает чужой spool: файл принадлежит одному производителю (R5.4). Режимы A и B отличаются только значениями переменных — кода в скриптах это не касается (R6.6).
  - Приёмка: `py -3 tests/test_harness_db_push.py` — код 0 (случаи: `--push event` создаёт строку в **своём** spool-файле и не создаёт файла базы; повторный запуск с тем же `--id` не дублирует; `--direct event` пишет в базу как сегодня; два производителя пишут в разные файлы, ни один не трогает чужой; **отрицательные**: `--push` при недоступном маршруте не падает, spool растёт, код выхода 0; `--push` не оставляет файла `harness-ingest-spool.jsonl` без суффикса источника); `py -3 scripts/harness-db.py --help` — код 0 и в выводе `--push`; `rg -n "harness\.db" scripts/harness-db.py` — упоминание только под `--direct`.

- [x] 10. `terminals.py` — читатель присутствия, а не вызывающий `orca`
  - _Type: backend_
  - _Requirements: 4.3, 6.4, 6.5_
  - _Tests: mvp_
  - Файлы: `harness/journal_writer/terminals.py`, `tests/test_terminals_presence.py` (новый), `tests/test_layering.py` (снять строку исключения `subprocess` для этого файла).
  - Что: модуль перестаёт быть единственным местом, запускающим внешнюю команду: `subprocess`, `TERMINAL_COMMAND`, `TERMINAL_TIMEOUT_SECONDS`, `titles_of` удаляются, `live_terminal_titles(now=None)` читает таблицу `presence` и возвращает **список `title`** только для строк с `received_at` не старше TTL, иначе `None`. Правило сохраняется дословно: `None` — «ответ нечитаем», пустой список — «живых нет»; ни одна ветка не возвращает `[]` на основании отсутствия снимка. Добавляется чтение строк присутствия для блока (`rows(now=None)` → `handle, title, status, last_output_at, dispatch_id, received_at, source, dispatch_known`, `confirmed`, `ageSeconds`); поля «жив» в базе нет. `tests/test_layering.py`: `journal_writer/terminals.py` убирается из списка разрешённого `subprocess` (остаются `app/jobs.py`, `sources/external/`).
  - Приёмка: `py -3 tests/test_terminals_presence.py` — код 0 (случаи: свежий снимок → список `title`; снимок старше TTL → `None`, **не** `[]`; снимка нет → `None`; строка с `dispatch_known: false` присутствует в `rows` и не исчезает; `ageSeconds` растёт с `now`); `rg -n "subprocess|orca terminal" harness` — код 1; `py -3 tests/test_layering.py`, `py -3 tests/test_readonly.py`, `py -3 tests/test_reconcile.py` — код 0; **отрицательный**: вызов `live_terminal_titles()` при пустой таблице `presence` возвращает `None` и не роняет reconcile.

- [x] 11. Скрипты VM: подготовка, юниты стека и присутствия, замер H1
  - _Type: backend_
  - _Requirements: 11.2, 11.3, 11.4, 11.6, 11.7_
  - _Tests: no_
  - Файлы: `scripts/vm/provision.sh` (новый), `scripts/vm/harness-stack.service` + `scripts/vm/harness-stack.timer` (новые), `scripts/vm/harness-presence.timer` + `scripts/vm/harness-presence.service` (новые), `scripts/vm/egress-probe.sh` (новый).
  - Что: `provision.sh` (внутри VM от root, повторяемый): пользователи `ops` (в группе `docker`) и `orca` (**не** в `docker`), Docker Engine вне Docker Desktop, каталоги обязательных источников (`install -d -o orca`), `/etc/harness/ingest.env` с `HARNESS_INGEST_TOKEN` (0640 root:orca, значение **не** печатается), установка всех юнитов; **не** меняет DNS, `hosts` и маршруты. `harness-stack.service` — `Type=oneshot`, `RemainAfterExit=yes`, `User=ops`, `WorkingDirectory=<репозиторий>/ops/harness`, `ExecStart=docker compose --profile observability up -d`, `ExecStop=docker compose stop` (только по требованию systemd; исполнитель её не вызывает); `Restart=` на `oneshot` не ставится — systemd такую комбинацию отклоняет. `harness-stack.timer` — `OnBootSec=1min`, `OnUnitActiveSec=10min`, `Unit=harness-stack.service`: повторный идемпотентный `up -d` и есть восстановление после падения контейнера с `restart: "no"` (R11.3). `harness-presence.timer` — `OnUnitActiveSec=10min`, `EnvironmentFile=/etc/harness/ingest.env`, `User=orca`; в `.service` — `ExecStart=/usr/bin/pwsh -NoProfile -File <путь к harness-watchdog.ps1>`, путь подставляет `provision.sh` из аргумента. `egress-probe.sh` — для `api.anthropic.com`, `api.openai.com`, `github.com`, `registry.npmjs.org` печатает `<host> <resolved|unresolved|sinkholed> <ip|-> <http-код|none>` (таймаут 5 с), код выхода всегда 0, сеть не меняет.
  - Приёмка: `bash -n scripts/vm/provision.sh; bash -n scripts/vm/egress-probe.sh` — код 0 оба; `bash scripts/vm/egress-probe.sh | grep -Ec '^[a-z.]+ (resolved|unresolved|sinkholed) \S+ \S+$'` печатает `4`; **отрицательные**: `rg -n "resolv\.conf|/etc/hosts|iptables|nft |ip route" scripts/vm/egress-probe.sh` — код 1; `rg -n "Restart=" scripts/vm/harness-stack.service` — код 1 (на `oneshot` его нет); `rg -n "HARNESS_INGEST_TOKEN=.*[A-Za-z0-9]{16}" scripts/vm/provision.sh` — код 1 (значения в скрипте нет); `rg -n "sudo -u orca docker ps" scripts/vm/provision.sh` — код 0 (самопроверка). Только внутри VM после `provision.sh` (иначе отчёт «не проверено в VM»): `sudo -u orca docker ps` — ненулевой код; `systemctl is-enabled harness-stack.service harness-stack.timer harness-presence.timer` — `enabled` все три; `systemctl list-timers harness-stack.timer` показывает следующий запуск; `sudo -u ops docker compose -f ops/harness/compose.yaml ps --services --status running` — пять сервисов при профиле `observability`.

- [x] 12. Фронтенд: присутствие без подтверждения — «не подтверждено», а не «жив»
  - _Type: ui_
  - _Requirements: 4.3, 6.5_
  - _Tests: mvp_
  - Файлы: `web/src/entities/agent-presence/**` (или существующий владелец `agents.presence` — найти по блоку в `web/src`, новый только если владельца нет), `web/src/pages/agents/**`, соответствующие `*.test.ts`.
  - Что: страница агентов читает строки блока `agents.presence` и различает три состояния: `confirmed: true` — терминал показан живым; `confirmed: false` — терминал показан с явной плашкой **«не подтверждено»**, `ageSeconds` подписан по-русски («нет данных 14 мин») и ни один элемент не выглядит живым (нет пульсации, нет зелёного статуса); блок пуст и снимка не было — «присутствие не настроено», а не «агентов нет». Список длиннее 25 строк скроллится в своём боксе с липким заголовком; числа через общий форматтер репозитория, не сырым интерполятором. Ни одна ссылка не ведёт на диспатч при `dispatchKnown: false`.
  - Приёмка: `npx vitest run web/src/pages/agents` — код 0 (**отрицательные**: `confirmed: false` не рисует живой статус и показывает «не подтверждено»; `dispatchKnown: false` не даёт ссылки; пустой блок без снимка даёт «присутствие не настроено»; строка с `ageSeconds: 3600` печатает «60 мин»); `node ~/.kiro/skills/impeccable/scripts/detect.mjs --json web/src/pages/agents` — 0 нарушений; один скриншот на 1440 и 390 после входных анимаций — приложен к отчёту; отчёт начинается строкой `SKILLS: impeccable=loaded oil-ui=loaded refactoring-ui=loaded animate=loaded`.

- [x] 13. Отправитель: `harness-watchdog.ps1` отправляет присутствие, spool и читает бюджет по HTTP
  - _Type: backend_
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 6.8, 13.5_
  - _Tests: no_
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\harness-watchdog.ps1` (рабочий, вне git), `.opencode/specs/proxy-budgets/producer-watchdog.ps1` (review-копия — **то же содержимое**), `tests/fixtures/watchdog-ingest/*.json` (если фикстура нужна для `-DryRun`).
  - Что: четыре шага тика в порядке из `design.md`, «Отправитель»: spool → presence → бюджет; три сегодняшние работы (reconcile, throttle, nudge) остаются и решений не меняют. `Invoke-OrcaCli @('terminal','list','--json')` тем же помощником, что закрывает терминалы; успех → снимок, не-ноль/не-JSON/`truncated` → **не отправлять**, строка `presence: not collected (<причина>)`; присутствие с таймаутом 5 с, любой не-`202` — одна строка и код 0, очереди снимков нет. Spool — **свой файл** `state/harness-ingest-spool-watchdog.jsonl`, только дописывание, курсор в `state/harness-ingest-spool-watchdog.cursor`, батчи по 500 до первого не-2xx, курсор двигается только после `2xx`; перезаписи файла нет, уплотнение — только при курсоре на конце и молчании производителя три тика (mtime старше 30 минут), через переименование; предел `HARNESS_INGEST_SPOOL_MAX_EVENTS` с одной строкой об отбросе. `query --sql` заменяется на `GET /api/ingest/queries/sessions?dispatchId=`, `503`/таймаут — сегодняшняя деградация «судим только по минутам». Токен: `HARNESS_INGEST_TOKEN` → `/etc/harness/ingest.env` → в режиме A `%USERPROFILE%\.config\opencode\secrets\harness-ingest.token` → иначе `ingest: no token, skipped` и код 0. Порт и адрес — через `scripts/harness-env.ps1`, литерала `E:\my-projects\...` (сегодня `:65`) не остаётся. `-DryRun` печатает решения и ничего не отправляет; строка отчёта одна и содержит `presence: <n> terminals, events: <принято>/<в spool>` без токена и тел.
  - Приёмка: `pwsh -NoProfile -File <копия> -DryRun -Now 2026-12-02T09:15:00Z` — код 0 и в выводе строки `spool: …`, `presence: …`, `budget: …` без токена, плюс итоговая строка формата `presence: <n> terminals, events: <a>/<b>`; `rg -n "HARNESS_INGEST_TOKEN" <обе копии>` — только чтение, значения нет; `rg -n "E:\\\\my-projects" <обе копии>` — код 1; `rg -n "harness-ingest-spool\.jsonl" <обе копии>` — код 1 (файл без суффикса источника не используется); **отрицательные**: `-DryRun` при недоступном харнессе даёт строку `presence: not delivered` и код 0 (не исключение); `-DryRun` без токена даёт `ingest: no token, skipped` и код 0; `Compare-Object` содержимого рабочих и review-копий — различий нет; `rg -n "docker (stop|down|rm|restart|kill)" <обе копии>` — код 1.

- [x] 14. `scripts/check-compose.py`: сверка compose, реестра, портов и умолчаний
  - _Type: backend_
  - _Requirements: 2.2, 7.3, 8.3, 12.2_
  - _Tests: mvp_
  - Файлы: `scripts/check-compose.py` (новый), `tests/test_check_compose.py` (новый).
  - Что: скрипт разбирает `docker compose -f ops/harness/compose.yaml config --format json` (путь можно подать `--compose-json <файл>` — для теста без docker) и проверяет: (а) каждое bind-монтирование сервиса `harness` есть в `ops/harness/mounts.json`, `read_only: true`, `kind` каталог, `target == source-умолчание`; (б) rw допустим только у томов `harness-snapshots`/`harness-store` и `/tmp`; (в) необязательный слот указывает на `ops/harness/empty` либо равен `target`; (г) ни один том и ни одно монтирование не называет `harness-ledger.jsonl`, `orca-orch.json`, `harness-account.jsonl`, и `harness.db` не появляется нигде, кроме `harness-store`; (д) числа портов хоста в `ports:` совпадают с `harness.config.STACK_PORTS` и со строками `<ИМЯ>=<число>` в `ops/harness/env.example` (одна проверка на три копии); (е) `rg -n "auth\.json" harness` пуст. Коды: 0 — сошлось, 1 — расхождение с названием нарушителя, 2 — docker/файл недоступен.
  - Приёмка: `py -3 tests/test_check_compose.py` — код 0 (случаи: настоящий compose сходится; **отрицательные** на синтетическом JSON: rw-монтирование источника → 1 и имя в выводе; файловое монтирование → 1; монтирование вне реестра → 1; `harness.db` вне `harness-store` → 1; порт 9191 вместо 9090 → 1; значение в `env.example` не совпадает с `STACK_PORTS` → 1); `py -3 scripts/check-compose.py` — код 0 на настоящем compose; `py -3 scripts/check-compose.py --compose-json ops/harness/does-not-exist.json` — код 2.

- [x] 15. Сквозная приёмка `scripts/stack-accept.py` и паритет режимов
  - _Type: backend_
  - _Requirements: 1.3, 1.4, 8.1, 8.4, 13.2, 14.1, 14.2, 14.3, 14.4, 14.5_
  - _Tests: mvp_
  - Файлы: `scripts/stack-accept.py` (новый), `tests/test_stack_accept.py` (новый).
  - Что: stdlib-программа, коды как у `otel-accept.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно. Шаги (каждый печатает `OK|FAIL <имя>`): (1) POST синтетической метрики `stack.accept.<runId>` на `COLLECTOR_BASE` `/v1/metrics`, ожидание серии в Prometheus и тот же `GET /api/otel/query` на origin харнесса; (2) отсутствие `Access-Control-Allow-Origin` в ответе `/api/otel/query` на `Origin: http://example.invalid`; (3) `/api/otel/config` содержит `grafanaBase`, и `null` при выключенном профиле; (4) `POST /api/ingest/presence` с валидным токеном → 202, и блок `agents.presence` в `/api/live` отдаёт `confirmed: true` не позже 5 с; (5) смена `mtime` файла и замена через `os.replace` в каталоге, который скрипт создаёт сам в `tempfile`, двигают `revision` в `/api/live` не позже 5 с; (6) `grep` собранного `dist/` на `127.0.0.1:(9090|3200|3300|3000|4318)` пуст; (7) `--parity <STATE> <ABSOLUTE-NOW>`: `serve.py --dump-state` на хосте и `docker compose run --rm harness --dump-state` на **одной** ingest-базе дают одинаковый вывод для каждого раздела без абсолютных путей (список с причиной у каждого); (8) `--probe-ingest`: **второй голый процесс** `serve.py` на свободном порту со своим временным томом и токеном — четыре отрицательных случая (без токена 401, устаревший `pushedAt` 409, тело больше предела 413, чужой `dispatchId` 202 + `dispatchKnown:false`); (9) `--probe-dead-prometheus`: второй процесс с мёртвым `HARNESS_PROMETHEUS_BASE` → `/api/otel/query` 502, `/health` 200; (10) `--probe-stale-presence`: снимок старше TTL → блок отдаёт `confirmed: false`, `ageSeconds > TTL`. Контейнеры не останавливаются ни на одном шаге; недоступное хранилище → код 2.
  - Приёмка: `py -3 tests/test_stack_accept.py` — код 0 (разбор шагов на заглушках `http.server`; случаи: ответ с `Access-Control-Allow-Origin` → шаг 2 FAIL и код 1; `grafanaBase` строкой при выключенном профиле → FAIL; `confirmed: true` при старом снимке → шаг 10 FAIL; **отрицательный**: нет хранилища → код 2, а не 1); `py -3 scripts/stack-accept.py --probe-ingest` и `--probe-dead-prometheus` — код 0 (свой процесс, живой стек не нужен); при поднятом владельцем стеке `py -3 scripts/stack-accept.py` — код 0 или 2 (стек не поднят — отчёт «не проверено», контейнеров не трогать).

- [x] 16. `docs/harness-in-vm.md`: решения, канал, измерения, граница ответственности
  - _Type: docs_
  - _Requirements: 2.6, 3.5, 7.5, 8.2, 11.1, 11.5, 12.1, 12.2, 12.3, 13.3, 13.4_
  - _Tests: no_
  - Файлы: `docs/harness-in-vm.md` (новый), `docs/vm-environment.md` (одна ссылка в «Открытые вопросы»), `docs/otel-stack.md` (ссылка и строка про `restart`).
  - Что: документ на русском, идентификаторы и команды английские. Разделы: топология и таблица «кто читает какой порт»; **канал ingest** — три маршрута, токен и где он лежит (`/etc/harness/ingest.env`, никогда в git), TTL и что означает «не подтверждено», четыре отрицательных случая приёмки; реестр монтирований (ссылка на `ops/harness/mounts.json`, не копия); решения Q1…Q6 с рекомендацией и тем, что меняется при другом ответе; различия WSL2 и полноценной VM; где работает Orca и pusher; **что одноразово, а что система записи** — отдельной строкой том `harness-store` и команда его `.backup`-копии; разделы с абсолютными путями, исключённые из паритета; переход T0…T3 и откат; **результат замера H1** — вывод `egress-probe.sh` из VM с пометкой «измерено <дата>, гипотеза подтверждена|не подтверждена», пока замера нет — строка «не измерено». `docs/otel-stack.md`: одна строка «восстановление — юнит VM, политика контейнера `no`» вместо утверждения про `unless-stopped`.
  - Приёмка: `rg -n "ops/harness/compose.yaml" docs/harness-in-vm.md` — код 0; `rg -n "ingest" docs/harness-in-vm.md` — код 0; `rg -n "harness-store" docs/harness-in-vm.md` — код 0; `rg -n "Q1|Q2|Q3|Q4|Q5|Q6" docs/harness-in-vm.md` — код 0 (все шесть названы); `rg -n "ops/otel/compose\.yaml" docs/harness-in-vm.md` — только строка «удалён спекой harness-compose» либо код 1; **отрицательные**: `rg -n "docker (stop|down|rm|restart|kill)" docs/harness-in-vm.md` — код 1 (документ не содержит инструкции остановки чужих контейнеров); `rg -n "HARNESS_INGEST_TOKEN=" docs/harness-in-vm.md` — код 1 (значения токена в документе нет); `rg -n "unless-stopped" docs/otel-stack.md docs/harness-in-vm.md` — код 1.

- [x] 17. `scripts/vm/export.ps1`: копия журнала `.backup` до остановки VM
  - _Type: backend_
  - _Requirements: 12.3, 12.5_
  - _Tests: no_
  - Файлы: `scripts/vm/export.ps1` (новый, если файла нет — иначе дополнение), `docs/vm-environment.md` (одна строка в разделе выгрузки).
  - Что: выгрузка обязана включать том `harness-store`. Копия снимается **только** `sqlite3.Connection.backup` (или `VACUUM INTO`), **никогда** постраничным `copy` WAL-базы: бинарника `sqlite3` в образе `python:3.14-slim` нет, поэтому команда — модуль Python с явным монтированием каталога выгрузки, дословно из `design.md`, «Время жизни данных»:
    `docker compose -f ops/harness/compose.yaml run --rm -v "${ExportDir}:/export" --entrypoint python3 harness -c "import sqlite3; s=sqlite3.connect('/var/lib/harness/harness.db'); d=sqlite3.connect('/export/harness.db'); s.backup(d); d.close(); s.close()"`.
    Сервис `harness` уже несёт том `harness-store`. `state/harness-ingest-spool-*.jsonl` и их курсоры в выгрузку не входят (очередь, не история, R12.5) — в скрипте это строка-комментарий с причиной. `docker stop|down|rm` скрипт не выполняет: остановку VM делает владелец.
  - Приёмка: `pwsh -NoProfile -File scripts/vm/export.ps1 -List` — код 0 и в перечислении есть `harness.db` и `harness-ledger.jsonl`; **отрицательные**: `rg -n "Copy-Item.*harness\.db|cp .*harness\.db" scripts/vm/export.ps1` — код 1 (постраничной копии нет); `rg -n "docker (stop|down|rm|restart)" scripts/vm/export.ps1` — код 1; `rg -n "harness-ingest-spool" scripts/vm/export.ps1` — только строка-комментарий «не выгружается»; `rg -n "harness-store|/var/lib/harness" scripts/vm/export.ps1` — код 0 (том назван); `rg -n "backup\(" scripts/vm/export.ps1` — код 0.

- [x] 18. ��������� ��⥫� ������⢨� � ����� `agents.presence` � ��⪥ `presence`
  - `harness/app/blocks/collectors/presence.py` �������� `summary.presence` ����� `terminals` �� `journal_writer.terminals.rows(ctx.now)`: ��ப� `handle, title, status, lastOutputAt, dispatchId, receivedAt, ageSeconds, source, dispatchKnown, confirmed`; `terminals: null`, ����� ⠡��� ���⠥��, � `[]`, ����� ᭨��� ���⠭ � �� ������ ������. � `harness/app/blocks/reads.py` ������ ���� `presence` � `LABELS` � � `fingerprint` (���� `MAX(presence.received_at)`, �⠥��� �१ `journal.open_db` � ०��� `direct`), �⮡� �ਭ��� push ������ `revision` �� 2 �. `tests/test_blocks_complete.py` � `tests/test_views_presence.py` ������� ����� ���� � ����� ����.
  - ��񬪠: `py -3 tests/test_views_presence.py`, `py -3 tests/test_blocks_complete.py` ? ��� 0; `py -3 tests/test_ingest.py` ? ��� 0; ����⥫��: ᭨��� ���� TTL ���� ��ப� � `confirmed: false` � `ageSeconds > TTL`, ᭨��� ��� ? `terminals: null` (�� `[]`); `py -3 scripts/stack-accept.py --probe-ingest` ? ��� 0.
  - _Requirements: 4.3, 4.9, 6.5, 8.5_
  - _Type: backend_
  - _Tests: mvp_
  - Отклонение (W18): 101 строка тестов на 106 строк продакшена — 0,95 против потолка 0,8
    правила `stabilize`. Тесты здесь — владельцы поведения, а не объём ради объёма: различение
    «нет снимка» (`null`) и «снимок пуст» (`[]`), переход TTL в `confirmed: false` с
    `ageSeconds > TTL`, маска `ageSeconds` в `volatile.py` против немаскированного `confirmed`,
    обновлённый golden-фикстур и дескриптор блока с меткой `presence` в `fingerprint`. Каждая
    группа соответствует отдельному утверждению спеки (R4.3, R4.9, R6.5); сокращать нечего.
- [~] 19. ��ॢ��� ������ ���� �⥭�� `opencode.db` �� `open_readonly`
  - `harness/sources/session_rows.py:273` ���뢠�� ��� ᢮�� `sqlite3.connect("mode=ro (that is, the read-only URI form)")`; �������� �� `sources/sqlite_snapshot.open_readonly(path, mode="snapshot")`, ��࠭�� ᥣ����譥� ��������� ?��� 䠩�� / �� ������ ? `{}`? (R9.8). ��������� `tests/test_sqlite_snapshot.py` ��砥� ?��� ���� � ���⥩��� ������� ���� ��� `HARNESS_SNAPSHOT_DIR` � �� ���뢠�� ���筨� �������?.
  - ��񬪠: `py -3 tests/test_sqlite_snapshot.py`, `py -3 tests/test_readonly.py`, `py -3 tests/test_layering.py`, `py -3 tests/test_state_parity.py` ? ��� 0; `rg -n "sqlite3\.connect" harness/sources/session_rows.py` ? ��� 1.
  - _Requirements: 9.1, 9.5_
  - _Type: backend_
  - _Tests: mvp_
  - Отклонение (W19): 41 строка тестов на 9 строк продакшена — 4,56 против потолка 0,8 правила
    `stabilize`. Продакшен здесь — одна замена вызова (`open_readonly(path, mode="snapshot")`),
    поэтому у кейса нет способа быть короче: он поднимает стор в WAL-режиме, направляет
    `HARNESS_SNAPSHOT_DIR` во временный каталог, доказывает `copies == 1` и сверяет строки со
    снимка с прямым чтением. Сокращать нечего: это ровно те утверждения R9.1/R9.5/R9.8, ради
    которых задача существует. Тот же класс отклонения уже записан у задачи 18 (0,95) и в
    `realtime/tasks.md:138-143` (1,16).

## Task Dependency Graph

```json
{
  "waves": [
    {
      "id": "W1",
      "tasks": [
        "1",
        "2",
        "3",
        "4"
      ],
      "dependsOn": [
        "harness-compose"
      ]
    },
    {
      "id": "W2",
      "tasks": [
        "5",
        "6",
        "7",
        "8"
      ],
      "dependsOn": [
        "W1"
      ]
    },
    {
      "id": "W3",
      "tasks": [
        "9",
        "10"
      ],
      "dependsOn": [
        "W2"
      ]
    },
    {
      "id": "W4",
      "tasks": [
        "11",
        "12",
        "13",
        "14"
      ],
      "dependsOn": [
        "W3"
      ]
    },
    {
      "id": "W5",
      "tasks": [
        "15",
        "16",
        "17"
      ],
      "dependsOn": [
        "W4"
      ]
    },
    {
      "id": "W6",
      "tasks": [
        "18",
        "19"
      ],
      "dependsOn": [
        "W5"
      ]
    }
  ],
  "after": {
    "4": [
      "2"
    ],
    "7": [
      "6"
    ],
    "8": [
      "1",
      "3"
    ],
    "9": [
      "8"
    ],
    "10": [
      "8"
    ],
    "12": [
      "8"
    ],
    "13": [
      "8",
      "9"
    ],
    "14": [
      "7"
    ],
    "15": [
      "5",
      "7",
      "8"
    ],
    "16": [
      "11",
      "14",
      "15"
    ],
    "17": [
      "7"
    ],
    "18": [
      "8",
      "10"
    ],
    "19": [
      "2"
    ]
  }
}
```

## Notes

- **Позиция в графе спек (правило харнесса 30.11.2026).** `dependsOn` волны W1 называет **спеку** `harness-compose`, а не волну, и это объявление двух родов сразу:
  - *перекрытие файлов* — эта спека правит `ops/harness/compose.yaml` и `tests/test_compose_manifest.py` (обе создаёт задача 4 `harness-compose`), `scripts/otel-accept.py` (её задача 7 правит докстринг), `docs/otel-stack.md` (её задача 8) и `ops/grafana/export.ps1`;
  - *зависимость по контракту* — она **потребляет** имена профилей `observability`/`budget`, имена шести сервисов и томов `harness-*`, форму портов `"127.0.0.1:<хост>:<контейнер>"`, `scripts/harness-env.ps1`, `ops/harness/.env` (ровно девять переменных — поэтому токен ingest живёт отдельно) и отсутствие `ops/otel/compose.yaml`.
  Порядок ревью один: сначала `harness-compose` целиком (включая её задачу 7 W4), потом эта спека. Параллельно их пускать нельзя ни при каком размере: два автора в одном `compose.yaml` и в одном тесте гарантируют конфликт.
- **Внутриволновые края.** `"4": ["2"]` — настоящий край W1: `sessions.py` правят и задача 2 (режим чтения), и задача 4 (маркеры). `"7": ["6"]` — compose ссылается на образ, который собирает задача 6. `"13": ["8","9"]` — pusher пользуется маршрутами ingest и маршрутом чтения бюджета. `"16": ["11","14","15"]` — документ цитирует вывод приёмки и юниты. Остальные края повторяют порядок волн и записаны, чтобы перенос задачи между волнами был проверяемым действием.
- **Одна задача — один файл-владелец.** `compose.yaml` правит только задача 7; `terminals.py` — только задача 10; `harness-db.py` — только задача 9; `mounts.json` — только задача 3. Никакая другая задача не заходит в эти файлы, поэтому волны W3–W4 можно ставить параллельно без «кто первый».
- **Задача 12 исполняется**, если владелец `agents.presence` в `web/` уже существует после `frontend-vue`; если блока ещё нет, задача создаёт его владельца и не блокирует остальные.
- **Задача 13 правит файл вне git.** Review-копия `.opencode/specs/proxy-budgets/producer-watchdog.ps1` должна получить то же содержимое: гейт судит копию, а работает рабочий файл, и расхождение между ними — дефект (проверяется `Compare-Object` в приёмке).
- **Секрет не попадает никуда, кроме своего файла.** `HARNESS_INGEST_TOKEN` читают только `harness/app/handlers/ingest.py` (через контекст), `harness-watchdog.ps1` (из окружения или файла) и `provision.sh` (создаёт файл). Отчёт задачи никогда не печатает значение; `rg`-проверки в приёмке это фиксируют.
- **ЗАПРЕЩЕНО в этой спеке:** `docker stop|down|rm|restart|kill` для любого контейнера, остановка/удаление проекта `otel`, правка `ops/harness/.env` (её владелец — `harness-compose`), добавление `docker.sock`/`privileged`/`orca` в контейнер, постраничная копия WAL-базы вместо `.backup`.
- **Осознанное изменение ответа «где истина».** После задачи 9 журнал живёт в томе `harness-store`, а не в `state/`. Выгрузка (задача 17) — часть принимаемого состояния, а не приложение: без неё потеря тома теряет журнал диспатчей.
- **Гейт 02.12.2026 и его долг.** Тир — T3 (токен, схема БД, переезд системы записи), поэтому гейт должен идти на Opus. Фактически: `kiro-cli` на этой машине не отвечает (зависает на тривиальном промпте, 60+ секунд, пустой вывод, `EXIT=-1`), а Kiro-вызовы с `claude-opus-5.5` зафиксированы как `status=failed` (`harness-role-calls.jsonl`, 10:31 и 10:33); PlusVibe-маршрут недоступен на момент гейта. Гейт выполнен вторым раундом на `opencode-go/deepseek-v4.1-flash` с ролью `spec-check` (read-only) и вернул `CHANGES REQUESTED` с 18 блокерами. **Все 18 закрыты правками этой редакции:** QB-04 (цитата несуществующего `realtime/watcher.py` → реальный механизм `blocks/revision.py:133` и `blocks/scheduler.py:47-48`), QB-03 (область `rg` сужена до файлов спеки, шесть требований без задач получили задачи, пароль Grafana убран из R3.3 — десятая переменная в `ops/harness/.env` ломала бы приёмку `harness-compose`), QB-07 (команда `.backup` была неисполнима без `sqlite3` в образе → модуль Python с явным `-v`), QB-05 (восстановление стека — `harness-stack.timer`, а не `Restart=` на `oneshot`; spool — файл на производителя с курсором вместо перезаписи; права на `/var/lib/harness` и `/var/cache/harness` создаются в образе с `ARG HARNESS_UID`). **Повторный гейт не запускался:** лимит — два раунда на спеку в сутки, и третий требует `-ForceDebt`. Поэтому `APPROVED` на этой редакции **нет**, и это первый пункт следующего раунда: прогнать её на Opus, когда Kiro или PlusVibe ответит, и сравнить вердикт с этим.
- **`SPLIT` гейта отклонён.** Гейт предложил пять спек (`harness-sqlite-snapshot`, `harness-compose-harness-service`, `harness-presence-ingest`, `harness-journal-store`, `harness-vm-provisioning`). Их границы совпадают с волнами W1…W5 этой спеки один в один, то есть разбиение даёт то же самое расписание, но пять гейтов, пять PR и пять точек расхождения вместо одного целевого состояния, которое владелец просил как «один compose». Разбиение остаётся возможным без потери текста: каждая волна уже самодостаточна по файлам и контрактам.
