# Design: claim-visibility

## Сервер

### Автообновление снимка

`serve.py` получает модуль обновления (внутри файла, без новой зависимости):

- `snapshot_state()` → `{ledgerAt, orcaAt, orcaTasks, ledgerRows, behind, ageMinutes}`:
  - `ledgerAt` — максимальный `createdAt` среди строк леджера (не mtime файла: файл
    переписывается целиком, mtime врёт);
  - `orcaAt` — mtime `orca-orch.json`;
  - `behind` — сколько задач в `orca-orch.json` новее `ledgerAt`;
  - `ageMinutes` — минуты от `ledgerAt` до сейчас.
- `refresh_needed` = `behind > 0` или `ageMinutes > 15`.
- `start_refresh()` — single-flight: глобальный флаг процесса + кулдаун 10 минут;
  запускает `powershell -NoProfile -File harness-ledger.ps1` через `subprocess.Popen`,
  stderr/stdout в буфер (последние 4 КБ), по завершении пишет `lastError` или очищает.
- `summary.freshness` = `{status: fresh|stale|refreshing|error, ledgerAt, orcaAt, ledgerRows,
  orcaTasks, behind, ageMinutes, refreshing, lastError, lastRefreshAt}`.

Состояние живёт в памяти процесса: дашборд локальный, один пользователь.

Флаг `--no-refresh` (по умолчанию выключен) запрещает запуск; `--selftest` выставляет его
принудительно, чтобы тесты не трогали чужие файлы.

### Метка «в работе»

- `spec_marker_index(paths)` — читает каждый `tasks.md` один раз и возвращает
  `{specPath: {num: marker}}` (парсер тот же, что у спеки на диске).
- Для каждой строки леджера: `claim.specMarker` берётся из живого файла по `(repo, spec,
  taskNum)`; если файла нет — `null`.
- `claim.startedAt` — из Orca-записи (`dispatches[-1].startedAt`), `minutesSinceStart` —
  от него до сейчас, `null`, если нет.
- `claim.hasCommit` — `git -C <worktree> rev-list --count <baseCommit>..HEAD > 0`, при
  отсутствии worktree — `null`.
- `claim.stale` — `specMarker == "~"` и `minutesSinceStart > 40` и `hasCommit == false`.
- `claim.orphan` — `specMarker == "~"`, но записи Orca нет.

## UI

- В таблице задач появляется колонка «В работе»: `○` / `◐` / `●` + минуты + «нет коммита».
- В шапке — строка снимка: «снимок: N задач, обновлён X назад» и, если идёт обновление,
  «обновляю снимок…». Пока `refreshing = true`, страница перезапрашивает `/api/state`
  каждые 3 секунды (не больше 10 раз).
- В `violations` новый вид `stale-claim` — он попадает в общий KPI и в «Нарушения по правилам».

## Свойства selftest

1. `snapshot_state()` на синтетических файлах даёт корректные `behind` и `ageMinutes`.
2. `--no-refresh` не запускает процесс (счётчик запусков должен остаться 0).
3. `spec_marker_index` возвращает `~` для пункта, помеченного `[~]`.
4. `claim.stale` истинно только при `~` + >40 минут + нет коммита.
5. `minutesSinceStart` = `null` при отсутствии `startedAt`.

## Волны

1. **Сервер** — `snapshot_state`, автообновление, `claim` в строках, `stale-claim`, selftest.
2. **UI** — колонка «В работе», строка снимка, авто-перезапрос, RU/EN.

Волны не пересекаются по файлам (`serve.py` vs `src/`), поэтому идут параллельно; гейт
у каждой свой.
