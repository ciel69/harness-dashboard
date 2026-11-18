# Implementation Plan: orchestrator-overhead

Mode: stabilize

_Tests: mvp_

## Overview

Четыре шага: продюсер пишет `harness-overhead.jsonl`, сервер его читает и считает `summary.overhead`, UI показывает бакет, топ-сессий, разрывы и баланс, README фиксирует контракт. Волна 0 — продюсер и сервер параллельно (файлы не пересекаются, контракт строк зафиксирован в `design.md`); волна 1 — UI; волна 2 — документация и живая сверка с провайдером.

## Tasks

- [ ] 1. Продюсер: сбор overhead в `harness-ledger.ps1`
  - Файл только один: `C:\Users\alex4\.config\opencode\scripts\harness-ledger.ps1`.
  - Добавить `Get-WorktreeSet`, `Get-OverheadRows`, `Get-ProviderDayResidual`, `Write-OverheadFile` по интерфейсам `design.md`; шаг вызывается после записи ledger, флаг `-NoOverhead` его отключает.
  - Остаток: `providerTotalRub` из `summary.totalPriceRub`; `dispatchesRub` только по `costSource = "plusvibe-window"` и только по `startedAt`; `count = 0` — измеренный ноль, остаток считается по формуле и может быть отрицательным.
  - Диапазон суток: от самой ранней overhead-сессии или диспатча до вчерашней UTC; сегодняшняя не входит; сутки раньше `PROVIDER_HISTORY_START = 2026-11-17` — `priced=false`, `unpricedReason="before-provider-history"`.
  - `-Repo` на overhead не влияет: покрывается весь аккаунт.
  - Сессии: `limit=1000` + `cursor.next`; на PlusVibe-модели → `covered-by-residual`; `cost=0` на direct-провайдере → `session-cost-missing`; путь, равный пути задачи, в overhead не попадает.
  - Kiro-сессии: владелец — задача, если любой из `workspacePaths`/`rootPaths` входит в множество путей задач (id сессии в записях диспатчей не хранится); остальные — `kind=kiro`, только `credits`.
  - Строка `kind=account` с фиксированным ключом `account`, `balanceRub` из `/v1/balance`, `providerTotalRub` за окно от `PROVIDER_HISTORY_START` до прогона; перезаписывается, не дублируется.
  - Приёмка (воспроизводимые прогоны, не рассуждения): файл создаётся; повторный прогон даёт тот же набор `key`; прогон с `-Repo cinderhold` даёт тот же набор overhead-строк, что без флага; для суток `residual + dispatchesRub == providerTotalRub` с точностью 0.01; ни одна строка сессии или kiro не имеет `dir`, равного пути задачи; сутки до 17.11 — `priced=false` с причиной.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11, 1.12, 1.13, 1.14, 1.15, 1.16, 5.3_

- [ ] 2. Сервер: источник, агрегат и `--selftest`
  - Файлы только два: `serve.py`, новый `tests/fixtures/overhead/overhead.sample.jsonl`.
  - `resolve_paths` + `load_overhead` + `build_overhead`, поле `overhead` в `/api/state`, `sources.overhead`, `sources.overheadPresent`.
  - `taskBillRub`/`taskRub` по `startedAt` диспатчей в периоде overhead, `billTotalRub`, `shareOfBillPct` (null при сумме ≤ 0), `taskPricedRows`/`taskRows`, `perDay` с парами `providerTotalRub`/`taskRub`, `gaps`, `account`, `topSessions` с `tokensIn`/`tokensOut`/`cacheRead`/`hot` при `costRub >= OVERHEAD_HOT_RUB = 10`.
  - `sessions`/`pricedSessions`/`coveragePct` — только `kind=session`; `coveredSessions` отдельно и вне знаменателя покрытия, без warning; `kiro` идёт в `credits`.
  - Отсутствующий файл — пустое состояние, не ошибка; битая строка — `--selftest` exit 1 с номером строки; дубль `key` — последняя строка + warning.
  - Фикстура: 10 строк (обычная, дорогая, unpriced, `covered-by-residual`, отрицательный residual, `paged-out`, `before-provider-history`, kiro, account, дубль ключа).
  - Приёмка: `py -3 serve.py --selftest` зелёный; свойства 3, 5, 6 и построчная часть свойства 2 проверены на фикстуре; `unpricedSessions + coveredSessions + pricedSessions == sessions`, `coveragePct == 100 * pricedSessions / (sessions - coveredSessions)`; `perMergedRub` и `costRub` задач не меняются при подсунутом overhead.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 3.5, 4.1, 4.2, 4.3, 4.4, 4.6_

- [ ] 3. UI: бакет, серия на графике, топ-сессий, разрывы, баланс
  - Файлы только три: `app.js`, `index.html`, `styles.css`.
  - Money: карточка «оркестрация вне задач» с долей счёта «по измеренному» и покрытием (`pricedSessions/(sessions - coveredSessions)` и `pricedTaskRows/taskRows`); «не менее» только при полном покрытии задач.
  - Топ-сессий в `#money-overhead`: дата, агент, модель, репо, title, ₽, tokensIn, tokensOut, cacheRead, доля (считает UI); `>= 10 ₽` помечено `.hot`; `covered-by-residual` — «в остатке», прочие без цены — «не измерено».
  - `#money-gaps`: дни с разрывом провайдер/задачи; строка `account` — баланс и общий счёт провайдера с датой прогона.
  - Негативный остаток показывается как есть; недоступный — «недоступно», никогда `0 ₽`.
  - `renderCostChart`: серия overhead по бакетам из `perDay`, в тултипе отдельной строкой; `perMergedRub` не трогает.
  - Overview: KPI-карточка над задачами с тем же покрытием; панель задачи — строка «overhead не входит».
  - Пустое состояние: «продюсер overhead не собирал» + команда; i18n RU/EN для всех новых подписей.
  - _Requirements: 2.1, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 4.5, 4.6, 5.1, 5.2_

- [ ] 4. Контракт в README и живая сверка
  - Файл только один: `README.md`.
  - Раздел контракта `harness-overhead.jsonl` (типы строк, обязательные поля, семантика `null`, `0` провайдера против `0` сессии, `PROVIDER_HISTORY_START`), метрика `overhead`, оговорка «вне `rubles per merge`», новый источник в таблице.
  - Живая сверка: прогнать продюсер на реальных данных, записать в отчёт сумму overhead, остаток по суткам, баланс и самую дорогую сессию; сверить `providerTotalRub` с динамикой `/v1/balance`.
  - Приёмка: README не расходится с фактическим `/api/state`; числа отчёта воспроизводимы командой.
  - _Requirements: 2.8, 3.5, 3.7, 3.8, 4.4_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3"] },
    { "id": 2, "tasks": ["4"] }
  ]
}
```

## Notes

- Задача 1 меняет файл **вне** репозитория дашборда: гейт должен получить его дифф отдельно (`diff` файла), иначе правка не попадёт в ревью.
- Задачи 1 и 2 не пересекаются по файлам и идут параллельно; поля строк берутся из `design.md`, не изобретаются.
- Задача 3 зависит от сервера: без `summary.overhead` рисовать нечего.
- Тестовая политика `mvp`: проверки живут в задачах 1 и 2, отдельной задачи на покрытие нет; существующие проверки `--selftest` остаются зелёными.
- Сеть появляется только в `Get-ProviderDayResidual` и в `/v1/balance`; при недоступности файл всё равно пишется с `null` и причиной.
- Провайдерская история PlusVibe начинается 17.11.2026 (до этого RouterAI): более ранние сутки получают `before-provider-history`, и это не дефект.
