# Requirements: harness-in-vm

Scope: один docker compose внутри одной Linux-VM — стек наблюдаемости (`otelcol`, `prometheus`, `tempo`, опционально `grafana`) и сам харнесс (`serve.py`); агенты и Orca исполняются в той же VM.

## Цель

Сегодня стек наблюдаемости живёт в Docker Desktop на Windows-хосте, харнесс — отдельным процессом `serve.py` на хосте, агенты — на хосте. Адреса стека зашиты литералами (`127.0.0.1:3300` и соседи) в скриптах, конфигах и коде, а харнесс читает состояние агентов по `~/...` и `E:\...` путям, которые в другом окружении не существуют.

Цель этой спеки — целевое состояние: **один compose, одна сеть, один origin**; харнесс — контейнер-читатель состояния агентов, у которого каждый читаемый путь является явным решением о монтировании; агенты, Orca и писатели состояния работают в той же VM на локальных путях. Спека описывает **цель**, а не сегодняшний обходной путь, и исполняется **после** сквозной проверки текущего окружения и после того, как `frontend-vue` вошла в основную ветку (она вводит `/api/otel/*`, прокси Prometheus и чтение серий через `harness/config.py`).

## Предусловия исполнения (не задачи)

1. Сквозная проверка текущего окружения (`ops/otel/install.ps1 -SmokeTest`, `scripts/otel-accept.py`) пройдена владельцем.
2. Спека `frontend-vue` смержена: существуют `harness/app/handlers/otel.py`, `PROMETHEUS_BASE` и `GRAFANA_BASE` в `harness/config.py`, переменные `HARNESS_PROMETHEUS_BASE` и `HARNESS_GRAFANA_BASE`.
3. Решения владельца из раздела «Открытые вопросы» либо получены, либо принят рекомендованный умолчательный вариант; задачи параметризованы так, что ни один вопрос не блокирует старт.

## Открытые вопросы владельцу

Каждый вопрос — решение владельца, не исполнителя. Рекомендованный умолчательный вариант уже заложен в задачи; смена ответа меняет только перечисленное.

| # | Вопрос | Рекомендация | Что изменится при другом ответе |
|---|---|---|---|
| Q1 | Гипервизор VM: WSL2-дистрибутив или полноценная VM (Hyper-V) | WSL2-дистрибутив `harness` (уже установлен, согласуется с `docs/vm-environment.md`) | Полноценная VM: другой способ автозапуска (не `wsl.conf`), своя сеть и свой IP — `STACK_BIND_ADDR`/`HARNESS_GRAFANA_BASE` указывают на адрес VM; граница изоляции жёстче; задача 9 меняет раздел 1 скрипта (provisioning), остальное то же |
| Q2 | Поставлять ли Grafana | Да, как compose-профиль `grafana`, **выключенный по умолчанию**, только консоль ad-hoc запросов | «Нет»: профиль и задача 7 удаляются, `otel-accept.py --panel` навсегда код 2; «Да, включена»: `COMPOSE_PROFILES=grafana` в `.env` |
| Q3 | Потолок Prometheus: сегодня `--storage.tsdb.retention.size=12GB` и `180d`; владелец называет объём «2 ГБ» | Оставить 180d / 12GB как переменные `PROMETHEUS_RETENTION_TIME` / `PROMETHEUS_RETENTION_SIZE` | Любое другое число — значение переменной в `.env`, код не меняется |
| Q4 | Как браузер достаёт VM: проброс `127.0.0.1` (WSL2) или адрес VM | `STACK_BIND_ADDR=127.0.0.1`, адрес браузера `http://127.0.0.1:${HARNESS_PORT}` | Адрес VM: `STACK_BIND_ADDR=<ip VM>`, правило файрвола только на `HARNESS_PORT` (и `GRAFANA_PORT` при Q2=да) |
| Q5 | Допустимо ли терять историю метрик и трейсов при пересоздании VM | Да: тома одноразовые (см. Requirement 9) | Нужна выгрузка TSDB — отдельная спека, здесь вне границ |

**Гипотеза, а не обещание (H1).** VM со своей сетью, возможно, достаёт `api.anthropic.com` и `api.openai.com`, которые на текущем хосте заглушены на уровне DNS. Это проверяется задачей 10 и записывается как измерение; ни одна другая задача не опирается на результат.

### Requirement 1: Один compose, одна сеть, один origin

**User Story:** как владелец, я хочу один compose-файл, в котором сервисы находят друг друга по имени, а браузер говорит с одним адресом.

#### Acceptance Criteria

1. WHEN выполняется `docker compose -f ops/otel/compose.yaml config --services` без профилей THE выход SHALL содержать ровно четыре сервиса: `otelcol`, `prometheus`, `tempo`, `harness`; WHEN добавлен `--profile grafana` THE выход SHALL содержать пять (плюс `grafana`).
2. WHEN сервис обращается к другому сервису THE адрес SHALL быть именем сервиса в сети compose (`http://prometheus:9090`, `http://tempo:3200`, `http://otelcol:4318`); WHEN выполняется `rg -n "localhost|127\.0\.0\.1" ops/otel/compose.yaml ops/otel/otelcol.yaml ops/otel/tempo.yaml ops/otel/prometheus.yml` THE совпадениями SHALL быть только self-scrape `localhost:9090` в `prometheus.yml` и умолчание `STACK_BIND_ADDR` (`127.0.0.1`) в публикациях портов `compose.yaml`.
3. WHEN браузер открывает страницу и вызывает `/api/state`, `/api/events`, `/api/otel/*` THE все вызовы SHALL идти на origin сервиса `harness`; WHEN запрос приходит с заголовком `Origin: http://example.invalid` THE ответ SHALL NOT содержать `Access-Control-Allow-Origin`.
4. WHEN собранный клиент ищется на абсолютные адреса стека THE в `dist/` SHALL NOT быть строк `127.0.0.1:9090`, `127.0.0.1:3200`, `127.0.0.1:3300`, `127.0.0.1:3000`, `127.0.0.1:4318`.
5. WHEN `harness` стартует в контейнере THE он SHALL слушать `0.0.0.0` внутри контейнера, быть опубликован только на `${STACK_BIND_ADDR}:${HARNESS_PORT}` хоста, а `allowRun` в `/api/state` SHALL быть `false` (существующее правило `allow_run = (not --no-run) and host in LOOPBACK`; запуск eval-прогонов со страницы в этой спеке не поддерживается).
6. WHEN сеть compose пересоздаётся THE ни один сервис SHALL NOT зависеть от IP-адреса другого сервиса.

### Requirement 2: Адреса и порты — только конфигурация

**User Story:** как владелец, я не хочу тратить час, когда порт 3000 оказался чужим: каждый порт и каждый адрес — переменная с документированным умолчанием.

#### Acceptance Criteria

1. WHEN читается `harness/config.py` THE в нём SHALL быть одна таблица портов стека (`otlp_http` 4318, `otlp_grpc` 4317, `prometheus` 9090, `tempo` 3200, `grafana` 3300, `harness` 8787) с именами переменных окружения `OTLP_HTTP_PORT`, `OTLP_GRPC_PORT`, `PROMETHEUS_PORT`, `TEMPO_PORT`, `GRAFANA_PORT`, `HARNESS_PORT`, и переменная `STACK_HOST` (умолчание `127.0.0.1`) для адресов, которые строятся с клиентской стороны.
2. WHEN `ops/otel/compose.yaml` публикует порт THE запись SHALL иметь вид `"${STACK_BIND_ADDR:-127.0.0.1}:${<PORT_VAR>:-<default>}:<внутренний порт>"`, а умолчания SHALL совпадать с таблицей `config.py` (проверяет один тест).
3. WHEN выполняется `rg -n "127\.0\.0\.1:[0-9]{4}" harness scripts ops/otel/install.ps1 ops/grafana/export.ps1 ops/otel/compose.yaml` THE код SHALL быть 1 (совпадений нет): литерал «адрес:порт» в коде, скриптах и compose не допускается.
4. WHEN в compose-сети читается адрес потребителя THE `harness` SHALL получать `HARNESS_PROMETHEUS_BASE=http://prometheus:9090`, `HARNESS_TEMPO_BASE=http://tempo:3200`, `HARNESS_COLLECTOR_BASE=http://otelcol:4318` из `environment:` compose, а голый процесс без этих переменных SHALL получать `http://${STACK_HOST}:${порт из таблицы}`.
5. WHEN читается `HARNESS_GRAFANA_BASE` THE это SHALL быть адрес **для браузера** (не внутрисетевой): умолчание `http://${STACK_HOST}:${GRAFANA_PORT}`; WHEN переменная задана пустой строкой THE `GRAFANA_BASE` в `config.py` SHALL быть `None`, а `GET /api/otel/config` SHALL возвращать `{"grafanaBase": null}`; присваивание `GRAFANA_BASE` в `config.py` SHALL остаться ровно одним (условие `frontend-vue`).
6. WHEN агенты исполняются в VM THE коллектор SHALL быть опубликован на `${STACK_BIND_ADDR}:${OTLP_HTTP_PORT}` и `:${OTLP_GRPC_PORT}` с умолчаниями `127.0.0.1:4318` / `:4317`, чтобы конфиги агентов (`opencode.jsonc`, `config.yaml` Hermes, `~/.codex`, окружение Orca), которые указывают `127.0.0.1:4318`, **не менялись**; `docs/harness-in-vm.md` SHALL перечислять каждого потребителя каждого порта.

### Requirement 3: Состав сервисов и Grafana

**User Story:** как владелец, я хочу обязательный минимум и необязательный довесок, чтобы лишний сервис не стоил памяти.

#### Acceptance Criteria

1. WHEN выполняется `docker compose -f ops/otel/compose.yaml config --images` THE образы `otel/opentelemetry-collector-contrib:0.165.0`, `prom/prometheus:v3.16.0`, `grafana/tempo:2.10.10` SHALL остаться прежними, а каждая строка `image:` SHALL оканчиваться точным тегом (регулярка из `docs/otel-stack.md`, «Проверка пинов»).
2. WHEN `COMPOSE_PROFILES` не задан THE `grafana` SHALL NOT запускаться; WHEN `COMPOSE_PROFILES=grafana` THE он SHALL запускаться на `${STACK_BIND_ADDR}:${GRAFANA_PORT}` и показывать datasources `prom` и `tempo` из `ops/grafana/provisioning`.
3. WHEN Grafana поставляется THE она SHALL быть консолью ad-hoc запросов: графики продуктовых экранов рисует фронтенд; анонимный доступ SHALL быть выключен (`GF_AUTH_ANONYMOUS_ENABLED: "false"`), пароль администратора — из неотслеживаемого `ops/otel/.env`; панели `otel-accept.py --panel` и дашборд `otel-tokens` остаются, но не требуются для работы фронтенда.
4. WHEN `grafana` не запущена THE `scripts/otel-accept.py --panel <uid>` SHALL завершаться кодом 2 («недоступно»), а не 1.
5. WHEN читаются `restart:` всех сервисов THE значение SHALL быть `unless-stopped` (сегодня в `compose.yaml` — `"no"`, а `docs/otel-stack.md` утверждает `unless-stopped`: расхождение закрывается здесь); лимиты `mem_limit` и `cpus` SHALL остаться прежними.

### Requirement 4: Харнесс — читатель состояния агентов, реестр монтирований

**User Story:** как владелец, я хочу знать про каждый путь, который читает харнесс, куда он смонтирован, на каком режиме и кто в него пишет.

#### Acceptance Criteria

1. WHEN читается `ops/otel/mounts.json` THE он SHALL быть реестром: для каждого читаемого пути запись `{id, sourceEnv, sourceDefault, target, mode, kind, writers, consumers, optional}`; полный список — в `design.md`, «Реестр монтирований».
2. WHEN сервис `harness` описан в compose THE каждое монтирование источника SHALL быть `read_only: true`, **каталогом** (не файлом) и иметь `target`, равный абсолютному пути источника в VM (без трансляции путей; необязательный слот, пока он не подключён, указывает на пустой каталог `ops/otel/empty/`, а его `target` — путь VM, где источник появится, и как только источник задан, он обязан совпасть с `target`); единственное записываемое место — именованный том `harness-snapshots` и временный `/tmp`.
3. WHEN выполняется `py -3 scripts/check-compose.py` THE код SHALL быть 0 при совпадении `docker compose config --format json` с `mounts.json`; WHEN в compose появляется rw-монтирование, файловое монтирование или монтирование вне реестра THE код SHALL быть 1 с названием нарушителя.
4. WHEN источник необязателен и отсутствует (Hermes, Codex) THE его слот SHALL указывать на пустой каталог `ops/otel/empty/`, харнесс SHALL NOT падать, `GET /api/state` SHALL оставаться 200.
5. WHEN писатели состояния (`scripts/harness-db.py`, `scripts/harness-ingest.py` по таймеру, Orca, плагин opencode со спулом) работают THE они SHALL оставаться процессами VM вне контейнера: контейнер `harness` ничего не пишет в каталог состояния.
6. WHEN каталог содержит секрет (`~/.local/share/opencode/auth.json`) THE реестр SHALL называть его в поле `secrets`, а `rg -n "auth\.json" harness` SHALL давать код 1 (харнесс файл не открывает).

### Requirement 5: Опрос, а не inotify

**User Story:** как владелец, я хочу, чтобы тот же compose работал и против смонтированного каталога Windows-хоста, где события inotify не доходят.

#### Acceptance Criteria

1. WHEN харнесс определяет, что состояние изменилось THE он SHALL опрашивать `(mtime_ns, size)` наблюдаемых файлов и `MAX(events.id)` журнала раз в секунду и нести монотонный в пределах процесса `revision` (текущая конструкция `harness/app/realtime/watcher.py`).
2. WHEN выполняется `rg -n -i "inotify|pyinotify|watchdog|fanotify|ReadDirectoryChanges" harness` THE код SHALL быть 1: ни одного подписчика на события файловой системы нет и не появляется — и **внутри VM, где inotify работал бы**, потому что тот же compose обязан работать против смонтированного каталога хоста.
3. WHEN наблюдаемый файл заменяется через rename THE `revision` SHALL сдвинуться; поэтому монтируются каталоги, а не файлы (файловое монтирование привязывается к inode и не видит замены).
4. WHEN у файла меняется только `mtime` THE следующий тик SHALL сдвинуть `revision` не позднее чем через 3 секунды после изменения.

### Requirement 6: SQLite только на чтение — снимок, не `immutable`

**User Story:** как владелец, я хочу читать WAL-базы, в которые пишет другой процесс, из контейнера, не повреждая их и не получая молча устаревших строк.

#### Acceptance Criteria

1. WHEN харнесс работает в контейнере THE каждое чтение SQLite чужого писателя SHALL идти через снимок: копия файла базы и его `-wal` в каталог `HARNESS_SNAPSHOT_DIR` (том `harness-snapshots`), открытая `file:<копия>?mode=ro`; `-shm` не копируется, SQLite пересоздаёт его для копии.
2. WHEN выбран режим THE `HARNESS_SQLITE_MODE` SHALL принимать `direct` (сегодняшний `file:<путь>?mode=ro`, умолчание для голого процесса) и `snapshot` (умолчание контейнера); режима `immutable` SHALL NOT быть: `?immutable=1` игнорирует `-wal`, значит каждая ещё не сброшенная в основной файл транзакция невидима молча, а если писатель сделает checkpoint во время чтения, результат не определён.
3. WHEN копия делается THE копия `-wal` SHALL браться после копии основного файла, и снимок SHALL считаться целостным, только если штамп `(mtime_ns, size)` основного файла и первые 32 байта `-wal` (заголовок с солями) совпали до и после копирования; иначе — до 3 повторов, затем `sqlite3.OperationalError("snapshot-torn")`, который существующие вызывающие превращают в предупреждение источника.
4. WHEN штамп основного файла не менялся с прошлого снимка THE копия основного файла SHALL переиспользоваться, а перекопироваться только `-wal`.
5. WHEN `harness/` читается THE все четыре места чтения (`sources/journal.py:open_db`, `sources/transcript.py`, два в `sources/sessions.py`) SHALL идти через один модуль; соединение писателя `journal_writer/schema.py` SHALL остаться нетронутым; `tests/test_readonly.py` SHALL быть зелёным, а новый модуль — внесён в его список разрешённых записей с причиной «пишет только под `HARNESS_SNAPSHOT_DIR`».
6. WHEN коммит лежит в `-wal` и не сброшен THE снимок SHALL его показывать; тест SHALL рядом показать, что `immutable=1` на той же базе его не видит (доказательство отказа от `immutable`).
7. WHEN на реальной `opencode.db` измерены размер и время «копия + открытие» THE время SHALL быть меньше 1 секунды при сегодняшнем размере; WHEN это не так THE исполнитель SHALL остановиться и сообщить числа владельцу (не расширять порог и не отключать снимок).
8. WHEN источника нет или он не открывается THE ошибка SHALL быть той же, что у сегодняшнего `mode=ro` (`sqlite3.OperationalError`), чтобы вызывающие не менялись.

### Requirement 7: Пути без трансляции, атрибуция проектов

**User Story:** как владелец, я хочу, чтобы харнесс видел те же абсолютные пути, что и агенты, без слоя перевода.

#### Acceptance Criteria

1. WHEN харнесс запущен в контейнере THE `HOME` контейнера SHALL быть `HOME` пользователя агентов в VM (`/home/orca`), контейнер SHALL работать под тем же `uid:gid` (`${HARNESS_UID}:${HARNESS_GID}`), а каждый `target` монтирования SHALL равняться пути источника.
2. WHEN `HARNESS_STATE_DIR` задан THE он SHALL быть умолчанием `--state-dir`; WHEN `HARNESS_EVALS` задан THE он SHALL быть умолчанием `--evals`; WHEN переменные не заданы THE умолчания SHALL остаться прежними (`~/.config/opencode/state` и сегодняшний литерал), чтобы `--dump-state` и golden не менялись.
3. WHEN `HARNESS_PROJECT_MARKERS` (список через запятую) задан THE `sources/sessions.py` SHALL использовать его вместо `PROJECT_MARKERS = ("/my-projects/", "/orca/workspaces/")`; WHEN не задан THE значение SHALL быть сегодняшним; compose SHALL задавать `/my-projects/,/orca/workspaces/,/src/`, и директория сессии `/home/orca/src/harness-dashboard` SHALL получать проект `harness-dashboard`, а без переменной — `(unattributed)`.
4. WHEN в режиме host-mount (каталог состояния Windows смонтирован в контейнер) `orca-orch.json` называет пути `E:\...`, которых в контейнере нет THE источники, зависящие от этих путей (сканирование спек, атрибуция), SHALL сообщать проблему источника, `GET /api/state` SHALL оставаться 200, и спека SHALL NOT делать их рабочими (трансляции путей нет).

### Requirement 8: VM

**User Story:** как владелец, я хочу знать, что именно предполагается про машину, и чтобы агенты не доставали Docker.

#### Acceptance Criteria

1. WHEN выбирается гипервизор THE решение SHALL быть владельца (Q1); умолчание — WSL2-дистрибутив `harness`; `docs/harness-in-vm.md` SHALL перечислять, что отличается в полноценной VM (автозапуск, сеть и адрес, DNS, граница изоляции, диск).
2. WHEN стек работает THE в VM SHALL быть собственный Docker Engine (не Docker Desktop хоста); compose запускает пользователь `ops`; пользователь агентов `orca` SHALL NOT состоять в группе `docker` и SHALL NOT иметь доступа к `docker.sock`: `sudo -u orca docker ps` SHALL завершаться ненулевым кодом.
3. WHEN VM загружается THE systemd-юнит `harness-stack.service` SHALL поднимать стек (`docker compose up -d`), а `restart: unless-stopped` SHALL возвращать контейнеры после падения.
4. WHEN проверяется гипотеза H1 THE `scripts/vm/egress-probe.sh` SHALL для каждого хоста печатать `<host> <resolved|unresolved|sinkholed> <ip|-> <http-код|none>`; результат записывается в `docs/harness-in-vm.md` как измерение; скрипт SHALL NOT менять DNS, `hosts` или маршруты.
5. WHEN Orca, агенты, хуки и таймер `harness-ingest.py` работают THE они SHALL работать в VM на VM-локальных путях и сами управлять git-ворктри VM; спека SHALL NOT вводить трансляцию путей, а `docs/harness-in-vm.md` SHALL сказать, что Orca вне VM переводит харнесс в деградированный host-mount режим (Requirement 7.4).
6. WHEN `serve.py` отвечает в контейнере THE `GET /health` SHALL возвращать 200; VM-проверка достижимости с хоста (`Invoke-WebRequest http://127.0.0.1:${HARNESS_PORT}/health`) SHALL быть записана в доках как измерение (проброс `localhost` WSL2 проверяется, а не обещается).

### Requirement 9: Время жизни данных

**User Story:** как владелец, я хочу знать, что одноразово, а что — истина.

#### Acceptance Criteria

1. WHEN читаются тома стека THE `otel-prometheus`, `otel-tempo`, `otel-collector`, `otel-grafana`, `harness-snapshots` SHALL быть названы в `docs/harness-in-vm.md` одноразовыми: потеря тома теряет историю метрик/трейсов (и неотправленную очередь коллектора), а не истину.
2. WHEN выполняется `docker compose config` THE ни один том SHALL NOT содержать `harness.db`, `harness-ledger.jsonl`, `orca-orch.json` и `harness-account.jsonl`: системой записи остаются SQLite харнесса и леджер на файловой системе VM; эта спека не переносит их в контейнеры и не владеет ими.
3. WHEN VM пересоздаётся THE выгрузка состояния SHALL оставаться ответственностью `scripts/vm/export.ps1` из `docs/vm-environment.md`; тома стека в неё не входят (Q5).
4. WHEN читаются `PROMETHEUS_RETENTION_TIME` и `PROMETHEUS_RETENTION_SIZE` THE умолчания SHALL быть `180d` и `12GB` (сегодняшние значения), а флаги Prometheus SHALL брать их из этих переменных.

### Requirement 10: Переход

**User Story:** как владелец, я хочу переезжать без остановки того, что работает.

#### Acceptance Criteria

1. WHEN один и тот же `ops/otel/compose.yaml` запускается THE различие режимов SHALL быть только в `ops/otel/.env`: режим A (host-mount: каталоги состояния хоста смонтированы через Docker Desktop) и режим B (vm-local: всё в VM), набор переменных — `ops/otel/env.example`.
2. WHEN выполняется `docker compose run --rm harness --dump-state <STATE> --now 2026-11-20T12:00:00Z --sections <разделы>` и `py -3 serve.py --dump-state <STATE> --now 2026-11-20T12:00:00Z --sections <разделы>` на одном каталоге состояния THE выходы SHALL быть идентичны для каждого раздела, не содержащего абсолютных путей; разделы с путями перечислены в `docs/harness-in-vm.md` с причиной.
3. WHEN работа этой спеки закончена THE сегодняшний стек Docker Desktop (`name: otel`) SHALL NOT быть остановлен или удалён ни одной задачей: вывод его из эксплуатации — действие владельца.
4. WHEN переход откатывается THE откат SHALL быть «перестать пользоваться VM-стеком и запустить `serve.py` на хосте»; общего изменяемого состояния у режимов нет, поэтому расхождений нет.

### Requirement 11: Сквозная приёмка

**User Story:** как владелец, я хочу одной командой убедиться, что цепочка агент → коллектор → Prometheus → харнесс → браузер работает.

#### Acceptance Criteria

1. WHEN выполняется `python3 scripts/stack-accept.py` в VM (или `py -3 scripts/stack-accept.py` в режиме A) THE код SHALL быть 0 при выполнении всех шагов: синтетическая метрика через `COLLECTOR_BASE` доходит до `GET <origin харнесса>/api/otel/query`; ответ без `Access-Control-Allow-Origin`; `/api/otel/config` даёт `grafanaBase: null` при выключенном профиле; сдвиг `mtime` файла состояния двигает `revision` в `/api/events` не позже чем за 5 секунд; режим `--parity` проходит Requirement 10.2.
2. WHEN выполняется `python3 scripts/stack-accept.py --probe-dead-prometheus` THE скрипт SHALL запустить **второй** голый процесс харнесса на свободном порту с `HARNESS_PROMETHEUS_BASE`, указывающим на мёртвый порт, и убедиться, что `/api/otel/query` отвечает 502, а `/api/state` — 200; контейнеры SHALL NOT останавливаться.
3. WHEN хранилище недоступно THE скрипт SHALL завершаться кодом 2 (по контракту `otel-accept.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно).

## Non-Goals

- Перенос `harness.db`, леджера и `orca-orch.json` в контейнеры или тома (Requirement 9.2).
- Трансляция путей `E:\` ↔ `/home/orca` и любая «двойная» адресация (Requirement 7).
- Порт `orca-orch.ps1`, `harness-ledger.ps1` и 18 Windows-строк в `harness/app/jobs.py` на Linux — это `docs/vm-environment.md` (фаза P3); здесь запуск eval-прогонов со страницы закрыт (`allowRun=false`).
- Git-реле, GitHub-политика, учётные данные, Godot-экран, ключи агентов — `docs/vm-environment.md`.
- Новые метрики, дашборды, правки `otelcol.yaml` (кроме переменных портов) — `otel-metrics`.
- Адаптеры транскриптов `claude` и `codex` (остаются заглушками), адаптер Hermes `state.db` (решение лестницы D8, задача 21 `otel-metrics`).
- Выгрузка и восстановление данных Prometheus и Tempo (Q5).
- Остановка, удаление или перезапуск контейнеров сегодняшнего стека Docker Desktop.
