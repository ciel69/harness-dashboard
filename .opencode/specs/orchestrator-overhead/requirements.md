# Requirements Document

Scope: учёт денег, потраченных **вне task worktree** (оркестратор и ручные сессии владельца) — отдельный бакет `overhead` в ledger и на дашборде.

## Introduction

Бюджет по спекам и задачам ведётся недавно, и всё, что не попало в задачу, дашборд не видит вообще. Замерено 18.11.2026:

| Сутки (UTC) | Провайдер PlusVibe | Запросов | Ledger (задачи) | Строк с ценой |
|---|---|---|---|---|
| 17.11 | 801.96 ₽ | 5730 | 139.70 ₽ | 8 |
| 18.11 | 162.36 ₽ | 1244 | 3.20 ₽ | 1 |

Баланс PlusVibe на момент замера: 134.70 ₽. За 24 часа провайдер списал 849 ₽, из них 459 ₽ — `claude-sonnet-5.5` (607 запросов) и 232 ₽ — `deepseek-v4.1-flash-1017` (3783 запроса). Дашборд показывает 142.91 ₽ за всю неделю.

Вторая половина картинки — сессии вне worktree: 36 сессий, 174.01 ₽, из них одна сессия `conductor` от 11.11 — **168.41 ₽**. PlusVibe не существовал до 17.11 (до этого — RouterAI), поэтому старые сутки в остаток не входят и вводить их в заблуждение не должны.

Спеку двигают два факта: счёт задач и счёт провайдера расходятся в разы, и увидеть это сегодня нечем. Overhead — это **остаток**: всё, что провайдер списал, минус всё, что уже приписано задачам, плюс то, что пришло на direct-провайдерах и в PlusVibe не появляется никогда.

## Glossary

- **Overhead** — деньги и кредиты, потраченные не внутри task worktree. Никогда не делится по задачам.
- **Task worktree** — каталог `orca\workspaces\<repo>\<task>`, путь задачи из `orca-orch.json`.
- **Session** — запись `/api/session` OpenCode: `location.directory`, `agent`, `model`, `providerID`, `cost`, `tokens`, `title`, `time.created`.
- **Provider day total** — серверный агрегат PlusVibe `summary.totalPriceRub` за UTC-сутки (не сумма строк ответа: строки обрезаются на 200).
- **Residual (остаток)** — `provider day total` минус `dispatchesRub` тех же суток.
- **dispatchesRub** — сумма `costRub` диспатчей с `costSource = "plusvibe-window"`, **начавшихся** в эти сутки. Диспатч никогда не делится между сутками.
- **Coverage (покрытие)** — `pricedSessions/(sessions - coveredSessions)`, `pricedDays/days`, `pricedTaskRows/taskRows`. Всегда едет вместе с суммой.
- **Priced** — цена измерена. `null` — неизвестна.
- **Ноль провайдера** — `count = 0` в агрегате означает «запросов не было», это измеренный ноль.
- **Ноль сессии** — `cost = 0` в `/api/session` означает «OpenCode не смог оценить», это неизвестное, а не ноль.
- **Bill (счёт)** — overhead + счёт задач за один и тот же период. Только рубли; Kiro credits в рубли не переводятся.

## Non-Goals

- **Атрибуция по Orca Run / спеке** (`coordinator_handle` → терминал → cwd) — отдельная единица: `run-current` возвращает `runId: null`, терминалы координатора `orphaned`.
- **Размазывание overhead по задачам pro rata** — искажает `rubles per merge` и прячет аварийные сессии.
- **Разделение «оркестратор» и «ручной чат владельца»** — оба в overhead; разделение — следующая единица.
- **Пересчёт Kiro credits в рубли.**
- **Живой опрос провайдера из дашборда** — сервер остаётся read-only и офлайновым.
- **Пересчёт истории до 17.11** — RouterAI не отдаёт PlusVibe-агрегат, старые сутки остаются без остатка.

## Requirements

### Requirement 1: Сбор overhead из трёх источников

**User Story:** как владелец харнесса, я хочу видеть деньги, потраченные вне задач, чтобы счёт на дашборде совпадал с реальным счётом провайдеров.

#### Acceptance Criteria

1. WHEN продюсер перестраивает ledger THE продюсер SHALL писать строку `kind = "session"` на каждую сессию, чей `location.directory` НЕ является task worktree.
2. WHEN сессия вне worktree имеет `cost > 0` и её провайдер не PlusVibe THE продюсер SHALL заполнить `costRub` из `session.cost` и поставить `priced = true`.
3. IF сессия вне worktree идёт через PlusVibe THEN строка SHALL остаться видимой с `priced = false`, `costRub = null`, `unpricedReason = "covered-by-residual"` — её запросы уже внутри остатка, двойного счёта быть не должно.
4. IF сессия вне worktree имеет `cost = 0` на не-PlusVibe провайдере THEN строка SHALL нести `priced = false`, `costRub = null`, `unpricedReason = "session-cost-missing"`.
5. WHEN продюсер считает остаток за UTC-сутки THE продюсер SHALL получить `provider day total` из агрегата провайдера; IF агрегата нет THEN SHALL резать запрос на временные окна, пока окно не вернёт меньше лимита строк; IF хоть одно окно упирается в лимит THEN `costRub = null`, `priced = false`, `unpricedReason = "paged-out"`.
6. WHEN рассчитан остаток THE `costRub` SHALL равняться `providerTotalRub - dispatchesRub`, где `dispatchesRub` — сумма `costRub` диспатчей с `costSource = "plusvibe-window"`, начавшихся в эти сутки.
7. WHEN остаток за сутки посчитан THE продюсер SHALL писать строку `kind = "residual"` с `repo = "(account)"` для каждой UTC-даты в диапазоне от самой ранней даты overhead-сессии или ledger-диспатча до вчерашней включительно; сегодняшняя неполная дата SHALL NOT входить.
8. WHEN провайдер за сутки вернул `count = 0` THE `providerTotalRub` SHALL быть `0` и `priced = true` — это измеренный ноль; остаток SHALL считаться по 1.6 и MAY быть отрицательным.
9. WHEN сутки раньше даты начала истории провайдера (`PROVIDER_HISTORY_START = 2026-11-17`) THE строка остатка SHALL нести `priced = false`, `costRub = null`, `unpricedReason = "before-provider-history"` — до этой даты расходы шли через RouterAI.
10. WHEN продюсер собирает Kiro-сессии THE владельцем сессии SHALL считаться задача, если любой из её `workspacePaths`/`rootPaths` входит в множество путей задач; все остальные Kiro-сессии SHALL идти в `kind = "kiro"` с `credits` и SHALL NOT прибавляться к рублям.
11. IF путь сессии равен пути задачи из `orca-orch.json` THEN сессия SHALL NOT попадать в overhead (защита от двойного счёта).
12. WHEN продюсер собран с `-Repo <name>` THE шаг overhead SHALL всё равно покрывать весь аккаунт: остаток и сессии по всем репозиториям, — иначе остаток вырастет на чужие диспатчи.
13. WHEN продюсер читает сессии THE он SHALL использовать пагинацию (`limit` до 1000 плюс `cursor.next`), чтобы старые сессии не терялись молча.
14. WHEN overhead записан THE продюсер SHALL писать строку `kind = "account"` с фиксированным ключом `account`, `balanceRub` из `/v1/balance` и `providerTotalRub` за окно от `PROVIDER_HISTORY_START` до момента прогона; повторный прогон SHALL перезаписать её, а не добавить новую.
15. WHEN overhead-строка уже существует с тем же ключом THE перестройка SHALL обновить её, а не добавить вторую (идемпотентность).
16. WHEN продюсер пишет строку сессии THE он SHALL заполнять `tokensIn`, `tokensOut`, `cacheRead`, `title` из ответа `/api/session` и SHALL NOT делать дополнительных запросов на сессию.

### Requirement 2: Честность цифр

**User Story:** как владелец харнесса, я хочу, чтобы неполное измерение выглядело как неполное, а не как экономия.

#### Acceptance Criteria

1. WHEN дашборд показывает любую сумму overhead THE UI SHALL показывать покрытие рядом (`pricedSessions/(sessions - coveredSessions)` и `pricedDays/days`).
2. WHEN overhead содержит неизмеренные единицы THE сводка SHALL нести `unpricedSessions` и причину каждой (`unpricedReason`), а сервер SHALL превращать причины в `warnings`.
3. WHEN сессия покрыта остатком (`unpricedReason = "covered-by-residual"`) THE сводка SHALL считать её в отдельном счётчике `coveredSessions`, SHALL NOT считать её в `unpricedSessions`, SHALL NOT включать в знаменатель `coveragePct` и SHALL NOT порождать warning; UI SHALL показывать «в остатке», а не «не измерено».
4. IF остаток недоступен (нет ключа, сеть, ошибка провайдера) THEN строка SHALL нести `costRub = null`, `priced = false`, `unpricedReason`, и UI SHALL показать «недоступно», SHALL NOT показать `0 ₽`.
5. IF остаток отрицательный THEN продюсер SHALL сохранить отрицательное значение и предупреждение `overhead-negative-residual`, а UI SHALL показать его как есть, SHALL NOT обрезать до нуля.
6. WHEN показана доля счёта THE UI SHALL считать `shareOfBillPct = overhead / (overhead + taskBill)` за один и тот же период, подписывать её «по измеренному» и добавлять `pricedTaskRows/taskRows`; «не менее» SHALL появляться только при полном покрытии задач.
7. IF `overhead + taskBill <= 0` THEN `shareOfBillPct` SHALL быть `null`.
8. WHEN сводка построена THE она SHALL отдавать по каждому дню пары `providerTotalRub` и `taskRub`, где `taskRub` — это `dispatchesRub` (только `costSource = "plusvibe-window"`); рубли direct-провайдеров SHALL NOT сравниваться с провайдерским итогом.
9. WHEN `taskBill` и `taskRub` считаются THE обе величины SHALL брать дату по `startedAt` диспатча, а не по `createdAt` записи задачи, — иначе задача, созданная вчера, попадёт в сегодняшний период.

### Requirement 3: Дашборд

**User Story:** как владелец, я хочу видеть оркестратора там же, где остальные деньги, чтобы замечать аварийные сессии.

#### Acceptance Criteria

1. WHEN открыт **Money** THE страница SHALL показывать бакет «оркестрация вне задач» рядом с существующими тремя (worker / routine gates / deep gates).
2. WHEN в окне есть overhead THE график расходов SHALL рисовать его отдельной серией, и он SHALL NOT попадать в `rubles per merge`.
3. WHEN в окне есть overhead THE страница SHALL показывать список топ-сессий: дата, агент, модель, репо, `title`, `costRub`, `tokensIn`, `tokensOut`, `cacheRead`, доля от overhead; сортировка по убыванию `costRub`, 10 строк по умолчанию; долю считает UI из `costRub/totalRub`.
4. WHEN открыт **Overview** THE KPI-строка SHALL показывать overhead и долю счёта с тем же покрытием.
5. WHEN открыта задача THE её стоимость SHALL остаться без overhead; панель SHALL содержать строку «overhead не входит».
6. IF overhead-файла нет THEN Money SHALL показать пустое состояние с командой продюсера, а не `0 ₽`.
7. WHEN есть строки `kind = "account"` THE Money SHALL показывать остаток баланса и общий счёт провайдера на момент прогона, с датой прогона.
8. WHEN есть дни с разрывом провайдер/задачи THE Money SHALL показывать эти дни списком (провайдер, задачи, остаток), чтобы разрыв был виден без пересчёта в голове.

### Requirement 4: Контракт и read-only

**User Story:** как сопровождающий дашборда, я хочу новый источник в тех же правилах, что и остальные.

#### Acceptance Criteria

1. WHEN сервер читает overhead THE он SHALL открывать файл только на чтение и SHALL NOT добавлять мутирующих обработчиков.
2. WHEN overhead-файла нет THE `/api/state` SHALL вернуть `overhead: []` без ошибки.
3. WHEN overhead-файл содержит невалидную строку THE `--selftest` SHALL завершиться кодом 1 и назвать строку.
4. WHEN посчитан `summary.overhead` THE он SHALL содержать `totalRub`, `sessionRub`, `residualRub`, `credits`, `sessions`, `pricedSessions`, `unpricedSessions`, `coveredSessions`, `coveragePct`, `days`, `pricedDays`, `taskRub`, `billTotalRub`, `shareOfBillPct`, `perRepo`, `perDay`, `topSessions`, `account`, `gaps`, `warnings`.
5. WHEN пользователь переключает язык THE новые подписи SHALL быть в i18n (`harness.lang`), а id агентов и моделей SHALL остаться как в данных.
6. WHEN поле суммы не измерено THE контракт SHALL говорить, что оно `null`, и UI SHALL отличать «нет данных» от «ноль».

### Requirement 5: Наблюдаемость ошибок оркестратора

**User Story:** как владелец, я хочу за минуту видеть сессию, которая выжигает бюджет.

#### Acceptance Criteria

1. WHEN сессия вне worktree дороже порога (`OVERHEAD_HOT_RUB = 10`) THE список топ-сессий SHALL помечать её.
2. WHEN строка сессии показана THE UI SHALL показывать `cacheRead` — по нему виден раздутый транскрипт.
3. WHEN единица не измерена THE продюсер SHALL хранить причину, чтобы «не измерено» всегда имело объяснение.
