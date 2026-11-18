# Design

## Overview

Две части, обе без изменения измеренной арифметики: продюсер отказывается запускать неоцениваемый диспатч, сервер добавляет к проекту его траты вне задач, UI показывает их строкой на странице проекта.

## Architecture

```
~/.config/opencode/scripts/orca-orch.ps1   start: model-required вместо предупреждения
E:\my-projects\harness-dashboard\
  .opencode/specs/spend-guards/producer.ps1   копия изменённого блока start для ревью
  serve.py                                    build_projects: overhead* поля
  app.js                                      строка на странице проекта, i18n
  README.md                                   правило запуска и новые поля проекта
```

## Components and Interfaces

### `orca-orch.ps1` — `start`

```powershell
function Resolve-DispatchModel($Rec, $ModelId)   # -> @{ model; source }
```

- `-Model` задан → `source = "flag"`.
- иначе читается `<worktree>\.opencode\opencode.jsonc` → `agent.build.model` → `source = "config"`.
- иначе, если `runtime = "opencode"` и нет `-AllowNoModel` → `Fail 'model-required'` до создания любых записей и терминалов.
- `-AllowNoModel` оставляет прежнее поведение и ставит `modelGap = true` в записи диспатча.
- `runtime = "kiro"` требование не касается.

### `serve.py` — `build_projects`

```python
{"repo", "tasks", "merged", "priced", "specs", "costRub", "perMergedRub", "tokens",
 "overheadRub", "overheadCredits", "overheadSessions", "overheadPricedSessions"}
```

`overhead*` берутся из `summary.overhead.perRepo` по имени репозитория; отсутствие данных → `null`.

### UI

| Место | Что появляется |
|---|---|
| страница проекта, под KPI | строка «вне задач: X ₽ · Y кр. · N сессий» с подсказкой о покрытии; при `null` — «не измерено» |
| таблица задач, панель | при `modelGap` чип «цена неизмерима: нет модели» |

## Data Models

Новое поле записи диспатча: `modelGap` (bool). Новых файлов нет.

## Error Handling

| Отказ | Поведение |
|---|---|
| Нет модели и нет конфига | `model-required`, ничего не создано |
| Конфиг битый | предупреждение, трактуется как отсутствие модели |
| `-AllowNoModel` | запуск с `modelGap = true` |
| Нет данных overhead по проекту | поля `null`, UI пишет «не измерено» |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: продюсер — прогон без `-Model` (ожидается `model-required` и отсутствие новой записи), с `-Model` (проходит), с `-AllowNoModel` (проходит, `modelGap`); сервер — свойство «Σ overheadRub = sessionRub» на живых данных и фикстура с одним проектом без сессий.
