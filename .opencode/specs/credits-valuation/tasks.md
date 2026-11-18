# Implementation Plan: credits-valuation

Mode: stabilize

_Tests: mvp_

## Overview

Три шага: сервер учится читать файл цен и считать датированную оценку, UI показывает её отдельной строкой, README фиксирует контракт. Продюсер не меняется, измеренные суммы не трогаются. Волны последовательные: файлы задач не пересекаются, но UI читает контракт сервера, а README описывает UI.

## Tasks

- [x] 1. Сервер: файл цен, датированная оценка, selftest
  - Файлы: `serve.py`, новый `harness-credits-pricing.example.json`, новые `tests/fixtures/credits/credits.pricing.sample.json` и `tests/fixtures/credits/credits.pricing.invalid.json`.
  - `load_pricing` + `rate_at` + `build_valuation`, `summary.credits.valuation` и `summary.credits.valuationStatus` по контракту `design.md`; `--credits-pricing <path>` для прогона по фикстуре; selftest-строка `credits-pricing`.
  - Ставка и курс — последняя запись с `validFrom <= дата строки`, отдельно; дата строки нормализуется в UTC-день; нет даты → `no-date`; нет периода → `no-pricing-period`.
  - `tiers` с одной датой допустимы при равной ставке (три пакета по $0.02), `fx` с дублем даты — ошибка; `usdPerCredit` внутри tier — ошибка.
  - Кредиты берутся из `credits` (не `creditsWork + creditsGate`) и из overhead-строк `kind=kiro`.
  - `estimatedRub = null` тогда и только тогда, когда `estimatedCredits == 0`; суммы складываются до округления.
  - Приёмка: `py -3 serve.py --selftest` зелёный с живым файлом и без него; невалидная фикстура даёт ожидаемый отказ с именем поля; свойства 1–5 на фикстуре: строки с датой раньше `validFrom` добавленного **более позднего** тарифа сохраняют `rateRef` и `rubEstimate` до копейки (и ожидаемое изменение строк после его даты), дубль `validFrom` в `fx` даёт ожидаемый отказ, снимок `summary.cost` до/после совпадает.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 4.1, 4.2, 4.3, 4.4, 4.5, 5.1, 5.3_

- [x] 2. UI: строка «Kiro в пересчёте (оценка)»
  - Файлы: `app.js`, `index.html`, `styles.css`.
  - Строка на Money (`#money-note`) и на Overview: сумма, покрытие кредитов и строк, `rateRef` в подсказке; приглушённый стиль `.estimate`.
  - Подсказка показывает ставку (USD за кредит) и курс с датами и называет область оценки (диспатчи + Kiro-сессии вне задач).
  - Два числа: измеренное и оценка; «измерено + оценка» только с пометкой «оценка» и без утверждений о покрытии объединённой суммы.
  - `valuationStatus = "missing"` → путь к файлу; `"invalid"` → путь и поле из кода ошибки; никогда `0 ₽`.
  - i18n RU/EN.
  - Приёмка: `node --check app.js`; на живом `/api/state` проверяется каждое из: `hero.value == cost.totalRub + overhead.totalRub` и
  `hero.value == measured + estimatedRub when an estimate exists, and the measured number alone otherwise`; строка задач равна `cost.totalRub`;
  доля равна `100*overhead.totalRub/hero.value` с точностью до 0.1; покрытие сессий равно
  `pricedSessions/(sessions-coveredSessions)`; строка оценки содержит `estimatedCredits/credits` и
  `estimatedRows/rows`; `valuationStatus`, `credits-pricing-invalid:<field>` и `sources.pricing` наблюдаемы
  на живом ответе, а отсутствие файла и невалидный файл проверены прогоном с `--credits-pricing` (фикстура
  и битая фикстура).
  - _Requirements: 2.2, 2.3, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.6_

- [x] 3. README: контракт файла цен и правило двух чисел
  - Файл: `README.md`.
  - Раздел про `harness-credits-pricing.json` (tiers/fx/overage, `validFrom`, правила дублей, ошибки, предупреждение про `validFrom` не позже первой строки), формулу оценки, `rateRef`, `summary.credits.valuation` и `valuationStatus`, правило «оценка никогда не входит в измеренный счёт», порядок величины (≈ $321 за 16 066 кредитов) и оговорку про Kiro-сессии внутри worktree.
  - Приёмка: `git diff --stat` — только README; утверждения сверены с `serve.py`.
  - _Requirements: 2.1, 3.6, 4.2, 5.1, 5.2_

- [x] 4. Кредиты в цене задачи
  - Файлы: `serve.py`, `app.js`, `index.html`, `styles.css`, `README.md`.
  - Сервер: `valuation.rowEstimates[]` (`{key, date, credits, rub, rateRef, estimateConfidence, reason}`) и `creditsEstimate` на каждой ledger-строке (join по `key`), тем же `rate_at`; `reason` из `no-credits | no-pricing-period | no-date`, `rub = null` в этих случаях.
  - UI: в таблице задач **одна** сумма «≈ {итого} ₽», где итого = измерено + оценка, а `title` раскрывает «точная цена OpenCode … ₽ · Kiro ≈ … ₽ (N кр.)»; при кредитах без измеренных рублей — та же пометка «≈» с пояснением в `title`.
  - Сортировка по цене — по измеренной сумме, оценка в неё не входит.
  - Единицы: каждая числовая колонка таблицы задач называет единицу (`₽`, `мин`, `токены`), «до ревью» переименовано в «до первого ревью, мин».
  - Hero «Всего потрачено» показывает «≈ {измерено + оценка} ₽», разбивку и `rateRef` в подсказке; без оценки — только измеренное, без «≈».
  - Приёмка: `py -3 serve.py --selftest` зелёный, плюс свойство «оценка по строкам сходится с агрегатом» (`|Σ rowEstimates.rub − estimatedRub| ≤ 0.005 × n`) и снимок `summary.cost` до/после; `node --check app.js`; на живых данных `ra-2`/`ra-3` (кредиты есть, рублей нет) показывают оценку, а не прочерк; задача без кредитов не показывает пометку об оценке; `costRub`, `totalRub`, `perMergedRub` не изменились; `README.md` получает абзац про `creditsEstimate` и `rowEstimates`.
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7_

- [ ] 5. Кредиты в итогах проектов и спек
  - Файлы: `serve.py`.
  - `build_overhead.perRepo` получает `creditsRub` (оценка по датам строк); `build_projects` — новые `creditsRub` и `totalRub` (= costRub + overheadRub + creditsRub) плюс `perMergedRub` с кредитами; `build_specs` — новые `creditsRub` (только задачи спеки) и `totalRub` (= costRub + creditsRub); `summary.cost` — `creditsRub`, `totalWithCreditsRub` и `perMergedRub` с кредитами; существующие измеренные поля не меняются.
  - Приёмка: на живых данных kanji-flow показывает `creditsRub ≈ 12 000 ₽` (7 415.97 кредитов), cinderhold ≈ 13 700 ₽; `py -3 serve.py --selftest` зелёный; свойство «`totalRub` проекта = `costRub` + `overheadRub` + `creditsRub`»; при отсутствии кредитов — `null`, не 0.
  - _Requirements: 9.1-9.8_

- [ ] 6. UI: полные суммы в проектах и спеках
  - Файлы: `app.js`, `styles.css`.
  - Индекс проектов, страница проекта, таблица спек: «≈ {totalRub}», подсказка с разбивкой; при `null` — только измеренное.
  - Приёмка: `node --check app.js`; на живом `/api/state` kanji-flow показывает ≈12 000 ₽, а не 166.86 ₽.
  - _Requirements: 9.5, 9.7_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] },
    { "id": 5, "tasks": ["6"] }
  ]
}
```

## Notes

- Продюсер (`harness-ledger.ps1`) в этой спеке не участвует: всё считается при чтении, история оценок не переписывается при смене тарифа.
- `overage` принимается валидацией, но не реализуется: у владельца его нет.
- Живой файл цен создаёт владелец; агент пишет только шаблон и фикстуры.
- Известная дыра, названная в Non-Goals и в UI-подписи: Kiro-сессия, открытая вручную внутри task worktree, не входит ни в overhead, ни в кредиты задачи.
