# Design

## Overview

Команда `spec-run` в `orca-orch.ps1` пишет метку жизненного цикла в `harness-spec-runs.jsonl`; на `-Done` она ищет сессии кондуктора по корню репозитория и окну времени и сохраняет их стоимость. Сервер читает файл, считает `summary.specBudget` и отдаёт разбивку; UI показывает полную цену с «≈» и подсказкой.

## Architecture

```
~/.config/opencode/scripts/orca-orch.ps1     + команда spec-run -Start|-Done [-Session]
~/.config/opencode/state/harness-spec-runs.jsonl   новый источник (пишет продюсер, читает сервер)
E:\my-projects\harness-dashboard\
  serve.py        load_spec_runs, build_spec_budget, summary.specBudget, perMergedRub
  app.js          Projects: колонка кондуктора и полная цена; подсказка-разбивка; i18n
  README.md       контракт файла и правило трёх частей
  tests/fixtures/spec-runs/spec-runs.sample.jsonl
```

## Components and Interfaces

### `orca-orch.ps1`

```powershell
function Start-SpecRun($SpecPath, $Session)   # -> запись
function Finish-SpecRun($SpecPath, $Session)  # -> запись с кондуктором
command 'spec-run' [-Spec <path>] (-Start | -Done) [-Session <id>]
```

`-Start`: `sessionId` — из `$env:OPENCODE_SESSION_ID` (переменная задана внутри любой сессии OpenCode; без неё поле остаётся пустым и работает оконный фолбэк). `repo` — из пути (`<repo>\.kiro\specs\<name>\tasks.md` → имя репозитория по каталогу выше `specs`), `spec` — имя каталога, `startedAt` — сейчас, `status="running"`. Открытая запись для той же спеки → предупреждение `already-running`, новая не создаётся.

- `-Done` для Kiro: если `sessionId` не записан, ищется Kiro-сессия, у которой `workspacePaths` содержит корень репозитория, а `createdAt` попадает в окно прогона; её `usage_summary` идёт в `conductorCredits`, `runtime="kiro"`, `metricsSource="kiro-session"`. Если найдены обе разновидности — `runtime="mixed"`.
- `-Done`: берёт открытую запись, ставит `finishedAt`. Если есть `sessionId` — читает `/api/session/<id>` и берёт `cost`, `tokens.*`, `credits` как есть (`metricsSource="session-api"`, `runtime="opencode"`, `conductorCredits=null`). Иначе ищет сессии `Get-Sessions` с `Normalize-Path(location.directory) == Normalize-Path(<repo root>)` и `time.created` в `[startedAt-120s, finishedAt]`; суммирует `cost`, `tokens.*`, `credits`; сессии OpenCode дают `runtime="opencode"`, Kiro-сессии — `runtime="kiro"`, обе разновидности — `runtime="mixed"`; сессии, уже отнесённые к более раннему завершённому прогону того же репозитория, исключаются, флаг `sharedSessions=true`. Запись через temp + `Move-Item`.

### Сервер

```python
def load_spec_runs(cache, path) -> tuple[list[dict], list[str]]
def build_spec_budget(rows, spec_runs) -> dict
```

`summary.specBudget`:

```python
{"items": [{"repo", "spec", "tasksRub", "tasksCreditsRub", "conductorRub",
            "totalRub", "merged", "perMergeRub", "conductorStatus",
            "runningSince", "gates", "provenance": {"tasks", "credits", "conductor"}}],
 "totals": {"tasksRub", "tasksCreditsRub", "conductorRub", "totalRub"},
 "warnings": []}
```

Правила:
- `tasksRub` — сумма `costRub` строк ledger этой спеки (провайдерский биллинг);
- `tasksCreditsRub` — сумма `creditsEstimate.rub` тех же строк: параллельная оценка Kiro-потребления, а не добавка к `costRub` (Kiro не проходит через провайдера);
- `conductorRub` — из записи прогона; сессии ограничены корнем репозитория, пути задач из `orca-orch.json` исключены, поэтому кондуктор и задачи разбивают разные множества сессий; `null` при `unmarked` / `unknown`;
- `provenance` — словарь `{"tasks": "ledger", "credits": "estimate", "conductor": "spec-run" | "unmarked" | "unknown"}`;
- `gates` — число записей `gates` в `orca-orch.json` этой спеки, чьё время попадает в окно прогона; без метки — `null`;
- `totalRub` — сумма трёх, только если все три `not null`, иначе сумма известных с пометкой неполноты;
- `perMergeRub` — `totalRub / merged`, «≈»;
- `gates` — число гейтов в окне прогона (для «дорогой петли»).

### UI

| Место | Что появляется |
|---|---|
| Projects → таблица спек | колонки «полная цена ≈», «кондуктор», «задача», «кредиты»; подсказка с разбивкой и провенансом |
| Overview KPI «за слитую задачу» | значение с «≈», подсказка разбивки |
| Money | итог по трём частям |

## Data Models

```json
{"key":"cinderhold\\v3-room-assault\\2026-11-18T12:00:00Z","repo":"cinderhold",
 "spec":"v3-room-assault","specPath":"E:\\my-projects\\cinderhold\\.kiro\\specs\\v3-room-assault\\tasks.md",
 "startedAt":"2026-11-18T12:00:00Z","finishedAt":"2026-11-18T15:30:00Z","status":"done",
 "sessionIds":["ses_..."],"conductorRub":42.17,"tokensIn":0,"tokensOut":0,"cacheRead":0,
 "credits":null,"sharedSessions":false,"conductorStatus":"ok","gates":3}
```

## Error Handling

| Отказ | Поведение |
|---|---|
| `-Done` без открытой записи | ошибка `not-running`, файл не трогается |
| OpenCode недоступен на `-Done` | запись пишется с `conductorStatus="unknown"`, `conductorRub=null` |
| Две метки на одну спеку | `already-running`, новая не создаётся |
| Пересечение прогонов | сессии уходят более раннему, второй `sharedSessions=true` |
| `-Session` вне окна или не найден | предупреждение `session-out-of-window`, сессия не добавляется |
| Кондуктор без сессий | `conductorRub=null`, `conductorStatus="unknown"`, UI пишет «кондуктор не помечен» |
| Файл битый | сервер пропускает строку с warning, `unreadable` |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: серверная проверка на фикстуре (три записи: завершённая, идущая, без сессий) + свойство «части не пересекаются» на живых данных; producer проверяется прогоном `-Start`/`-Done` на реальной спеке.
