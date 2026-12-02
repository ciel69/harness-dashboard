# harness-compose: один проект `harness`, один файл, два профиля

Один compose-проект `harness` в одном файле `ops/harness/compose.yaml`: четыре сервиса
наблюдаемости (`observability`) и бюджетный контур LiteLLM (`budget`). Запуск без Docker —
только запасной путь `litellm-run.ps1` (раздел «Запасной путь»).

Этот документ владеет порядком переезда, профилями, откатом и правилами добавления сервиса.
Устройство самого стека наблюдаемости (коллектор, дашборды, метрики) остаётся в `docs/otel-stack.md`;
файлы конфигурации четырёх сервисов остаются в `ops/otel/` (только конфигурация, без compose),
provisioning и дашборды Grafana — в `ops/grafana/`.

## Топология

| Сервис | Профиль | Образ (тег закреплён) | Порт хоста → контейнера | Том |
|---|---|---|---|---|
| `otelcol` | `observability` | `otel/opentelemetry-collector-contrib:0.165.0` | `127.0.0.1:4317:4317`, `127.0.0.1:4318:4318` | `harness-collector` |
| `prometheus` | `observability` | `prom/prometheus:v3.16.0` | `127.0.0.1:9090:9090` | `harness-prometheus` |
| `tempo` | `observability` | `grafana/tempo:2.10.10` | `127.0.0.1:3200:3200` | `harness-tempo` |
| `grafana` | `observability` | `grafana/grafana:13.2.6` | `127.0.0.1:3300:3000` | `harness-grafana` |
| `litellm` | `budget` | `ghcr.io/berriai/litellm:1.111.1` | `127.0.0.1:4000:4000` | — (каталог `LITELLM_CONFIG_DIR` в `/config:ro`) |
| `litellm-db` | `budget` | `pgvector/pgvector:pg18` | `127.0.0.1:15440:5432` | `litellm-pgdata` → `/var/lib/postgresql/18/docker` |

Два значения в таблице — не выбор, а замер:

- **Тег LiteLLM.** Версия прокси на хосте: `litellm --version` печатает
  `LiteLLM: Current Version = 1.111.1`, и образом закреплён тот же `1.111.1`; `latest` и `main`
  запрещены.
- **`PGDATA`.** Том `litellm-pgdata` монтируется в каталог данных, **прочитанный из образа**
  (`docker run --rm pgvector/pgvector:pg18 sh -c 'echo $PGDATA'` → `/var/lib/postgresql/18/docker`),
  а не в предполагаемый `/var/lib/postgresql/data`: у официальных `postgres` 18 путь другой, и
  ошибка здесь даёт пустой том.

Порты публикуются только на loopback: каждый элемент `ports:` имеет вид
`"127.0.0.1:<хост>:<контейнер>"`, ни `0.0.0.0`, ни `localhost`. Номера портов те же, что были до
переезда, поэтому `harness/config.py` и дашборд на `http://127.0.0.1:8787` правок не требуют.

Сервисов без профиля в файле нет. Замер на установленной версии (Compose v2.39.2-desktop.1,
02.12.2026, `LITELLM_CONFIG_DIR` задан): `docker compose -f ops/harness/compose.yaml config --services`
**без профилей** печатает
пустой список и завершается кодом 0 — активировать нечего. Поэтому единственная команда, которая
поднимает стек, всегда называет оба профиля. Без `ops/harness/.env` (и без `LITELLM_CONFIG_DIR` в
окружении) тот же разбор падает кодом 1 с `required variable LITELLM_CONFIG_DIR is missing a value`:
молчаливого разбора бюджетного профиля без секретов нет.

## Профили

Профиль выбирает, какие сервисы вообще существуют для команды; обе половины стека независимы.

- **`observability`** — `otelcol`, `prometheus`, `tempo`, `grafana`. Поднимается одной командой:

  ```
  docker compose -f ops/harness/compose.yaml --profile observability up -d
  ```

- **`budget`** — `litellm` и `litellm-db`, требует сгенерированного `ops/harness/.env`:

  ```
  powershell -NoProfile -File scripts/harness-env.ps1
  docker compose -f ops/harness/compose.yaml --profile budget up -d
  ```

- **Весь стек** — единственная команда запуска, которая называет оба профиля:

  ```
  docker compose -f ops/harness/compose.yaml --profile observability --profile budget up -d
  ```

`scripts/harness-env.ps1` пишет `ops/harness/.env` девятью переменными из `secrets/` (провайдерские
ключи, DSN `postgresql://litellm:litellm@litellm-db:5432/litellm`, `LITELLM_CONFIG_DIR`, `POSTGRES_*`);
файл не попадает в git (`git check-ignore -v ops/harness/.env`). Compose читает его сам из каталога
проекта — и как `env_file` контейнера `litellm`, и для интерполяции `${LITELLM_CONFIG_DIR:?…}`.

Остановка (владелец, контейнеры — его):

```
docker compose -f ops/harness/compose.yaml stop
```

## Переезд: runbook

Роли разделены жёстко: **контейнеры меняет владелец** — все `docker compose up|stop|rm`, `pg_dump` и
`psql`; **исполнитель** пишет файлы и скрипты и читает состояние (`config`, `ps`, HTTP, `--check`).
Простой определён явно: **от `litellm-run.ps1 stop` до ответа 200 на `/health/liveliness` контейнера
`litellm`** — это шаги 6–9 таблицы. Всё остальное в простой не входит и помечено «нет».

простой: не более 60 с, измерено <число> с на репетиции

| # | Шаг | Кто | Проверка | Простой |
|---|---|---|---|---|
| 1 | `ops/harness/compose.yaml` и `ops/harness/.env` (`scripts/harness-env.ps1`) готовы; имя старого контейнера `litellm-db` названо владельцем и записано в этот документ | исполнитель | `docker compose -f ops/harness/compose.yaml --profile observability --profile budget config` — код 0; `git check-ignore -v ops/harness/.env` — код 0 | нет |
| 2 | **репетиция всего окна** (раздел «Репетиция окна»): `litellm-run.ps1 stop` → `pg_dump` → restore в одноразовый том → `up` прокси → 200 на `/health/liveliness`; суммарное время замеряется | владелец | число секунд записано в строку простоя; > 60 с — переезд запрещён | нет |
| 3 | `docker compose -f ops/harness/compose.yaml --profile observability up -d` | владелец | четыре контейнера `harness-*` в `docker compose ... ps`; порты 4317/4318/9090/3200/3300 отвечают | нет |
| 4 | `/api/otel/config`, `/api/otel/query`, `/` на 8787 | исполнитель | 200; `grafanaBase` = `http://127.0.0.1:3300` | нет |
| 5 | снимок бюджета: `py -3 scripts/litellm-budget-sync.py --check` и `spend` трёх полос в файл вне git | исполнитель | `--check` код 0; снимок непустой | нет |
| 6 | `powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 stop` — новых записей в базу нет | владелец | pid-файла нет, `:4000` не отвечает | **начало** |
| 7 | `pg_dump -U litellm litellm` из старого контейнера в файл вне git | владелец | дамп непустой; `count(*)` строк `litellm_spendlogs` в дампе записан | да |
| 8 | `docker stop` старого `litellm-db`; `docker compose -f ops/harness/compose.yaml --profile budget up -d litellm-db`; `psql -f <дамп>` в новую базу | владелец | `count(*)` в новой базе равен записанному; три строки `budget` (`pv-deep`, `pv-flash`, `bots`) на месте | да |
| 9 | `docker compose -f ops/harness/compose.yaml --profile budget up -d litellm` | владелец | `/health/liveliness` 200; `/key/list` 200 с тремя ключами | **конец** |
| 10 | три полосы ключами из `secrets/litellm-<полоса>.key`; `scripts/litellm-budget-sync.py --check`; сверка `spend` со снимком шага 5 | исполнитель | `/v1/models` 200 на каждой полосе со своей моделью; `spend` не обнулился | нет |
| 11 | удалить ручной контейнер `litellm-db`, затем проект `otel` (`docker compose -p otel down`), затем анонимный том старой базы | **владелец** | `docker compose -p otel ps` пуст | нет |
| 12 | файл `ops/otel/compose.yaml` удалён задачей 7 (`git rm`); правки `docs/otel-stack.md` и `AGENTS.md` | исполнитель | единственный compose — `ops/harness/compose.yaml` | нет |

Почему дамп после остановки прокси (6 → 7): между дампом и остановкой процесса прокси успел бы
записать строки расхода, и они потерялись бы навсегда. Отсюда порядок «остановить → дамп → заменить
базу», и простой считается от остановки, а не от дампа.

Дамп и его журнал лежат вне репозитория — `~/.config/opencode/state/litellm-migration-<дата>.sql`;
правила `.gitignore` (`ops/harness/*.dump`, `ops/harness/*.sql`) — вторая страховка, а не место
хранения.

Порт 15440 занят старым контейнером до шага 8, поэтому шаги 6–8 идут подряд и вместе с шагом 9
составляют окно простоя. Шаг 11 идёт последним: **до** него старый контейнер ещё можно поднять, а
**после** — откат возможен только из дампа.

## Репетиция окна

Предел 60 с нельзя обещать, не измерив `pg_dump`, `initdb`, restore и подъём прокси на этой машине,
поэтому шаг 2 проигрывает **всё окно** и замеряет его сумму:

1. `litellm-run.ps1 stop` — прокси остановлен, таймер пошёл;
2. `pg_dump` старой базы в файл вне git;
3. `docker compose -f ops/harness/compose.yaml --profile budget up -d litellm-db` на **одноразовом**
   томе (не на `litellm-pgdata`) и restore дампа в него;
4. `up` прокси на этом томе и 200 на `/health/liveliness` — таймер остановлен.

В документ записывается суммарное время именно этой последовательности (строка простоя выше); число
подставляет владелец после шага 2. Если сумма не уложилась в 60 с, **переезд запрещён**: runbook не
расширяет ни предел, ни состав окна, а возвращает вопрос владельцу. Репетиция ничего не ломает —
одноразовый том и файл дампа удаляются после замера, рабочие `litellm-pgdata` и старая база не
участвуют.

## Проверка полос и базы

Автоматическая проверка живого стека — `scripts/harness-compose-verify.py`, коды как у
`scripts/otel-accept.py`: `0` — прошло, `1` — утверждение не выполнено, `2` — недоступно (стек не
поднят, docker недоступен); печатает `OK|FAIL <шаг>`, ни одна его команда не меняет состояние
контейнеров (`ps`, `config`, HTTP GET). Шаги: шесть сервисов проекта `harness` и их порты;
`/health/liveliness` 200; `/key/list` с master-ключом 200 и три полосовых ключа (это чтение
restored-базы, а не признак живости процесса); три полосы `/v1/models` со своей моделью; `/v1/models`
без заголовка → 401; `/api/otel/config`, `/api/otel/query`, `/` на 8787; `serve.py --selftest`;
`--snapshot <файл JSON>` — сверка `spend` трёх полос.

Ручная последовательность — то же самое без скрипта:

1. `/key/list` с master-ключом: 200 и ключи `lane-pv-deep`, `lane-pv-flash`, `lane-bots`; сам ключ
   полосы в выводе не появляется;
2. по каждой полосе `GET http://127.0.0.1:4000/v1/models` с `Authorization: Bearer <содержимое
   secrets/litellm-<полоса>.key>` — 200 и имя модели полосы в списке; 401 на любую полосу — провал, а
   не предупреждение;
3. `py -3 scripts/litellm-budget-sync.py --check` — код 0: хранилище не пишется, расхождений с
   `litellm.config.yaml` нет;
4. `spend` трёх полос сверяется со снимком шага 5; `spend = 0` там, где снимок был непустым, — провал.

Если проверка полос, базы или бюджета не прошла, шаг 11 (удаление старого) **не выполняется**:
runbook называет откат, развилки «по ситуации» нет.

## Откат

К шагу 9 порт 15440 занят новым `litellm-db`, поэтому старая база не «возвращается» сама — нужна
последовательность целиком (владелец):

1. освободить порт от нового контейнера:

   ```
   docker compose -f ops/harness/compose.yaml --profile budget stop litellm litellm-db
   ```

2. поднять старый контейнер базы (имя записано в шаге 1; в этом документе —
   `<имя старого контейнера litellm-db>`):

   ```
   docker start <имя старого контейнера litellm-db>
   ```

3. вернуть прокси процессом на старой базе:

   ```
   powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 start
   ```

   (с `LITELLM_DATABASE_URL=postgresql://litellm:litellm@127.0.0.1:15440/litellm`); `status` должен
   дать `"healthy":true`, иначе причина — в `state/litellm.log`.

До шага 8 откат проще: старый контейнер ещё работает и держит 15440, достаточно не поднимать новый
`litellm-db`. После шага 11 (`docker rm` старого контейнера) откат к старой базе невозможен —
остаётся только восстановление дампа в том `litellm-pgdata`; поэтому шаг 11 идёт последним и только
после зелёной приёмки.

Наблюдаемость возвращается из git и старой командой (владелец):

```
git show <база>:ops/otel/compose.yaml > ops/otel/compose.yaml
docker compose -f ops/otel/compose.yaml up -d
```

Тома `otel_otel-collector`, `otel_otel-prometheus`, `otel_otel-tempo`, `otel_otel-grafana` переезд не
удаляет: их судьба — решает владелец после переезда.

## Как добавить сервис

Ровно три шага, всё в одном файле `ops/harness/compose.yaml`; второго compose-файла не появляется.

1. **Блок сервиса** в `services:` — `image` с закреплённым тегом (не `latest`, не `main`), порт
   только видом `"127.0.0.1:<хост>:<контейнер>"`, `restart` по поведению сервиса (`"no"` для
   наблюдаемости, `unless-stopped` для того, от чего зависит харнесс), `profiles: ["<имя>"]`.
2. **Профиль** — имя профиля в команде запуска и в разделе «Профили». Сервис без профиля — только
   явное исключение «всегда включён», названное здесь же; молча оставленный без профиля сервис не
   поднимется ни одной командой.
3. **Том** — если сервис хранит состояние, объявить том в разделе `volumes:` и смонтировать именованно
   (`<том>:/путь`), не оставляя анонимный том.

Проверка на живом файле: `docker compose -f ops/harness/compose.yaml --profile <имя> config
--services` печатает новый сервис под своим профилем и не печатает его в чужих; `git ls-files
"ops/**/compose*.y*ml"` возвращает ровно `ops/harness/compose.yaml`.

## Запасной путь

`litellm-run.ps1` — **единственная** альтернатива стеку, и только когда Docker недоступен: контейнер
первичен, процесс на хосте запасной, а не «на выбор». Один и тот же `litellm.config.yaml` обслуживает
оба пути: `general_settings.database_url` читается как `os.environ/LITELLM_DATABASE_URL`, контейнер
получает DSN `litellm-db:5432`, процесс — loopback-порт опубликованной базы.

Переменные:

- `LITELLM_DATABASE_URL` — обязательна для `start`, значения по умолчанию нет:
  `postgresql://litellm:litellm@127.0.0.1:15440/litellm`; контейнер `litellm-db` при этом должен быть
  поднят (порт 15440);
- `LITELLM_DEEP_KEY` и `LITELLM_FLASH_KEY` ← `~/.config/opencode/secrets/plusvibe.key`,
  `LITELLM_BOTS_KEY` ← `deepseek.key`, `LITELLM_MASTER_KEY` ← `litellm-master.key` — скрипт загружает
  их сам; это **провайдерские** ключи, уходящие наверх, а не виртуальные ключи полос из
  `secrets/litellm-<полоса>.key` (те принадлежат клиенту).

Порядок: владелец останавливает контейнер `litellm`, чтобы освободить порт 4000
(`docker compose -f ops/harness/compose.yaml --profile budget stop litellm`), затем

```
$env:LITELLM_DATABASE_URL = 'postgresql://litellm:litellm@127.0.0.1:15440/litellm'
powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 start
```

Проверка — `status`: JSON с полями `port`, `pid`, `healthy`, `config` и код 0. `healthy:true` значит
больше, чем живой процесс: `start` и `status` дополнительно читают `/key/list` с master-ключом, и
процесс с негодным DSN сообщается как `healthy:false` (с `error`), а не зелёной строкой. Без
`LITELLM_DATABASE_URL` `start` завершается кодом 1, пишет имя переменной в `state/litellm.log` и не
запускает процесс; пустое присваивание в PowerShell 5.1 удаляет переменную, поэтому «пустая» и
«незаданная» — одно состояние.

Обратный переход на контейнер: `litellm-run.ps1 stop`, затем `docker compose -f
ops/harness/compose.yaml --profile budget up -d litellm`.
