# Design

## Overview

Счёт раскладывается на три непересекающиеся части, которые вместе дают полный счёт аккаунта: сессии вне worktree на не-PlusVibe провайдерах (точная цена из `/api/session`), остаток PlusVibe (агрегат провайдера минус уже приписанное задачам) и Kiro credits (отдельная единица). Продюсер `harness-ledger.ps1` пишет `harness-overhead.jsonl` рядом с ledger; дашборд остаётся read-only и читает новый источник.

Ключевое решение: **overhead — остаток, а не атрибуция**. Запрос PlusVibe нельзя приписать ни сессии, ни репозиторию (провайдер не несёт этих размерностей), поэтому гарантия другая: каждая единица счёта попадает ровно в одну корзину — задачу или overhead. Рубли, которые оконная атрибуция уже приписала задаче (`costFiltered = false`), остаются в задаче: они не теряются, но и не двоятся.

## Architecture

```
~/.config/opencode/scripts/harness-ledger.ps1     продюсер: + сбор overhead
~/.config/opencode/state/harness-overhead.jsonl   новый источник
E:\my-projects\harness-dashboard\
  serve.py      resolve_paths, load_overhead, build_overhead, build_summary, selftest
  app.js        renderMoney (бакет + топ-сессий + разрывы + баланс), renderCostChart, i18n
  index.html    #money-overhead, #money-gaps
  styles.css    .hot, .overhead-note
  README.md     контракт данных и оговорка про per-merge
  tests/fixtures/overhead/overhead.sample.jsonl
```

Поток: `orca-orch.json` + `/api/session` + `/v1/usage` + `/v1/balance` + `~/.kiro/sessions` → `harness-ledger.ps1` → `harness-overhead.jsonl` → `serve.py` → `/api/state` → `app.js`.

## Components and Interfaces

### Продюсер (`harness-ledger.ps1`)

```powershell
function Get-WorktreeSet($Records)                      # Set[string] нормализованных $rec.path
function Get-OverheadRows($Records, $Sessions, $KiroSessions)
function Get-ProviderDayResidual([datetime]$Day)        # summary-first, window-slicing as fallback
function Write-OverheadFile([string]$Path, $Rows)       # temp + Move-Item (атомарно)
```

Правила, обязательные к соблюдению в реализации:

- **`-Repo` не фильтрует overhead.** Шаг всегда обрабатывает весь аккаунт: иначе остаток за сутки вычитает только диспатчи одного репозитория и вырастает на чужие.
- **`dispatchesRub` берёт только `costSource = "plusvibe-window"`.** У диспатча на direct-провайдере рубли есть в budget-снимке, но в агрегате PlusVibe их нет; вычитать их из провайдерского итога запрещено.
- **Сутки — по дате `startedAt` диспатча**, диспатч никогда не делится между сутками.
- **Диапазон суток**: от `min(самая ранняя overhead-сессия, самый ранний диспатч)` до вчерашней включительно; сегодняшняя неполная дата не входит.
- **`count = 0` у провайдера** означает измеренный `providerTotalRub = 0`; остаток считается по формуле и **может быть отрицательным** (диспатч стартовал в 23:55, запросы легли на следующие сутки).
- **Сутки раньше `PROVIDER_HISTORY_START = 2026-11-17`** получают строку с `priced = false`, `unpricedReason = "before-provider-history"`: до этой даты расходы шли через RouterAI и PlusVibe о них не знает.
- **Сессии на PlusVibe-моделях** пишутся с `priced = false`, `unpricedReason = "covered-by-residual"` — их запросы уже в остатке. В сводке это `coveredSessions`, не `unpricedSessions`.
- **Kiro-сессия принадлежит задаче по пути**, а не по диспатчу: записи диспатчей не хранят id сессии (в `orca-orch.json` 74 значения `creditsSource = "kiro-session"` и ни одного поля `session`). Сессия, у которой любой `workspacePaths`/`rootPaths` входит в `Get-WorktreeSet`, задаче и принадлежит; остальные идут в overhead.
- **Пагинация сессий**: `limit=1000` + `cursor.next`; потерять страницу молча нельзя.
- **У `/v1/usage` параметры `offset`/`page`/`cursor` игнорируются**, `data` обрезается на 200 строк, поэтому фолбэк — резать окно времени, пока срез не вернёт меньше лимита. Не удалось — `paged-out`.

### Сервер (serve.py)

```python
OVERHEAD_REQUIRED = ("key", "kind", "at")
OVERHEAD_KINDS = ("session", "residual", "kiro", "account")
OVERHEAD_HOT_RUB = 10.0

def load_overhead(cache, path, strict=False) -> tuple[list[dict], list[str]]
def build_overhead(rows, ledger_rows, dispatches) -> dict
def build_summary(rows, rules, reviews, evals, overhead, warnings) -> dict
```

`build_overhead` возвращает контракт требования 4.4:

```python
{
  "totalRub": float | None,       # sessionRub + residualRub, только priced
  "sessionRub": float | None,     # только kind=session с priced=true
  "residualRub": float | None,    # сумма kind=residual, включая отрицательные
  "credits": float | None,        # kind=kiro, не складывается с рублями
  "sessions": int,                # ТОЛЬКО kind=session, знаменатель покрытия
  "pricedSessions": int,          # priced=true среди них
  "unpricedSessions": int,        # priced=false, кроме covered-by-residual
  "coveredSessions": int,         # covered-by-residual: деньги измерены в остатке
  "coveragePct": float | None,    # 100 * pricedSessions / (sessions - coveredSessions), null при 0 в знаменателе
  "days": int,                    # сутки, у которых есть residual-строка
  "pricedDays": int,              # из них priced=true
  "taskBillRub": float | None,    # Σ costRub диспатчей (любой costSource) по startedAt в периоде
  "taskRub": float | None,        # Σ costRub диспатчей plusvibe-window того же периода
  "billTotalRub": float | None,
  "shareOfBillPct": float | None, # null при billTotalRub <= 0
  "taskPricedRows": int, "taskRows": int,
  "perRepo": [{"repo", "sessions", "pricedSessions", "costRub", "credits"}],
  "perDay": [{"at", "sessionRub", "residualRub", "kiroCredits", "providerTotalRub", "taskRub"}],
  "topSessions": [{"at", "agent", "model", "repo", "title", "costRub", "priced",
                   "tokensIn", "tokensOut", "cacheRead", "hot", "unpricedReason"}],
  "account": {"at", "balanceRub", "providerTotalRub"} | None,
  "gaps": [{"at", "providerTotalRub", "taskRub", "residualRub"}],
  "warnings": []
}
```

`summary.cost` получает `billTotalRub`, `shareOfBillPct`, `taskPricedRows`, `taskRows`; `perMergedRub` не меняется.

Период: `taskBillRub`, `taskRub` и `perDay[].taskRub` считаются по `startedAt` диспатчей в диапазоне дат overhead (требование 2.9), а не по `createdAt` записи задачи и не по всей истории ledger.

### UI (app.js)

| Место | Что появляется |
|---|---|
| `renderMoney` — `#money-kpis` | карточка «оркестрация вне задач»: `moneyCell(totalRub)`, sub `shareOfBillPct% · покрытие N/M` + `pricedTaskRows/taskRows` |
| `renderMoney` — `#money-note` | `account` (баланс и общий счёт провайдера с датой прогона), предупреждения причин |
| `renderMoney` — `#money-overhead` | топ-сессий (10 по умолчанию), `.hot` при `costRub >= 10`, доля считается в UI; `covered-by-residual` → «в остатке», прочие без цены → «не измерено» |
| `renderMoney` — `#money-gaps` | дни с разрывом: провайдер, задачи (`taskRub`), остаток |
| `renderCostChart` | серия overhead по бакетам из `perDay`, в тултипе отдельной строкой; `perMergedRub` не трогает |
| `renderOverview` | KPI-карточка «над задачами» с долей счёта и покрытием |
| панель задачи | строка `money.overheadExcluded` |

## Data Models

### `harness-overhead.jsonl`

Общие поля: `key` (уникальный), `kind`, `at` (`YYYY-MM-DD`, UTC), `repo`, `priced` (bool), `costRub` (number|null), `unpricedReason` (string|null).

**kind=session**

```json
{"key":"session:ses_e1310e919ffeR7ZNEUNi1L2wNX","kind":"session","at":"2026-11-11",
 "repo":"cinderhold","dir":"E:\\my-projects\\cinderhold","agent":"conductor",
 "model":"deepseek/deepseek-flash","provider":"deepseek","startedAt":"2026-11-11T19:14:00Z",
 "title":"Перенос промптов orca-cli","costRub":168.405,"priced":true,
 "tokensIn":9015223,"tokensOut":903156,"cacheRead":713519593,"unpricedReason":null}
```

Сессия на PlusVibe-модели — та же строка, но `"priced":false, "costRub":null, "unpricedReason":"covered-by-residual"`.

**kind=residual**

```json
{"key":"residual:2026-11-17","kind":"residual","at":"2026-11-17","repo":"(account)",
 "costRub":662.26,"priced":true,"providerTotalRub":801.96,"dispatchesRub":139.70,
 "requests":5730,"unpricedReason":null}
```

`costRub` может быть `0` (измеренный ноль), отрицательным (окна поглотили чужие запросы) или `null` (`paged-out`, `provider-unavailable`, `before-provider-history`).

**kind=kiro**

```json
{"key":"kiro:9f2c...","kind":"kiro","at":"2026-11-17","repo":"cinderhold",
 "dir":"E:\\my-projects\\cinderhold","credits":1.2,"turns":14,"automation":false,
 "costRub":null,"priced":false,"unpricedReason":"credits-are-not-rubles"}
```

**kind=account** — ключ фиксированный, перезаписывается каждым прогоном:

```json
{"key":"account","kind":"account","at":"2026-11-18","repo":"(account)",
 "balanceRub":134.70,"providerTotalRub":965.30,"windowFrom":"2026-11-17",
 "ranAt":"2026-11-18T11:14:06Z","costRub":null,"priced":false,
 "unpricedReason":"informational"}
```

### Семантика null по полям сводки

| Поле | `null` значит |
|---|---|
| `totalRub`, `sessionRub`, `residualRub` | ни одна единица не измерена |
| `coveragePct` | знаменатель `sessions - coveredSessions` равен 0 |
| `taskBillRub`, `taskRub`, `billTotalRub`, `shareOfBillPct` | нет priced-строк за период либо сумма ≤ 0 |
| `account` | в файле нет строки `kind=account` |
| `perDay[].providerTotalRub` | остаток за сутки не измерен (`priced=false`) |

## Correctness Properties

### Property 1: Разбиение счёта без пересечений

Множество `dir` session-строк и `dir` kiro-строк не пересекается с множеством путей записей `orca-orch.json`, а ось `key` не содержит дублей.

**Validates: Requirements 1.1, 1.10, 1.11, 1.15**

### Property 2: Остаток замыкает счёт задач по суткам

Для суток с `priced = true`: `residual.costRub + dispatchesRub == providerTotalRub` с точностью 0.01; по непрерывному ряду измеренных суток `Σ residual.costRub + Σ dispatchesRub == Σ providerTotalRub`.

**Validates: Requirements 1.6, 1.8, 1.9**

### Property 3: Неизвестное остаётся неизвестным, а покрытое — покрытым

Для каждой строки `priced = false ⇒ costRub is null`; `coveragePct == 100 * pricedSessions / (sessions - coveredSessions)` (null, когда знаменатель 0); `unpricedSessions + coveredSessions + pricedSessions == sessions`; строки `kind=kiro` не увеличивают ни `sessions`, ни `pricedSessions`.

**Validates: Requirements 1.4, 2.1, 2.2, 2.3, 4.6**

### Property 4: Продюсер идемпотентен и полон

Два прогона подряд на одном входе дают одинаковый набор `key` и одинаковые суммы (строка `account` с фиксированным ключом перезаписывается); прогон с `-Repo` даёт тот же набор overhead-строк, что и без него.

**Validates: Requirements 1.12, 1.14, 1.15**

### Property 5: Изоляция от счёта задач

Любой набор overhead-строк оставляет `ledger[].costRub` и `cost.perMergedRub` неизменными.

**Validates: Requirements 3.5**

### Property 6: Неполная страница не превращается в сумму

`unpricedReason = "paged-out"` ⇒ `costRub is null`, а причина попала в `warnings`.

**Validates: Requirements 1.5, 2.4**

## Error Handling

| Отказ | Поведение |
|---|---|
| Нет ключа / 401 / сеть при `/v1/usage` | residual-строка за сутки всё равно пишется: `priced=false`, `costRub=null`, `unpricedReason="provider-unavailable: <reason>"`; сутки остаются в `days`, но не в `pricedDays` |
| Агрегат `summary` отсутствует | резать окно времени, пока срез не вернёт меньше 200 строк; не удалось — `paged-out` |
| Отрицательный остаток | сохраняется + warning `overhead-negative-residual` |
| `/api/session` недоступен | overhead-файл всё равно пишется (residual/kiro живут без него) + `sessions-unavailable` |
| Сессии потерялись из-за пагинации | запрещено: `cursor.next` дочитывается; иначе `sessions-partial` в warning |
| Битый JSONL / нет обязательного поля | `--selftest` exit 1 с номером строки; в рантайме строка пропускается + warning |
| Дубль `key` | побеждает последняя строка + warning `overhead-duplicate-key` |
| Файла нет | `/api/state` → `overhead: []`, `sources.overheadPresent=false`, Money — пустое состояние |
| Не-ASCII `title` | пишется UTF-8, UI экранирует через `esc()` |

## Testing Strategy

Политика — `_Tests: mvp`: проверки живут **в задачах 1 и 2**, отдельной задачи на покрытие нет. Владелец проверок делится по исполнителю:

- **Задача 1 (продюсер, PowerShell)**: свойства 1, 4 и 2 целиком (построчно и по непрерывному ряду суток), идемпотентность, `-Repo`-инвариант, `before-provider-history` — воспроизводимыми прогонами скрипта на живых данных.
- **Задача 2 (сервер, Python)**: `py -3 serve.py --selftest`, свойства 3, 5, 6 и построчная часть свойства 2 на фикстуре `tests/fixtures/overhead/overhead.sample.jsonl`.
- **Фикстура**: 10 строк — обычная сессия, дорогая (`>= 10 ₽`), unpriced-сессия, сессия `covered-by-residual`, отрицательный residual, `paged-out`, `before-provider-history`, `kiro`, `account` без цены, дубль `key`.
- **Живая сверка** (задача 4, ручная): прогнать продюсер, сравнить `providerTotalRub` за сутки с динамикой `/v1/balance`, зафиксировать числа в отчёте.
