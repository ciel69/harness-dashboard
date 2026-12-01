# Design

## Overview

Две независимые части, обе меняют путь платного вызова.

1. **Прокси-бюджеты.** LiteLLM становится единственной точкой денег: три полосы (`pv-deep`, `pv-flash`, `bots`), у каждой свой ключ и дневной бюджет с периодом `1d`, проверяемый на каждом запросе. Цены моделей PlusVibe и `max_budget` полос живут в конфиге прокси в USD и пересчитываются из рублей скриптом `scripts/fx-config.py` по курсу ЦБ с запасом +3 % — ежедневно, по триггеру сторожа. Переполнение бюджета — `429`, а не тихий проход.
2. **Сторож диспатчей.** `opencode-go` прокси не видит, поэтому её защищает отдельный watchdog, который убивает диспатч по первому сработавшему порогу (40 мин / 60 ходов / 5 М токенов; локальный кодер — 25 мин), пишет событие `killed` в журнал `harness-dashboard`, уводит диспатч в терминальный статус `timeout` в двух хранилищах и запускает ежедневный пересчёт курса.

Части связаны только общим журналом: прокси пишет свои строки в собственный журнал LiteLLM, сторож — в `events` нашего журнала. Оба пути независимы, поэтому падение одного не блокирует другой.

## Architecture

```
C:\Users\alex4\.config\opencode\
  opencode.jsonc                     три провайдера прокси (litellm-deep/flash/bots)
  scripts\litellm.config.yaml        рабочий конфиг прокси: полосы, бюджеты, USD-цены
  scripts\orca-orch.ps1              guard `plusvibe-daily-cap` (вторая линия, не меняется по сути)
  scripts\harness-watchdog.ps1       сторож: убийство по порогу + триггер fx-config.py раз в сутки
  state\fx-config.json               lastRunAt последнего успешного пересчёта
  state\litellm.log                  журнал прокси (строка на отказ и на пересчёт)

E:\my-projects\harness-dashboard\
  scripts\fx-config.py               RUB -> USD: цены моделей И max_budget полос
  harness/journal_writer/            таблица `events`: новый вид `fx-refresh` (только данные)
  .opencode/specs/proxy-budgets/
    litellm.config.yaml              копия конфига для ревью (артефакт этой спеки)
    producer-watchdog.ps1            копия изменённого блока сторожа для ревью
```

`litellm.config.yaml`, скрипты и `opencode.jsonc` живут вне git-репозитория harness-dashboard там, где лежат остальные скрипты харнесса (`~/.config/opencode/`). Копии изменённых блоков для ревью кладутся в папку спеки, как это сделано в `spend-guards` (`producer.ps1`). `scripts/fx-config.py` — в репозитории, потому что он тестируется юнит-тестом.

## Components and Interfaces

### `litellm.config.yaml` — конфиг прокси

Три провайдера-полосы, каждый со своим `api_key` и `api_base`, и три элемента `budget` с периодом:

```yaml
model_list:
  - model_name: pv-deep-*
    litellm_params:
      model: openai/claude-sonnet-5.5
      api_base: https://plusvibeapi.ru/v1
      api_key: os.environ/LITELLM_DEEP_KEY
      input_cost_per_token: 0.00000X     # fx-config.py: RUB / rate / 1e6 * 1.03
      output_cost_per_token: 0.0000X
  - model_name: pv-flash-*
    litellm_params: { model: openai/deepseek-v4.1-flash-1017, api_key: os.environ/LITELLM_FLASH_KEY, ... }
  - model_name: bots-*
    litellm_params: { model: deepseek/deepseek-flash, api_key: os.environ/LITELLM_BOTS_KEY, ... }

budget:
  - budget_id: pv-deep
    max_budget: <120 ₽ в USD>        # пересчитывается fx-config.py
    budget_duration: "1d"            # ОБЯЗАТЕЛЕН: без периода бюджет не сбрасывается
  - budget_id: pv-flash
    max_budget: <180 ₽ в USD>
    budget_duration: "1d"
  - budget_id: bots
    max_budget: <BOTS_MAX_BUDGET_RUB в USD>
    budget_duration: "1d"
```

Точная схема ключей LiteLLM (`budget` vs `litellm_settings`, virtual keys) сверяется при реализации по документации установленной версии — это записано в задаче 1 как обязательный шаг. Инвариант, который проверяет приёмка: **каждый бюджет полосы имеет период `1d`**, и `max_budget` пересчитывается тем же скриптом, что и цены.

### `scripts/fx-config.py` — RUB → USD

```
get_cbr_rate() -> float                 # курс ЦБ РФ, RUB за 1 USD
load_rub_prices() -> dict               # {model_id: {"in": rub, "out": rub}}
convert_price(rub, rate, slip=1.03) -> usd_per_token
convert_budget(rub, rate, slip=1.03) -> usd_budget     # БЕЗ деления на 1e6
write_config(path, usd_prices, usd_budgets)            # атомарно: temp + os.replace
journal(conn_kind, payload)             # events через harness-db.py event
```

- Читает рублёвые цены (из того же источника, где сейчас лежат цены PlusVibe) и курс ЦБ.
- `usd_per_token = rub_per_token / rate / 1e6 * 1.03` (рубль за токен → доллар за токен с запасом).
- `usd_budget = rub_per_day / rate * 1.03` (рубль за день → доллар за день с запасом; **деления на 1e6 нет**).
- Пишет конфиг атомарно: temp-файл рядом, затем `os.replace`. `mtime` меняется только при реальном изменении содержимого.
- Записывает `lastRunAt` в `~/.config/opencode/state/fx-config.json` **только при успехе**.
- Пишет строку в `events` через CLI `scripts/harness-db.py event --kind fx-refresh --task harness-dashboard/proxy-budgets --payload-json <JSON>`; при отказе ЦБ — та же строка с `payload.error`, конфиг не трогается.
- **Сам себя не запускает.** Триггер — в `harness-watchdog.ps1` (см. ниже): сторож вызывается раз в 10 минут и запускает скрипт, когда `now - lastRunAt >= 24h`.

### `scripts/harness-watchdog.ps1` — сторож диспатчей

В скрипт добавляются две вещи.

```powershell
function Test-DispatchOverBudget($Dispatch, $Sessions, $Now)   # -> @{ over; reason; threshold }
# reason: "minutes" | "turns" | "tokens"
# threshold: 40 | 60 | 5000000 | 25 (local)
# $Sessions: строки таблицы sessions по dispatch_id (turns, tokens_in, tokens_out, cache_read, cache_write)

function Stop-Dispatch($Dispatch, $TaskKey, $Reason, $Threshold)
# 1. убивает процесс/сессию воркера (как это делает `orca orchestration worker-stop`)
# 2. scripts/harness-db.py event --kind killed --task $TaskKey --payload-json '{"reason":..,"threshold":..,"dispatch":..}'
# 3. scripts/harness-db.py dispatch --id $Dispatch.id --task $TaskKey --status timeout --finished-at <ISO>
# 4. в состоянии orca-orch.json: status = 'timeout', finishedAt = <ISO>; сохранить через Save-State

function Invoke-FxRefresh($Now)
# если нет fx-config.json или (now - lastRunAt) >= 24h -> py -3 <repo>/scripts/fx-config.py
# вызывается раз за прогон сторожа, ПОСЛЕ reconcile, ДО разбора диспатчей
```

Пороги: `40 минут`, `60 ходов`, `5 000 000 токенов` — первый из; локальный кодер (`runtime = "local"`) — `25 минут`.

Тестируется через `-DryRun`: в этом режиме скрипт не убивает процессы и не пишет БД, а печатает JSON-решение `{"dispatch": id, "reason": ..., "threshold": ...}`. Это единственный способ прогнать PowerShell-сторож из Python-теста без живого диспатча.

### `harness/journal_writer` — два новых вида события

`append_event(conn, kind, task_key, payload)` уже существует (`harness/journal_writer/tables.py:169`). Новые виды `killed` и `fx-refresh` не требуют ни новой колонки, ни новой таблицы: `events` (`harness/journal_writer/schema.py:62-66`) имеет `kind TEXT NOT NULL, task_key, payload`. Нужна только запись строки с валидным JSON-`payload` — **кода в журнале не меняется**, меняются только данные.

## Data Models

**Событие `killed`** (`events`):

| Колонка | Значение |
|---|---|
| `kind` | `"killed"` |
| `task_key` | ключ убитого диспатча |
| `at` | ISO-время убийства |
| `payload` | `{"reason": "minutes"\|"turns"\|"tokens", "threshold": 40\|60\|5000000\|25, "dispatch": "<id>"}` |

**Событие `fx-refresh`** (`events`):

| Колонка | Значение |
|---|---|
| `kind` | `"fx-refresh"` |
| `task_key` | `"harness-dashboard/proxy-budgets"` |
| `at` | ISO-время пересчёта |
| `payload` | `{"date": "YYYY-MM-DD", "rate": <число>, "effectiveRate": <число>}` либо `{"date": ..., "error": "<текст>"}` при отказе ЦБ |

**Терминальный статус диспатча** — `timeout`, оба хранилища: `dispatches.status` (журнал) и `status` в `orca-orch.json`. `reconcile` может записать `crashed` (воркер успел оставить exit-маркер) — оба значения терминальны и отличны от `running`.

Изменения схемы БД нет: используется существующая таблица `events`. Это снимает риск миграций — вид события не валидируется схемой жёстко.

**Конфиг прокси** — единственное новое место хранения денег. Поля цен и `max_budget` — числа (USD), обновляются `fx-config.py`.

## Error Handling

| Отказ | Поведение |
|---|---|
| Прокси вернул `429` по бюджету полосы | Запрос не уходит провайдеру; OpenCode видит ошибку; строка в журнале прокси с полосой/моделью/превышением. |
| Прокси лежит | Работа идёт прямым провайдером; `plusvibe-daily-cap` остаётся второй линией (документированный путь). |
| API ЦБ недоступен | `fx-config.py` сохраняет прежний курс, пишет событие `fx-refresh` с `payload.error`, конфиг не портится, `lastRunAt` не двигается — сторож повторит через 10 минут. |
| Цена модели в USD не пересчитана | Запрос всё равно идёт; бюджет считается по последнему известному курсу — расхождение покрывает запас +3 %. |
| Сторож убил диспатч | Событие `killed` в `events`; `status = timeout` в журнале и в состоянии; кондуктор решает перевыпуск/разбор. |
| Сторож не может прочитать ходы/токены | Порог ходов/токенов пропускается, остаётся таймаут — сторож деградирует к 40 мин, а не падает. |
| Полоса закрылась навсегда после первых 120 ₽ | Дефект конфига: нет `budget_duration: "1d"`. Ловится приёмкой задачи 1 (конфиг без периода не принимается). |

## Testing Strategy

- T3: платный путь. Тесты механики обязательны там, где есть граница.
- `fx-config.py`: юнит на `convert_price` (запас 1.03) и `convert_budget` (запас 1.03, **без** 1e6); юнит на поведение при недоступном ЦБ (не пишет нули, `lastRunAt` не двигается).
- Сторож: `harness-watchdog.ps1 -DryRun` на границах `40 / 60 / 5000000` и `25`; прогон даёт JSON-решение по каждому порогу и молчание ниже порога. Тест — `tests/test_watchdog_thresholds.py`, вызывает PowerShell через `subprocess.run(powershell -NoProfile -File <path> -DryRun ...)`.
- Журнал: `append_event` пишет `killed` и `fx-refresh` с валидным JSON-`payload` и читается обратно из `events`.
- Провайдеры: тест разбирает `opencode.jsonc` через `config-check.js` (код 0) и проверяет, что в нём нет `plusvibe/*`/`deepseek/*` строк в `model`/`*_model`.
- Негативный: запрос сверх бюджета полосы → `429` (проверка на тестовой полосе либо на моках, без сжигания реального бюджета).
