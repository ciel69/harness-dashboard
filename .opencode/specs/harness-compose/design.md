# Design: harness-compose

## Целевая топология

Один compose-проект `harness`, один файл `ops/harness/compose.yaml`, два профиля:

| сервис | профиль | образ (тег закреплён) | порт хоста → контейнера | том |
|---|---|---|---|---|
| `otelcol` | `observability` | `otel/opentelemetry-collector-contrib:0.165.0` | `127.0.0.1:4317:4317`, `127.0.0.1:4318:4318` | `harness-collector` |
| `prometheus` | `observability` | `prom/prometheus:v3.16.0` | `127.0.0.1:9090:9090` | `harness-prometheus` |
| `tempo` | `observability` | `grafana/tempo:2.10.10` | `127.0.0.1:3200:3200` | `harness-tempo` |
| `grafana` | `observability` | `grafana/grafana:13.2.6` | `127.0.0.1:3300:3000` | `harness-grafana` |
| `litellm` | `budget` | `ghcr.io/berriai/litellm:<версия установленного прокси>` | `127.0.0.1:4000:4000` | — (конфиг read-only) |
| `litellm-db` | `budget` | `pgvector/pgvector:pg18` | `127.0.0.1:15440:5432` | `litellm-pgdata` |

Сервисы без профиля не остаются. Что именно печатает `docker compose config --services` без профилей, спека **не предписывает**: это поведение установленной версии Compose, оно замеряется в задаче 1 и записывается в документ одной строкой (R1.6). Единственная документированная команда запуска всегда называет оба профиля.

Файлы конфигурации четырёх observability-сервисов **остаются** в `ops/otel/` (`otelcol.yaml`, `currency.generated.yaml`, `prometheus.yml`, `tempo.yaml`, `.env` для пароля Grafana) и монтируются из нового файла относительными путями `../otel/...`; provisioning и дашборды Grafana — `../grafana/...`. Причина: пути `ops/otel/*.json|yaml` зашиты в `scripts/otel-accept.py:4-13`, `scripts/otel_gates.py:106,472,1182`, `scripts/otel-gen-currency.py:4,46`, `scripts/otel_reconcile.py:112,756`, `scripts/otel-ttft-probe.py:5`; перенос каталога — отдельная работа и отдельное решение владельца (Q1). Каталог `ops/otel/` после переезда держит только конфигурацию.

## Контракт файла `ops/harness/compose.yaml`

Форма задаётся дословно; исполнитель не меняет имена сервисов, томов, переменных и профилей — на них ссылаются задачи, документы и проверки.

```yaml
name: harness

services:
  otelcol:
    profiles: ["observability"]
    image: otel/opentelemetry-collector-contrib:0.165.0
    mem_limit: 512m
    cpus: "1.0"
    command:
      - "--config=/etc/otelcol/otelcol.yaml"
      - "--config=/etc/otelcol/currency.generated.yaml"
    ports: ["127.0.0.1:4317:4317", "127.0.0.1:4318:4318"]
    volumes:
      - ../otel/otelcol.yaml:/etc/otelcol/otelcol.yaml:ro
      - ../otel/currency.generated.yaml:/etc/otelcol/currency.generated.yaml:ro
      - harness-collector:/var/lib/otelcol
    depends_on: [prometheus, tempo]
    restart: "no"

  prometheus:
    profiles: ["observability"]
    image: prom/prometheus:v3.16.0
    mem_limit: 1g
    cpus: "1.0"
    command:
      - --config.file=/etc/prometheus/prometheus.yml
      - --web.enable-remote-write-receiver
      - --web.enable-otlp-receiver
      - --storage.tsdb.path=/prometheus
      - --storage.tsdb.retention.time=180d
      - --storage.tsdb.retention.size=12GB
    ports: ["127.0.0.1:9090:9090"]
    volumes:
      - ../otel/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - harness-prometheus:/prometheus
    restart: "no"

  tempo:
    profiles: ["observability"]
    image: grafana/tempo:2.10.10
    mem_limit: 512m
    cpus: "0.5"
    command: ["-config.file=/etc/tempo/tempo.yaml"]
    ports: ["127.0.0.1:3200:3200"]
    volumes:
      - ../otel/tempo.yaml:/etc/tempo/tempo.yaml:ro
      - harness-tempo:/var/tempo
    restart: "no"

  grafana:
    profiles: ["observability"]
    image: grafana/grafana:13.2.6
    mem_limit: 512m
    cpus: "0.5"
    env_file: [../otel/.env]          # пароль администратора, пишется ops/otel/install.ps1
    environment:
      GF_AUTH_ANONYMOUS_ENABLED: "true"
      GF_AUTH_ANONYMOUS_ORG_ROLE: "Viewer"
    ports: ["127.0.0.1:3300:3000"]
    volumes:
      - ../grafana/provisioning:/etc/grafana/provisioning:ro
      - ../grafana/dashboards:/var/lib/grafana/dashboards:ro
      - harness-grafana:/var/lib/grafana
    depends_on: [prometheus, tempo]
    restart: "no"

  litellm:
    profiles: ["budget"]
    image: ghcr.io/berriai/litellm:<pinned>
    command: ["--config", "/config/litellm.config.yaml", "--port", "4000"]
    env_file: [.env]
    environment:
      PYTHONPATH: /config
      PYTHONIOENCODING: utf-8
      PYTHONUTF8: "1"
    ports: ["127.0.0.1:4000:4000"]
    volumes:
      - ${LITELLM_CONFIG_DIR:?LITELLM_CONFIG_DIR is not set}:/config:ro
    depends_on: [litellm-db]
    restart: unless-stopped

  litellm-db:
    profiles: ["budget"]
    image: pgvector/pgvector:pg18
    environment:
      POSTGRES_USER: litellm
      POSTGRES_PASSWORD: litellm
      POSTGRES_DB: litellm
    ports: ["127.0.0.1:15440:5432"]
    volumes:
      - litellm-pgdata:<PGDATA образа>
    restart: unless-stopped

volumes:
  harness-collector: {}
  harness-prometheus: {}
  harness-tempo: {}
  harness-grafana: {}
  litellm-pgdata: {}
```

Три места, где форма выше — не догадка, а требование проверить факт и записать его:

1. **`<pinned>`** — тег образа LiteLLM. Берётся из версии, которую печатает установленный на хосте `litellm --version` (`litellm.config.yaml` называет 1.111.1), и сверяется с тегами, опубликованными `ghcr.io/berriai/litellm`. `latest` и `main` запрещены (R1.4). Фактический тег записывается в `docs/harness-compose.md`.
2. **`<PGDATA образа>`** — каталог данных. Для официальных `postgres` 18 он отличается от `/var/lib/postgresql/data`, поэтому путь **читается из образа** (`docker run --rm pgvector/pgvector:pg18 sh -c 'echo $PGDATA'`), а не предполагается; том монтируется ровно туда (R4.1).
3. **Монтирование `/config`** — источник `${LITELLM_CONFIG_DIR:?…}` из `ops/harness/.env`. Монтируется **каталог**, а не файл: `scripts/fx-config.py` переписывает `litellm.config.yaml` ежедневно, а bind-монтирование одного файла не переживает атомарную замену (inode меняется, контейнер продолжает видеть старый). Каталог read-only, `PYTHONPATH=/config` — так рядом с конфигом виден `litellm_budget_refusal.py`, который `litellm_settings.callbacks` (`litellm.config.yaml:139`) требует в том же каталоге.

Сервис `litellm-db` секретов прокси **не получает**: у него только `environment` с `POSTGRES_*`. `env_file: [.env]` стоит лишь у `litellm`, иначе провайдерские ключи и master-ключ попадали бы в контейнер базы без нужды.

## Секреты и `ops/harness/.env`

Один сгенерированный файл, два потребителя: `env_file` контейнера `litellm` и интерполяция Compose (`${LITELLM_CONFIG_DIR:?…}`) — Compose читает `.env` из каталога проекта автоматически. Ровно девять переменных:

```
LITELLM_DEEP_KEY=<plusvibe.key>
LITELLM_FLASH_KEY=<plusvibe.key>
LITELLM_BOTS_KEY=<deepseek.key>
LITELLM_MASTER_KEY=<litellm-master.key>
LITELLM_DATABASE_URL=postgresql://litellm:litellm@litellm-db:5432/litellm
LITELLM_CONFIG_DIR=C:/Users/alex4/.config/opencode/scripts
POSTGRES_USER=litellm
POSTGRES_PASSWORD=litellm
POSTGRES_DB=litellm
```

Генератор — `scripts/harness-env.ps1` (новый): читает `~/.config/opencode/secrets/{plusvibe,deepseek,litellm-master}.key`, обрезает перевод строки, пишет файл одной операцией, отказывает (код 1), если хоть один ключ отсутствует или пуст, и **не** пишет частичный файл (R3.1, R3.2). `ops/harness/.env` добавлен в `.gitignore` тем же коммитом.

Разделение двух видов ключей — жёсткое, повтор 2026-12-01 недопустим: `LITELLM_DEEP_KEY`/`LITELLM_FLASH_KEY`/`LITELLM_BOTS_KEY` — **провайдерские** ключи, уходят наверх (`api_key: os.environ/…` в `litellm.config.yaml`); виртуальные ключи полос (`secrets/litellm-<полоса>.key`) в окружение контейнера не попадают никогда — их читает только клиент в `opencode.jsonc`.

## Контракт DSN: один конфиг на два пути

`litellm.config.yaml`, строка `general_settings.database_url`:

```yaml
database_url: os.environ/LITELLM_DATABASE_URL
```

- контейнер: `postgresql://litellm:litellm@litellm-db:5432/litellm` (из `.env`);
- хост-процесс: `postgresql://litellm:litellm@127.0.0.1:15440/litellm` — выставляет `litellm-run.ps1` перед стартом, рядом с существующей загрузкой `$KeyFiles`.

Подстановка `os.environ/<имя>` в этом файле уже используется для `master_key` (`litellm.config.yaml:154`) и `api_key` моделей, но что она работает и для `general_settings.database_url` — **проверяется, а не предполагается**: живое доказательство — `GET /key/list` с master-ключом (200 и три полосовых ключа), потому что этот ответ читается из базы (R3.4). Liveliness доказательством не считается: контейнер может быть живым без соединения с Postgres.

Если установленная версия читает это поле буквально, задача 3 **останавливается** и возвращает вопрос архитектору; откат («генерируемая копия конфига с выписанным DSN в `state/`») — решение архитектора, а не самостоятельная правка формы запуска.

`litellm-run.ps1` начинает `start` с проверки `LITELLM_DATABASE_URL`: незаданная переменная (в PowerShell 5.1 пустое присваивание её удаляет, поэтому «пустая» и «незаданная» — одно состояние) — код 1, причина в `state/litellm.log`, процесс не стартует (R7.5). Значение по умолчанию не подставляется.

## Порядок переезда и окно простоя

Роли разделены жёстко: контейнеры меняет **владелец** (`docker compose up|stop|rm`), исполнитель пишет файлы, скрипты и документ и читает состояние (`config`, `ps`, HTTP). Ни одна задача не выполняет `docker stop|down|rm|kill`.

Простой определён явно: **от `litellm-run.ps1 stop` до ответа 200 на `/health/liveliness` контейнера `litellm`** — то есть шаги 6-9 таблицы. Всё остальное — «простоя нет».

| # | Шаг | Кто | Проверка | Простой |
|---|---|---|---|---|
| 1 | `ops/harness/compose.yaml` + `ops/harness/.env` сгенерирован | исполнитель | `docker compose config` код 0 со всеми профилями; без профилей поведение записано | нет |
| 2 | **репетиция всего окна**: `litellm-run.ps1 stop` → `pg_dump` старой базы → restore в одноразовый том → `up` прокси → 200 на `/health/liveliness`; суммарное время замеряется | владелец | число секунд записано в документ; > 60 с — переезд запрещён, решение владельца | нет |
| 3 | `docker compose --profile observability up -d` | владелец | 4 контейнера `harness-*`, порты 9090/3200/3300/4317/4318 отвечают | нет |
| 4 | `/api/otel/config`, `/api/otel/query`, `/` на 8787 | исполнитель | 200, `grafanaBase` = 3300 | нет |
| 5 | снимок: `py -3 scripts/litellm-budget-sync.py --check` и `spend` трёх полос в файл вне git | исполнитель | `--check` код 0, снимок непустой | нет |
| 6 | `litellm-run.ps1 stop` — новых записей в базу нет | владелец | pid-файла нет, `:4000` не отвечает | **начало** |
| 7 | `pg_dump -U litellm litellm` из старого контейнера в файл вне git | владелец | дамп непустой, счётчик `litellm_spendlogs` в дампе записан | да |
| 8 | `docker stop` старого `litellm-db`; `docker compose --profile budget up -d litellm-db`; `psql -f dump.sql` | владелец | `count(*)` в новой базе равен записанному; три строки `budget` на месте | да |
| 9 | `docker compose --profile budget up -d litellm` | владелец | `/health/liveliness` 200, `/key/list` 200 с тремя ключами | **конец** |
| 10 | три полосы ключами из `secrets/litellm-*.key`; `scripts/litellm-budget-sync.py --check`; сверка spend со снимком шага 5 | исполнитель (задача 6) | `/v1/models` 200 на каждой полосе, свой ключ в `/key/list`, `spend` не обнулился | нет |
| 11 | удалить ручной контейнер `litellm-db`, затем проект `otel`, затем анонимный том | **владелец** | `docker compose -p otel ps` пуст | нет |
| 12 | `git rm ops/otel/compose.yaml`, правка документов и ссылок вне markdown | исполнитель (задачи 7, 8) | R5.1, R5.4, R5.5 | нет |

Почему дамп после остановки прокси (шаг 6 → 7): между дампом и остановкой процесса прокси успел бы записать строки расхода, и они потерялись бы навсегда — именно эту дыру закрывает G9. Поэтому порядок «остановить → дамп → заменить базу» и простой считается от остановки, а не от дампа.

Почему шаг 2 — репетиция **всего окна**: предел 60 с нельзя обещать, не измерив `pg_dump`, `initdb`, restore и подъём прокси на этой машине. Замер только `initdb` + restore окно занижает: дамп большой базы и первый старт Postgres — часть того же простоя (B2 второго раунда). Репетиция идёт в одноразовый том и ничего не ломает; её число попадает в документ, и при превышении переезд **останавливается** (R8.2), а не «расширяет окно».

Откат (последовательность целиком, потому что к шагу 9 порт 15440 уже занят новым `litellm-db` и старая база не может просто «вернуться»):

1. `docker compose -f ops/harness/compose.yaml --profile budget stop litellm litellm-db` — освободить порт 15440 от нового контейнера;
2. `docker start <имя старого контейнера>` — старая база снова на 15440 (имя владелец записывает в документ до переезда, шаг 1);
3. `powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 start` — прокси процессом на старой базе; `status` должен дать `healthy:true`.

До шага 8 откат проще: старый контейнер ещё работает, достаточно не поднимать новый. После шага 11 (`docker rm` старого контейнера) откат к старой базе невозможен — остаётся только восстановление дампа в новый том; поэтому шаг 11 идёт последним и только после зелёной приёмки. Наблюдаемость возвращается через `git show <база>:ops/otel/compose.yaml > ops/otel/compose.yaml` и `docker compose -f ops/otel/compose.yaml up -d`.

## Проверка

- `scripts/harness-compose-verify.py` (новый, stdlib): коды как у `scripts/otel-accept.py` — 0 прошло, 1 утверждение не выполнено, 2 недоступно. Печатает `OK|FAIL <шаг>`. Шаги: шесть портов по владельцу контейнера из `docker compose ps` (проект `harness`); `/health/liveliness` 200; `/key/list` с master-ключом 200 и три полосовых ключа; три полосы `/v1/models` (200 + имя модели); `GET /v1/models` без заголовка → 401; `/api/otel/config` (`grafanaBase`), `/api/otel/query` 200, `GET /` на 8787; `--snapshot <файл JSON>` — сверка `spend` трёх полос. Ни одна команда не меняет состояние контейнеров.
- `tests/test_compose_manifest.py` (новый, `pytest`) — owning-тест манифеста, и только манифеста: `name: harness`; шесть сервисов и их профили; `ports` только вида `127.0.0.1:<хост>:<контейнер>` с ожидаемыми номерами; пять томов; каждый `image` с закреплённым тегом; `harness/config.py` содержит 9090/3200/3300. Единственность compose-файла сюда **не** входит: до задачи 7 в дереве два файла, и тест был бы красным волну W2 впустую (эту строку владеет приёмка задачи 7). Один тест на поведение, без fuzz и golden-файлов.
- Ручные проверки владельца — шаги 2, 3, 6, 8, 9, 11 runbook; их результат фиксируется в отчёте задачи 6, но задачи исполняются только в читающей части.

## Файлы

| файл | действие |
|---|---|
| `ops/harness/compose.yaml` | новый — единственный compose |
| `ops/harness/.env` | генерируется `scripts/harness-env.ps1`, в git не попадает |
| `.gitignore` | правила на `ops/harness/.env` и дампы |
| `scripts/harness-env.ps1` | новый — генератор окружения из `secrets/` |
| `scripts/harness-compose-verify.py` | новый — приёмка стека (0/1/2) |
| `C:\Users\alex4\.config\opencode\scripts\litellm.config.yaml` | `database_url` через `os.environ/LITELLM_DATABASE_URL` (+ копия для ревью) |
| `C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1` | требует `LITELLM_DATABASE_URL`, отказывает при незаданной (+ копия для ревью) |
| `ops/otel/compose.yaml` | удаляется задачей 7 |
| `scripts/otel-accept.py` | только докстринг-ссылка на путь compose |
| `scripts/otel-gen-currency.py` | только `HEADER`: путь compose → `ops/harness/compose.yaml` |
| `ops/otel/currency.generated.yaml` | перегенерируется тем же генератором, руками не правится (`--check`, `tests/test_otel_currency.py`) |
| `ops/otel/install.ps1` | переуказывается задачей 7: `ops/harness/compose.yaml`, профиль `observability`, том `harness_harness-collector`; остаётся писателем `ops/otel/.env` для `grafana` |
| `docs/harness-compose.md` | новый — runbook, профили, «как добавить сервис», откат, замеры |
| `docs/otel-stack.md` | команды, установка, остановка, тома `otel_otel-*`; строки 10-11 и 180-182 о `install.ps1` — задачей 7 |
| `C:\Users\alex4\.config\opencode\AGENTS.md` | раздел про контейнеры: один файл, одна команда, путь |
| `tests/test_compose_manifest.py` | новый — owning-тест манифеста |

## Риски и неизвестные

- **`general_settings.database_url` и `os.environ/`** — не проверено на установленной версии; доказательство — `/key/list`, откат назван, исполнитель останавливается.
- **`PGDATA` образа pg18** — читается из образа; ошибка здесь даёт пустой том и «потерянную» базу, поэтому шаг 8 сверяет `count(*)` до удаления старого контейнера.
- **Поведение Compose без профилей** — не предписывается, замеряется (R1.6): версия Compose решает, будет ли `${VAR:?}` ронять разбор, когда профиль не выбран.
- **Атомарная замена конфига** — снимается монтированием каталога (G5); правка `litellm.config.yaml` требует `docker compose restart litellm`, как сегодня требует перезапуска процесса.
- **Порт 15440** занят старым контейнером до шага 8 — поэтому шаги 6-8 идут подряд и определяют простой.
- **Устаревший комментарий `harness/config.py:47`** (говорит `ops/otel/compose.yaml`) осознанно не правится: файл — контракт этой спеки; остаток перечислен в документе задачи 8 и передаётся задаче 1 `harness-in-vm`, которая переписывает портовую таблицу файла целиком.

## Тесты

`mvp`: единственный owning-тест — манифест compose (`tests/test_compose_manifest.py`): он ловит тихие регрессии переезда (снятый `127.0.0.1`, потерянный том, незакреплённый тег, разъехавшиеся порты с `harness/config.py`). Остальное — файл конфигурации, генератор окружения, скрипт-приёмка, документ, удаление файла — проверяется командой приёмки своей задачи. Решение и причина — `.orca/QUESTIONS.md` Q3.
