# Design

## Overview

`orca-orch.ps1` получает команду `reprice`: найти диспатчи без цены, восстановить модель из сессии OpenCode того же worktree, посчитать окно провайдера тем же `Get-DispatchPrice` и сохранить цену в диспатч и в бюджетный снимок задачи. Уже оценённое не трогается.

## Architecture

```
~/.config/opencode/scripts/orca-orch.ps1    + команда reprice (вне git: патч-артефакт)
E:\my-projects\harness-dashboard\
  .opencode/specs/pricing-backfill/producer.patch   дифф скрипта для гейта
  README.md                                          строка про reprice в таблице команд
```

Поток: `Get-Sessions` → сопоставление сессий с worktree → `Get-DispatchPrice` → `Update-DispatchRecord` → `Get-TaskBudget` → `Update-Record budget`.

## Components and Interfaces

```powershell
function Resolve-DispatchModel($Rec, $Dispatch, $Sessions)   # -> @{ model; source; reason }
function Reprice-Task($Rec, $Sessions)                       # -> отчёт по задаче
command 'reprice' [-Task <name>]
```

`Resolve-DispatchModel`:
- если `$Dispatch.model` непуст → `@{ model; source='record' }`;
- иначе берёт сессии с `Normalize-Path($_.location.directory) -eq Normalize-Path($Rec.path)` и `time.created` в окне `startedAt-60s .. finishedAt+60s`;
- уникальные `"<providerID>/<id>"` из их `model`;
- 1 → `source='session'`; 0 → `reason='no-session'`; >1 → `reason='ambiguous-model'`.

`Reprice-Task`:
- пропускает задачу, если у всех диспатчей `costRub != null`;
- для каждого диспатча с `runtime='opencode'` и `costRub = null`: модель из `Resolve-DispatchModel`, затем `Get-DispatchPrice` с временным клоном диспатча, в котором `model` подставлен (существующая функция читает `$D.model`);
- `Update-DispatchRecord` пишет `model`, `modelSource`, `costRub`, `pricedRequests`, `costForeign`, `costModels`, `costFiltered`, `costSource`;
- после диспатчей: `budget.costRub` = сумма уже сохранённых `costRub` диспатчей задачи, `costReported` = число непустых, покрытие — по тем же полям; **никаких повторных запросов к провайдеру на этом шаге**, поэтому оценённые ранее диспатчи не могут измениться. Снимок пишется только если числа отличаются от прежних.

## Data Models

Ничего нового в форматах: используются существующие поля диспатча (`model`, `modelSource`, `costRub`, `pricedRequests`, `costForeign`, `costModels`, `costFiltered`, `costSource`) и `budget` записи. `modelSource` — новое поле, значения `record | session`.

## Correctness Properties

### Property 1: Оценённое не меняется

Для любого набора диспатчей с `costRub != null` поля `costRub`, `pricedRequests`, `model` после `reprice` идентичны прежним.

**Validates: Requirements 1.5, 2.4**

### Property 2: Модель не угадывается

`model` заполняется только при ровно одной уникальной модели среди подходящих сессий; иначе диспатч остаётся без модели и с причиной в отчёте.

**Validates: Requirements 1.2, 1.3, 1.4**

### Property 3: Итог сходится

После `reprice` `budget.costRub` равен сумме `costRub` оценённых диспатчей задачи (округление до 4 знаков), а `costReported` — числу оценённых.

**Validates: Requirements 2.2, 2.3**

### Property 4: Идемпотентность

Второй прогон не меняет ни одного поля (сравнение состояния до/после по всем задачам).

**Validates: Requirements 3.1, 3.2**

### Property 5: Без источника — без записи

Если недоступны сессии OpenCode **или** ключ PlusVibe, команда завершается ошибкой до первой записи и не пишет ни диспатчи, ни бюджет.

**Validates: Requirements 3.4**

## Error Handling

| Отказ | Поведение |
|---|---|
| OpenCode недоступен | ошибка `opencode-api`, состояние не тронуто |
| Нет сессии для диспатча | `no-session`, диспатч не оценён |
| Несколько моделей | `ambiguous-model`, диспатч не оценён |
| Окно без запросов | `no-requests-in-window`, `costRub` остаётся `null` |
| Задача без бюджетного снимка | снимок создаётся из сохранённых `costRub` диспатчей |
| Окно диспатча пересекается с оценённым | `overlapping-window`, диспатч не оценён |
| Ключ PlusVibe отсутствует | ошибка `plusvibe-key` до первой записи, состояние не тронуто |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: проверки — прогон `reprice -Task cinderhold/ra-2` и сверка отчёта, повторный прогон (идемпотентность), прогон по всем задачам с проверкой, что оценённые не изменились; затем пересборка ledger и сверка строк `ra-*`.
