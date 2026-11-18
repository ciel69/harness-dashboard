# Implementation Plan: pricing-backfill

Mode: stabilize

_Tests: mvp_

## Overview

Одна задача: команда `reprice` в `orca-orch.ps1` плюс патч-артефакт для гейта. Затем ручная сверка на трёх реальных задачах `cinderhold` и пересборка ledger.

## Tasks

- [x] 1. `reprice` в `orca-orch.ps1`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git) + артефакты `.orca/reprice/harness-before.ps1`, `.orca/reprice/harness-after.ps1`, `.opencode/specs/pricing-backfill/producer.patch` в worktree задачи и `README.md` (строка `reprice` в таблице команд).
  - `Resolve-DispatchModel` и `Reprice-Task` по интерфейсам `design.md`; регистрация команды `reprice [-Task]` в диспетчере команд и в справке.
  - Только `runtime='opencode'` и `costRub = null`; модель из сессий worktree в окне диспатча; неоднозначность — не оценено и причина в отчёте.
  - После диспатчей — пересчёт `budget` из **сохранённых** `costRub` (без новых запросов к провайдеру), `costReported` и покрытие; снимок пишется только при изменении чисел.
  - Приёмка (условная по провайдеру): `reprice -Task cinderhold/ra-2` и `-Task cinderhold/ra-3` восстанавливают модель с `modelSource='session'`; если окно провайдера ещё доступно — диспатч получает `costRub != null`, иначе остаётся `costRub = null` с причиной `no-requests-in-window` при восстановленной модели; повторный прогон не меняет ни одного поля; `reprice` по всем задачам не меняет уже оценённые (сверка до/после по `dd-2-1`, `dd-5-1`); после `harness-ledger.ps1` строки `ra-*` несут либо цену, либо явную причину отсутствия.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4_

- [ ] 2. Защита от наложения и `-Reset`
  - Файл: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` + патч-артефакт в worktree.
  - Конец окна при `finishedAt = null` — момент запуска; пересечение с оценённым окном той же модели даёт `overlapping-window`; `-Reset` работает только с `-Task` и обнуляет цену перед пересчётом.
  - Приёмка: `reprice -Task cinderhold/ra-2 -Reset` обнуляет 7.35 ₽ и повторно не оценивает (пересечение с ra-3), `ra-3` так же; `ra-1` обнуляется и остаётся без цены с причинами по каждому окну; оценённые ранее задачи (`dd-2-1`, `dd-5-1`) не тронуты; повторный прогон ничего не меняет; после `harness-ledger.ps1` строки `ra-*` несут `costReported = 0` и причину.
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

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

- Скрипт вне git: гейт получает `producer.patch`, собранный `git diff --no-index` по двум снапшотам.
- `reprice` не запускается автоматически ни из одной другой команды.
- Если окно провайдера уже не отдаёт данные за 18.11, диспатчи останутся неоцененными с причиной `no-requests-in-window` — это ожидаемый исход, а не дефект.
