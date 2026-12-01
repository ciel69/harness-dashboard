# Implementation Plan: harness-in-vm

_Tests: mvp_

Mode: stabilize

Status: deferred (owner decision 2026-11-27) — do not gate or dispatch until harness stabilization is closed; tracked as item 10. Dispatch additionally needs `ORCA_ORCH_SPEC_AUTHORS` to name the owner's git identity, because `requirements.md` was committed by the owner (`0c3e769`), not by `architect`: `orca-orch.ps1 start` answers `spec-author-not-architect` otherwise (`Get-SpecAuthorName`, `orca-orch.ps1:630-647`, `Assert-SpecAuthoredByArchitect`, `:668-694`).

## Overview

Целевое состояние: один docker compose в одной VM (`otelcol`, `prometheus`, `tempo`, `harness`, опционально `grafana` профилем), агенты и Orca в той же VM. Спека исполняется **после** сквозной проверки текущего окружения и после слияния `frontend-vue` (оттуда берутся `harness/app/handlers/otel.py`, `PROMETHEUS_BASE`, `GRAFANA_BASE`).

**Тесты: `mvp`.** Механика одобрена владельцем в `docs/vm-environment.md`; тест нужен там, где живёт поведение, которое легко сломать молча: таблица портов (`config.py`), снимок SQLite (потеря WAL-коммитов — тихая ошибка), атрибуция проекта по маркерам, сверка compose с реестром. Каждый такой тест — один владелец на поведение, без fuzz и golden-файлов. Задачи, чья суть — файл конфигурации, образ, юнит, скрипт измерения или документ, помечены `_Tests: no`: их проверяет команда приёмки, а не отдельный тест.

**Правила исполнения (репозиторий).** Docker Desktop принадлежит владельцу: ни одна задача не выполняет `docker stop|down|rm|restart|kill` и не трогает проект `otel` сегодняшнего стека. Приёмка «хранилище недоступно» моделируется мёртвым портом (вторым процессом `serve.py` с чужой переменной окружения), а не остановкой контейнера. Команды `docker compose ... config` ничего не запускают и безопасны; поднимает стек владелец.

**Решения владельца (не исполнителя)** — Q1…Q5 в `requirements.md`: гипервизор (рекомендация WSL2), поставлять ли Grafana (рекомендация: профиль, выкл.), потолки Prometheus, адрес браузера, судьба томов. Рекомендованные значения заложены в задачи; смена ответа правит только `.env` или помеченные в Q-таблице места.

## Tasks

- [ ] 1. Таблица портов и адресов в `harness/config.py`, умолчания `--state-dir` и `--evals`
  - _Type: backend_
  - _Requirements: 2.1, 2.4, 2.5, 7.2_
  - _Tests: mvp_
  - Файлы: `harness/config.py`, `harness/app/cli.py`, `tests/test_config_stack.py` (новый).
  - Что: в `harness/config.py` добавить **дословно** контракт из `design.md`, «Адреса и порты»: `STACK_PORTS`, `STACK_PORT_ENV`, `STACK_HOST`, `stack_port(name)`, `stack_base(name)`, `PROMETHEUS_BASE`, `TEMPO_BASE`, `COLLECTOR_BASE`, `GRAFANA_BASE`. `stack_port` читает переменную из `STACK_PORT_ENV`, при нечисловом значении бросает `ValueError`. `GRAFANA_BASE`: переменная `HARNESS_GRAFANA_BASE` задана пустой строкой → `None`; не задана → `stack_base("grafana")`; присваивание `GRAFANA_BASE` в файле **ровно одно** (если `frontend-vue` уже завёл его с умолчанием `http://127.0.0.1:3000`, переопределить умолчание на таблицу, не заводя второе присваивание; `PROMETHEUS_BASE` аналогично). `cli.py`: умолчание `--state-dir` — `os.environ.get("HARNESS_STATE_DIR") or DEFAULT_STATE_DIR`, умолчание `--evals` — `os.environ.get("HARNESS_EVALS") or DEFAULT_EVALS`; при незаданных переменных вывод `--dump-state` не меняется. Серии и контракт `/api/otel/*` не менять.
  - Приёмка: `py -3 tests/test_config_stack.py` — код 0 (владелец поведения: таблица и приоритет переменных; случаи: умолчания; `PROMETHEUS_PORT=9191` меняет `stack_base("prometheus")`; `HARNESS_PROMETHEUS_BASE` побеждает порт; `HARNESS_GRAFANA_BASE=""` даёт `None`; **отрицательный**: `PROMETHEUS_PORT=abc` → `ValueError`, а не молчаливое умолчание); `py -3 tests/test_otel_handler.py` — код 0 (если тест фиксирует старое умолчание `3000`, правится тест); `py -3 tests/test_state_parity.py` — код 0; `rg -c "^GRAFANA_BASE\s*=" harness/config.py` печатает `1`.

- [ ] 2. Снимок SQLite вместо прямого `mode=ro`: модуль `sqlite_snapshot` и четыре читателя
  - _Type: backend_
  - _Requirements: 5.2, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8_
  - _Tests: mvp_
  - Файлы: `harness/sources/sqlite_snapshot.py` (новый), `harness/sources/journal.py`, `harness/sources/transcript.py`, `harness/sources/sessions.py` (только два места `sqlite3.connect`), `tests/test_sqlite_snapshot.py` (новый), `tests/test_readonly.py`, `tests/test_layering.py`.
  - Что: контракт **дословно** из `design.md`, «SQLite: снимок, не `immutable`»: `open_readonly(path, timeout=5.0)`, `MODE_ENV = "HARNESS_SQLITE_MODE"` (`direct` — умолчание для голого процесса и поведение, идентичное сегодняшнему `file:<путь>?mode=ro`; `snapshot`), `SNAPSHOT_DIR_ENV = "HARNESS_SNAPSHOT_DIR"`. Алгоритм `snapshot` — шесть шагов из `design.md`: штамп `(mtime_ns, size)` основного файла и `-wal`; копия основного файла только при сдвиге штампа; копия `-wal` **после** основного файла; сверка штампа основного файла и первых 32 байт `-wal` до/после; до 3 повторов, затем `sqlite3.OperationalError("snapshot-torn")`; `-shm` не копируется; любая запись только под `HARNESS_SNAPSHOT_DIR` (предохранитель `_inside`). Режима `immutable` не добавлять. Четыре места (`journal.py:open_db`, `transcript.py`, два в `sessions.py`) звать `open_readonly`; сохранить кодирование пути (`replace("?", "%3f")`, `db_uri`) и тип ошибки `sqlite3.OperationalError` для отсутствующего файла. Соединение писателя `journal_writer/schema.py` не менять. `test_readonly.py`: запись об исключении для нового модуля с причиной «читательская копия: пишет только под HARNESS_SNAPSHOT_DIR»; `test_layering.py`: строка слоя `sources` для модуля. Если на реальной `opencode.db` время «копия + открытие» ≥ 1 с — **остановиться и сообщить размер и время владельцу**, порог не расширять и снимок не отключать (6.7).
  - Приёмка: `py -3 tests/test_sqlite_snapshot.py` — код 0 (владелец поведения: видимость WAL-коммита; случаи: база в WAL-режиме с незакоммиченным в основной файл коммитом — снимок его **видит**; **отрицательный (доказательство отказа от `immutable`)**: на той же базе `sqlite3.connect("file:<путь>?immutable=1", uri=True)` его **не видит**; рваная копия — подмена штампа между копиями три раза подряд даёт `OperationalError("snapshot-torn")`; отсутствующий файл даёт `OperationalError`; штамп не менялся — основной файл не копируется повторно (счётчик копий); запись вне `HARNESS_SNAPSHOT_DIR` отказывает); `py -3 tests/test_readonly.py`, `py -3 tests/test_layering.py`, `py -3 tests/test_state_parity.py`, `py -3 serve.py --selftest` — все код 0; `rg -n -i "inotify|pyinotify|watchdog|fanotify|ReadDirectoryChanges" harness` — код 1; `rg -n "immutable" harness/sources/journal.py harness/sources/transcript.py harness/sources/sessions.py` — код 1 (читатели режим `immutable` не используют; модуль `sqlite_snapshot.py` называет его только в docstring как причину отказа).

- [ ] 3. Реестр монтирований, пример окружения и пустой слот
  - _Type: backend_
  - _Requirements: 4.1, 4.4, 4.6, 10.1_
  - _Tests: no_
  - Файлы: `ops/otel/mounts.json` (новый), `ops/otel/env.example` (новый), `ops/otel/empty/.gitkeep` (новый), `.gitignore` (только если `ops/otel/.env` уже перечислен — не менять).
  - Что: `mounts.json` — машиночитаемая копия таблицы «Реестр монтирований» из `design.md`, **без пропусков строк**: девять записей (`state`, `opencode-data`, `kiro-sessions`, `kiro-logs`, `claude-projects`, `codex-sessions`, `hermes-state`, `repos`, `orca-workspaces`) и том `harness-snapshots`; поля записи `{id, sourceEnv, sourceDefault, target, mode, kind, writers, consumers, secrets, optional}`; `mode` всегда `ro` (кроме тома `harness-snapshots`: `rw`), `kind` всегда `dir`, `target == sourceDefault` для обязательных путей VM; у `optional: true` слотов (`codex-sessions`, `hermes-state`, `orca-workspaces`) `sourceDefault` — `ops/otel/empty`, а `target` — `/home/orca/.codex/sessions`, `/home/orca/.hermes-state`, `/home/orca/orca/workspaces`; `secrets` у `opencode-data` называет `auth.json`. `env.example` — все переменные с умолчаниями и однострочным комментарием: `STACK_BIND_ADDR=127.0.0.1`, `STACK_HOST=127.0.0.1`, `OTLP_HTTP_PORT=4318`, `OTLP_GRPC_PORT=4317`, `PROMETHEUS_PORT=9090`, `TEMPO_PORT=3200`, `GRAFANA_PORT=3300`, `HARNESS_PORT=8787`, `PROMETHEUS_RETENTION_TIME=180d`, `PROMETHEUS_RETENTION_SIZE=12GB`, `COMPOSE_PROFILES=`, `HARNESS_UID=1000`, `HARNESS_GID=1000`, `HARNESS_SQLITE_MODE=snapshot`, `HARNESS_PROJECT_MARKERS=/my-projects/,/orca/workspaces/,/src/`, `HARNESS_GRAFANA_BASE=` (пусто = Grafana не поставляется; при `COMPOSE_PROFILES=grafana` указать адрес для браузера, например `http://127.0.0.1:3300`), все `*_SRC` из реестра. Секретов в файле нет (пароль Grafana остаётся в неотслеживаемом `ops/otel/.env`; `env.example` его не касается). `ops/otel/.env` не читать и не менять.
  - Приёмка: `node -e "const m=JSON.parse(require('fs').readFileSync('ops/otel/mounts.json','utf8')); const mounts=m.mounts||m; process.exit(mounts.length===10 && mounts.every(x=>x.id&&x.target&&x.kind==='dir')?0:1)"` — код 0; `node -e "const t=require('fs').readFileSync('ops/otel/env.example','utf8'); process.exit(['STACK_BIND_ADDR','PROMETHEUS_PORT','GRAFANA_PORT','HARNESS_PORT','PROMETHEUS_RETENTION_SIZE','HARNESS_SQLITE_MODE'].every(k=>t.includes(k+'='))?0:1)"` — код 0; **отрицательный**: `rg -n -i "password|secret|token|api[_-]?key" ops/otel/env.example` — код 1.

- [ ] 4. Атрибуция проекта по маркерам из конфигурации
  - _Type: backend_
  - _Requirements: 7.3, 7.4_
  - _Tests: mvp_
  - Файлы: `harness/sources/sessions.py` (только `PROJECT_MARKERS` и `project_of`), `tests/test_sessions_origin.py`.
  - Что: `PROJECT_MARKERS` строится из `HARNESS_PROJECT_MARKERS` (список через запятую, пробелы вокруг элементов отбрасываются, пустая строка и незаданная переменная = сегодняшнее значение `("/my-projects/", "/orca/workspaces/")`). Контракт `project_of(directory)` не меняется: маркер называет каталог сразу после себя; всё остальное — `(unattributed)`, ничего не угадывается. Источники, зависящие от путей, которых нет в окружении (например `E:\...` из `orca-orch.json` в контейнере), сообщают проблему источника и не роняют `/api/state`; транслировать пути не нужно и нельзя.
  - Приёмка: `py -3 tests/test_sessions_origin.py` — код 0 (владелец поведения: список маркеров; случаи: без переменной `/home/orca/src/harness-dashboard` → `(unattributed)`; с `HARNESS_PROJECT_MARKERS=/my-projects/,/orca/workspaces/,/src/` → проект `harness-dashboard`; `/my-projects/x` по-прежнему `x`; **отрицательный**: путь `E:\my-projects\x` при незаданной переменной не ломает чтение и даёт то же, что до правки; `/api/state` по `orca-orch.json` с несуществующими путями репозиториев — 200 и проблема источника); `py -3 tests/test_state_parity.py` — код 0.

- [ ] 5. Адреса стека в скриптах — из конфигурации, не литералами
  - _Type: backend_
  - _Requirements: 1.4, 2.3, 3.4_
  - _Tests: no_
  - Файлы: `scripts/otel-accept.py`, `scripts/otel_gates.py`, `ops/otel/install.ps1`, `ops/grafana/export.ps1`.
  - Что: `otel-accept.py` и `otel_gates.py` берут `PROM`, `TEMPO`, `GRAFANA`, `COLLECTOR` из `harness.config` (`PROMETHEUS_BASE`, `TEMPO_BASE`, `GRAFANA_BASE`, `COLLECTOR_BASE`); `GRAFANA_BASE is None` — `--panel` завершается **кодом 2** («Grafana не поставляется»), не 1. `install.ps1` и `export.ps1` не импортируют Python: порты читают из `$env:<ИМЯ_ПЕРЕМЕННОЙ>`, при отсутствии — из строки `<ИМЯ>=<число>` файла `ops/otel/env.example` (единственное документированное место умолчаний вне `config.py`; `config.py` и `env.example` держит равными тест задачи 8). Литералов «127.0.0.1:число» в этих файлах не остаётся; коды выхода `otel-accept.py` (0/1/2) не меняются.
  - Приёмка: `rg -n "127\.0\.0\.1:[0-9]{4}" harness scripts ops/otel/install.ps1 ops/grafana/export.ps1` — код 1 (совпадений нет); `py -3 scripts/otel-accept.py --print-matrix` — код 0 (режим без сети); `py -3 tests/test_otel_accept.py` и `py -3 tests/test_otel_gates.py` — код 0; **отрицательный**: `$env:HARNESS_GRAFANA_BASE=''; py -3 scripts/otel-accept.py --panel otel-tokens` — код 2, а не 1.

- [ ] 6. Образ `harness`: многоступенчатая сборка без лишнего
  - _Type: backend_
  - _Requirements: 1.4, 1.5, 4.2_
  - _Tests: no_
  - Файлы: `ops/harness/Dockerfile` (новый), `.dockerignore` (новый).
  - Что: builder `node:22-slim` — `npm ci` и `npm run build` (даёт `dist/`); runtime `python:3.14-slim` (точный тег) — копирует `harness/`, `serve.py`, `index.html`, `styles.css`, `README.md`, `dist/` и (если фронтенд уже в `web/`) собранный `web/dist`; `ccusage` — в runtime-слой вместе с `node`, версия закреплена; ни `tests/`, ни `.git`, ни `.orca`, ни `ops/otel/.env`, ни `__pycache__`, ни `node_modules`. `ENTRYPOINT ["python3", "serve.py"]`, `CMD ["--host", "0.0.0.0", "--port", "8787", "--no-run"]`; `ENV PYTHONDONTWRITEBYTECODE=1`; пользователь не root (uid задаётся compose). Образ **собирается и не запускается** в этой задаче (`docker build` разрешён, `run` и `up` нет).
  - Приёмка: `docker build -f ops/harness/Dockerfile -t harness-dashboard:vm-check .` — код 0; `docker run --rm --entrypoint python3 harness-dashboard:vm-check -c "import harness.app.cli"` — код 0; **отрицательный**: `docker run --rm --entrypoint sh harness-dashboard:vm-check -c "test ! -e tests && test ! -e .git && test ! -e ops/otel/.env"` — код 0 (этих путей в образе нет); `rg -n "127\.0\.0\.1:[0-9]{4}" dist/app.js` — код 1 или файл отсутствует (код 2 допустим только при отсутствии `dist/`, тогда сначала `npm run build`).

- [ ] 7. `ops/otel/compose.yaml`: один compose, переменные портов, сервис `harness`, профиль `grafana`
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.5, 1.6, 2.2, 2.3, 2.4, 2.6, 3.1, 3.2, 3.3, 3.5, 4.2, 4.4, 7.1, 9.4, 10.1_
  - _Tests: no_
  - Файлы: `ops/otel/compose.yaml`, `ops/otel/prometheus.yml` (комментарий), `docs/otel-stack.md` (одна строка про `restart` и порты — ссылка на `docs/harness-in-vm.md`).
  - Что: `name: otel` сохранить; образы и `mem_limit`/`cpus` прежние; `restart: unless-stopped` у всех; порты в форме `"${STACK_BIND_ADDR:-127.0.0.1}:${PROMETHEUS_PORT:-9090}:9090"` и так для всех (`otelcol` 4317/4318, `tempo`, `grafana` с внутренним `3000`, `harness` с внутренним `8787`); Prometheus `--storage.tsdb.retention.time=${PROMETHEUS_RETENTION_TIME:-180d}` и `--storage.tsdb.retention.size=${PROMETHEUS_RETENTION_SIZE:-12GB}`. `grafana` получает `profiles: ["grafana"]`; `env_file: .env` остаётся только у него. Сервис `harness`: `build: {context: ../.., dockerfile: ops/harness/Dockerfile}`, `user: "${HARNESS_UID:-1000}:${HARNESS_GID:-1000}"`, `read_only: true`, `tmpfs: [/tmp]`, `environment`: `HOME=/home/orca`, `HARNESS_PROMETHEUS_BASE=http://prometheus:9090`, `HARNESS_TEMPO_BASE=http://tempo:3200`, `HARNESS_COLLECTOR_BASE=http://otelcol:4318`, `HARNESS_GRAFANA_BASE=${HARNESS_GRAFANA_BASE-}` (пустая при выключенном профиле — внутри нет значения по умолчанию), `HARNESS_SQLITE_MODE=${HARNESS_SQLITE_MODE:-snapshot}`, `HARNESS_SNAPSHOT_DIR=/var/cache/harness`, `HARNESS_PROJECT_MARKERS`, `HARNESS_STATE_DIR=/home/orca/.config/opencode/state`; `depends_on: [prometheus]`; монтирования — **только** строки реестра `mounts.json`, каждое `type: bind`, `read_only: true`, `source: ${<ИМЯ>_SRC:-<умолчание>}`, `target:` тот же путь; плюс именованный том `harness-snapshots` → `/var/cache/harness`. Томов с `harness.db`, леджером, `orca-orch.json` нет. Контейнеры не запускать и не останавливать.
  - Приёмка: `docker compose -f ops/otel/compose.yaml config --services` — код 0, ровно `otelcol`, `prometheus`, `tempo`, `harness` (`Measure-Object` → 4); `docker compose -f ops/otel/compose.yaml --profile grafana config --services` — код 0, пять (с `grafana`); `docker compose -f ops/otel/compose.yaml config --images | ForEach-Object { $_ -match ':v?\d+\.\d+(\.\d+)?[\w.-]*$|@sha256:[0-9a-f]{64}$' }` — все `True`; **отрицательный**: `docker compose -f ops/otel/compose.yaml config --format json | node -e "const c=JSON.parse(require('fs').readFileSync(0,'utf8')); const bad=Object.values(c.services.harness.volumes||[]).filter(v=>v.type==='bind'&&!v.read_only); process.exit(bad.length===0?0:1)"` — код 0 (rw-монтирования bind нет); `rg -n "localhost|127\.0\.0\.1" ops/otel/compose.yaml | rg -v "STACK_BIND_ADDR"` — код 1 (других совпадений нет).

- [ ] 8. `scripts/check-compose.py`: сверка compose, реестра, портов и умолчаний
  - _Type: backend_
  - _Requirements: 2.2, 4.3, 9.2_
  - _Tests: mvp_
  - Файлы: `scripts/check-compose.py` (новый), `tests/test_check_compose.py` (новый).
  - Что: скрипт разбирает `docker compose -f ops/otel/compose.yaml config --format json` (путь к JSON можно подать `--compose-json <файл>` — для теста без docker) и проверяет: (а) каждое bind-монтирование сервиса `harness` есть в `ops/otel/mounts.json`, имеет `read_only: true`, `kind` каталог и `target == source-умолчание`; (б) rw допустим только для тома `harness-snapshots` и `/tmp`; (в) для необязательного слота: источник — `ops/otel/empty` либо равен `target`; (в2) ни один том не называет `harness.db`, `harness-ledger.jsonl`, `orca-orch.json`, `harness-account.jsonl`; (г) умолчания портов в `ports:` совпадают с `harness.config.STACK_PORTS` и со строками `<ИМЯ>=<число>` в `ops/otel/env.example` (одна проверка на три копии); (д) `rg -n "auth\.json" harness` пуст. Коды: 0 — сошлось, 1 — расхождение с названием нарушителя, 2 — docker/файл недоступен.
  - Приёмка: `py -3 tests/test_check_compose.py` — код 0 (владелец поведения: сверка; случаи: настоящий compose сходится; **отрицательные** на синтетическом JSON: rw-монтирование источника → код 1 и его имя в выводе; файловое монтирование → код 1; монтирование вне реестра → код 1; том с `harness.db` → код 1; порт 9191 вместо 9090 в `ports:` → код 1); `py -3 scripts/check-compose.py` — код 0 (на настоящем compose); `py -3 scripts/check-compose.py --compose-json ops/otel/does-not-exist.json` — код 2.

- [ ] 9. Фронтенд: `grafanaBase: null` — Grafana не поставляется, ссылки скрыты
  - _Type: ui_
  - _Requirements: 3.2, 3.3_
  - _Tests: mvp_
  - Файлы: `web/src/entities/grafana-link/**`, `web/src/entities/grafana-link/*.test.ts` (оба существуют после `frontend-vue`; если `web/` ещё нет — задача не исполняется и переносится на момент её слияния).
  - Что: `useGrafanaBase` и всё, что строит ссылки (`exploreUrl`, `tokensDashboardUrl`), трактуют `grafanaBase === null` из `GET /api/otel/config` как «Grafana не поставляется»: ссылки скрыты, блок показывает «Grafana недоступна» (то же состояние, что и при ошибке конфига), ни исключений, ни пустых `href`. Графики продуктовых экранов не зависят от Grafana и не меняются.
  - Приёмка: `npx vitest run web/src/entities/grafana-link` — код 0 (**отрицательные**: `null` → `useGrafanaBase` остаётся `null`, ссылка не строится, исключения нет; ошибка `otelConfig` — то же; строка `http://127.0.0.1:3300` → ссылка строится как раньше); `rg -n "127\.0\.0\.1:(3000|3300|9090)" web/src` — код 1.

- [ ] 10. Скрипты VM: подготовка, юнит стека, замер гипотезы H1
  - _Type: backend_
  - _Requirements: 8.2, 8.3, 8.4, 8.6_
  - _Tests: no_
  - Файлы: `scripts/vm/provision.sh` (новый), `scripts/vm/harness-stack.service` (новый), `scripts/vm/egress-probe.sh` (новый).
  - Что: `provision.sh` (запускается внутри VM от root, повторяемый): пользователи `ops` (в группе `docker`) и `orca` (**не** в `docker`), Docker Engine вне Docker Desktop, каталоги обязательных источников из реестра (`install -d -o orca`), установка юнита; **не** меняет DNS, `hosts` и маршруты. `harness-stack.service` — `Type=oneshot`, `RemainAfterExit=yes`, `User=ops`, `WorkingDirectory=<репозиторий>/ops/otel`, `ExecStart=docker compose up -d`, `ExecStop=docker compose stop` (останавливает только своим юнитом по требованию systemd; исполнитель задач её не вызывает). `egress-probe.sh` — для хостов `api.anthropic.com`, `api.openai.com`, `github.com`, `registry.npmjs.org` печатает по строке `<host> <resolved|unresolved|sinkholed> <ip|-> <http-код|none>` (`sinkholed` — `0.0.0.0`, `127.0.0.0/8`, `::1`; таймаут запроса 5 секунд), код выхода всегда 0; ничего не пишет и ничего не меняет в сети. Скрипт `egress-probe.sh` — **измерение гипотезы H1**: результат не предполагается заранее.
  - Приёмка: `bash -n scripts/vm/provision.sh; bash -n scripts/vm/egress-probe.sh` — код 0 оба; `bash scripts/vm/egress-probe.sh` — код 0, четыре строки формата `<host> <статус> <ip|-> <код|none>` (`bash scripts/vm/egress-probe.sh | grep -Ec '^[a-z.]+ (resolved|unresolved|sinkholed) \S+ \S+$'` печатает `4`); **отрицательный**: `rg -n "resolv\.conf|/etc/hosts|iptables|nft |ip route" scripts/vm/egress-probe.sh` — код 1 (скрипт-замер сеть не трогает); `rg -n "sudo -u orca docker ps" scripts/vm/provision.sh` — код 0 (самопроверка внутри скрипта: `orca` не достаёт docker). Только внутри VM после `provision.sh` (исполнитель вне VM эту часть не выполняет и сообщает «не проверено в VM»): `sudo -u orca docker ps` — **ненулевой** код (отрицательный: у агентов нет доступа к docker.sock); `systemctl is-enabled harness-stack.service` — код 0 (`enabled`); `sudo -u ops docker compose -f ops/otel/compose.yaml ps --services --status running` — четыре сервиса.

- [ ] 11. Сквозная приёмка `scripts/stack-accept.py` и паритет режимов
  - _Type: backend_
  - _Requirements: 1.3, 1.4, 5.1, 5.3, 5.4, 10.2, 11.1, 11.2, 11.3_
  - _Tests: mvp_
  - Файлы: `scripts/stack-accept.py` (новый), `tests/test_stack_accept.py` (новый).
  - Что: stdlib-программа, коды как у `otel-accept.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно. Шаги (каждый печатает `OK|FAIL <имя>`): (1) POST синтетической метрики `stack.accept.<runId>` на `COLLECTOR_BASE` `/v1/metrics`, ожидание серии в Prometheus и тот же `GET /api/otel/query` на origin харнесса (`stack_base("harness")`); (2) заголовок `Access-Control-Allow-Origin` в ответе `/api/otel/query` на запрос с `Origin: http://example.invalid` **отсутствует**; (3) `/api/otel/config` содержит `grafanaBase`, и значение `null`, когда профиль выключен; (4) смена `mtime` файла в каталоге состояния **и** замена файла через rename (`os.replace` временного файла того же имени) двигают `revision` в `/api/events` не позже 5 секунд (`--state-dir` указывает каталог, который скрипт создаёт сам в `tempfile`, не живой); (5) `grep` собранного `dist/` на `127.0.0.1:(9090|3200|3300|3000|4318)` пуст; (6) `--parity <STATE> <ABSOLUTE-NOW>`: `serve.py --dump-state` на хосте и `docker compose run --rm harness --dump-state` дают одинаковый вывод для каждого раздела без абсолютных путей (список разделов с путями — константа с причиной у каждого); (7) `--probe-dead-prometheus`: **второй голый процесс** `serve.py` на свободном порту с `HARNESS_PROMETHEUS_BASE`, указывающим на занятый-и-закрытый порт, → `/api/otel/query` отвечает 502, `/api/state` — 200; контейнеры не останавливаются. Хранилище недоступно (соединение отказано) → код 2.
  - Приёмка: `py -3 tests/test_stack_accept.py` — код 0 (владелец поведения: разбор шагов на заглушках `http.server`; случаи: ответ с `Access-Control-Allow-Origin` → шаг 2 даёт FAIL и код 1; `grafanaBase` строкой при выключенном профиле → FAIL; **отрицательный**: нет хранилища → код 2, а не 1); `py -3 scripts/stack-accept.py --probe-dead-prometheus` — код 0 (запускает свой процесс, живой стек не нужен); при поднятом владельцем стеке `py -3 scripts/stack-accept.py` — код 0 или код 2 (стек не поднят — исполнитель останавливается и сообщает, контейнеров не трогает).

- [ ] 12. `docs/harness-in-vm.md`: решения, измерения, граница ответственности
  - _Type: docs_
  - _Requirements: 2.6, 4.5, 8.1, 8.5, 9.1, 9.3, 10.3, 10.4_
  - _Tests: no_
  - Файлы: `docs/harness-in-vm.md` (новый), `docs/vm-environment.md` (одна ссылка в раздел «Открытые вопросы»), `docs/otel-stack.md` (ссылка в начало).
  - Что: документ на русском, идентификаторы и команды английские. Разделы: топология и таблица «кто читает какой порт» (`otelcol` 4318/4317 — агенты, `install.ps1`, `otel-accept.py`, `stack-accept.py`; `prometheus` — `harness` по имени, `otel-accept.py`; `tempo` — то же; `harness` — браузер); реестр монтирований (ссылка на `ops/otel/mounts.json`, не копия); решения Q1…Q5 владельца с рекомендацией и тем, что меняется при другом ответе; различия WSL2 и полноценной VM (таблица из `design.md`); где работает Orca (внутри VM, на `pwsh`; Orca вне VM переводит харнесс в деградированный режим A, путей не переводит); одноразовые тома и система записи (`harness.db`, леджер, `orca-orch.json` — на ФС VM, **не** в контейнерах); `scripts/vm/export.ps1` — ответственность `docs/vm-environment.md`; разделы с абсолютными путями, исключённые из паритета; переход T0…T3 и откат; **результат замера H1** — вставка вывода `egress-probe.sh` из VM с пометкой «измерено <дата>, гипотеза подтверждена|не подтверждена»; пока замера нет, раздел содержит строку «не измерено» и не утверждает ничего. Вывод из эксплуатации стека Docker Desktop — действие владельца, документ его не описывает как шаг исполнителя.
  - Приёмка: `rg -c "harness.db" docs/harness-in-vm.md` — число ≥ 1 и `rg -n "система записи" docs/harness-in-vm.md` — код 0; `rg -n "Q1|Q2|Q3|Q4|Q5" docs/harness-in-vm.md` — код 0 (все пять вопросов названы); **отрицательный**: `rg -n "docker (stop|down|rm|restart|kill)" docs/harness-in-vm.md` — код 1 (документ не содержит инструкции остановки чужих контейнеров); `node C:\Users\alex4\.config\opencode\skills\kiro-specs\scripts\check-spec.mjs .opencode/specs/harness-in-vm` — код 0.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": "W1", "tasks": ["1", "2", "3", "4"], "dependsOn": [] },
    { "id": "W2", "tasks": ["5", "6"], "dependsOn": ["W1"] },
    { "id": "W3", "tasks": ["7"], "dependsOn": ["W2"] },
    { "id": "W4", "tasks": ["8", "9", "10"], "dependsOn": ["W3"] },
    { "id": "W5", "tasks": ["11", "12"], "dependsOn": ["W4"] }
  ],
  "after": {
    "4": ["2"],
    "5": ["1", "3"],
    "7": ["1", "3", "6"],
    "8": ["7"],
    "10": ["7"],
    "11": ["5", "8"],
    "12": ["10", "11"]
  }
}
```

## Notes

- Волна W1: четыре задачи на трёх поддеревьях (`harness/config.py`+`cli.py`; `harness/sources/*`; `ops/otel/*.json`). Внутри W1 `sessions.py` правят задачи 2 и 4 — поэтому `"4": ["2"]` (единственный внутриволновой край по файлу); задача 12 после 11 (документ цитирует вывод приёмки) — второй внутриволновой край. Остальные края повторяют порядок волн и записаны, чтобы перенос задачи между волнами был проверяемым действием. Задача 7 — единственная, правящая `compose.yaml`.
- Задача 9 исполняется только если `web/` из `frontend-vue` уже в основной ветке; иначе остаётся открытой и не блокирует остальные (в графе она лишь в W4).
- Ни одна задача не останавливает, не удаляет и не перезапускает контейнеры; сегодняшний стек Docker Desktop (проект `otel`) выводит из эксплуатации владелец.
- Спека не переносит `harness.db`, леджер и `orca-orch.json` в контейнеры: они остаются системой записи на файловой системе VM.
