# Design

## Overview

Две независимые части, обе меняют путь платного вызова.

1. **Прокси-бюджеты.** LiteLLM становится единственной точкой денег: три полосы (`pv-deep`, `pv-flash`, `bots`), у каждой свой ключ и дневной бюджет с периодом `1d`, проверяемый на каждом запросе. Цены моделей PlusVibe и `max_budget` полос живут в конфиге прокси в USD: цены берутся из рублёвых цен фида `/v1/usage`, бюджеты — из рублей полос, и обе величины пересчитываются `scripts/fx-config.py` по курсу ЦБ ежедневно, по триггеру сторожа. Запас +3 % стоит **только в цене**; в бюджете его нет, иначе коэффициент сокращается и защиты не остаётся. Переполнение бюджета — `429`, а не тихий проход. Прокси поднимает `litellm-run.ps1` и он же пишет `state/litellm.log`.
2. **Маршрут.** Единственная точка подмены модели — `orca-orch.ps1 route`: при `modelRouting.paid = "proxy"` id `plusvibe/*` и `deepseek/*` превращаются в провайдер полосы прокси, до записи модели воркеру. При `"direct"` маршрут не меняется, и прямой провайдер с `plusvibe-daily-cap` остаётся рабочим — это критерий 5.
3. **Сторож диспатчей.** `opencode-go` прокси не видит, поэтому её защищает отдельный watchdog: он убивает диспатч по первому сработавшему порогу (40 мин / 60 ходов / 5 М токенов; локальный кодер — 25 мин) конкретным механизмом своего лаунчера, пишет событие `killed` в журнал `harness-dashboard`, уводит диспатч в терминальный статус `timeout` в двух хранилищах (в `orca-orch.json` — только через подкоманду `orca-orch.ps1 timeout`) и запускает ежедневный пересчёт курса.

Части связаны только общим журналом: прокси пишет свои строки в собственный журнал LiteLLM, сторож — в `events` нашего журнала. Оба пути независимы, поэтому падение одного не блокирует другой.

## Architecture

```
C:\Users\alex4\.config\opencode\
  opencode.jsonc                     три провайдера прокси (litellm-deep/flash/bots) + modelRouting.paid
  scripts\litellm.config.yaml        рабочий конфиг прокси: полосы, бюджеты, USD-цены
  scripts\litellm-run.ps1            запуск/остановка прокси, пишет state/litellm.log
  scripts\orca-orch.ps1              guard `plusvibe-daily-cap`, маршрут `route`, подкоманда `timeout`
  scripts\harness-watchdog.ps1       сторож: убийство по порогу + триггер fx-config.py раз в сутки
  secrets\litellm-deep.key           клиентские ключи полос (flash, bots — рядом)
  state\fx-config.json               lastRunAt, рублёвые цены, lastErrorAt
  state\litellm.log                  журнал прокси (строка на отказ и на пересчёт)

E:\my-projects\harness-dashboard\
  scripts\fx-config.py               RUB -> USD: цены моделей И max_budget полос
  harness/journal_writer/            таблица `events`: новый вид `fx-refresh` (только данные)
  .opencode/specs/proxy-budgets/
    litellm.config.yaml              копия конфига для ревью (артефакт этой спеки)
    producer-watchdog.ps1            копия изменённого блока сторожа для ревью
    producer-litellm-run.ps1         копия скрипта запуска прокси для ревью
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
      input_cost_per_token: 0.00000X     # fx-config.py: rub_per_1m / rate / 1e6 * 1.03
      output_cost_per_token: 0.0000X
  - model_name: pv-flash-*
    litellm_params: { model: openai/deepseek-v4.1-flash-1017, api_key: os.environ/LITELLM_FLASH_KEY, ... }
  - model_name: bots-*
    litellm_params: { model: deepseek/deepseek-flash, api_key: os.environ/LITELLM_BOTS_KEY, ... }

budget:
  - budget_id: pv-deep
    max_budget: <120 ₽ в USD>        # пересчитывается fx-config.py: rub / rate, БЕЗ 1,03
    budget_duration: "1d"            # ОБЯЗАТЕЛЕН: без периода бюджет не сбрасывается
  - budget_id: pv-flash
    max_budget: <180 ₽ в USD>
    budget_duration: "1d"
  - budget_id: bots
    max_budget: <BOTS_MAX_BUDGET_RUB в USD>
    budget_duration: "1d"
```

Модели `pv-deep` в конфиге — обе: `openai/claude-sonnet-5.5` и `openai/claude-opus-5.5` (T3-гейт по Opus обязан попасть в глубокую полосу, а не в flash). Полоса `pv-flash` — `openai/deepseek-v4.1-flash-1017`; полоса `bots` — `deepseek/deepseek-flash` с `api_base` DeepSeek напрямую.

**Ключи.** `api_key` в `model_list` — это ключ **провайдера** (PlusVibe: `~/.config/opencode/secrets/plusvibe.key`, DeepSeek: ключ провайдера `deepseek`), а не ключ полосы. Ключ полосы — **виртуальный ключ LiteLLM** (`/key/generate` с `budget_id` и `models`), который OpenCode присылает как `apiKey` провайдера `litellm-*`; он один и определяет, из бюджета какой полосы списывается запрос. Разделение обязательно, иначе обе полосы `pv-*` ходят с одним ключом и полосу задать нечем. Виртуальные ключи и их бюджеты хранятся в БД LiteLLM (`database_url` в конфиге прокси, `sqlite:///<state>/litellm.db`; Postgres не нужен), поэтому `database_url` — обязательный ключ конфига, а не опция.

Точная схема ключей LiteLLM (`budget` верхнего уровня vs `litellm_settings`, формат `/key/generate`) сверяется при реализации по документации установленной версии — это записано в задаче 1 как обязательный шаг, и смена схемы **не меняет семантику**: три полосы, у каждой `budget_duration: "1d"`, `max_budget` из рублей без запаса, ключ полосы отдельный от ключа провайдера. Инвариант, который проверяет приёмка: **каждый бюджет полосы имеет период `1d`**, `max_budget` пересчитывается тем же скриптом, что и цены, и пробный запрос с ключом `pv-flash` не списывается из бюджета `pv-deep`.

### `scripts/fx-config.py` — RUB → USD

```
get_cbr_rate() -> float                 # курс ЦБ РФ, RUB за 1 USD (XML_daily.asp, Valute/Value)
load_rub_prices() -> dict               # {model_id: {"in": rub_per_1m, "out": rub_per_1m}} из ленты /v1/usage
convert_price(rub_per_1m, rate, slip=1.03) -> usd_per_token
convert_budget(rub_per_day, rate) -> usd_budget          # БЕЗ запаса и БЕЗ деления на 1e6
write_config(path, usd_prices, usd_budgets)              # атомарно: temp + os.replace
journal(conn_kind, payload)             # events через harness-db.py event
```

- **Источник рублёвых цен — лента провайдера, другого нет.** `GET https://plusvibeapi.ru/v1/usage?from=<ISO>&to=<ISO>&limit=1000` с заголовком `Authorization: Bearer <plusvibe.key из ~/.config/opencode/secrets/plusvibe.key>`. Поле `detail_retention_days` ленты = 30, поэтому окно — последние 30 дней. Для каждой модели из `model_list` берутся строки, где `model` или `requestedModel` равны её плюс-модели (`claude-sonnet-5.5`, `claude-opus-5.5`, `deepseek-v4.1-flash-1017`, `deepseek-flash`), и рублёвая цена за 1 М токенов выводится как
  `rub_per_token = priceRub / (promptTokens + completionTokens + cacheReadTokens)`, `rub_per_1m = rub_per_token * 1e6`,
  по медиане строк окна: `cacheReadTokens` провайдер уже считает по своей cache-ставке, а медиана отсекает единичные аномалии.
  `in`/`out` не различаются в ленте (провайдер отдаёт одну `priceRub` на запрос), поэтому обе колонки получают одну и ту же ставку, и это записано в `payload.warnings` события `fx-refresh` — цена `out` по ней завышена, что для бюджета-предохранителя безопасно.
- Результат записывается в `~/.config/opencode/state/fx-config.json` (`rubPrice.<model>.in|out`, `lastRunAt`, `lastErrorAt`), чтобы следующий прогон не перечитывал ленту для цены и мог сохранить прежнюю цену, когда строк нет.
- `usd_per_token = rub_per_1m / rate / 1e6 * 1.03` (1,03 — запас, он **только здесь**).
- `usd_budget = rub_per_day / rate` (**без** запаса: иначе `×1,03` в цене и `×1,03` в бюджете сокращаются, и полоса отсекает ровно 120 ₽/180 ₽).
- Пишет конфиг атомарно: temp-файл рядом, затем `os.replace`. `mtime` меняется только при реальном изменении содержимого.
- Записывает `lastRunAt` в `~/.config/opencode/state/fx-config.json` **только при успехе**; при отказе ЦБ — `lastErrorAt` и не чаще одного события `fx-refresh` с `payload.error` в час.
- Пишет строку в `events` через CLI `scripts/harness-db.py event --kind fx-refresh --task harness-dashboard/proxy-budgets --payload-json <JSON>`; при отказе ЦБ — та же строка с `payload.error`, конфиг не трогается.
- Принимает `--config <path>` и `--state <path>`, чтобы тест не трогал живой `~/.config/opencode/scripts/litellm.config.yaml` (N6).
- **Сам себя не запускает.** Триггер — в `harness-watchdog.ps1` (см. ниже): сторож вызывается раз в 10 минут и запускает скрипт, когда `now - lastRunAt >= 24h`.

### `scripts/litellm-run.ps1` — прокси как процесс

```
start   # litellm --config <litellm.config.yaml> --port 4000, stdout+stderr -> state/litellm.log
stop    # закрывает процесс по pid из state/litellm.pid
status  # {"port":4000,"pid":<pid>,"healthy":true|false,"config":"<путь>"}, код 1 если не healthy
```

- Ключи **провайдеров** (`LITELLM_DEEP_KEY`, `LITELLM_FLASH_KEY`, `LITELLM_BOTS_KEY`) загружаются в окружение процесса из файлов провайдера — `~/.config/opencode/secrets/plusvibe.key` и `secrets/deepseek.key` — **до** старта, поэтому конфиг читает их как `os.environ/...` и не содержит секретов.
- Виртуальные ключи полос (`secrets/litellm-<lane>.key`) — это ключи **клиента**: их читает `opencode.jsonc` (`{file:...}`), в окружение прокси они не попадают. Подмена одного другим отправляет виртуальный ключ в апстрим и роняет каждый платный вызов (замерено 01.12.2026; Requirement 5.4, задача 8).
- `state/litellm.log` пишет только этот скрипт: LiteLLM свой файл не создаёт, а критерий 1 измеряется именно по нему.
- `healthy` проверяется запросом `GET http://127.0.0.1:4000/health/liveliness` (код 200), без обращения к модели.

### `orca-orch.ps1 route` — единственная точка подмены модели

```
orca-orch.ps1 route -Model plusvibe/claude-opus-5.5
# -> {"in":"plusvibe/claude-opus-5.5","out":"litellm-deep/claude-opus-5.5","lane":"pv-deep","routing":"proxy"}
```

- Режим читается из `modelRouting.paid` в `C:\Users\alex4\.config\opencode\opencode.jsonc`; переменная `ORCA_ORCH_MODEL_ROUTING` его перекрывает (только для теста и ручного отказа). Значение по умолчанию — `"proxy"`.
- Таблица полос одна на оба механизма: `claude-opus-*` и `claude-sonnet-*` → `litellm-deep`/`pv-deep`, `deepseek-v4.1-flash*` → `litellm-flash`/`pv-flash`, `deepseek-flash` → `litellm-bots`/`bots`. Она же — источник строк `model`/`*_model` в `opencode.jsonc`, поэтому две таблицы разойтись не могут, и это проверяет `tests/test_routing.py`.
- Функция применяется в трёх местах, названных в Requirement 1.1: `Set-WorktreeModel` (конфиг worktree), путь `-Launcher worker` и `--model` терминального лаунчера. `opencode`-только: Kiro-модели (`claude-sonnet-4.5` и прочие Kiro-идентификаторы) в PlusVibe не ходят и маршрутом не трогаются.
- `Assert-PlusVibeBudget` (`orca-orch.ps1:2033`) срабатывает только на `plusvibe/*`, поэтому на маршруте через прокси вторая линия по счётчику перестаёт действовать — и это правильно: на маршруте деньги стережёт прокси. На `"direct"` guard работает как раньше. И он проверяет **id, которым будет сделан вызов**: в `Invoke-Spec` пустой или беспрефиксный `-Model` получает `plusvibe/` уже после проверки, поэтому там guard переносится на резолвленный `$modelId` (Requirement 3.9, задача 9).
- Провайдеры `plusvibe` и `deepseek` в `opencode.jsonc` **остаются объявленными и без ссылок**: их удаление сделало бы откат невозможным без правки конфига под нагрузкой.

### `scripts/harness-watchdog.ps1` — сторож диспатчей

В скрипт добавляются параметры и две вещи.

```powershell
param(
  [switch]$DryRun, [switch]$FxRun,
  [int]$IdleMinutes = 15, [int]$CooldownMinutes = 30,
  [string]$StatePath, [string]$CfgPath, [string]$DbPath, [string]$DispatchRoot,
  [string]$FxStatePath, [string]$LogPath, [string]$Now
)
# Значения по умолчанию — прежние пути ($env:USERPROFILE\.config\opencode\state\...),
# поэтому живой вызов автоматизации не меняется, а тест подкладывает свои.

function Test-DispatchOverBudget($Dispatch, $Sessions, $Now)   # -> @{ over; reason; threshold }
# reason: "minutes" | "turns" | "tokens"
# threshold: 40 | 60 | 5000000 | 25 (local)
# $Sessions: строки таблицы sessions по dispatch_id (turns, tokens_in, tokens_out, cache_read, cache_write)

function Stop-Dispatch($Dispatch, $TaskKey, $Reason, $Threshold)
# 1. убивает процесс по лаунчеру:
#    launcher=terminal -> orca terminal close --terminal <handle>; затем маркер exit-<id>.txt = 137
#    launcher=worker   -> orca orchestration worker-stop --dispatch <orcaDispatchId>
#    отказ Orca -> payload.killError, шаги 2-4 всё равно выполняются
# 2. scripts/harness-db.py event --kind killed --task $TaskKey --payload-json '{"reason":..,"threshold":..,"dispatch":..}'
# 3. scripts/harness-db.py dispatch --id $Dispatch.id --task $TaskKey --status timeout --finished-at <ISO>
# 4. orca-orch.ps1 timeout -Task $TaskKey -Dispatch $Dispatch.id     # НЕ запись orca-orch.json напрямую

function Invoke-FxRefresh($Now)
# если нет fx-config.json или (now - lastRunAt) >= 24h -> py -3 <repo>/scripts/fx-config.py
# вызывается раз за прогон сторожа, ПОСЛЕ reconcile, ДО разбора диспатчей
# под -DryRun только печатает {"fx":"refresh"|"fresh",...} и НИЧЕГО не запускает
```

**Почему `orca-orch.ps1 timeout`, а не запись файла.** `orca-orch.json` пишет только `orca-orch.ps1`: `Save-State` (`orca-orch.ps1:1024`) под `Enter-StateLock` (`:1043`), и `Update-State` (`:1054`) — единственный безопасный способ поменять поле диспатча. Сторож, который открыл бы тот же файл сам, состязался бы с любым параллельным вызовом `orca-orch` (`start`, `close`, `reconcile`) и мог бы потерять целый апдейт состояния на 19 МБ. Поэтому подкоманда `timeout -Task <key> -Dispatch <id>` получает диспатч, ставит ему `status = "timeout"` и `finishedAt`, пишет под замком и печатает изменённую запись.

**Почему маркер `137`.** У терминального диспатча есть поле `exitFile` (`orca-orch.ps1:2409`), и `Get-DispatchLive` (`:2435`) считает воркер живым, пока маркера нет. Закрытие терминала Orca само маркер не пишет (его пишет только runner, `:2385`), поэтому сторож пишет `137` (SIGKILL) — это и есть доказательство «здесь закончилось не само».

Пороги: `40 минут`, `60 ходов`, `5 000 000 токенов` — первый из; локальный кодер (`runtime = "local"`) — `25 минут`.

Тестируется через `-DryRun`: в этом режиме скрипт не убивает процессы, не вызывает Orca, не пишет БД и не пишет живой журнал (лот уходит в `-LogPath`, если он задан), а печатает JSON-решение `{"dispatch": id, "task": key, "reason": ..., "threshold": ..., "action": "would-kill"}` на каждый диспатч и строку `{"fx": "refresh"|"fresh", ...}` по пересчёту. `-Now <ISO>` подменяет время во всех сравнениях, `-StatePath`/`-CfgPath`/`-DbPath`/`-DispatchRoot`/`-FxStatePath` — подкладывают состояние. Запуск `fx-config.py` под `-DryRun` не происходит никогда: для него есть отдельный переключатель `-FxRun`, и тест гоняет сам скрипт отдельно с подложенными путями. Это единственный способ прогнать PowerShell-сторож из Python-теста без живого диспатча.

Режим `-FxRun` — тоже только `Invoke-FxRefresh` и выход: он не разбирает диспатчи и не может по ошибке убить воркера.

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
| `payload` | `{"date": "YYYY-MM-DD", "rate": <число>, "effectiveRate": <число>}` либо `{"date": ..., "error": "<текст>"}` (не чаще раза в час, Requirement 2.7) при отказе ЦБ; `warnings` перечисляет модели без своих строк в ленте |

**Терминальный статус диспатча** — `timeout`, оба хранилища: `dispatches.status` (журнал) и `status` в `orca-orch.json` (пишется подкомандой `orca-orch.ps1 timeout`, не сторожем). `reconcile` может записать `crashed` (воркер успел оставить exit-маркер) — оба значения терминальны и отличны от `running`. Читатели терминальных статусов, которые обязаны знать `timeout`: `$DoneStatuses` сторожа (`harness-watchdog.ps1:30`), списки статусов `harness/journal_writer` и серверный API борда (`web/`).

Изменения схемы БД нет: используется существующая таблица `events`. Это снимает риск миграций — вид события не валидируется схемой жёстко.

**Конфиг прокси** — единственное новое место хранения денег. Поля цен и `max_budget` — числа (USD), обновляются `fx-config.py`.

## Error Handling

| Отказ | Поведение |
|---|---|
| Прокси вернул `429` по бюджету полосы | Запрос не уходит провайдеру; OpenCode видит ошибку; строка в журнале прокси с полосой/моделью/превышением. |
| Прокси лежит | Работа идёт прямым провайдером: `modelRouting.paid = "direct"` (рукой или `ORCA_ORCH_MODEL_ROUTING=direct`), `orca-orch.ps1 route` не меняет модель, `plusvibe-daily-cap` остаётся второй линией. Проверяется `tests/test_routing.py`, а не разделом README. |
| API ЦБ недоступен | `fx-config.py` сохраняет прежний курс, пишет событие `fx-refresh` с `payload.error` не чаще раза в час, конфиг не портится, `lastRunAt` не двигается — сторож повторит через 10 минут. |
| Модель без строк в ленте `/v1/usage` | Берётся прежняя рублёвая цена из `fx-config.json`, `payload.warnings` называет модель; цена `0` в конфиг не пишется никогда. |
| Цена модели в USD не пересчитана | Запрос всё равно идёт; бюджет считается по последнему известному курсу — расхождение покрывает запас +3 % **в цене**. |
| Сторож убил диспатч | Событие `killed` в `events`; `status = timeout` в журнале и в состоянии; при отказе Orca — `payload.killError`; кондуктор решает перевыпуск/разбор. |
| Сторож не может прочитать ходы/токены | Порог ходов/токенов пропускается, остаётся таймаут — сторож деградирует к 40 мин, а не падает. |
| Полоса закрылась навсегда после первых 120 ₽ | Дефект конфига: нет `budget_duration: "1d"`. Ловится приёмкой задачи 1 (конфиг без периода не принимается). |

## Testing Strategy

- T3: платный путь. Тесты механики обязательны там, где есть граница.
- `fx-config.py`: юнит на `convert_price` (запас 1.03 присутствует) и `convert_budget` (запаса **нет**, нет и `1e6`) — это и есть проверка B2; юнит на поведение при недоступном ЦБ (не пишет нули, `lastRunAt` не двигается, событие с `payload.error` не чаще раза в час); юнит на модель без строк в ленте (берётся прежняя цена из отметки). Конфиг и отметка передаются параметрами `--config`/`--state`.
- Сторож: `harness-watchdog.ps1 -DryRun -StatePath <tmp> -DbPath <tmp> -FxStatePath <tmp> -Now <ISO>` на границах `40 / 60 / 5000000` и `25`; прогон даёт JSON-решение по каждому порогу и молчание ниже порога; на несуществующем `-DbPath` деградирует до минут; `-DryRun` не запускает `fx-config.py` и не пишет живой лог. Тест — `tests/test_watchdog_thresholds.py`, вызывает PowerShell через `subprocess.run(['powershell','-NoProfile','-File',<path>,'-DryRun', ...])` и разбирает stdout как JSON.
- Маршрут: `tests/test_routing.py` гоняет `orca-orch.ps1 route -Model <id>` без сети на обоих значениях `modelRouting.paid` и сверяет пару «модель → полоса» с таблицей Requirement 4. Это измерение критерия 5.
- Статусы: `tests/test_terminal_statuses.py` требует `timeout` в `$DoneStatuses` сторожа и в множестве терминальных статусов борда.
- Журнал: `append_event` пишет `killed` и `fx-refresh` с валидным JSON-`payload` и читается обратно из `events`.
- Провайдеры: тест разбирает `opencode.jsonc` через `config-check.js` (код 0) и проверяет, что в нём нет `plusvibe/*`/`deepseek/*` строк в `model`/`*_model`, а `modelRouting.paid` присутствует.
- Негативный: запрос сверх бюджета полосы → `429` (проверка на тестовой полосе либо на моках, без сжигания реального бюджета).
