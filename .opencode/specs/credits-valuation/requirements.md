# Requirements Document

Scope: пересчёт Kiro-кредитов в рубли как **оценка** — отдельная единица, не входящая в измеренный счёт.

## Introduction

Кредиты Kiro — третья единица измерения в харнессе, и до сих пор они нигде не переводились в рубли: по спеке `orchestrator-overhead` это был осознанный Non-Goal, потому что `costRub` задач и overhead собираются из фактических списаний, а кредиты — из журналов сессий. В результате самая крупная строка расходов (16 066 кредитов overhead за историю) в рублях не измерена.

Тариф владельца линеен: 1000 кредитов за $20, 2000 за $40, 5000 за $100 — все три дают ровно **$0.02 за кредит**. Оверджа (токенов вне подписки) нет. Порядок величины: 16 066 × $0.02 = $321.32, при 92.5 ₽/$ это ≈ 29 700 ₽; вместе с 342 кредитами задач (≈ 633 ₽) выходит ≈ 30 300 ₽ против 4 449 ₽ измеренных. Оценка вводится так, чтобы её нельзя было спутать с измеренной суммой.

## Glossary

- **Кредит** — единица потребления Kiro из журналов сессий. В рубли переводится только как оценка и только в отдельных полях.
- **Ставка кредита** — `usdPerCredit = usd / credits` для пакета, привязанная к `validFrom`.
- **Курс** — рубли за доллар США с датой начала действия `validFrom`.
- **Оценка (`rubEstimate`)** — `credits × usdPerCredit × rubPerUsd` по ставкам, действовавшим на дату строки.
- **rateRef** — `tier:<id>@<validFrom>/fx@<validFrom>`, где `<id>` — лексикографически первый `id` среди пакетов с этой датой.
- **Измеренный счёт** — `costRub` задач и overhead. Кредиты в него не входят никогда: Kiro не проходит через биллинг OpenCode, поэтому пересечения нет по построению.
- **Покрытие оценки** — `estimatedCredits / credits`, где `estimatedCredits` — кредиты строк, у которых оценка получилась.

## Non-Goals

- **Изменение измеренных сумм** (`costRub`, `totalRub`, `billTotalRub`, `shareOfBillPct`, `perMergedRub`). Оценка кредитов живёт только в отдельных полях.
- **Автоматическое получение тарифов с сайта Kiro** — цены вводит владелец.
- **Овердж-ставки** — у владельца их нет; поле `overage` принимается валидацией, но не реализуется.
- **Мультивалютность** — только USD→RUB.
- **Ретроактивный пересчёт уплаченного** — история платежей вне предмета.
- **Кредиты Kiro-сессии, открытой вручную внутри task worktree** — продюсер исключает такие сессии из overhead по пути, а в ledger попадают только кредиты, записанные на диспатч. Это известная дыра; её закрытие требует изменения продюсера и относится к следующей единице. UI обязан назвать область оценки (Requirement 3.6).

## Requirements

### Requirement 1: Источник цен — файл владельца

**User Story:** как владелец, я хочу, чтобы цифра стоимости кредита бралась из моих тарифов и курсов, а не из догадки агента.

#### Acceptance Criteria

1. WHEN сервер читает оценки THE он SHALL брать ставки только из `harness-credits-pricing.json` в каталоге состояния.
2. WHEN файл содержит `tiers` THE каждая запись SHALL иметь `id`, `credits > 0`, `usd > 0`, `validFrom`; отсутствие `validFrom` SHALL быть ошибкой `invalid:tiers.validFrom`, а поле `usdPerCredit` внутри tier SHALL быть ошибкой `invalid:tiers.usdPerCredit` (не хранится — выводится).
3. WHEN файл содержит `fx` THE каждая запись SHALL иметь `rubPerUsd > 0` и `validFrom`; две записи `fx` с одинаковым `validFrom` SHALL быть ошибкой.
4. WHEN два `tiers` имеют одинаковый `validFrom` THE это SHALL быть допустимо, если `usd/credits` у них совпадает, и ошибкой `invalid:tiers.validFrom` в остальных случаях.
5. IF файла нет THEN сервер SHALL отдать `valuation = null` и `valuationStatus = "missing"` и SHALL NOT добавлять ничего в `warnings` — отсутствие файла сообщается только через `valuationStatus`, кода `credits-pricing-missing` в контракте нет; IF файл невалиден THEN `valuation = null`, `valuationStatus = "invalid"`, warning `credits-pricing-invalid:<field>`, где `<field>` — часть кода ошибки после `invalid:` (например `tiers.validFrom`); UI и selftest SHALL сопоставлять одну и ту же строку.
6. WHEN ставки заданы на разные даты THE для строки SHALL применяться последняя запись с `validFrom <= дата строки`, отдельно для ставки и для курса; дата строки SHALL нормализоваться в UTC-день `YYYY-MM-DD`.
7. IF на дату строки нет действующей ставки или курса THEN `rubEstimate` SHALL быть `null`, `unpricedReason = "no-pricing-period"`.
8. IF у строки нет даты или она не распознаётся THEN `rubEstimate = null`, `unpricedReason = "no-date"`.
9. WHEN кредиты для оценки суммируются THE сервер SHALL брать поле `credits` и SHALL NOT складывать `creditsWork` и `creditsGate` поверх него.

### Requirement 2: Оценка не смешивается с измеренным

**User Story:** как владелец, я хочу видеть полный счёт, но не принимать оценку за факт.

#### Acceptance Criteria

1. WHEN строка кредитов оценена THE `rubEstimate` SHALL лежать в отдельном поле и SHALL NOT попадать в `costRub`, `totalRub`, `billTotalRub`, `shareOfBillPct` или `perMergedRub`.
2. WHEN оценка отдана THE `valuation` и каждый элемент `rateRefs` SHALL нести `estimateConfidence = "estimate"` и свой `rateRef`.
3. WHEN сумма оценок показана THE рядом SHALL стоять покрытие в кредитах (`estimatedCredits` из `credits`) и в строках (`estimatedRows` из `rows`), а неизмеренные кредиты SHALL быть перечислены с кодом причины.
4. WHEN добавлен тариф с `validFrom = D'` THE меняются только оценки строк с датой ≥ D'; строка с датой < D' SHALL сохранить прежние `rateRef` и `rubEstimate` до копейки. Запись задним числом SHALL считаться явной корректировкой и оговариваться в README.
5. WHEN кредитов нет вовсе THE `valuation` SHALL быть `null`; IF `credits > 0`, а `estimatedCredits == 0` THEN `estimatedRub` SHALL быть `null`, а SHALL NOT `0`.
6. WHEN `estimatedRub` собран THE он SHALL суммироваться до округления; округление до копеек — только при отдаче, чтобы `Σ rateRefs[].rub` не расходился с итогом.

### Requirement 3: Дашборд

**User Story:** как владелец, я хочу видеть на Money строку «Kiro в пересчёте (оценка)» рядом с измеренным счётом.

#### Acceptance Criteria

1. WHEN открыт **Money** THE страница SHALL показывать строку «Kiro в пересчёте (оценка)»: сумму, покрытие кредитов и строк, `rateRef` в подсказке.
2. WHEN показаны измеренный счёт и оценка THE они SHALL стоять двумя отдельными числами; UI SHALL NOT складывать их в одну цифру без подписи «оценка».
3. WHEN показана сумма «измерено + оценка» THE она SHALL нести пометку «оценка» и назвать обе части; утверждения о покрытии объединённой суммы SHALL NOT делаться, потому что у измеренной части своя, отличная полнота.
4. IF `valuationStatus = "missing"` THEN строка SHALL назвать путь к файлу; IF `"invalid"` THEN SHALL назвать путь и поле из кода ошибки.
5. WHEN пользователь наводит на строку THE подсказка SHALL показывать ставку (USD за кредит) и курс с датами действия.
6. WHEN строка показана THE подпись SHALL называть область оценки: кредиты диспатчей и Kiro-сессии вне задач; вручную открытые сессии внутри worktree в оценку не входят.

### Requirement 4: Контракт и проверка

**User Story:** как сопровождающий, я хочу, чтобы новый источник жил по тем же правилам.

#### Acceptance Criteria

1. WHEN сервер читает файл цен THE он SHALL открывать его только на чтение.
2. WHEN посчитана оценка THE `summary.credits` SHALL содержать `valuation` с полями `estimatedRub`, `credits`, `estimatedCredits`, `estimatedRows`, `rows`, `coveragePct`, `rateRefs[]`, `unpricedCredits`, `unpriced[]`, `estimateConfidence`, `periodStart`, `periodEnd`, `warnings[]`, а `summary.credits.valuationStatus` SHALL быть `ok | missing | invalid`.
3. WHEN `--selftest` запущен без файла цен THE он SHALL напечатать строку `credits-pricing` с пометкой «empty state» и завершиться успешно.
4. WHEN живой файл цен невалиден THE `--selftest` SHALL завершиться кодом 1 и назвать поле; невалидная фикстура SHALL проверяться как ожидаемый отказ, не как падение прогона.
5. WHEN дата строки раньше первой записи `validFrom` THE оценка SHALL остаться `null` и попасть в `unpriced[]` с кодом `no-pricing-period`, а не в 0.
6. WHEN пользователь переключает язык THE новые подписи SHALL быть в i18n (`harness.lang`).

### Requirement 5: Файл тарифов

**User Story:** как владелец, я хочу завести тариф один раз и забыть.

#### Acceptance Criteria

1. WHEN репозиторий содержит шаблон THE `harness-credits-pricing.example.json` SHALL показывать три пакета ($20/$40/$100) с общим `validFrom`, курс и комментарий, что живой файл лежит в каталоге состояния.
2. WHEN владелец меняет тариф THE он SHALL добавить запись с новой датой, а SHALL NOT править старую; шаблон SHALL предупреждать, что `validFrom` должен быть не позже самой ранней строки истории, иначе покрытие будет 0%.
3. WHEN в `fx` две записи делят `validFrom` THE валидация SHALL считать это ошибкой; в `tiers` — только если ставки различаются.

### Requirement 6: Кредиты в цене задачи

**User Story:** как владелец, я хочу видеть, сколько стоила задача с учётом Kiro, а не прочерк при записанных кредитах.

#### Acceptance Criteria

1. WHEN сервер строит состояние THE для каждой строки ledger с кредитами он SHALL положить `creditsEstimate = {rub, rateRef, estimateConfidence: "estimate", reason}` тем же датированным курсом и по той же дате, что и агрегат (`valuation.rowEstimates[]`).
2. IF `credits` пуст или равен нулю THEN `reason = "no-credits"`; IF на дату строки нет ставки — `reason = "no-pricing-period"`; IF дата не распознаётся — `reason = "no-date"`; в этих случаях `rub = null`, а `rateRef` пуст.
3. WHEN у задачи есть `creditsEstimate` THE UI SHALL показывать её рядом с измеренной суммой как отдельное число с пометкой «оценка», а SHALL NOT прибавлять её к `costRub`.
4. WHEN у задачи есть кредиты, но измеренных рублей нет THE строка SHALL показывать «≈ {rub} ₽ · оценка», а SHALL NOT показывать прочерк.
5. WHEN показана сумма «измерено + оценка» THE она SHALL называть обе части и не утверждать покрытие объединённой суммы.
6. WHEN строка без кредитов THE UI SHALL показывать только измеренную сумму, без пометок об оценке.
7. WHEN таблица задач отсортирована по цене THE сортировка SHALL идти по измеренной сумме, а оценка SHALL NOT влиять на порядок.

**Validates: R2.1, R2.2, R3.2, R3.3**
