# Implementation Plan: pricing-backfill

Mode: stabilize

_Tests: mvp_

## Overview

Одна задача: команда `reprice` в `orca-orch.ps1` плюс патч-артефакт для гейта. Затем ручная сверка на трёх реальных задачах `cinderhold` и пересборка ledger.

## Tasks

- [ ] 1. `reprice` в `orca-orch.ps1`
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (вне git) + артефакты `.orca/reprice/harness-before.ps1`, `.orca/reprice/harness-after.ps1` и `.opencode/specs/pricing-backfill/producer.patch` в worktree задачи.
  - `Resolve-DispatchModel` и `Reprice-Task` по интерфейсам `design.md`; регистрация команды `reprice [-Task]` в диспетчере команд и в справке.
  - Только `runtime='opencode'` и `costRub = null`; модель из сессий worktree в окне диспатча; неоднозначность — не оценено и причина в отчёте.
  - После диспатчей — пересчёт `budget` (сумма оценённых, `costReported`, покрытие) и сохранение снимка.
  - Приёмка: `reprice -Task cinderhold/ra-2` оценивает диспатч и пишет `modelSource='session'`; `reprice -Task cinderhold/ra-3` тоже; повторный прогон обеих задач не меняет ни одного поля; `reprice` по всем задачам не меняет уже оценённые (сверка до/после по `dd-2-1`, `dd-5-1`); после `harness-ledger.ps1` строки `ra-*` несут `costRub != null` и `costReported > 0`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] }
  ]
}
```

## Notes

- Скрипт вне git: гейт получает `producer.patch`, собранный `git diff --no-index` по двум снапшотам.
- `reprice` не запускается автоматически ни из одной другой команды.
- Если окно провайдера уже не отдаёт данные за 18.11, диспатчи останутся неоцененными с причиной `no-requests-in-window` — это ожидаемый исход, а не дефект.
