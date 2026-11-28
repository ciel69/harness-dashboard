# Requirements: role-invocations

Scope: одна механика — вызов роли через `orca-orch.ps1 spec` на любом доступном runtime и запись
каждого вызова в `harness-role-calls.jsonl`. Метрики и ingest — отдельная спека (см. Non-Goals).

## Goal

`orca-orch.ps1 spec` умеет только Kiro: когда Kiro недоступен, архитектор и спека-гейт недоступны из
оркестратора, хотя роль описана в `opencode.jsonc`. Нужно: (1) вызывать роль на любом доступном
runtime/модели с явным фолбэком, (2) писать машиночитаемую запись о каждом вызове — кто вызвал,
какая модель, чем кончилось. Запись — единственный источник для будущих метрик роли.

## Non-Goals

- **Ingest в `dispatches`** — отдельная спека `role-calls-ingest`. Причина: `dispatches.task_key`
  `NOT NULL` (`harness/journal_writer/schema.py:37`), колонки `caller` нет, единственный писатель —
  `commands.py` (требует `--task`), не `backfill.py`.
- **Соответствие словаря `caller` записи словарю `caller_of`** (`harness/views/sessions.py:165-187`:
  `owner`, `conductor`, `automation`, `probe`, `unknown`, `owner (via <agent>)`, `<agent> (role call)`).
  Эта спека словарь `caller_of` не меняет и не реализует; она фиксирует только решение — запись хранит
  `owner | conductor | agent:<name> | unknown`, а ingest (`role-calls-ingest`) переводит `agent:<name>` в
  `<name> (role call)`, остальные три значения переносит как есть (см. 2.5 и Assumptions в `design.md`).
- **Смена источника `hbm matrix` / `views/agents.py`** — там `session_facts`, и `views/agents.py:39-44`
  фиксирует, что читателя `roleCalls` нет; переключение меняет числа «до/после» и делается отдельно.
- **Стоимость вызова в рублях и токенах** — поля `rub`, `tokensIn`, `tokensOut`, `cacheRead` пишутся
  как `null`: цену OpenCode-сессии считает следующая спека из `sessions`, а не `spec`. По той же причине
  не пишется `sessionId` сессии, которую запустил сам скрипт: `opencode run` не отдаёт её в stdout.
- **Изменение схемы `harness.db`**, логики вердиктов, правил о том, кто одобряет спеку.
- **Новые провайдеры, модели и Kiro-профили** — только объявленные в `opencode.jsonc` и
  `~/.kiro/agents`. Профиль `architect` для Kiro не создаётся.
- **Интерактивные сессии владельца как таковые** — записываются только программные вызовы роли.
- **Повтор вызова на OpenCode внутри той же команды** после `unauthorized` — одна команда пишет одну
  строку; повторяет вызов вызывающий.
- **Поведение `start`, `gate`, `converge`, `close` и guard `spec-deferred`** — не меняется.

## Requirements

### Requirement 1: Вызов роли на выбранном runtime

#### Acceptance Criteria

1. THE команда `spec` SHALL принимать новые параметры `-Role <name>` и `-Caller <value>` без значений по
   умолчанию в `param()` и SHALL использовать существующие `-Runtime`, `-Model`, `-Agent`, `-Spec`,
   `-Scope`, `-Effort`. Умолчание `$Runtime = 'opencode'` SHALL остаться как есть: этот параметр читают
   `start` и `gate`; менять его запрещено.
2. THE выбор «передан ли `-Runtime`» SHALL определяться на уровне скрипта строкой
   `$script:RuntimeGiven = $PSBoundParameters.ContainsKey('Runtime')` рядом с `$script:BaseGiven`
   (внутри функций `$PSBoundParameters` пуст). WHEN `-Runtime` не передан, `spec` SHALL работать как
   `auto`; WHEN передан, SHALL принимать только `auto`, `kiro`, `opencode`, иное значение —
   `bad-args` до запуска модели, без записи.
3. THE эффективная роль SHALL браться из `-Role`, иначе из `-Agent`, иначе быть пустой. IF `-Role` и
   `-Agent` переданы и различаются, THEN вызов SHALL завершиться `bad-args` до запуска модели и без записи.
   Эффективная роль, если она непуста, SHALL проходить `Assert-AgentAllowed` (он остаётся и вызывается
   в тот же момент, что и сегодня) и SHALL быть единственным именем, которое уходит в `--agent` на обоих
   runtime. `-Role` не заменяет `-Agent`: это второе имя того же значения. Поле `role` записи SHALL
   отражать только эффективную роль, то есть явно заданную.
4. WHEN ни `-Role`, ни `-Agent` не переданы, THE команда SHALL на Kiro работать как сегодня: профиль не
   применяется (`agentProfile=none`), предупреждения нет, `role=null`; а на OpenCode SHALL запускать
   профиль `architect` (`--agent architect`), но писать `role=null`: `architect` остаётся только в
   stdout-ключе `agent` как профиль запуска, а не как роль вызова. Причина: в `~/.kiro/agents` профиля
   `architect` нет, и отказ на Kiro сломал бы сегодняшний гейт; запись роли, которую вызывающий не
   называл, смешала бы в метриках авторство спеки и гейты. На OpenCode без явной роли SHALL печататься
   ровно одно предупреждение в stderr `implicit-role: …` до запуска модели (на Kiro — никогда). Профиль
   `architect` объявлен с `edit: allow`
   (`opencode.jsonc:41-46`): вызов без явной роли на OpenCode НЕ read-only, и гейт обязан называть
   read-only роль явно (правило документирует `AGENTS.md`, см. 1.10). Поведение «вызов без роли на Kiro
   остаётся сегодняшним: `role=null`, `agentProfile=none`, нет `implicit-role`, нет отказа» принимается
   командой, а не документом; механическая приёмка — шаги 2, 10 и 12 задачи 1.
5. WHEN runtime `auto`, THE команда SHALL выбирать Kiro, только если резолвер пути вернул существующий
   файл и последняя читаемая строка файла записей с `runtime=kiro` (строка, разобранная как JSON, с
   разбираемым `at`) либо не `unauthorized`, либо старше 30 минут;
   иначе SHALL выбирать OpenCode с `fallback=kiro-missing` (нет бинарника) или `kiro-unauthorized`
   (действует пауза). WHEN файла записей нет или он нечитаем, решение SHALL опираться только на
   бинарник. Пауза снимается сама через 30 минут либо более новой строкой `runtime=kiro` с другим
   статусом.
6. IF запрошенный runtime недоступен (`-Runtime kiro` без Kiro; `-Runtime opencode` без CLI; `auto`, где
   нет ни одного), THEN THE команда SHALL завершиться кодом процесса 2 с `code: runtime-unavailable` и
   подсказкой (`-Runtime opencode` либо установка CLI), не запуская модель. Код 2 SHALL выставляться
   новой функцией `Exit-Json` (вывод JSON и `exit 2`), потому что `Fail` всегда даёт 1.
7. THE модель по умолчанию SHALL быть: на Kiro — прежняя `claude-sonnet-4.5`, на OpenCode —
   `plusvibe/deepseek-v4.1-flash-1017`. WHEN `-Model` передан без `/` и вызов идёт на OpenCode (явно
   или фолбэком), THE команда SHALL добавить префикс `plusvibe/` (каталог PlusVibe пишет `claude-opus-5.5`
   так же, как Kiro); в запись SHALL попасть итоговый id. Ветка Kiro SHALL остаться без изменений:
   модель, `--effort`, brief-файл, `Get-KiroCredits`.
8. WHEN вызов идёт на OpenCode, THE команда SHALL исполнять профиль роли через
   `opencode run --standalone --agent <role> --auto --model <id>` и SHALL возвращать JSON с ключами из
   `design.md` («Контракт stdout»), не переименовывая существующие.
9. IF роль запрошена явно (`-Role` или `-Agent`) и её профиль не применился (Kiro:
   `Get-KiroAgentProfile` вернул не `applied`; OpenCode: код возврата не 0 и stderr содержит
   `Agent not found`), THEN THE команда SHALL отказаться от вызова под чужим профилем: код процесса 1
   через `Fail`, `code: role-profile-missing`, запись со `status=failed`, `exit=null`. Детектор OpenCode
   SHALL смотреть только stderr и только при ненулевом коде; ответ модели не анализируется. Явная
   роль на Kiro, для которой в `~/.kiro/agents` нет профиля, SHALL давать `role-profile-missing`: в
   частности `-Runtime kiro -Role spec-check` (профиля `spec-check` там нет, новые профили запрещены).
   Механическая приёмка — шаги 3, 6 (в) и 12 задачи 1; стабильный stdout отказа — в `design.md`
   («Контракт stdout», «Отказ `role-profile-missing`»).
10. THE раздел «Implementation runtime» в `AGENTS.md` SHALL описывать `auto` (включая паузу 30 минут),
    явный выбор, оба кода отказа (`runtime-unavailable` — 2, `role-profile-missing` — 1), правило
    префикса `plusvibe/` и файл записей так же, как их реализует команда, и SHALL требовать, чтобы гейт,
    идущий на **OpenCode**, вызывался с явной read-only ролью `-Role spec-check` (объявлена в
    `opencode.jsonc:67`) вместе с явным `-Runtime opencode`, а на `auto` роль не передавал. Это
    единственное содержание критерия: текст `AGENTS.md`; поведение команды в нём описывается, но
    принимается по 1.4 и 1.9. Приёмка — чтение текста `AGENTS.md` задачей 2.
11. WHEN задана `ORCA_ORCH_KIRO_EXE`, THE новый резолвер пути Kiro SHALL брать путь только из неё и
    возвращать `$null`, если файла нет, не переходя к `PATH`; переменная существует, чтобы недоступность
    Kiro проверялась без правки установленного бинарника. Новые резолверы Kiro и OpenCode SHALL
    возвращать `$null` вместо `Fail`; существующие `Get-KiroExe` и `Get-OpencodeExe` SHALL остаться без
    изменений, потому что их читают другие команды.
12. THE команды `start`, `gate`, `converge`, `close` и guard `spec-deferred` SHALL не меняться; их
    умолчания `$Model` и `$Runtime` не трогаются.

### Requirement 2: Запись каждого вызова

#### Acceptance Criteria

1. WHEN выполняется программный вызов роли, THE команда SHALL дописать ровно одну строку в файл
   `harness-role-calls.jsonl` в каталоге `$StateDir` (тот же, что у состояния оркестратора, с учётом
   `ORCA_ORCH_STATE`: так тест изолируется от живого журнала) с полями: `at`, `kind`, `role`, `caller`,
   `runtime`, `model`, `dir`, `spec`, `exit`, `status`, `verdict`, `credits`, `rub`, `tokensIn`,
   `tokensOut`, `cacheRead`, `durationSec`, `sessionId`, `fallback`.
2. THE поле `at` SHALL быть ISO-8601 UTC с суффиксом `Z` из `Get-NowIso`; других форматов нет.
3. THE поле `status` SHALL принимать одно из `ok` (код модели 0), `failed` (иная ошибка, в том числе
   отказ `role-profile-missing`), `runtime-unavailable` (модель не запускалась — нет runtime),
   `unauthorized` (только Kiro: код модели не 0 и stderr — не ответ модели — содержит маркер из
   закрытого списка в `design.md`). Сканирование stdout и ответа модели SHALL быть запрещено: ложное
   срабатывание отключило бы оплаченный Kiro.
4. THE поле `exit` SHALL быть целым кодом процесса модели, а `null` — когда модель не запускалась.
   Строка с `exit=null` SHALL считаться несостоявшимся вызовом роли для метрик. Код процесса самой
   команды `spec` при `status=failed` или `unauthorized` SHALL оставаться 0, пока модель отработала:
   кондуктор отличает результат по `verdict`, а не по коду; «исправлять» это запрещено. Единственное
    исключение: ответ OpenCode `Agent not found` означает, что модель не стартовала; строка получает
    `exit=null` и `durationSec=null`, хотя процесс `opencode` завершился кодом 1 и stdout `exitCode` равен 1.
5. THE поле `caller` SHALL принимать одно из `owner`, `conductor`, `agent:<name>`, `unknown` и SHALL
   заполняться по порядку: `-Caller`, `ORCA_ORCH_CALLER`, `unknown`; пустым или `null` не бывает.
   Недопустимое `-Caller` — `bad-args` до запуска модели; недопустимое значение переменной —
   `unknown` с предупреждением. Это словарь писателя, он **не** совпадает с `caller_of`
   (`harness/views/sessions.py:165-187`); решение: словарь писателя сохраняется, а соответствие
   записывает ingest (`role-calls-ingest`), в таблице вида `owner`→`owner`, `conductor`→`conductor`,
   `unknown`→`unknown`, `agent:<name>`→`<name> (role call)`. Значения `automation`, `probe` и форма
   `owner (via <agent>)` — это происхождения и формы разбора сессий; писатель их не порождает, `-Caller
   automation` и `-Caller probe` — `bad-args`, и в ingest для них соответствия нет.
6. THE поле `credits` SHALL быть числом из `Get-KiroCredits` на Kiro и `null` на OpenCode и при
   несостоявшемся вызове; `rub`, `tokensIn`, `tokensOut`, `cacheRead` SHALL быть `null` всегда в этой
   спеке.
7. THE поля `kind` и `fallback` SHALL присутствовать в каждой строке: `kind` — константа `spec`
   (`gate` зарезервировано), `fallback` — `kiro-missing`, `kiro-unauthorized` или `null`.
8. THE файл SHALL только дополняться: существующие строки не перезаписываются и не удаляются.
9. THE значения SHALL браться так: `role` — явно заданная эффективная роль или `null` на обоих runtime (см. 1.4; профиль запуска
    `architect` в `role` не попадает); `runtime` —
   фактический runtime либо запрошенный при отказе (для `auto` без единого runtime — `null`); `model` —
   итоговый id (см. 1.7), `null` при отказе до выбора модели; `dir` — разрешённый путь `-Scope`;
   `spec` — значение `-Spec`, иначе `null`; `sessionId` — id сессии вызывающего из
   `OPENCODE_SESSION_ID`, иначе `null`; `durationSec` — целое число секунд процесса модели, `null` при
   несостоявшемся вызове; `verdict` — результат `Get-VerdictFromText` (`APPROVED`,
   `CHANGES REQUESTED`, `NEEDS DEEP REVIEW`) или `null`.
10. THE строка SHALL писаться для отказов после выбора runtime (`runtime-unavailable`,
    `role-profile-missing`) и для любого запуска модели. Отказы до выбора runtime — `bad-args`,
    `dir-not-found`, `spec-invalid`, `agent-replaced` от `Assert-AgentAllowed` и `file-not-found` от
    `Resolve-Text` (`-Brief @<файл>`, файла нет) — строки не пишут и остаются на `Fail` с кодом 1.
    Brief читается **до** выбора runtime (после `Assert-AgentAllowed`), поэтому нечитаемый brief не
    запускает ни резолверы, ни модель и не оставляет записи; `failed` с записью — только для вызова,
    у которого модель стартовала.
11. BEFORE дозаписи THE команда SHALL создать каталог, если его нет. IF запись не удалась (любое
    исключение) после одной повторной попытки, THEN THE результат вызова SHALL сохраниться, в stderr
    SHALL появиться `role-call-write-failed: <причина>`, а в JSON — `writeFailed: true`; иначе
    `writeFailed: false`.
