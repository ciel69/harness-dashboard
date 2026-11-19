# Design: live-sync

## Решение

`~/.config/opencode/state/harness.db` (SQLite, WAL). Пишет **оркестратор** в момент события
через единственный писатель — `scripts/harness-db.py` (питон в системе есть, `sqlite3` в
stdlib, драйверов ставить не нужно). Читает **сервер** напрямую тем же `sqlite3`.

Почему не PowerShell-драйвер: `System.Data.SQLite` не входит в Windows PowerShell 5.1,
а тянуть нативную сборку ради INSERT — лишняя точка отказа. Один питон-хелпер с
подкомандами дешевле и переносим.

## Схема (schema_version = 1)

```sql
CREATE TABLE schema_meta (version INTEGER NOT NULL);

CREATE TABLE tasks (
  key TEXT PRIMARY KEY, repo TEXT, task TEXT, spec TEXT, task_num TEXT,
  base TEXT, base_commit TEXT, branch TEXT, parent TEXT, status TEXT,
  created_at TEXT, closed_at TEXT, merged_at TEXT, merge_head TEXT,
  last_commit_at TEXT, last_commit_sha TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX tasks_status ON tasks(status);

CREATE TABLE dispatches (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, role TEXT, agent TEXT,
  runtime TEXT, model TEXT, brief_path TEXT, started_at TEXT, finished_at TEXT,
  exit_code INTEGER, status TEXT, credits REAL, cost_rub REAL, updated_at TEXT NOT NULL
);
CREATE INDEX dispatches_task ON dispatches(task_key);

CREATE TABLE gates (
  id TEXT PRIMARY KEY, task_key TEXT NOT NULL, kind TEXT, model TEXT,
  verdict TEXT, started_at TEXT, finished_at TEXT, credits REAL, updated_at TEXT NOT NULL
);
CREATE INDEX gates_task ON gates(task_key);

CREATE TABLE spec_items (
  repo TEXT NOT NULL, spec TEXT NOT NULL, num TEXT NOT NULL, marker TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (repo, spec, num)
);

CREATE TABLE costs (
  key TEXT PRIMARY KEY, repo TEXT, spec TEXT, task TEXT, created_at TEXT,
  runtime TEXT, model TEXT, cost_rub REAL, cost_work_rub REAL,
  cost_gate_routine_rub REAL, cost_gate_deep_rub REAL,
  credits REAL, tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER,
  currency TEXT, parts_json TEXT, updated_at TEXT NOT NULL
);

CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  task_key TEXT, payload TEXT
);
CREATE INDEX events_at ON events(at);
```

Правила: `tasks/dispatches/gates/costs/spec_items` — upsert по ключу; `events` —
append-only. Каждая запись обновляет `updated_at`.

**Кто кого перебивает.** Писателей два: хуки оркестратора и `backfill`. Разграничение
жёсткое: `backfill` пишет ТОЛЬКО денежные колонки `costs` и может создать отсутствующую
строку `tasks` (`INSERT OR IGNORE`), но НИКОГДА не обновляет `status`, `closed_at`,
`merged_at`, `last_commit_*` у существующей задачи. Хуки пишут только жизненный цикл и
никогда — деньги. Так backfill не может откатить свежее событие, а хук не затирает цену.

**Очередь недоступной базы.** Любой хук при коде 3 дописывает свою команду строкой в
`state/harness-db-outbox.jsonl` (`{"at","argv"}`). Первый успешный вызов любой команды
разбирает очередь сверху вниз, выполняет её и очищает файл. Это закрывает потерю вердиктов
гейтов, которых нет в state-файле.

## Писатель `harness-db.py`

```
harness-db.py init
harness-db.py task        --key k [--repo .. --task .. --spec .. --task-num .. --base ..
                             --base-commit .. --branch .. --parent .. --status .. --created-at ..
                             --closed-at .. --merged-at .. --merge-head ..]
harness-db.py dispatch    --id d --task k [--role .. --agent .. --runtime .. --model ..
                             --brief .. --started-at .. --finished-at .. --exit-code .. --status ..]
harness-db.py gate        --id g --task k --kind routine|deep [--model .. --verdict ..
                             --started-at .. --finished-at .. --credits ..]
harness-db.py spec-item   --repo r --spec s --num n --marker " "/"~"/"x"
harness-db.py event       --kind K [--task k] [--payload-json '{...}']
harness-db.py backfill    --ledger <jsonl> --overhead <jsonl> --state <json>
harness-db.py --dry-run …                                  # что будет записано, без записи
harness-db.py query       --sql "…" | --name <preset>     # JSON в stdout
```

Коды возврата: 0 — записано, 3 — база недоступна (вызывающий продолжает работу),
2 — ошибка аргументов. Любая команда печатает одну строку JSON `{ok, table, key}`.

## Хуки в `orca-orch.ps1`

| Команда | Что пишется |
|---|---|
| `new-task` | `tasks` + `event:task-created` |
| `start` | `dispatches` (started_at, status=running) + `spec-item` (`~`) + `tasks.last_commit_at/sha` + `event:dispatch-started` |
| `wait`/фиксация выхода | `dispatches.finished_at/exit_code/status` + `event:dispatch-finished` |
| `gate` | `gates` + `event:gate-verdict` |
| `close` | `tasks.status/merged_at/merge_head/closed_at/last_commit_at` + `event:task-closed` |
| `mark`, `close -Merge`, `rollup` | `spec_items` по изменённым пунктам + `event:spec-item` |
| `spec-run -Start/-Done` | `event:spec-run` (в payload — спека и стоимость кондуктора) |

Каждый хук — вызов `harness-db.py …` с `-ErrorAction SilentlyContinue`; при коде 3 пишется
`db-write-failed:` в stderr, команда оркестратора не падает. При `start` сначала
выполняется `init` (идемпотентно), чтобы первый запуск создал схему.

Ресинк: `start` перед записью сверяет `tasks.updated_at` с `orca-orch.json` для своей
задачи и переписывает её, если в базе старая версия (лечит пропущенные записи).

## Сервер

- `db_available()` → путь и версия схемы.
- `build_state`: если база есть — `tasks` берутся из неё; деньги — из `costs` (их пишет
  продюсер); `claim` собирается join'ом `tasks` + `spec_items` + git-проверкой коммита.
- `summary.sync = {source: "db"|"files", lastEventAt, lagSeconds, tasks, dispatches}`.
- `stale` при `lagSeconds > 120` и наличии незакрытых задач.
- Фолбэк: базы нет → старый путь (леджер + `orca-orch.json`), `source = "files"`.
- Сервер ничего не пишет: только `SELECT`.

## Продюсер

`harness-ledger.ps1 -ToDb`: после построения строк леджера вызывает
`harness-db.py backfill`, тот делает upsert в `costs` и `dispatches` (деньги, кредиты,
токены, parts). Без `-ToDb` продюсер работает как раньше — файлы остаются для истории.

## UI

- Колонка «В работе»: `○` (нет метки/пусто), `◐` (`~`), `●` (`x`), плюс «N мин» и
  «нет коммита» при `claim.stale`.
- Строка в шапке: «синхронизировано N с назад · источник: db».
- Автообновление: `setInterval` 15 с, только при `document.visibilityState === 'visible'`,
  без накопления запросов.

## Свойства selftest (python, без сети)

1. `init` создаёт все таблицы и `schema_version = 1`; повторный `init` не падает.
2. `task` дважды с разными `status` → одна строка, `updated_at` растёт.
3. `dispatch` с `finished_at` и `exit_code` обновляет ту же строку.
4. `event` добавляет строки, `id` растёт, старые не меняются.
5. `spec-item` upsert по `(repo, spec, num)`.
6. `backfill` дважды на одних данных → число строк в `costs` не растёт.
7. `query --name tasks-active` возвращает только задачи без `closed_at`.
8. Код возврата 3 на недоступной базе (путь в несуществующую папку).
9. `backfill` не меняет `status`/`closed_at`/`last_commit_at` существующей задачи: подложить
   задачу со `status=active`, прогнать backfill со строкой, где та же задача `merged`, и
   убедиться, что статус остался `active`.
10. Очередь: команда при недоступной базе даёт код 3 и одну строку в outbox; после
    восстановления базы первый же успешный вызов применяет очередь и очищает её.
11. `--dry-run` печатает таблицы и колонки, которые тронула бы команда, и ничего не пишет.

## Волны

| # | Задача | Файлы | Зависит от |
|---|---|---|---|
| 1 | Писатель и схема | `scripts/harness-db.py`, `tests/fixtures/harness-db/*` | — |
| 2 | Хуки оркестратора | `orca-orch.ps1` | 1 |
| 3 | Сервер читает базу | `serve.py`, `README.md` | 1 |
| 4 | Наполнение истории | `harness-ledger.ps1` (`-ToDb`), `harness-db.py backfill` | 1 |
| 5 | Экран | `src/views/tasks.js`, `src/main.js`, `i18n`, `styles.css` | 3 |

Волны 2–4 не пересекаются по файлам и идут параллельно после 1; 5 — после 3.
