# Implementation Plan: claim-visibility

Mode: stabilize

_Tests: mvp_

## Overview

Дашборд перестаёт быть снимком, который никто не обновляет: сервер сам запускает продюсер,
когда видит отставание, а строка задачи несёт живую метку из `tasks.md` и время с начала
работы. Две волны (сервер и UI) не пересекаются по файлам и идут параллельно.

## Tasks

- [ ] 1. Сервер: автообновление снимка и `claim`
  - Файлы: `serve.py`, `README.md`.
  - `snapshot_state()` (ledgerAt = максимальный `createdAt`, orcaAt = mtime, behind,
    ageMinutes), `refresh_needed`, `start_refresh()` (single-flight, кулдаун 10 минут,
    лог в 4 КБ), `--no-refresh`, принудительный запрет в `--selftest`.
  - `spec_marker_index()`, `claim` в каждой строке, `stale-claim` в `summary.violations`.
  - Приёмка: `py -3 serve.py --selftest` зелёный (новые свойства 1–5); на живых данных —
    `freshness` со всеми полями, `claim.specMarker = "~"` у `cinderhold/srp-1.1` и
    `cinderhold/srp-2.2`, `minutesSinceStart` > 0, `hasCommit = true`;
    искусственно состаренный снимок (подменить ledgerAt в тесте) даёт `refreshing = true`
    и через несколько секунд `fresh`.
  - _Requirements: 1.1–1.7, 2.1–2.4, 2.7_

- [ ] 2. UI: колонка «В работе» и строка снимка
  - Файлы: `src/views/tasks.js` (или `src/main.js`, где живёт таблица задач), `src/i18n.js`,
    `styles.css`, `index.html`.
  - Колонка `○ / ◐ / ●` + минуты + «нет коммита»; строка снимка в шапке; перезапрос
    `/api/state` каждые 3 секунды при `refreshing = true`, максимум 10 раз; i18n RU/EN.
  - Приёмка: `npm run build` зелёный; на живых данных у `srp-1.1` и `srp-2.2` виден `◐` и
    время с начала; при `refreshing` появляется «обновляю снимок…».
  - _Requirements: 2.5, 2.6_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] }
  ]
}
```

## Notes

- Волны 1 и 2 не пересекаются по файлам: `serve.py` против `src/*`. Диспетч параллельный,
  гейт у каждой свой.
- `--selftest` обязан запрещать запуск продюсера: тест не имеет права трогать чужие state-файлы.
- Метка читается из живого `tasks.md`, а не из `specStatusAtDispatch`: владелец смотрит на
  текущее состояние, а не на момент диспетча.
