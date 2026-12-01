# Design

## Overview

Две независимые части, обе меняют путь платного вызова.

1. **Прокси-бюджеты.** LiteLLM становится единственной точкой денег: три полосы (`pv-deep`, `pv-flash`, `bots`), у каждой свой ключ и дневной бюджет, проверяемый на каждом запросе. Цены моделей PlusVibe живут в конфиге прокси в USD и пересчитываются из рублей скриптом `scripts/fx-config.py` раз в день по курсу ЦБ с запасом +3 %. Переполнение бюджета — `429`, а не тихий проход.
2. **Сторож диспатчей.** `opencode-go` прокси не видит, поэтому её защищает отдельный watchdog, который убивает диспатч по первому сработавшему порогу (40 мин / 60 ходов / 5 М токенов; локальный кодер — 25 мин) и пишет событие `killed` в журнал `harness-dashboard`.

Части связаны только общим журналом: прокси пишет свои строки в собственный журнал LiteLLM, сторож — в `events` нашего журнала. Оба пути независимы, поэтому падение одного не блокирует другой.

## Architecture

```
C:\Users\alex4\.config\opencode\
  scripts\orca-orch.ps1              guard `plusvibe-daily-cap` (вторая линия, не меняется по сути)
  scripts\harness-watchdog.ps1       сторож диспатчей (пороги -> убийство -> событие)
  scripts\fx-config.py               RUB -> USD, курс ЦБ + 3 %, раз в день

E:\my-projects\harness-dashboard\
  harness/journal_writer/            таблица `events`: новый вид `killed`
    tables.py                        append_event("killed", task_key, payload)
  .opencode/specs/proxy-budgets/
    litellm.config.yaml              конфиг полос, бюджетов и USD-цен (артефакт этой спеки)
    producer-watchdog.ps1            копия изменённого блока сторожа для ревью (вне git-репо)
```

Конфиг LiteLLM (`litellm.config.yaml`) и скрипты живут вне git-репозитория harness-dashboard там, где лежат остальные скрипты харнесса (`~/.config/opencode/scripts/`). Копии изменённых блоков для ревью кладутся в папку спеки, как это сделано в `spend-guards` (`producer.ps1`).

## Components and Interfaces

### `litellm.config.yaml` — конфиг прокси

Три провайдера-полосы, каждый со своим `api_key` и `api_base`:

```yaml
model_list:
  - model_name: pv-deep-*
    litellm_params:
      model: openai/claude-sonnet-5.5
      api_base: <plusvibe>
      api_key: os.environ/LITELLM_DEEP_KEY
      input_cost_per_token: 0.00000X     # из fx-config.py, RUB * курс * 1.03
      output_cost_per_token: 0.0000X
  - model_name: pv-flash-*
    litellm_params: { model: openai/deepseek-v4.1-flash-1017, api_key: os.environ/LITELLM_FLASH_KEY, ... }
  - model_name: bots-*
    litellm_params: { model: deepseek/deepseek-flash, api_key: os.environ/LITELLM_BOTS_KEY, ... }

litellm_settings:
  max_budget: ...
budget:
  pv-deep:  { max_budget: <120 ₽ в USD на день> }
  pv-flash: { max_budget: <180 ₽ в USD на день> }
  bots:     { max_budget: <копеечный> }
```

Точная схема ключей LiteLLM (`budget`, `max_budget`, virtual keys) уточняется при реализации по документации установленной версии; важна семантика — дневной бюджет на полосу, проверяемый на каждом запросе.

### `scripts/fx-config.py` — RUB → USD

```
get_cbr_rate() -> float          # курс ЦБ РФ, RUB за 1 USD
load_rub_prices() -> dict         # {model_id: {"in": rub, "out": rub}}
convert(rub, rate, slip=1.03) -> usd_per_token
write_config(path, usd_prices)   # обновляет input_cost_per_token/output_cost_per_token
journal(rate, effective_rate)    # строка в журнал: дата, курс ЦБ, курс * 1.03
```

- Читает рублёвые цены (из того же источника, где сейчас лежат цены PlusVibe) и курс ЦБ.
- `usd_per_token = rub_per_token / rate / 1e6 * 1.03` (рубль за токен → доллар за токен с запасом).
- Пишет конфиг атомарно (temp + rename): `mtime` меняется только при реальном изменении.
- При недоступности сети/API ЦБ — не пишет нули, сохраняет прежний курс, пишет ошибку в журнал.
- Запускается по расписанию раз в день (внешний планировщик; в этой спеке — команда запуска + запись в журнал, триггер задаётся тем же механизмом, что и `harness-watchdog`).

### `scripts/harness-watchdog.ps1` — сторож диспатчей

Дополняется функция убийства по порогу:

```powershell
function Test-DispatchOverBudget($Dispatch, $Now)   # -> @{ over; reason; threshold }
# reason: "minutes" | "turns" | "tokens"
# threshold: "40" | "60" | "5000000" | "25" (local)

function Stop-Dispatch($Dispatch, $Reason, $Threshold)
# 1. убивает процесс/сессию воркера
# 2. append-event -Kind killed -Task $task_key -Payload '{"reason":..,"threshold":..,"dispatch":..}'
# 3. обновляет dispatch: status != running
```

Пороги: `40 минут`, `60 ходов`, `5 000 000 токенов` — первый из; локальный кодер (`local`, llama.cpp) — `25 минут`.

### `harness/journal_writer` — новый вид события

`append_event(conn, kind, task_key, payload)` уже существует (`harness/journal_writer/tables.py`). Новый вид `killed` не требует новой колонки: `events` (`harness/journal_writer/schema.py`, строки 62–66) имеет `kind TEXT NOT NULL, task_key, payload`. Нужна только запись строки с `kind = "killed"` и валидным JSON-`payload`.

## Data Models

**Событие `killed`** (`events`):

| Колонка | Значение |
|---|---|
| `kind` | `"killed"` |
| `task_key` | ключ убитого диспатча |
| `at` | ISO-время убийства |
| `payload` | `{"reason": "minutes"\|"turns"\|"tokens", "threshold": 40\|60\|5000000\|25, "dispatch": "<id>"}` |

Изменения схемы БД нет: используется существующая таблица `events`. Это снимает риск миграций — вид события не валидируется схемой жёстко.

**Конфиг прокси** — единственное новое место хранения денег. Поля цен — числа (USD за токен), обновляются `fx-config.py`.

## Error Handling

| Отказ | Поведение |
|---|---|
| Прокси вернул `429` по бюджету полосы | Запрос не уходит провайдеру; OpenCode видит ошибку; строка в журнале прокси с полосой/моделью/превышением. |
| Прокси лежит | Работа идёт прямым провайдером; `plusvibe-daily-cap` остаётся второй линией (документированный путь). |
| API ЦБ недоступен | `fx-config.py` сохраняет прежний курс, пишет ошибку в журнал, конфиг не портится. |
| Цена модели в USD не пересчитана | Запрос всё равно идёт; бюджет считается по последнему известному курсу — расхождение покрывает запас +3 %. |
| Сторож убил диспатч | Событие `killed` в `events`; `status` не `running`; кондуктор решает перевыпуск/разбор. |
| Сторож не может прочитать ходы/токены | Порог ходов/токенов пропускается, остаётся таймаут — сторож деградирует к 40 мин, а не падает. |

## Testing Strategy

- T3: платный путь. Тесты механики обязательны там, где есть граница.
- `fx-config.py`: юнит на преобразование `rub -> usd_per_token` с запасом 1.03 и на поведение при недоступном ЦБ (не пишет нули).
- Сторож: тест порога (`Test-DispatchOverBudget`) на границах 40/60/5e6 и 25; тест, что убийство пишет `killed` и уводит `status` из `running`.
- Журнал: тест, что `append_event("killed", ...)` пишет валидный `payload` и виден в `events`.
- Негативный: запрос сверх бюджета полосы → `429` (проверка на тестовой полосе либо на моках, без сжигания реального бюджета).
