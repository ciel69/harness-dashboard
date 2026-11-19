# Requirements: live-sync

## Цель

Жизненный цикл задачи должен попадать в дашборд **в момент события**, а не когда кто-то
запустит продюсер. Источник истины — база, в которую пишет сам оркестратор.

Основание (измерено 19 ноября): Hermes вёл `v3-strip-render-perf` с 12:06 до 13:53,
`tasks.md` нёс `[~]`, в Orca жили `srp-1.1` и `srp-2.2` с коммитами — но дашборд показывал
пустоту, потому что последняя строка снимка была от 09:48. Ручной прогон продюсера (17 с)
«починил» это, то есть проблема не в данных, а в том, что их никто не записывает вовремя.

## Requirement 1: База как журнал жизненного цикла

### Acceptance Criteria

1. WHEN оркестратор создаёт задачу THE запись SHALL появиться в базе
   `~/.config/opencode/state/harness.db` (SQLite, журнал WAL) в таблице `tasks`:
   `key, repo, task, spec, task_num, base, base_commit, branch, parent, status,
   created_at, closed_at, merged_at, merge_head, last_commit_at, last_commit_sha`.
   WHEN задача взята в работу или закрыта THE `last_commit_at`/`last_commit_sha` SHALL
   обновляться из `git rev-parse HEAD` ветки тем же вызовом, чтобы `claim` не ходил в git
   на каждый запрос страницы.
2. WHEN диспатч создаётся THE `dispatches` SHALL получить строку
   `id, task_key, role, agent, runtime, model, brief_path, started_at, finished_at,
   exit_code, status, credits, cost_rub`.
3. WHEN воркер завершается THE `dispatches.status` и `finished_at` SHALL быть обновлены
   в том же вызове, который фиксирует выход, без участия сторонних процессов.
4. WHEN гейт выносит вердикт THE `gates` SHALL получить строку
   `id, task_key, kind, model, verdict, started_at, finished_at, credits`.
5. WHEN меняется метка пункта спеки (`mark`, `start`, `close`) THE `spec_items` SHALL
   получить `repo, spec, num, marker, updated_at`, а `events` — строку
   `at, kind, task_key, payload`.
6. WHEN команда оркестратора повторяется THE запись SHALL быть идемпотентной
   (`INSERT … ON CONFLICT(key) DO UPDATE`), а `events` — append-only, без правок истории.
7. WHEN база недоступна (файл занят, диск, разряд) THE оркестратор SHALL НЕ падать:
   команда выполняется, в stderr пишется `db-write-failed: <причина>`, а сама запись
   кладётся в очередь `state/harness-db-outbox.jsonl`; WHEN следующая запись проходит
   THE очередь SHALL быть дописана в базу и очищена. Потерянная запись не остаётся
   потерянной молча: очередь — часть контракта, а не «best effort».

## Requirement 2: Дашборд читает базу

### Acceptance Criteria

1. WHEN `harness.db` существует THE `/api/state` SHALL строить строки задач из неё
   (задачи, диспатчи, гейты, метки), а деньги — из тех же таблиц `costs`/`sessions`,
   заполняемых продюсером.
2. WHEN базы нет THE сервер SHALL работать по старому пути (леджер + state-файл) и
   сообщать `summary.sync.source = "files"` vs `"db"`. WHEN источник `files` THE экран
   SHALL показывать это прямо в строке синхронизации, чтобы данные из файлов нельзя было
   принять за живые.
3. WHEN база есть, но последняя запись старше 120 секунд и в ней есть незакрытые задачи
   THE `summary.sync.state` SHALL быть `"stale"`, а экран SHALL показывать предупреждение
   «база не обновляется», даже если файлы свежее.
3. WHEN считается свежесть THE `summary.sync` SHALL содержать
   `{source, lastEventAt, lagSeconds, tasks, dispatches}`; `stale` — только если
   `lagSeconds > 120` и есть незакрытые задачи.
4. WHEN задача `[~]` и с `started_at` прошло больше 40 минут, а `last_commit_at`
   раньше `started_at` (или пуст) THE `claim.stale` SHALL быть `true` и попадать в
   `summary.violations` как `stale-claim`. Проверка идёт по полям базы, без вызова git
   на запрос страницы.
5. WHEN `started_at` неизвестен THE `minutesSinceStart` SHALL быть `null`, а не 0.

## Requirement 3: История и деньги

### Acceptance Criteria

1. WHEN запускается наполнение (`harness-ledger.ps1 -ToDb` или `harness-db.py backfill`)
   THE существующие строки леджера и overhead SHALL попасть в `tasks`/`dispatches`/`costs`
   идемпотентно, без дублей.
2. WHEN наполнение повторяется THE число строк SHALL не расти, если не появлялось новых.
3. WHEN цены пересчитываются THE деньги SHALL остаться из провайдеров (та же логика
   `rate_at`), база — только хранилище.

## Requirement 4: Экран

### Acceptance Criteria

1. WHEN таблица задач отрисована THE колонка «В работе» SHALL показывать
   `○ / ◐ / ●` и время с начала; `◐` — для `[~]`, `●` — для `[x]`.
2. WHEN `claim.stale` THE рядом SHALL быть пометка «нет коммита».
3. WHEN шапка отрисована THE строка синхронизации SHALL показывать «синхронизировано
   N с назад» и источник (`db` / `files`).
4. WHEN страница открыта THE она SHALL перезапрашивать `/api/state` раз в 15 секунд,
   только пока вкладка видима.

## Non-goals

- Никакого сетевого сервера БД: SQLite-файл, один пользователь.
- Никаких миграций «вниз»: схема версионируется полем `schema_version`.
- Сервер не пишет в базу: писатель один — оркестратор.
