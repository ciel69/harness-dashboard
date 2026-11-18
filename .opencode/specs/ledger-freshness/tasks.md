# Implementation Plan: ledger-freshness

Mode: stabilize

_Tests: mvp_

## Overview

Две волны: сервер считает `summary.freshness` и печатает строку в `--selftest`, затем UI показывает индикатор в шапке. Файлы не пересекаются, но UI читает поля сервера, поэтому порядок последовательный.

## Tasks

- [ ] 1. Сервер: `summary.freshness`
  - Файлы: `serve.py`.
  - Сравнение mtime `harness-ledger.jsonl` и `orca-orch.json` (путь уже есть в `paths`), счётчики `ledgerRows`/`orcaTasks` (`tasks` в orca-состоянии), флаг `status` (`fresh | stale | unknown`) по требованиям 1.2–1.5, `behind`, `command`, `warnings`.
  - Read-only, кэш по `(mtime_ns, size)`; отсутствие или нечитаемость любого из файлов — `status = "unknown"`, `stale = true` и warning, не падение.
  - `--selftest` печатает строку `freshness` с обоими mtime и `stale`.
  - Приёмка: `py -3 serve.py --selftest` зелёный; на живых данных после пересборки `stale = false`; после искусственного сдвига mtime снимка (или при `orcaTasks > ledgerRows`) `stale = true` и warning `ledger-stale:<behind>`; `summary.cost` и `summary.overhead` не изменились.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 3.1, 3.2, 3.3_

- [ ] 2. UI: строка в шапке
  - Файлы: `app.js`, `index.html`, `styles.css`.
  - Строка «снимок отстаёт: в Orca {orcaTasks} задач, в снимке {ledgerRows}» рядом с датой генерации; `title` и копирование команды по клику; скрыта при `stale = false`; i18n RU/EN; видна на всех вкладках.
  - Приёмка: `node --check app.js`; на живом `/api/state` со `stale = true` строка видна и копирует команду, при `stale = false` — отсутствует.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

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

- Порогов нет: любое отставание по mtime или по числу задач — уже сигнал.
- Индикатор не блокирует ни один вид и ничего не пересчитывает.
