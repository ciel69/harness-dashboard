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

- **`observability`** — `otelcol`, `prometheus`, `tempo`, `grafana`. Поднимается одной командой
  (владелец: контейнеры — его):

  ```
  docker compose -f ops/harness/compose.yaml --profile observability up -d
  ```

- **`budget`** — `litellm` и `litellm-db`, требует сгенерированного `ops/harness/.env` (владелец):

  ```
  powershell -NoProfile -File scripts/harness-env.ps1
  docker compose -f ops/harness/compose.yaml --profile budget up -d
  ```

- **Весь стек** — единственная команда запуска, которая называет оба профиля (владелец):

  ```
  docker compose -f ops/harness/compose.yaml --profile observability --profile budget up -d
  ```

`scripts/harness-env.ps1` пишет `ops/harness/.env` девятью переменными, и из `secrets/` берутся только
четыре — провайдерские ключи `LITELLM_DEEP_KEY`, `LITELLM_FLASH_KEY`, `LITELLM_BOTS_KEY` и
`LITELLM_MASTER_KEY`; остальные пять зафиксированы в самом скрипте: DSN
`postgresql://litellm:litellm@litellm-db:5432/litellm` (`LITELLM_DATABASE_URL`), `LITELLM_CONFIG_DIR`,
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`. Файл не попадает в git
(`git check-ignore -v ops/harness/.env`). Compose читает его сам из каталога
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

Пока вместо числа стоит `<число>`, документ не окончателен, и переезд по нему не начинается: число
вписывает владелец после шага 2, из замера репетиции.

| # | Шаг | Кто | Проверка | Простой |
|---|---|---|---|---|
| 1 | `ops/harness/compose.yaml` и `ops/harness/.env` (`scripts/harness-env.ps1`) готовы; имя старого контейнера `litellm-db` названо владельцем и записано в этот документ | исполнитель | `docker compose -f ops/harness/compose.yaml --profile observability --profile budget config` — код 0; `git check-ignore -v ops/harness/.env` — код 0 | нет |
| 2 | **репетиция всего окна** (раздел «Репетиция окна»): `litellm-run.ps1 stop` → `pg_dump` → restore в одноразовый контейнер на своём томе → `litellm-run.ps1 start` → 200 на `/health/liveliness`; суммарное время замеряется | владелец | число секунд записано в строку простоя; > 60 с — переезд запрещён | нет |
| 3 | `docker compose -f ops/harness/compose.yaml --profile observability up -d` | владелец | четыре контейнера `harness-*` в `docker compose ... ps`; порты 4317/4318/9090/3200/3300 отвечают | нет |
| 4 | `/api/otel/config`, `/api/otel/query`, `/` на 8787 | исполнитель | 200; `grafanaBase` = `http://127.0.0.1:3300` | нет |
| 5 | снимок бюджета: `py -3 scripts/litellm-budget-sync.py --check` и `spend` трёх полос в файл вне git | исполнитель | `--check` код 0; снимок непустой | нет |
| 6 | `powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 stop` — новых записей в базу нет | владелец | pid-файла нет, `:4000` не отвечает | **начало** |
| 7 | `pg_dump -U litellm litellm` из старого контейнера в файл вне git | владелец | дамп непустой; `count(*)` строк `litellm_spendlogs` в дампе записан | да |
| 8 | `docker stop` старого `litellm-db`; `docker compose -f ops/harness/compose.yaml --profile budget up -d litellm-db`; `psql -f <дамп>` в новую базу | владелец | `count(*)` в новой базе равен записанному; три строки `budget` (`pv-deep`, `pv-flash`, `bots`) на месте | да |
| 9 | `docker compose -f ops/harness/compose.yaml --profile budget up -d litellm` | владелец | `/health/liveliness` 200; `/key/list` 200 с тремя ключами | **конец** |
| 10 | три полосы ключами `secrets/litellm-deep.key` (полоса `pv-deep`), `secrets/litellm-flash.key` (`pv-flash`), `secrets/litellm-bots.key` (`bots`); `scripts/litellm-budget-sync.py --check`; сверка `spend` со снимком шага 5 | исполнитель | `/v1/models` 200 на каждой полосе со своей моделью; `spend` не обнулился | нет |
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
поэтому шаг 2 проигрывает **всё окно** и замеряет его сумму. Механизм у репетиции свой и
самодостаточный: **сервис `litellm-db` проекта `harness` на этом шаге не поднимается** — он всегда
монтирует рабочий том `litellm-pgdata`, а репетиция обязана его не касаться. Вместо него поднимается
одноразовый контейнер того же образа `pgvector/pgvector:pg18` со своим именованным томом
`litellm-pgdata-rehearsal` на репетиционном порту 15441; порт 15440 остаётся за старым контейнером,
и останавливать его в репетиции не нужно.

Все команды раздела выполняет **владелец**.

1. **Остановить прокси — замер пошёл.**

   ```
   $sw = [System.Diagnostics.Stopwatch]::StartNew()
   powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 stop
   ```

2. **Дамп старой базы** из старого контейнера `<имя старого контейнера litellm-db>` в файл вне git.
   В PowerShell 5.1 нет `<`, а `>` перекодирует поток, поэтому дамп пишет сам `pg_dump` внутри
   контейнера, а файл забирается `docker cp`:

   ```
   docker exec <имя старого контейнера litellm-db> pg_dump -U litellm --file=/tmp/rehearsal.sql litellm
   docker cp <имя старого контейнера litellm-db>:/tmp/rehearsal.sql C:\Users\alex4\.config\opencode\state\litellm-rehearsal.sql
   ```

   Копия внутри старого контейнера уходит вместе с ним на шаге 11, отдельной уборки не требует.

3. **Поднять одноразовую базу на своём пустом томе** — тем же образом и с тем же `PGDATA`, что и
   сервис; `initdb` пустого тома входит в замер так же, как войдёт в шаг 8:

   ```
   docker volume create litellm-pgdata-rehearsal
   docker run -d --name litellm-db-rehearsal -p 127.0.0.1:15441:5432 -e POSTGRES_USER=litellm -e POSTGRES_PASSWORD=litellm -e POSTGRES_DB=litellm -v litellm-pgdata-rehearsal:/var/lib/postgresql/18/docker pgvector/pgvector:pg18
   ```

   дождаться `accepting connections` (повторять, пока не напечатает):

   ```
   docker exec litellm-db-rehearsal pg_isready -U litellm -d litellm
   ```

4. **Restore дампа в одноразовую базу** — тоже без `<`:

   ```
   docker cp C:\Users\alex4\.config\opencode\state\litellm-rehearsal.sql litellm-db-rehearsal:/tmp/rehearsal.sql
   docker exec litellm-db-rehearsal psql -U litellm -d litellm -v ON_ERROR_STOP=1 -f /tmp/rehearsal.sql
   ```

   `ON_ERROR_STOP=1` не даёт `psql` проглотить ошибку restore, а следующий шаг доказывает, что база
   читается: `start` отвечает `"healthy":true` только при 200 на `/key/list` из восстановленной базы.
   Сверка счётчика строк — работа шагов 7–8 настоящего окна, где владелец записывает число из дампа и
   сверяет его с новой базой; репетиция замеряет время той же последовательности, а не данные.

5. **Поднять прокси на одноразовой базе и получить 200 — замер остановлен.** Эта нога идёт запасным
   путём, и это единственное исключение из правила «процесс — только когда Docker недоступен»: здесь
   процесс не заменяет стек, а замеряет его окно. На момент репетиции прокси и так работает процессом
   на старой базе, поэтому шаг 6 возвращает его туда же. `litellm-run.ps1 start` поднимает тот же
   процесс `litellm` той же версии `1.111.1` с тем же `litellm.config.yaml` и тем же прогревом схемы;
   штатный `docker compose --profile budget up -d litellm` поднял бы за собой сервис `litellm-db` на
   рабочем томе — ровно то, чего репетиция не делает.

   ```
   $env:LITELLM_DATABASE_URL = 'postgresql://litellm:litellm@127.0.0.1:15441/litellm'
   powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 start
   $sw.Stop(); 'простой: {0:N1} с' -f $sw.Elapsed.TotalSeconds
   ```

   `"healthy":false` с кодом 1 — репетиция провалена (причина в `state/litellm.log`), переезд не
   начинается. Прокси в окне — контейнер `litellm`, и его старт — это та же работа плюс запуск
   контейнера, поэтому замер репетиции — нижняя граница окна: результат вблизи 60 с переезд не
   разрешает, решение остаётся за владельцем.

6. **Убрать репетицию и вернуть прокси на рабочую базу** (в замер не входит):

   ```
   powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 stop
   docker rm -f litellm-db-rehearsal
   docker volume rm litellm-pgdata-rehearsal
   $env:LITELLM_DATABASE_URL = 'postgresql://litellm:litellm@127.0.0.1:15440/litellm'
   powershell -NoProfile -File C:\Users\alex4\.config\opencode\scripts\litellm-run.ps1 start
   ```

Уборка удаляет одноразовый контейнер, его том и файл дампа; рабочий `litellm-pgdata` и старая база в
репетиции не участвуют и после неё остаются как были, поэтому репетиция ничего не ломает.

В документ записывается суммарное время именно этой последовательности (строка простоя выше); число
подставляет владелец после шага 2. Если сумма не уложилась в 60 с, **переезд запрещён**: runbook не
расширяет ни предел, ни состав окна, а возвращает вопрос владельцу.

## Проверка полос и базы

Автоматическая проверка живого стека — `scripts/harness-compose-verify.py` (появится в задаче 6 этой
же волны; до неё ниже ручная последовательность, у которой нет другого пути), коды как у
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
2. по каждой полосе `GET http://127.0.0.1:4000/v1/models` с `Authorization: Bearer <ключ полосы>` —
   ключ лежит в `secrets/litellm-deep.key` (`pv-deep`), `secrets/litellm-flash.key` (`pv-flash`) или
   `secrets/litellm-bots.key` (`bots`); 200 и имя модели полосы в списке; 401 на любую полосу — провал,
   а не предупреждение. Имена — те же, что в `KEY_FILES` (`scripts/litellm-budget-sync.py:133-137`);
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
  `secrets/litellm-deep.key`, `secrets/litellm-flash.key` и `secrets/litellm-bots.key` (те
  принадлежат клиенту).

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
