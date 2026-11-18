# Design

## Overview

Оценка считается **на сервере при чтении**: `harness-credits-pricing.json` — новый источник, а кредиты уже есть в ledger-строках и в overhead-строках `kind=kiro`. Продюсер не меняется, история не переписывается: ставка выбирается по дате самой строки, поэтому добавление нового тарифа сдвигает только строки после его `validFrom`.

Измеренные рубли кредиты не содержат: Kiro не проходит через биллинг OpenCode, `Price-Dispatches` возвращает `null` для `runtime != opencode`. Поэтому «измерено + оценка» не двоит счёт по построению.

## Architecture

```
~/.config/opencode/state/harness-credits-pricing.json     новый источник (owner-authored)
E:\my-projects\harness-dashboard\
  harness-credits-pricing.example.json                   шаблон с тремя пакетами
  serve.py      load_pricing, rate_at, build_valuation, build_summary, selftest
  app.js        строка оценки на Money и Overview, подсказка со ставкой и курсом, i18n
  index.html    место под строку оценки
  styles.css    .estimate (приглушённый стиль)
  README.md     контракт файла цен, формула, правило двух чисел
  tests/fixtures/credits/credits.pricing.sample.json     валидная фикстура
  tests/fixtures/credits/credits.pricing.invalid.json    невалидная (ожидаемый отказ)
```

Поток: ledger `credits` + overhead `kind=kiro` → `build_valuation(rows, pricing)` → `summary.credits.valuation` → UI.

## Components and Interfaces

### Файл цен

```json
{
  "currency": "USD",
  "tiers": [
    { "id": "sub-1000", "credits": 1000, "usd": 20,  "validFrom": "2026-10-01" },
    { "id": "sub-2000", "credits": 2000, "usd": 40,  "validFrom": "2026-10-01" },
    { "id": "sub-5000", "credits": 5000, "usd": 100, "validFrom": "2026-10-01" }
  ],
  "overage": null,
  "fx": [ { "rubPerUsd": 92.5, "validFrom": "2026-10-01" } ]
}
```

Правила валидации и выбора:

- `usdPerCredit = usd / credits`; поле `usdPerCredit` внутри tier — ошибка, чтобы не было двух источников истины.
- Несколько tier с одной датой допустимы, если их `usd/credits` равны (три пакета владельца: ровно 0.02). Разные ставки на одну дату — ошибка `invalid:tiers.validFrom`.
- `rateRef` называет лексикографически первый `id` среди пакетов с этой датой: `tier:sub-1000@2026-10-01/fx@2026-10-01`.
- Для `fx` дубль `validFrom` — всегда ошибка.
- Выбор: последняя запись с `validFrom <= D` отдельно для ставки и для курса.
- `validFrom` должен быть не позже самой ранней строки истории, иначе покрытие 0% — шаблон об этом предупреждает.

### Сервер (serve.py)

```python
PRICING_REQUIRED = ("tiers", "fx")

def load_pricing(cache, path, strict=False) -> tuple[dict | None, list[str]]
def rate_at(pricing, day) -> tuple[float | None, str | None]     # (rubPerCredit, rateRef)
def build_valuation(credit_rows, pricing) -> dict | None
def build_summary(..., pricing, ...) -> dict                     # summary.credits.valuation + valuationStatus
```

Контракт `summary.credits.valuation`:

```python
{
  "estimatedRub": float | None,      # null iff estimatedCredits == 0
  "credits": float,
  "estimatedCredits": float,
  "estimatedRows": int,
  "rows": int,
  "coveragePct": float | None,       # 100 * estimatedCredits / credits, null при credits == 0
  "rateRefs": [{"rateRef", "credits", "rub", "estimateConfidence": "estimate"}],
  "unpricedCredits": float,
  "unpriced": [{"date", "source", "credits", "unpricedReason"}],
  "estimateConfidence": "estimate",
  "periodStart": "YYYY-MM-DD" | None,   # границы ВСЕХ учтённых строк
  "periodEnd": "YYYY-MM-DD" | None,
  "warnings": [str]
}
```

`summary.credits.valuationStatus` — `ok | missing | invalid`; при `missing`/`invalid` `valuation = null`, а код ошибки идёт в верхнеуровневый `warnings` (`credits-pricing-invalid:<field>`); у `missing` предупреждения нет — статус и путь в UI достаточно.

Источник строк: `ledger[].credits` (только это поле, не `creditsWork + creditsGate`) и `overhead` строки `kind=kiro`. Дата строки — UTC-день из `createdAt` / `at`; нераспознанная — `unpricedReason = "no-date"`.

`estimatedRub` суммируется из неокруглённых произведений; округление до копеек — на отдаче.

### Per-row estimate (serve.py)

`build_valuation` дополнительно возвращает `rowEstimates[]` — по элементу на строку ledger с кредитами:
`{key, date, credits, rub, rateRef, estimateConfidence, reason}`. `key` — `key` строки ledger; дубликат
`key` недопустим (последняя строка побеждает, как в остальных источниках). Дата — тот же UTC-день
(`createdAt`), нормализованный тем же кодом, что и для агрегата; строка с `no-date` не входит ни в
агрегат, ни в `rowEstimates[]` как оценённая. `rub` округляется до копеек при отдаче, но
`|Σ rowEstimates[].rub − estimatedRub| ≤ 0.005 × n` (агрегат считается из неокруглённых значений).
Overhead-строки в `rowEstimates[]` не входят: агрегат берёт `kind=kiro`, и набор строк у них общий с
ledger-строками по кредитам.

### UI (app.js)

Владелец утвердил одну карточку-итог вместо отдельных денежных карточек (18.11.2026), поэтому
оценка живёт внутри неё, а не отдельной строкой.

| Место | Что появляется |
|---|---|
| Money и Overview — hero-карточка `Всего потрачено` | значение = счёт задач (ledger) + траты без привязки к задачам; под ним строки разбивки: «задачи {value} · цена у {priced} из {rows} строк», «не привязано к задачам {value} · {share} общего счёта · сессии {priced}/{measured}» |
| та же карточка — объединённая сумма | «≈ {измерено + оценка} ₽» с подсказкой «измерено {X} ₽ · Kiro ≈ {Y} ₽ ({credits} кр., {rateRef})» |
| та же карточка — строка оценки | «Kiro ≈ {estimatedRub} · оценка · {estimatedCredits}/{credits} кредитов · {estimatedRows}/{rows} строк»; появляется только когда оценка есть, никогда не входит в значение hero |
| роль-карточки (worker / routine / deep) | под подписью «счёт задач по ролям», источник — тот же `cost.totalRub`, что и в hero |
| `<details>` в hero | объяснение трат без привязки, область оценки (диспатчи + Kiro вне задач), ставка и курс с датами из `rateRefs[]`, причины неизмеренных кредитов |
| `missing` / `invalid` | видимая строка «файл тарифов не найден: <path>», для `invalid` — плюс поле из `credits-pricing-invalid:<field>` |

Формулы и состояния (обязательны к соблюдению):

- `hero.value = summary.cost.totalRub + summary.overhead.totalRub`, обе части — только если измерены;
  null-часть не превращается в 0, а называется в строке `heroMissing`.
- строка задач: `{summary.cost.totalRub} · цена у {summary.overhead.taskPricedRows} из {summary.overhead.taskRows} строк`.
- строка «не привязано»: `{summary.overhead.totalRub} · {share} · сессии {pricedSessions}/{sessions - coveredSessions}`,
  где `share` считается в UI как `100 * overhead.totalRub / hero.value` и рисуется прочерком при `hero.value <= 0`.
  Серверное `shareOfBillPct` остаётся в контракте для API, но в UI не используется: оно посчитано по периоду
  диспатчей, а hero — по ledger, и на экране два числа не должны противоречить друг другу.
- строка оценки показывается всегда, когда `valuationStatus != ok` ИЛИ `valuation.credits > 0`; при
  `estimatedRub = null` она читается как «не оценено · 0/{credits} кредитов · 0/{rows} строк · причины».
- на самой строке стоит короткая подпись области оценки; полная версия и ставка с курсом — в `<details>`,
  а ставка и курс дополнительно в `title` строки (hover), из `rateRefs[]`, без пересчёта.
- путь к файлу берётся из `sources.pricing`, не из константы.

Правила: hero складывает только измеренное и никогда не складывает оценку; единицы измерения рисуются
как часть числа (`.kpi-value small` ≈ 0.55em), а не мелким шрифтом.

## Data Models

Ничего не пишется. Файл цен читается, оценки живут в ответе `/api/state`. Схема ledger и overhead не меняется.

## Correctness Properties

### Property 1: Оценка не касается измеренного

Для любого файла цен значения `ledger[].costRub`, `summary.cost.*` (включая `totalRub`, `billTotalRub`, `shareOfBillPct`, `perMergedRub`) и `summary.overhead.totalRub` остаются теми же.

**Validates: Requirements 2.1, 2.5**

### Property 2: Ставка выбирается по дате строки

Для строки с датой D применяется последняя запись с `validFrom <= D` отдельно для ставки и для курса; добавление тарифа с `validFrom = D'` меняет `rateRef`/`rubEstimate` только строк с датой ≥ D', строки раньше остаются теми же до копейки.

**Validates: Requirements 1.6, 2.4**

### Property 3: Покрытие честное

`estimatedCredits` = сумма кредитов строк с непустым `rubEstimate`; `coveragePct = 100 * estimatedCredits / credits`, `null` при нуле кредитов; `estimatedRub is None` тогда и только тогда, когда `estimatedCredits == 0`; строки без периода попадают в `unpriced[]`, но не в сумму.

**Validates: Requirements 1.7, 2.3, 2.5**

### Property 4: Оценка нигде не выдаётся за факт

`valuation.estimateConfidence` и каждый `rateRefs[].estimateConfidence` равны `"estimate"`; ни одно поле с оценкой не называется `costRub`/`totalRub`; `estimatedRub` не встречается внутри `summary.cost`.

**Validates: Requirements 2.2, 3.2, 3.3**

### Property 5: Нет цен — нет оценки

Отсутствующий файл даёт `valuationStatus = "missing"`, невалидный — `"invalid"`, оба с `valuation = null` и своим кодом в `warnings`; ни в одном случае не появляется `0 ₽` и не подставляется ставка по умолчанию.

**Validates: Requirements 1.5, 3.4, 4.3, 4.4**

## Error Handling

| Отказ | Поведение |
|---|---|
| Файла нет | `valuationStatus = "missing"`, `valuation = null`, без warning; `--selftest` печатает empty state и зелёный |
| Невалидный живой файл | `valuationStatus = "invalid"`, `--selftest` exit 1 с именем поля |
| Невалидная фикстура | проверяется как ожидаемый отказ: selftest проходит, если ошибка названа тем полем, которое сломано |
| Дата строки раньше первой записи | `rubEstimate = null`, `unpricedReason = "no-pricing-period"`, запись в `unpriced[]` |
| У строки нет кредитов | `creditsEstimate.rub = null`, `reason = "no-credits"`, строка не входит в `rowEstimates[]` как оценённая |
| Строка без даты | `rubEstimate = null`, `unpricedReason = "no-date"` |
| `credits = 0` в строке | строка не попадает ни в `credits`, ни в покрытие |
| Файл меняется во время чтения | кэш по `(mtime_ns, size)`, как у остальных источников |

## Testing Strategy

`Mode: stabilize`, `_Tests: mvp`: проверки в серверной задаче — `--selftest` плюс две фикстуры и синтетические кредитные строки.

- `credits.pricing.sample.json` — валидная: три пакета с общей датой, два курса с разными датами.
- `credits.pricing.invalid.json` — невалидная по одному ожидаемому полю (например, `fx` без `validFrom`); selftest обязан вернуть именно это поле.
- Синтетические строки (в коде selftest, не в файле цен): до первого периода, между периодами, после второго курса, без даты. Строка «между периодами» обязана дать ровно `tier:sub-1000@2026-10-01/fx@<более поздняя дата>` — ставка и курс выбираются независимо.
- Дубль `validFrom` в `fx` проверяется невалидной фикстурой; дубль в `tiers` с равной ставкой проверяется валидной фикстурой (три пакета). Они проверяют свойства 2 и 3, включая «до/после добавления тарифа с более поздней датой».
- `--credits-pricing <path>` — параметр для прогона оценки по фикстуре, чтобы живой файл владельца не требовался.
- Свойство 1 проверяется сравнением снимка `summary.cost` и `summary.overhead.totalRub` до и после подстановки фикстуры.
