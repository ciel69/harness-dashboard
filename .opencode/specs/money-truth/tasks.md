# Implementation Plan: money-truth

Mode: stabilize

_Tests: yes_

## Overview

Суммы сводятся со счетами провайдеров поверх уже разложенного бэкенда. Валюта берётся у
провайдера, траты по проекту — из сессий, сорт числа нельзя перепутать, расхождение со счётчиком
видно числом. Кредиты Kiro перестают суммировать накопительные события.

**Выполняется после `backend-structure` (W5).** До неё деньги лежат в новой структуре с прежним
поведением, включая ошибки; паритет-снимок обновляется здесь намеренно.

## Task Dependency Graph

```
{
  "waves": [
    {
      "id": "M1",
      "tasks": [
        "1",
        "2"
      ],
      "dependsOn": [
        "backend-structure W5"
      ]
    },
    {
      "id": "M2",
      "tasks": [
        "3"
      ],
      "dependsOn": [
        "M1"
      ]
    },
    {
      "id": "M3",
      "tasks": [
        "4"
      ],
      "dependsOn": [
        "M2"
      ]
    },
    {
      "id": "M4",
      "tasks": [
        "5"
      ],
      "dependsOn": [
        "M3"
      ]
    },
    {
      "id": "M5",
      "tasks": [
        "6"
      ],
      "dependsOn": [
        "M4"
      ]
    },
    {
      "id": "M6",
      "tasks": [
        "7"
      ],
      "dependsOn": [
        "M5"
      ]
    }
  ]
}
```

## Tasks

- [ ] 1. Кредиты Kiro: финальное значение вместо суммы
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\harness-ledger.ps1` (вне git; снимок
    фрагмента в `.opencode/specs/money-truth/ledger-credits-snippet.ps1`).
  - `Get-KiroCredits`: максимальное накопленное значение по событиям `usage_summary` одной
    сессии; незавершённая сессия помечается неполной.
  - Приёмка: на сессии `954fa0ef…/sess_aea4b834…` результат 109,4, не 261,7; по 419 сессиям —
    около 2 762, не 17 645; повторный прогон продюсера число не меняет.
  - _Requirements: 4.1, 4.2, 4.3_

- [ ] 2. Карта валют и четыре сорта в API
  - Файлы: `harness/domain/currency.py` (новый), `harness/domain/money.py`,
    `harness/sources/journal_rows.py`, `harness/views/spend.py`, `tests/test_money_currency.py`,
    `tests/test_money_parts.py` (новый).
  - `PROVIDER_CURRENCY`; неизвестный провайдер → `null` + `currency-unknown`; курс только из
    `fx[]` по дате строки; `summary.money` с `confirmedRub`/`estimatedRub`/`upperBoundRub`/
    `rows[]`/`warnings[]`.
  - Части цены задачи читаются из строки `costs` (`cost_work_rub`, `cost_gate_routine_rub`,
    `cost_gate_deep_rub`); строки `dispatches` отвечают только за то, сколько частей есть, и
    `NULL` в их `cost_rub` — не признак неизмеренной части (M17: 92 из 92 gate и 79 из 79 work
    хранятся пустыми). Роль без диспатчей не даёт части вовсе; роль с диспатчами и без денег в
    `costs` даёт `unknown`, а не `0 ₽`.
  - Приёмка: одиннадцать свойств из `design.md`; паритет обновлён одним коммитом; `--selftest`
    зелёный; `summary.cost` и `summary.overhead` по составу не изменились; `tests/test_money_parts.py`
    доказывает три случая M17 (все диспатчи без цены + деньги гейта в `costs` → часть измерена;
    роль без диспатчей → части нет; диспатчи есть, денег в `costs` нет → `unknown`), и падает,
    если части снова начнут выводиться из диспатчей.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [ ] 3. Траты по проекту из сессий
  - Файлы: `harness/views/projects.py`, `tests/test_spend_project.py`.
  - Проект из каталога сессии; `(unattributed)` не теряется; раздельные суммы по валютам плюс
    итог в рублях.
  - Приёмка: на живых данных `cinderhold` 21 155 ₽ (при верхней границе), `language-service`
    5 182 ₽, `harness-dashboard` 1 242 ₽; сумма по проектам равна сумме подтверждённого и
    оценки; `(unattributed)` присутствует, если такие сессии есть.
  - _Requirements: 2.1, 2.2, 2.5_

- [ ] 4. Раздача счёта PlusVibe по весам
  - Файлы: `harness/domain/money.py`, `harness/sources/external/ccusage.py`,
    `tests/test_money_alloc.py`.
  - `bill × weight / Σ weight`; вес из `ccusage`, при его отсутствии — токены с
    `weight_source: "tokens"`; вызов внешнего CLI только из `sources/external/`.
  - Приёмка: Σ по сессиям равна `spendMonthRub` (2 514,90) до копейки; фикстура 1/2/7 при
    1 000 ₽ даёт 100/200/700; без `ccusage` свойство сохраняется.
  - _Requirements: 2.3, 2.4_

- [ ] 5. Сверки и коды нарушений
  - Файлы: `harness/views/summary.py`, `harness-rules.jsonl`-совместимые коды.
  - `counter-gap`, `bill-mismatch`, `no-counter`, `book-over-bill`, `store-divergence`,
  `fx-missing`.
  - Приёмка: RouterAI показывает `-8,59 %` (3 655,91 против 4 000,01); 17–19.11 даёт
    `book-over-bill` (1 844,78 против 1 641,40); леджер против журнала даёт `store-divergence`
    (1 008,86 против 5 878,09); DeepSeek помечен `no-counter`.
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_

- [ ] 6. UI: строка сверки и таблица проектов
  - Файлы: `src/main.js`, `src/i18n.js`, `styles.css`.
  - Под героем: «подтверждено счётчиками X ₽ · оценка Y ₽ · нет счётчика: DeepSeek». На Money —
    таблица проектов с валютами и сортом.
  - Приёмка: герой 6 170,81 ₽, не верхняя граница; ни одного `0 ₽` вместо отсутствующего
    значения; обе локали целы.
  - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [ ] 7. README: раздел про деньги
  - Файлы: `README.md`.
  - Ссылка на `docs/money-rules.md`, таблица провайдеров, четыре сорта, описание `summary.money`.
  - Приёмка: числа в README совпадают с тем, что отдаёт API.
  - _Requirements: 3.3, 6.1_
