# Implementation Plan: harness-compose

## Overview

Целевое состояние: один compose-проект `harness` (`ops/harness/compose.yaml`), шесть сервисов в двух профилях, БД LiteLLM в именованном томе `litellm-pgdata` после `pg_dump` → restore, прокси в контейнере; `ops/otel/compose.yaml` удалён; хост-процесс `litellm-run.ps1` остаётся запасным путём.

**Тесты: `mvp`.** Один owning-тест — `tests/test_compose_manifest.py` (манифест: имя проекта, сервисы и профили, loopback-порты, тома, закреплённые теги, сверка портов с `harness/config.py`). Остальные задачи `_Tests: no`: файл конфигурации, генератор окружения, скрипт-приёмка, документ и удаление файла проверяются командой приёмки, а не отдельным тестом.

**Правила исполнения (репозиторий).** Docker Desktop принадлежит владельцу: ни одна задача не выполняет `docker stop|down|rm|restart|kill` и не меняет контейнеры. Разрешены `docker compose config`, `ps`, `docker image inspect`, `docker run --rm <образ> sh -c 'echo $PGDATA'` (только чтение) и HTTP-проверки. Все `docker compose up|stop|rm`, `pg_dump`, `psql` и удаление старого контейнера/проекта/тома выполняет владелец по runbook `docs/harness-compose.md`; задачи их описывают и проверяют результат.

**Зависимости от других спек.**
- `coverage-live-labels` (открыта, 4 задачи) правит `docs/otel-stack.md` — файл пересекается с задачей 8. Задача 8 стартует после слияния её правки, иначе две ветки правят один документ.
- `harness-in-vm` (отложена) задачами 7 и 12 правит `ops/otel/compose.yaml` и `docs/otel-stack.md` — после этой спеки её задача 7 недействительна (compose-файл удалён, проект переименован); `harness-in-vm` переписывается отдельным раундом архитектора до своего запуска, запускать её в текущем виде нельзя.
- `telemetry-plane` (открыта, 1 задача) владеет `docs/telemetry-plane.md`, где тоже встречаются команды старого compose; этот документ в файловый список не входит и остаётся её.
- `proxy-budgets` (закрыта, слита) определила `litellm.config.yaml` и `litellm-run.ps1`; эта спека меняет в них ровно одно — источник DSN.

**Решения владельца (не исполнителя)** — Q1…Q5 в `.orca/QUESTIONS.md`: каталог конфигов после переезда, способ монтирования, объём тестов, `restart`-политика, порядок удаления старого проекта. Рекомендованные ответы заложены в задачи; смена ответа правит только названное в Q-таблице место.

## Tasks

- [ ] 1. `ops/harness/compose.yaml` — единственный compose: шесть сервисов, два профиля, пять томов
  - _Type: backend_
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 6.2_
  - _Tests: no_
  - Файлы: `ops/harness/compose.yaml` (новый).
  - Что: форма **дословно** из `design.md`, «Контракт файла `ops/harness/compose.yaml`»: `name: harness`; `otelcol`, `prometheus`, `tempo`, `grafana` в профиле `observability` с сегодняшними образами, `mem_limit`/`cpus`, командами и `restart: "no"`; `litellm` и `litellm-db` в профиле `budget` с `restart: unless-stopped`; порты только `"127.0.0.1:<хост>:<контейнер>"` (4317, 4318, 9090, 3200, 3300, 4000, 15440); тома `harness-collector`, `harness-prometheus`, `harness-tempo`, `harness-grafana`, `litellm-pgdata`; конфиги observability монтируются из `../otel/...`, Grafana — из `../grafana/...`; `env_file: [.env]` стоит **только** у `litellm`, у `litellm-db` — `environment` с `POSTGRES_USER/PASSWORD/DB`; `litellm` получает `command --config /config/litellm.config.yaml --port 4000`, монтирование `${LITELLM_CONFIG_DIR:?…}:/config:ro`, `PYTHONPATH=/config`; том `litellm-pgdata` монтируется в `PGDATA`, **прочитанный из образа** (`docker run --rm pgvector/pgvector:pg18 sh -c 'echo $PGDATA'`), не предполагаемый. Тег LiteLLM — из `litellm --version` на хосте и опубликованных тегов `ghcr.io/berriai/litellm`; `latest`/`main` запрещены. Файл `ops/harness/.env` не создавать (задача 2), `up` не запускать. Записать в отчёт две измеренные строки для документа: фактический тег LiteLLM, фактический `PGDATA`.
  - Приёмка: `docker compose -f ops/harness/compose.yaml --profile observability --profile budget config --services` (при `.env`, созданном задачей 2) — код 0, отсортированно равно `grafana, litellm, litellm-db, otelcol, prometheus, tempo`; `--profile observability` — ровно четыре, `litellm` и `litellm-db` отсутствуют; `docker compose -f ops/harness/compose.yaml config --images | ForEach-Object { $_ -match ':v?\d+\.\d+(\.\d+)?[\w.-]*$|@sha256:[0-9a-f]{64}$' }` — все `True`; `rg -n "\"0\.0\.0\.0:|\"localhost:|image: .*:(latest|main)$" ops/harness/compose.yaml` — код 1; поведение `docker compose -f ops/harness/compose.yaml config --services` **без профилей** замерено, код и список записаны в отчёт одной строкой; **отрицательный**: `docker compose -f ops/harness/compose.yaml --profile budget config --services` после временного переименования `.env` — ненулевой код, в выводе названа `LITELLM_CONFIG_DIR` (файл вернуть на место).

- [ ] 2. `scripts/harness-env.ps1` и `ops/harness/.env` в `.gitignore`
  - _Type: backend_
  - _Requirements: 3.1, 3.2, 4.5_
  - _Tests: no_
  - Файлы: `scripts/harness-env.ps1` (новый), `.gitignore`.
  - Что: генератор окружения: читает `C:\Users\alex4\.config\opencode\secrets\plusvibe.key` → `LITELLM_DEEP_KEY` и `LITELLM_FLASH_KEY`, `deepseek.key` → `LITELLM_BOTS_KEY`, `litellm-master.key` → `LITELLM_MASTER_KEY`; пишет `ops/harness/.env` ровно с девятью переменными из `design.md` («Секреты и `ops/harness/.env`»): перечисленные четыре, `LITELLM_DATABASE_URL=postgresql://litellm:litellm@litellm-db:5432/litellm`, `LITELLM_CONFIG_DIR=C:/Users/alex4/.config/opencode/scripts`, `POSTGRES_USER=litellm`, `POSTGRES_PASSWORD=litellm`, `POSTGRES_DB=litellm`. Ключи **провайдерские**, не виртуальные (`secrets/litellm-<полоса>.key` в файл не попадают — так было 2026-12-01 и все платные вызовы получили 401). Отсутствующий или пустой файл ключа — код 1, перечисление недостающих, `.env` не создаётся и не перезаписывается частично; повторный запуск даёт тот же результат. `.gitignore`: правила `ops/harness/.env`, `ops/harness/*.dump`, `ops/harness/*.sql` рядом с существующим `ops/otel/.env`.
  - Приёмка: `powershell -NoProfile -File scripts/harness-env.ps1` — код 0; `rg -c "^(LITELLM_(DEEP|FLASH|BOTS|MASTER)_KEY|LITELLM_DATABASE_URL|LITELLM_CONFIG_DIR|POSTGRES_(USER|PASSWORD|DB))=" ops/harness/.env` печатает `9`, а `rg -c "^[A-Z_]+=" ops/harness/.env` — тоже `9` (девятая строка не лишняя); `git check-ignore -v ops/harness/.env` — код 0; `powershell -NoProfile -File scripts/harness-env.ps1 -SecretsDir <пустой временный каталог>` — код 1, `ops/harness/.env` не изменён (`Get-FileHash` до/после совпадает); **отрицательный**: `rg -n "litellm-(pv-deep|pv-flash|bots)\.key" scripts/harness-env.ps1` — код 1.

- [ ] 3. Один DSN на два пути: `litellm.config.yaml` через `os.environ/LITELLM_DATABASE_URL`, `litellm-run.ps1` её требует
  - _Type: backend_
  - _Requirements: 3.3, 3.5, 3.6, 7.1, 7.2, 7.3, 7.5_
  - _Tests: no_
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` (рабочий, вне git), `.opencode/specs/proxy-budgets/litellm.config.yaml` (копия для ревью — обновить тем же содержимым), `C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` (рабочий, вне git), `.opencode/specs/proxy-budgets/producer-litellm-run.ps1` (копия для ревью).
  - Что: в `general_settings` строка `database_url: postgresql://litellm:litellm@127.0.0.1:15440/litellm` заменяется на `database_url: os.environ/LITELLM_DATABASE_URL`; комментарий рядом называет два значения (контейнер — `litellm-db:5432`, хост — `127.0.0.1:15440`) и причину. `litellm-run.ps1`: перед запуском процесса `start` требует `LITELLM_DATABASE_URL` — незаданная (в PowerShell 5.1 пустое присваивание удаляет переменную, поэтому «пустая» и «незаданная» — одно состояние) даёт код 1, имя переменной в `state/litellm.log`, значение по умолчанию не подставляется. Остальной контракт скрипта (`start|stop|status`, pid-файл, лог, health `:4000/health/liveliness`) не меняется. Если установленная версия читает `general_settings.database_url` буквально, не подставляя `os.environ/`, — записать это в отчёт и **остановиться**: откат требует решения архитектора.
  - Приёмка: `rg -n "database_url: os.environ/LITELLM_DATABASE_URL" C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` — код 0, ровно одно совпадение; `rg -n "LITELLM_DATABASE_URL" C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` — код 0; `powershell -NoProfile -File ...\litellm-run.ps1 status` — код 0 или 1 по факту живости, JSON с полями `port`, `pid`, `healthy`, `config`; `Get-FileHash` рабочих и ревью-копий совпадает; **отрицательный**: `Remove-Item Env:LITELLM_DATABASE_URL -ErrorAction SilentlyContinue; powershell -NoProfile -File ...\litellm-run.ps1 start` — код 1, в `state/litellm.log` строка с именем переменной, порт 4000 не занят новым процессом; живое доказательство соединения с базой (`/key/list`) даёт задача 6, не эта.

- [ ] 4. `tests/test_compose_manifest.py` — owning-тест манифеста
  - _Type: backend_
  - _Requirements: 1.4, 2.3, 9.4_
  - _Tests: mvp_
  - Файлы: `tests/test_compose_manifest.py` (новый).
  - Что: тест читает `ops/harness/compose.yaml` (если `yaml` недоступен — `docker compose -f ops/harness/compose.yaml config --format json`, путь можно подать переменной) и проверяет: `name == "harness"`; множество сервисов ровно `{otelcol, prometheus, tempo, grafana, litellm, litellm-db}`; профили — `observability` у первых четырёх, `budget` у двух последних, сервисов без профиля нет; каждый `ports`-элемент соответствует `^127\.0\.0\.1:\d+:\d+$`; множество портов хоста ровно `{4317, 4318, 9090, 3200, 3300, 4000, 15440}`; тома верхнего уровня ровно `{harness-collector, harness-prometheus, harness-tempo, harness-grafana, litellm-pgdata}`; каждый `image` с закреплённым тегом; `harness/config.py` содержит `9090`, `3200`, `3300` в `PROMETHEUS_BASE`/`TEMPO_BASE`/`GRAFANA_BASE`. Единственность compose-файла и отсутствие `ops/otel/compose.yaml` **не проверяются**: до задачи 7 в дереве два файла, и этот тест был бы красным всю волну W2 (владелец этой строки — приёмка задачи 7). **Отрицательные** случаи — на синтетической строке манифеста: порт `0.0.0.0:9090:9090` → падение; незакреплённый `:latest` → падение; пропавший том → падение. Один тест на поведение, без fuzz и golden-файлов.
  - Приёмка: `py -3 -m pytest tests/test_compose_manifest.py -q` — код 0; число тестовых функций 1–4; **отрицательный**: локальная подмена манифеста (порт `0.0.0.0`) валит тест (доказательство, что проверка ловит регресс; в коммит не входит); `py -3 -m pytest tests/ -q -x` — без новых падений относительно базы.

- [ ] 5. `docs/harness-compose.md` — runbook переезда, профили, «как добавить сервис», откат
  - _Type: docs_
  - _Requirements: 1.4, 4.6, 6.1, 6.3, 7.4, 8.1, 8.2, 8.3, 8.5_
  - _Tests: no_
  - Файлы: `docs/harness-compose.md` (новый).
  - Что: документ на русском, идентификаторы и команды английские. Разделы: топология и таблица сервисов/портов/томов из `design.md`; **профили** (`observability`, `budget`) и две команды запуска; **runbook** — таблица шагов 1-12 из `design.md` «Порядок переезда», у каждого шага столбец `Кто` (владелец — все `docker compose up|stop|rm`, `pg_dump`, `psql`; исполнитель — файлы, скрипты, чтение) и столбец проверки; **простой** определён как «от `litellm-run.ps1 stop` до 200 на `/health/liveliness` контейнера», строка «простой: не более 60 с, измерено <число> с на репетиции» с местом под число; **репетиция** описана отдельным шагом и замеряет **всё окно** (stop → `pg_dump` → restore в одноразовый том → `up` прокси → 200), с запретом переезда при превышении 60 с; **проверка полос и базы** — `scripts/harness-compose-verify.py` плюс ручная последовательность (`/v1/models`, `/key/list`, `--check`); **откат** — последовательность целиком из `design.md` «Откат» (новый `litellm`/`litellm-db` остановлены → `docker start` старого контейнера на 15440 → `litellm-run.ps1 start`; после шага 11 откат только из дампа), плюс возврат наблюдаемости; **«Как добавить сервис»** — три шага, ни одного второго файла; **запасной путь** — `litellm-run.ps1` как единственная альтернатива при отсутствии Docker, с переменными и проверкой; фактический тег образа LiteLLM и `PGDATA` (из отчёта задачи 1) записаны здесь; шаги удаления старого контейнера/проекта/анонимного тома помечены «владелец»; строка о судьбе томов `otel_otel-*` (сегодня `docs/otel-stack.md:253-259`) — «решает владелец после переезда».
  - Приёмка: `rg -n "ops/harness/compose.yaml" docs/harness-compose.md` — код 0; `rg -n "observability" документа` и `rg -n "budget"` находят оба профиля; `rg -n "не более 60" docs/harness-compose.md` — код 0; `rg -n "репетиц" docs/harness-compose.md` — код 0; `rg -c "^\| " docs/harness-compose.md` ≥ 12; заголовки `## Откат`, `## Как добавить сервис`, `## Профили`, `## Запасной путь` — все на месте; **отрицательный**: ни одна строка `docker (stop|down|rm|restart|kill)` не адресована исполнителю — построчная проверка столбца `Кто`, результат в отчёт; `rg -n "запасн" docs/harness-compose.md` — код 0.

- [ ] 6. `scripts/harness-compose-verify.py` и приёмка живого стека
  - _Type: backend_
  - _Requirements: 2.4, 3.1, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4, 5.2, 8.4, 9.1, 9.2, 9.3_
  - _Tests: no_
  - Файлы: `scripts/harness-compose-verify.py` (новый).
  - Что: stdlib-программа, коды как у `scripts/otel-accept.py`: 0 — прошло, 1 — утверждение не выполнено, 2 — недоступно (стек не поднят, docker недоступен). Печатает `OK|FAIL <шаг>`. Шаги: (1) `docker compose -f ops/harness/compose.yaml ps --format json` — шесть сервисов в проекте `harness`, каждый отвечает за свой порт; (2) `GET http://127.0.0.1:9090/-/healthy`, `:3200/ready`, `:3300/api/health` — 200; (3) `GET :4000/health/liveliness` — 200; (4) `GET :4000/key/list` с master-ключом — 200 и три полосовых ключа (чтение restored-базы, а не признак живости); (5) три полосы: `GET :4000/v1/models` с ключом из `C:\Users\alex4\.config\opencode\secrets\litellm-<полоса>.key`, 200 и имя модели полосы в списке; (6) `GET :4000/v1/models` без `Authorization` — 401; (7) `GET :8787/api/otel/config` — `grafanaBase == http://127.0.0.1:3300`; `GET :8787/api/otel/query?...` — 200; `GET :8787/` — 200; (8) `py -3 serve.py --selftest` — код 0; (9) `--snapshot <файл JSON>`: сверка `spend` трёх полос со снимком (`--check` бюджета и `docker exec`-независимая проверка `count(*)` уже сделаны владельцем в шагах 5, 8, 10 runbook — скрипт читает только HTTP). Ни одна команда не меняет состояние контейнеров (`ps`, `config`, HTTP GET). Затем — прогон на живом стеке после шагов 3, 6-10 runbook; результат (код и хвост вывода) в отчёт. Если стек не поднят — код 2, задача закрывается отчётом «не проверено, стек не поднят», без остановки контейнеров.
  - Приёмка: `py -3 scripts/harness-compose-verify.py --help` — код 0; на поднятом стеке — код 0 (на неподнятом — код 2 и строка «стек не поднят»); `rg -n "docker (stop|down|rm|restart|kill)" scripts/harness-compose-verify.py` — код 1; `py -3 scripts/litellm-budget-sync.py --check` — код 0; **отрицательные**: подмена ключа полосы на мусор (`--lane-key bots=<файл-мусор>`) — шаг 5 даёт `FAIL` и код 1; запуск против закрытого порта 4000 — код 2, а не 1.

- [ ] 7. Удаление `ops/otel/compose.yaml` и ссылки на путь в докстринге
  - _Type: backend_
  - _Requirements: 5.1, 5.3, 6.4_
  - _Tests: no_
  - Файлы: `ops/otel/compose.yaml` (удаление), `scripts/otel-accept.py` (только докстринг/комментарий со ссылкой на путь compose).
  - Что: `git rm ops/otel/compose.yaml` — **только после** отчёта задачи 6 с кодом 0 (и после того, как владелец выполнил шаги 11 runbook, иначе ветка расходится с реальностью). В `scripts/otel-accept.py` ссылка `ops/otel/compose.yaml` (строка 4 и, если есть, комментарии) заменяется на `ops/harness/compose.yaml`; ни одной другой строки скрипта не трогать. Никаких других файлов в `ops/otel/` не перемещать.
  - Приёмка: `git ls-files "ops/**/compose*.y*ml"` — ровно `ops/harness/compose.yaml`; `Test-Path ops/otel/compose.yaml` — `False`; `py -3 -m pytest tests/test_compose_manifest.py -q` — код 0; `rg -n "ops/otel/compose\.yaml" scripts` — код 1; `py -3 scripts/otel-accept.py --print-matrix` — код 0 (импорт и разбор не сломаны); **отрицательный**: `git status --short ops/otel/` показывает только удалённый `compose.yaml`, ни одного изменённого `otelcol.yaml`/`prometheus.yml`/`tempo.yaml`.

- [ ] 8. `docs/otel-stack.md` и глобальный `AGENTS.md`: один файл, одна команда
  - _Type: docs_
  - _Requirements: 5.4, 6.3, 7.4_
  - _Tests: no_
  - Файлы: `docs/otel-stack.md`, `C:\Users\alex4\.config\opencode\AGENTS.md` (рабочий, вне git).
  - Что: в `docs/otel-stack.md` **все пять** сегодняшних вхождений `ops/otel/compose.yaml` (`:3`, `:942`, `:1079`, `:1105`, `:1403`, все — строки команд) заменяются на `ops/harness/compose.yaml` с `--profile observability`; в разделе установки названы проект `harness`, шесть сервисов, два профиля и то, что конфиги четырёх сервисов остаются в `ops/otel/` (только конфигурация, без compose); в разделе «Остановка» — `docker compose -f ops/harness/compose.yaml stop` как команда владельца, без `down`; строки 253-259 про тома `otel_otel-*` получают примечание «имена томов проекта `otel`; судьба — решение владельца после переезда, см. `docs/harness-compose.md`»; одна строка «старый проект `otel` выведен из эксплуатации, история — `docs/harness-compose.md`». Секции, которые правит `coverage-live-labels`, не переписываются. В `C:\Users\alex4\.config\opencode\AGENTS.md` раздел про контейнеры (в §0a, правило «Docker Desktop принадлежит владельцу») дополняется абзацем: все сервисы харнесса — один файл `ops/harness/compose.yaml`, один проект `harness`, команда с двумя профилями; `litellm-run.ps1` — запасной путь без Docker. Правило владельца контейнеров не меняется.
  - Приёмка: `rg -n "ops/otel/compose\.yaml" docs/otel-stack.md README.md docs/harness-compose.md` возвращает только строки трёх допустимых видов (R5.4): слово «удалён», `git show <база>:ops/otel/compose.yaml`, `docker compose -f ops/otel/compose.yaml up -d` в разделе «Откат» — результат построчной проверки в отчёт; `rg -n "ops/harness/compose\.yaml" docs/otel-stack.md` — код 0; `rg -n "ops/harness/compose\.yaml" C:\Users\alex4\.config\opencode\AGENTS.md` — код 0; `rg -n "otel_otel-" docs/otel-stack.md` — строки с примечанием о судьбе томов; `node C:\Users\alex4\.config\opencode\skills\kiro-specs\scripts\check-spec.mjs .opencode/specs/harness-compose` — код 0; **отрицательный**: `rg -n "docker (down|rm|kill)" docs/otel-stack.md C:\Users\alex4\.config\opencode\AGENTS.md` — код 1.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": "W1", "tasks": ["1", "2", "3"], "dependsOn": [] },
    { "id": "W2", "tasks": ["4", "5"], "dependsOn": ["W1"] },
    { "id": "W3", "tasks": ["6"], "dependsOn": ["W2"] },
    { "id": "W4", "tasks": ["7", "8"], "dependsOn": ["W3", "coverage-live-labels"] }
  ],
  "after": {
    "4": ["1"],
    "5": ["1", "3"],
    "6": ["5"],
    "7": ["6"],
    "8": ["6"]
  }
}
```

## Notes

- **Порядок ревью:** W1 (1, 2, 3) → W2 (4, 5) → W3 (6) → W4 (7, 8). Три задачи W1 не пересекаются по файлам: `ops/harness/compose.yaml`; `scripts/harness-env.ps1`+`.gitignore`; `litellm.config.yaml`+`litellm-run.ps1` с ревью-копиями. W2: тест после манифеста, документ после манифеста и DSN (runbook цитирует и тег образа, и источник DSN). W3 — приёмка до любого удаления. W4: удаление и документация после доказанной приёмки.
- **Внутриволновые края:** `"4": ["1"]` (тест читает настоящий манифест), `"5": ["1","3"]` (runbook цитирует форму и DSN), `"6": ["5"]` (приёмка следует runbook), `"7": ["6"]`, `"8": ["6"]` — удаление и документ только после кода 0 приёмки.
- **Внешняя зависимость:** волна W4 зависит от `coverage-live-labels` (её правка `docs/otel-stack.md` должна быть в базе раньше задачи 8). `harness-in-vm` в `dependsOn` не входит: она отложена, и зависеть от неё значит не запуститься никогда; её задача 7 признана недействительной (см. «Зависимости от других спек»).
- **Почему одна спека, а не две.** Гейт предлагал `SPLIT` на `harness-compose-observability` и `harness-compose-budget`. Отклонено: владелец просил один стек и один файл, обе половины правят `ops/harness/compose.yaml` и `docs/harness-compose.md`, значит они всё равно шли бы последовательно — цена разделения два гейта и два PR за то же изменение. Решение записано в `requirements.md`, Non-Goals (G10).
- **Ни одна задача не останавливает и не удаляет контейнеры.** Все `docker compose up|stop|rm`, `pg_dump`, `psql` и удаление старого контейнера/тома адресованы владельцу в runbook; исполнитель выполняет `docker compose config|ps`, `docker image inspect`, `docker run --rm` для чтения `PGDATA` и HTTP-проверки.
- **`harness/config.py` не меняется** ни одной задачей: порты 9090/3200/3300 сохранены намеренно, тест задачи 4 проверяет это как контракт. Устаревший комментарий `config.py:47` — известный остаток, описан в документе задачи 8.
- **Порядок дампа (G9):** прокси останавливается **до** `pg_dump`, иначе строки расхода между дампом и остановкой теряются; простой считается от остановки прокси до 200 на `/health/liveliness`.
- **Отложенный долг:** если `general_settings.database_url` не поддерживает `os.environ/` в установленной версии, задача 3 останавливается и возвращает вопрос архитектору; если репетиция не укладывается в 60 с, переезд запрещён до решения владельца — оба предела не расширяются молча.

## Gate record

- **Раунд 1** (`spec-check`, Opus через PlusVibe, 02.12.2026): `CHANGES REQUESTED`, 16 блокеров, `ESCALATE: yes`, рекомендация `SPLIT`. Исправлено: R1.5/R1.6 (поведение Compose без профилей замеряется, а не утверждается), девять переменных `.env` в трёх местах, одно правило для `LITELLM_DATABASE_URL`, `/key/list` как доказательство соединения с базой, `--check` в бюджетной проверке, карта R→задачи, тест манифеста без проверки единственности compose, разведение R5.4 и отката, замер всего окна простоя. Отклонено с причиной: `SPLIT` (G10).
- **Раунд 2** (тот же гейт, дельта): блокеры 8-16 раунда 1 подтверждены закрытыми; остались четыре — предел 60 с мерился на части окна, откат не разводил занятый порт 15440, R5.4 не считал строку отката `up -d`, находки вида (B4). **Исправлено после капа** (третьего раунда по правилу двух раундов нет, поэтому эти правки гейтом не подтверждены и считаются принятым долгом): репетиция меряет всё окно (R8.2, `design.md` шаг 2), откат описан последовательностью из трёх команд с освобождением порта (R4.6, `design.md` «Откат»), R5.4 и приёмка задачи 8 перечисляют три допустимых вида строк и все пять сегодняшних вхождений в `docs/otel-stack.md`, `key_alias` вместо самого ключа в R3.4.
- **Kiro недоступен на момент гейта:** три вызова `orca-orch spec -Runtime kiro -Model claude-opus-5.5` завершились кодом 1 за 63-64 с без вывода и без кредитов, прямой probe `kiro-cli chat` дал `ServerConnectionResetError … TRANSIENT`. Гейт выполнен на том же Opus через `-Runtime opencode -Role spec-check`; субагент `spec-oracle` не мог читать файлы (MCP `repo-filesystem` ограничен другими проектами).
- **Что осталось долгом:** подтверждение гейтом правок, сделанных после капа; `POSTGRES_*` в `.env` и `environment` у `litellm-db` дублируются (замечание гейта, оставлено осознанно); устаревший комментарий `harness/config.py:47` не правится.
