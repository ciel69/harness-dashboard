# Design: money-truth

## Порядок

Спека выполняется **после `backend-structure`** (волны W0–W5). К этому моменту код уже живёт в
`harness/`, деньги лежат в `harness/domain/money.py` и `harness/domain/credits.py` в том виде,
в котором они были в `serve.py` (паритет сохранён, ошибки тоже). Здесь меняется **поведение**, и
паритет-снимок обновляется намеренно — одним коммитом, который называет изменённые поля.

## Решение

Деньги перестают быть одной колонкой `costRub` и становятся четырьмя явными сортами с валютой
провайдера. Источник истины по деньгам — **сессия**; строка задачи отвечает только на вопрос
«сколько стоила эта задача».

## Модули

| Модуль | Что содержит |
|---|---|
| `harness/domain/currency.py` | `PROVIDER_CURRENCY`, `rub_from_usd`, выбор курса по дате, `MoneyKind` |
| `harness/domain/money.py` | `allocate_bill()`, `session_price()`, сорта, покрытие |
| `harness/domain/credits.py` | кредиты Kiro: финальное значение (читает продюсер, но правило — здесь) |
| `harness/sources/external/ccusage.py` | вызов `ccusage … session --json`, вес и сверка токенов |
| `harness/views/spend.py` | `summary.money`: `confirmedRub`, `estimatedRub`, `upperBoundRub`, `rows[]` |
| `harness/views/projects.py` | траты по проектам из сессий |
| `harness/views/summary.py` | сверки: `counter-gap`, `bill-mismatch`, `no-counter`, `book-over-bill`, `store-divergence` |
| `scripts/harness-ledger.ps1` | фикс кредитов (вне git; снимок фрагмента в спеке) |
| `src/main.js`, `src/i18n.js` | строка сверки и таблица проектов |

## Карта валют

Единственное место — `PROVIDER_CURRENCY`:

```python
PROVIDER_CURRENCY = {
    "plusvibe": "RUB",   # /v1/balance -> balance_rub; цены запроса нет
    "routerai": "RUB",   # /api/v1/key -> usage
    "deepseek": "USD",   # только баланс; помесячного счётчика нет
    "lmstudio": "RUB",   # локально, 0 — настоящий ноль
    "opencode": None,    # старые строки без провайдера
}
```

Неизвестный провайдер → `None` + `currency-unknown:<p>`. Новый провайдер входит только вместе с
валютой, счётчиком и тестовой строкой.

## Формулы

```
цена(сессия)   = cost_провайдера                        # валюта провайдера, сорт measured
               | bill(провайдер) × weight / Σ weight     # PlusVibe, сорт measured (раздача)
weight         = ccusage.totalCost  |  tokens_in+out+cache_read
проект(сессия) = из каталога: /my-projects/<name> → <name>;
                 /orca/workspaces/<repo>/… → <repo>; иначе (unattributed)
траты(проект)  = Σ цена(сессия ∈ проект) → ₽ по курсу дня
```

## Схема ответа API

Аддитивный блок, старые ключи `cost`/`overhead` сохраняются:

```jsonc
"money": {
  "confirmedRub": 6170.81,
  "estimatedRub": 26675.52,
  "upperBoundRub": 32846.33,
  "rows": [
    {"provider":"routerai","currency":"RUB","kind":"measured","amount":3655.91,
     "counter":4000.01,"gapPct":-8.59,"source":"sessions"},
    {"provider":"plusvibe","currency":"RUB","kind":"measured","amount":2514.90,
     "counter":2514.90,"gapPct":0.0,"source":"bill"},
    {"provider":"deepseek","currency":"USD","kind":"estimate","amount":324.41,
     "amountRub":26675.52,"counter":null,"note":"no-counter"}
  ],
  "projects": [
    {"project":"cinderhold","sessions":751,"tokens":7305400000,
     "rub":{"routerai":3328.07,"plusvibe":1281.50},"usd":{"deepseek":201.22},
     "totalRub":21155.20}
  ],
  "warnings":["counter-gap:routerai:-8.59","no-counter:deepseek","book-over-bill:2026-11-19"]
}
```

Герой показывает `confirmedRub`; `upperBoundRub` — только отдельной строкой.

## Кредиты Kiro

`Get-KiroCredits` сейчас суммирует `usage_summary` события. Правило: **финальное накопленное
значение сессии**, а не сумма.

Измерение для проверки: одна сессия, 42 события — сумма 261,7, максимум 109,4; глобально
17 645 «суммой» против 2 762 «финальным».

## Сверки

| Код | Условие |
|---|---|
| `currency-unknown:<p>` | провайдера нет в карте |
| `fx-missing:<day>` | нет курса на дату строки |
| `counter-gap:<p>:<pct>` | расхождение с счётчиком > 2 % |
| `bill-mismatch:<p>` | раздача не равна счёту > 1 % |
| `no-counter:<p>` | у провайдера нет счётчика |
| `book-over-bill:<day>` | Σ `cost_rub` дня > `providerTotalRub` дня |
| `store-divergence` | сумма задач леджера ≠ журнала |
| `credit-accumulation` | продюсер всё ещё суммирует события |

## Свойства selftest (python, без сети)

1. карта валют: `routerai → RUB`, `deepseek → USD`; неизвестный → `None` + `currency-unknown`.
2. раздача: веса 1/2/7 при счёте 1 000 ₽ → 100/200/700, Σ = 1 000.
3. раздача без `ccusage` (`weight_source: tokens`) сохраняет Σ = счёт.
4. две даты FX дают разные рубли на одинаковой сумме.
5. нет курса → `null` + `fx-missing`, не ноль.
6. проект из каталога: три случая из формулы, плюс `(unattributed)`.
7. `estimate` не попадает в `confirmedRub`; `upperBoundRub = confirmed + estimated`.
8. кредиты: фикстура с 42 накопительными событиями → финальное значение.
9. `book-over-bill` на фикстуре 1 844,78 против 1 641,40.
10. `store-divergence` на фикстуре 1 008,86 против 5 878,09.
11. герой при отсутствии счётчиков → `null`.

## Волны

| # | Задача | Зависит от |
|---|---|---|
| 1 | Кредиты Kiro: финальное значение (продюсер) | `backend-structure` W5 |
| 2 | Карта валют и сорта в API | — |
| 3 | Траты по проекту из сессий | 2 |
| 4 | Раздача счёта PlusVibe по весам | 2, 3 |
| 5 | Сверки и коды | 2, 4 |
| 6 | UI: строка сверки и проекты | 5 |
| 7 | README про деньги | 5 |

1 и 2 независимы по файлам и идут параллельно.
