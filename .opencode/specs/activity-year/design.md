# Design: activity-year

## Решение

Годовой ряд собирается на сервере отдельным агрегатом, а не растягиванием окна:
`summary.spend.days` и `summary.activity.days` остаются 14-дневными (их читает график
трат), а календарь получает свой `summary.activity.year`. Так одно окно не ломает другое.

## Контракт

```json
"activity": {
  "days":  [ ... 14 дней окна ... ],
  "range": { "from": "...", "to": "...", "days": 14, "maxActions": 0, "maxSpendRub": 0 },
  "year": {
    "from": "2025-11-17", "to": "2026-11-19",
    "days": [
      { "date": "2026-11-18", "actions": 253, "dispatches": 5, "merged": 3, "sessions": 41,
        "requests": 5170, "gates": 9, "fixRounds": 2, "credits": 104.8,
        "spendRub": 1097.75, "measured": true, "topRepos": ["cinderhold", "harness-dashboard"] }
    ],
    "activeDays": 87, "totalActions": 5120, "maxActions": 253, "maxSpendRub": 1903.34
  }
}
```

Правила:

- `to = max(сегодня UTC, дата последней строки)`; `from` — понедельник недели,
  содержащей `to − 364 дня`; `days` — непрерывный список от `from` до воскресенья недели,
  содержащей `to` (53 недели × 7 = 371 дата, плюс возможный хвост недели).
- Каждая дата присутствует всегда: без строк — нули и `spendRub = null`, `measured = false`.
- `actions = dispatches + sessions + merged`; `requests` — сумма `requests` сессий дня или
  `null`, если сессий нет (как в `activity.days`).
- `spendRub`/`measured` берутся из того же денежного расчёта, что и окно, но по годовому
  диапазону: `build_spend(..., window=year_range)`; результат маппится по дате. Второй
  реализации курса и тарифа не появляется.
- `activeDays` — число дат с `actions > 0`; `totalActions` — сумма `actions`;
  `maxActions`, `maxSpendRub` — максимумы по году для шкалы календаря.

## Сервер

- `year_window(today, last_row_day)` → `(from, to)`.
- `build_activity_year(rows, overhead, pricing, valuation_ok, today)` → `summary.activity.year`;
  внутри вызывает `build_spend` для годового окна один раз и `build_activity`-подобную
  агрегацию по датам.
- `build_state` кладёт годовой агрегат рядом с `activity.days`.

### Свойства selftest

1. `year.days` — непрерывный список без пропусков: каждая следующая дата ровно на день
   позже предыдущей.
2. `activeDays` = число дней с `actions > 0`; `totalActions` = сумма `actions`.
3. `maxActions` = максимум `actions`; `maxSpendRub` = максимум `spendRub` по измеренным дням.
4. День без строк присутствует, `actions = 0`, `spendRub = null`, `measured = false`.
5. `summary.spend.days` и `summary.activity.days` НЕ изменились (14 дат) после появления года.
6. Строка старше `year.from` в годовой ряд не попала.

## UI

`src/views/heatmap.js` переписывается на год:

- источник — `summary.activity.year`, с откатом на `summary.activity.days`, если года нет
  (старый сервер);
- геометрия: `cell = 12`, `gap = 3`, слева колонка подписей дней недели (~28 px), сверху
  полоса месяцев (~18 px); ширина = 53 × 15 + 28 ≈ 823 px, панель на всю ширину;
- месяцы подписываются над первой неделей своего месяца, без повторов;
- подписи дней недели — `Пн/Ср/Пт` (EN `Mon/Wed/Fri`) на строках 0, 2, 4;
- заголовок: `{activeDays} дней с активностью за год · {totalActions} действий`;
- клик по дню вне 14-дневного окна подсвечивает клетку и НЕ двигает графики — `setCursorDay`
  вызывается только если дата входит в окно графика;
- обработчик клавиатуры вешается один раз на контейнер, состояние выбора хранит дату
  (строку), а не DOM-узел.

Стили: пять ступеней одной шкалы (`--heat-1 … --heat-5`), пустая клетка — только рамка.
Не переиспользовать `--teal` (в графике эффективности он значит «хорошо»).

## Волны

1. **Сервер** — `summary.activity.year`, свойства selftest, README. Зависимостей нет.
2. **UI** — годовая сетка в `heatmap.js`, `index.html`, `styles.css`, `i18n.js`. Зависит от 1.
