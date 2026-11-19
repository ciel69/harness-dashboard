# Design: spend-account

## Принцип

Одна единица на экране — рубль. В рубли попадает только то, у чего есть
доказуемая цена: рублёвый счёт провайдера, сконвертированный по курсу даты
долларовый счёт, оценка кредитов по ставке Kiro и доля подписки. Всё, что
доказать нельзя, не попадает в сумму и называется отдельно.

Правило «одна работа — одна оценка»: строка с `runtime = kiro` не даёт рублёвой
базы (её `costRub` — внутренняя единица Kiro), она даёт только кредиты. Это
устраняет двойной счёт, который сегодня есть у Kiro-задач: в
`summary.cost.totalRub` они лежат рублями, а в `summary.credits` — ещё и кредитами.

## Источники и валюта

| Источник | Артефакт | Валюта | Как в рубли |
|---|---|---|---|
| PlusVibe (задачи + сессии) | ledger / overhead `kind=session` | RUB | как есть |
| PlusVibe (счёт провайдера) | overhead `kind=residual` | RUB | `providerTotalRub` приоритетнее строк |
| RouterAI (задачи, аудио) | ledger / overhead | RUB | как есть |
| DeepSeek напрямую | ledger / overhead | USD | × `rubPerUsd` на дату |
| Kiro | overhead `kind=kiro` + ledger `credits` | кредиты | × `rate_at(дата)` |
| Codex | файл тарифов, `subscriptions` | USD/мес | `usd × fx / дней_в_месяце` |
| Пустой/неизвестный провайдер | ledger / overhead | `null` | не входит, перечисляется |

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
      "estimated": true,
      "basis": "provider",
      "unpricedRows": 3,
      "parts": { "subscriptions": [{ "id": "codex", "usd": 20, "rub": 53.5 }] }
    }
  ],
  "range": { "from": "2026-11-06", "to": "2026-11-19", "days": 14,
             "estimatedDays": 12, "unpricedDays": 2 },
  "totalRub": 7412.6,
  "estimated": true,
  "unpricedCurrency": { "rows": 175, "rubIfKnown": null },
  "warnings": ["subscriptions-not-declared", "currency-unknown:175 rows"]
}
```

Правила:

- `rub` — только строки с валютой RUB (задачи и сессии), плюс `providerTotalRub`,
  если он есть за этот день; при `basis = "provider"` строки провайдера за день
  **не** добавляются.
- `usdRub` — строки с валютой USD, уже умноженные на курс даты.
- `creditsRub` — по `max(kiro-строки дня, ledger-кредиты дня)` и `rate_at`.
- `subscriptionsRub` — сумма долей подписок дня.
- `totalRub` = сумма известных частей; `null`, когда известных частей нет.
- `estimated` = `true`, если `usdRub` или `creditsRub` или `subscriptionsRub` не `null`.
- `unpricedCurrency.rubIfKnown` всегда `null`: если бы мы знали, сколько это в
  рублях, они были бы в сумме. Поле существует, чтобы UI не пытался его вывести.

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

`requests` — сумма `requests` у сессий дня, когда поле есть; иначе `null`
(в ledger `requests` нет, поэтому день без сессий даёт `null`, а не 0).

## Сервер: функции

- `currency_for_provider(provider)` → `"RUB" | "USD" | None` (таблица выше).
- `currency_for_model(model, runtime)` → то же для ledger-строк; `runtime == "kiro"`
  всегда `None`.
- `rub_from_usd(amount, day, pricing)` → `amount * rubPerUsd(day)` или `None`.
- `subscriptions_for_day(day, pricing)` → `[{id, usd, rub}]`; месяц берётся по
  `calendar.monthrange`.
- `build_spend(rows, overhead, pricing, window)` → `summary.spend`.
- `build_activity(rows, overhead, spend, window)` → `summary.activity`.
- Пересчёт курса и ставки — существующие `rate_at`/`rate_selection`, второй
  реализации не появляется. `build_spend` вызывается после `build_valuation`
  (нужен `valuationStatus`) и после `build_overhead` (нужны residual-строки).

### Приоритет residual

```python
provider_day = {r["at"]: r["providerTotalRub"] for r in overhead
                if r["kind"] == "residual" and r.get("providerTotalRub") is not None}
```

Если дата есть в `provider_day`, `rub = provider_day[date]` и `basis = "provider"`;
иначе `rub = sum(строки дня с валютой RUB)` и `basis = "rows"`. Резидуал никогда
не прибавляется к строкам.

### Свойства для selftest

1. `sum(days[].totalRub, где не null) == spend.totalRub` (допуск 0.01).
2. День без строк и без подписки → `totalRub is null`.
3. День с residual `providerTotalRub = 100` и строками провайдера на 300 →
   `rub == 100`, `basis == "provider"` (двойного счёта нет).
4. Строка `runtime=kiro, costRub=3.52, credits=7.258` → в `rub` не входит, в
   `creditsRub` входит один раз.
5. Строка USD 1.00 при `rubPerUsd = 82.2281` → `usdRub == 82.2281`, `estimated`.
6. Подписка `$20` в ноябре (30 дней) → `20 * fx / 30` в день, 30 дней дают `$20 * fx`.
7. `currency = null` → не в сумме, `unpricedCurrency.rows` растёт.
8. `valuationStatus != ok` → все `creditsRub` и `totalRub` с кредитами `null`.

## Продюсер (`harness-ledger.ps1`, вне git)

В репозиторий кладётся снимок изменённого фрагмента
`.opencode/specs/spend-account/producer-snippet.ps1` — гейт читает его как
артефакт, потому что сам продюсер живёт в `~/.config/opencode/scripts`.

Изменение одно: при записи строки сессии добавить `currency` по таблице
провайдеров (`plusvibe`/`routerai`/`lmstudio` → `RUB`, `deepseek` → `USD`,
иначе `null`). Существующие поля не меняются, `costRub` остаётся «как записано
провайдером», признак валюты едет рядом.

Если продюсер не обновлён, сервер не падает: отсутствие `currency` трактуется
как `null` **только** для строк без провайдера, а для известных провайдеров
валюта выводится из имени провайдера. Это делает правку продюсера совместимой.

## UI

После `frontend-build` клиент живёт в `src/`.

| Модуль | Содержимое |
|---|---|
| `src/charts/spend.js` | `renderSpendChart()` — составные столбики по дням |
| `src/charts/cursor.js` | общий курсор: `registerCursor(name, fn)`, `setCursorDay(date)`, `getCursorDay()` |
| `src/views/heatmap.js` | `renderHeatmap()`, `heatSteps(values)`, `activityTipHtml(day)` |

`src/charts/efficiency.js` перестаёт строить свою ось: даты приходят из
`summary.spend.days` (одна ось на два графика), линия рвётся на днях без `eff`.

Шкала календаря: значения `> 0` сортируются, границы ступеней — по квантилям
(20/40/60/80%), цвет — пять ступеней существующей палитры `--tone-*`; ноль и
пусто различимы (пустая клетка — только рамка).

`state.selectedDay` (`YYYY-MM-DD` или `null`) хранится в памяти, не в
`localStorage`; метрика календаря (`spend` | `actions`) — в `localStorage` ключом
`harness.heat`.

## Резка на волны

1. **Продюсер + тарифы** — `currency` в строках, `subscriptions` и загрузчик,
   пример файла, README-раздел. Зависимостей нет.
2. **Сервер** — `build_spend`, `build_activity`, свойства selftest. Зависит от 1.
3. **График трат** — `charts/spend.js`, `charts/cursor.js`, переделка оси
   эффективности. Зависит от 2 и от `frontend-build` (весь клиент в `src/`).
4. **Календарь** — `views/heatmap.js`, подсказка, переключатель метрики. Зависит от 3.

Волны 1 и 2 не пересекаются с `frontend-build` по файлам (`serve.py` — только 2,
и только аддитивно), поэтому идут параллельно с ним.
