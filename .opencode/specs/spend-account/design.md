# Design: spend-account

## Принцип

Одна единица на экране — рубль. В рубли попадает только то, у чего есть
доказуемая цена: рублёвый счёт провайдера, сконвертированный по курсу даты
долларовый счёт, оценка кредитов по ставке Kiro и доля подписки. Всё, что
доказать нельзя, не попадает в сумму и называется отдельно.

Второй принцип — **валюта по роли, а не по строке**. В ledger деньги уже
разложены: `costWorkRub`, `costGateRoutineRub`, `costGateDeepRub`. Гейты идут
через PlusVibe и лежат в рублях независимо от того, на какой модели шла работа.
Поэтому строка с работой на `deepseek/…` — это доллары в `costWorkRub` и рубли в
гейтовых частях, и никакого двойного счёта в `summary.cost.totalRub` нет:
на Kiro-строке `costWorkRub = 0`, кредиты — это работа, а `costRub` — рублёвые гейты.

## Источники и валюта

| Источник | Артефакт | Валюта | Как в рубли |
|---|---|---|---|
| PlusVibe, работа и сессии | ledger `costWorkRub`, overhead `kind=session` | RUB | как есть |
| PlusVibe, счёт провайдера | overhead `kind=residual` | RUB | `providerTotalRub` вместо рублёвых строк PlusVibe за день |
| Гейты | ledger `costGateRoutineRub` / `costGateDeepRub` | RUB | как есть |
| RouterAI (задачи, аудио) | ledger `costWorkRub`, overhead `kind=session` | RUB | как есть |
| DeepSeek напрямую (работа) | ledger `costWorkRub`, overhead `kind=session` | USD | × `rubPerUsd` на дату |
| Kiro (работа) | overhead `kind=kiro` + ledger `credits` | кредиты | × `rate_at(дата)` |
| Codex | файл тарифов, `subscriptions` | USD/мес | `usd × fx / дней_в_месяце` |
| Пустой/неизвестный провайдер | ledger / overhead | `null` | не входит, перечисляется |

Модель Kiro в `model` распознаётся по отсутствию префикса провайдера: `claude-*`,
`deepseek-3.2`, `glm-*`, `qwen3-*`, `minimax-*` — имена моделей Kiro, у них нет
`provider/`. Строка с составной моделью (`claude-opus-5.5,deepseek/…`) делится по
запятой: для валюты работы берётся первая часть **с** префиксом провайдера.

## Контракт `/api/state`

### `summary.spend`

```json
{
  "days": [
    {
      "date": "2026-11-18",
      "rub": 297.3997,
      "usdRub": 12.4,
      "creditsRub": 172.1,
      "subscriptionsRub": 53.5,
      "totalRub": 535.4,
      "measured": true,
      "estimated": true,
      "basis": "provider",
      "unpricedRows": 3,
      "parts": {
        "rub": 297.3997,
        "usd": 12.4,
        "credits": 172.1,
        "subscriptions": [{ "id": "codex", "usd": 20, "rub": 53.5 }]
      }
    }
  ],
  "range": { "from": "2026-11-06", "to": "2026-11-19", "days": 14,
             "measuredDays": 12, "estimatedDays": 11, "unpricedDays": 2 },
  "totalRub": 0.0,
  "estimated": true,
  "unpricedCurrency": { "rows": 0, "rubIfKnown": null },
  "warnings": ["subscriptions-not-declared", "gate-currency-defaulted:0", "currency-unknown:0 rows"]
}
```

`rubIfKnown` и все числа в примере — форма контракта, не данные; реальные значения
печатает воркер в отчёте.

Правила:

- `rub` — строки и части с валютой RUB (работа + гейты + рублёвые сессии). Если за
  день есть `residual.providerTotalRub`, его значение **заменяет** рублёвые строки
  **только PlusVibe** за этот день; RouterAI и прочие рублёвые провайдеры
  добавляются независимо. `basis = "provider"` в этом случае, иначе `"rows"`.
- `usdRub` — суммы с валютой USD, умноженные на курс даты.
- `creditsRub` — по `max(kiro-строки дня, ledger-кредиты дня)` и `rate_at`.
- `subscriptionsRub` — сумма долей подписок дня.
- `rub` = `null`, если за день нет ни одной рублёвой строки; `creditsRub` = `null`,
  если кредитов нет; `subscriptionsRub` = `null`, если подписок нет.
- `totalRub` = сумма известных частей (`rub`, `usdRub`, `creditsRub`,
  `subscriptionsRub`), `null`, только если известных частей нет вообще.
- `measured` = `true` тогда и только тогда, когда известна хотя бы одна из частей
  `rub`, `usdRub`, `creditsRub`. День, где есть только доля подписки, измеренным
  не считается: подписка — это фон, а не работа.
- `estimated` = `true`, если `usdRub`, `creditsRub` или `subscriptionsRub` не `null`.
- `unpricedCurrency.rubIfKnown` всегда `null`: если бы мы знали сумму, она была бы
  в рублях. Поле существует, чтобы UI не пытался его вывести.

### `summary.activity`

```json
{
  "days": [
    { "date": "2026-11-18", "dispatches": 5, "merged": 3, "sessions": 41,
      "requests": 5170, "gates": 9, "fixRounds": 2, "credits": 104.8,
      "spendRub": 535.4, "topRepos": ["harness-dashboard", "cinderhold"] }
  ],
  "range": { "from": "2026-11-06", "to": "2026-11-19", "days": 14,
             "maxActions": 61, "maxSpendRub": 742.2 }
}
```

`requests` — сумма `requests` у сессий дня; если у дня нет сессий — `null`, а не 0.
`spendRub` дня = `spend.days[i].totalRub` только при `measured = true`, иначе `null`.

## Окно

Окно — те же даты, что у `summary.days`: UTC-сутки, заканчивающиеся
`max(сегодня, дата последней строки)`; длина и первая дата берутся из того же
расчёта, что строит `summary.days`. `spend.days`, `activity.days` и `summary.days`
имеют одинаковый набор дат; календарь дополняет их пустыми клетками до полных
недель. Второго определения окна в коде не появляется.

## Сервер: функции

- `currency_for_provider(provider)` → `"RUB" | "USD" | None`.
- `is_kiro_model(name)` → `True`, если у имени нет `provider/`.
- `currency_for_work(model)` → `"RUB" | "USD" | None` (первая часть с префиксом).
- `rub_from_usd(amount, day, pricing)` → `amount * rubPerUsd(day)` или `None`.
- `subscriptions_for_day(day, pricing)` → `[{id, usd, rub}]` (`calendar.monthrange`).
- `spend_components(rows, overhead, pricing, valuation_ok)` → дневные части.
- `build_spend(...)` → `summary.spend`; `build_activity(rows, overhead, spend, window)`
  → `summary.activity`.
- Пересчёт курса и ставки — существующие `rate_at`/`rate_selection`. `build_spend`
  вызывается после `build_valuation` (нужен `valuationStatus`) и после
  `build_overhead` (нужны residual-строки).

### Приоритет residual

```python
provider_day = {r["at"]: r["providerTotalRub"] for r in overhead
                if r["kind"] == "residual" and r.get("providerTotalRub") is not None}
```

Rublи PlusVibe за день: `provider_day[date]`, если дата есть; иначе сумма
рублёвых строк PlusVibe. К результату прибавляются рублёвые строки остальных
провайдеров (RouterAI). Резидуал никогда не прибавляется к строкам PlusVibe.

Когда `valuationStatus != ok`, курса нет: `usdRub`, `creditsRub` и
`subscriptionsRub` равны `null`, и день показывает только измеренные рубли.

### Свойства для selftest

1. `sum(days[].totalRub, где не null) == spend.totalRub` (допуск 0.01).
2. День без строк и без подписки → `totalRub is null`, `measured false`.
3. День: residual `providerTotalRub = 100`, рублёвые строки PlusVibe на 300,
   RouterAI на 50 → `rub == 150`, `basis == "provider"`.
4. Строка `runtime=kiro, costWorkRub=0, costGateRoutineRub=3.52, credits=7.258` →
   `rub == 3.52`, `creditsRub` учитывает 7.258 один раз, в `rub` кредитов нет.
5. Строка работы USD 1.00 при `rubPerUsd = 82.2281` → `usdRub == 82.2281`,
   `estimated true`, `measured true`.
6. Подписка `$20` в ноябре (30 дней) → в день `20 * fx / 30`, за 30 дней —
   `20 * fx`; день только с подпиской → `measured false`.
7. Строка с `currency = null` → не в сумме, `unpricedCurrency.rows` растёт на 1.
8. `valuationStatus != ok` → `creditsRub`, `usdRub`, `subscriptionsRub` равны
   `null`, `estimated false`, `totalRub` — только измеренные рубли.
9. `cost.totalRub`, `overhead.sessionRub`, `projects[].costRub` до и после
   `build_spend` совпадают (снимок тех же входов).
10. `spend.days`, `activity.days`, `summary.days` — одинаковый список дат.

## Продюсер (`harness-ledger.ps1`, вне git)

В репозиторий кладётся снимок изменённого фрагмента
`.opencode/specs/spend-account/producer-snippet.ps1`: гейт читает его как артефакт,
потому что сам продюсер живёт в `~/.config/opencode/scripts`.

Изменение одно: при записи строки сессии добавить `currency` по таблице
провайдеров. Существующие поля и порядок строк не меняются, `costRub` остаётся
«как записано провайдером», признак валюты едет рядом.

Обратная совместимость: если поля `currency` в строке нет, сервер выводит валюту
из имени провайдера (таблица выше). Отсутствие поля — это не «неизвестно»,
а «продюсер старый»; `null` получают только строки, у которых и провайдера нет.

## UI

После `frontend-build` клиент живёт в `src/`.

| Модуль | Содержимое |
|---|---|
| `src/charts/spend.js` | `renderSpendChart()` — составные столбики по дням |
| `src/charts/cursor.js` | общий курсор: `registerCursor(name, fn)`, `setCursorDay(date)`, `getCursorDay()` |
| `src/views/heatmap.js` | `renderHeatmap()`, `heatSteps(values)`, `activityTipHtml(day)` |

`src/charts/efficiency.js` перестаёт строить свою ось: даты приходят из
`summary.spend.days`, линия рвётся на днях без `eff` (отрезки, а не линия через
пропуск).

Шкала календаря: значения `> 0` сортируются, границы ступеней — по квантилям
(20/40/60/80%), цвет — пять ступеней существующей палитры `--tone-*`; пустая
клетка — только рамка, ноль и пусто различимы.

`state.selectedDay` (`YYYY-MM-DD` или `null`) хранится в памяти, не в
`localStorage`; метрика календаря (`spend` | `actions`) — в `localStorage` ключом
`harness.heat`.

## Резка на волны

1. **Продюсер + тарифы** — `currency` в строках, `subscriptions` в примере файла,
   снимок фрагмента. Зависимостей нет.
2. **Сервер** — `build_spend`, `build_activity`, десять свойств selftest, README.
   Зависит от 1 и от мержа `frontend-build` волны 1 (`serve.py`, `README.md`).
3. **График трат** — `charts/spend.js`, `charts/cursor.js`, переделка оси
   эффективности. Зависит от 2 и от завершения `frontend-build`.
4. **Календарь** — `views/heatmap.js`, подсказка, переключатель метрики. Зависит от 3.
