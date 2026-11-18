# Implementation Plan: spec-visibility

Mode: stabilize

_Tests: mvp_

## Overview

Три шага: сервер обходит каталоги спек и отдаёт `summary.specsOnDisk`, UI показывает строку на Overview и блок на Projects, README фиксирует контракт. Волны последовательные: UI читает поля сервера, README описывает UI.

## Tasks

- [ ] 1. Сервер: скан каталогов спек и `summary.specsOnDisk`
  - Файлы: `serve.py`, новые `tests/fixtures/specs/with-tasks/tasks.md`, `tests/fixtures/specs/empty/tasks.md`, `tests/fixtures/specs/broken/tasks.md`.
  - `scan_spec_dir`, `scan_specs`, `build_specs_on_disk` по контракту `design.md`; пути репозиториев из `orca-orch.json`, дедупликация.
  - Счётчики: только строки `- [x]`/`- [ ]`/`- [~]`; `optional` при `*` после чекбокса или `(optional)` в тексте; `Mode:` из первых 40 строк.
  - Сопоставление с ledger по имени каталога (использовать существующий `spec_name`); `dispatched`, `ledgerRows`, `stale` (30 суток).
  - `--selftest` строка `specs-on-disk`: число найденных, число недиспатченных, отказ битого файла в warning.
  - Приёмка: `py -3 serve.py --selftest` зелёный; на живых данных в `summary.specsOnDisk.items` есть `v3-room-assault` (cinderhold) с `dispatched=false`, `total>0`; свойства 1–4 на фикстуре; `summary.cost` и `summary.overhead` не изменились.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 3.1, 3.2, 3.3, 3.4_

- [ ] 2. UI: строка на Overview и блок спек на Projects
  - Файлы: `app.js`, `index.html`, `styles.css`.
  - Overview: «спеки на диске: N, из них без задач M» со ссылкой; скрыть при нуле.
  - Projects и страница проекта: блок спек с именем, `done/total`, `Mode`, датой, метками «не диспатчена» и «устарела»; `inProgress` выделен.
  - Deep link `#projects/<repo>/spec/<name>`: подсветка и прокрутка к строке.
  - i18n RU/EN; при отсутствии спек — пустое состояние без ошибки.
  - Приёмка: `node --check app.js`; на живом `/api/state` строка Overview показывает `v3-room-assault`; переход по deep link подсвечивает строку.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.4_

- [ ] 3. README: контракт `summary.specsOnDisk`
  - Файл: `README.md`.
  - Раздел про третий источник: какие каталоги, какие счётчики, что значит `stale` и `dispatched`, почему спека может быть видна без задач; строка в таблице источников и в `--selftest`.
  - Приёмка: `git diff --stat` — только README; утверждения сверены с `serve.py`.
  - _Requirements: 1.7, 2.1, 3.3_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] }
  ]
}
```

## Notes

- После этой спеки борда показывает спеку с момента появления каталога; «что делает оркестратор прямо сейчас» остаётся вне области (нужен живой опрос сессий).
- Фикстуры спек лежат в `tests/fixtures/specs/` и не являются настоящими спеками: `Mode:` в них нет намеренно, проверяется `mode = null`.
- Пути репозиториев берутся из `orca-orch.json`; пропавший каталог — warning, не падение.
