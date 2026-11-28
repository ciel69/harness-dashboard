# Design: role-invocations

## Контекст

Факты проверены 28.11.2026 по `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` (файл вне git) и
по установленному CLI; источник указан у каждого.

1. `Invoke-Spec` (строки 3554–3595) запускает только Kiro: `Get-KiroExe` (695–700) ищет `kiro-cli` в
   `PATH`, затем в `$KiroDefaultExe`, иначе `Fail 'kiro-missing'`. Модель по умолчанию — `claude-sonnet-4.5`
   (3568). Профиль роли: `Get-KiroAgentProfile $Agent $dir`; при `missing` — только `Add-Warning` и запуск
   под профилем по умолчанию (3572). `--agent` добавляется только при `applied` (3581).
2. `param()` уже содержит `[string]$Agent` (68), `[string]$Spec` (75), `[string]$Runtime = 'opencode'` (84);
   `$Runtime` читают `start` и `gate` (например 3076, 3094). Строка 144 — образец:
   `$script:BaseGiven = $PSBoundParameters.ContainsKey('Base')`.
3. `Fail` (154–161) бросает исключение; верхний `catch` печатает `Write-Failure` и делает `exit 1`
   (4269–4271). Выхода с другим кодом в скрипте нет, функции `Exit-Json` нет — её вводит эта спека.
4. `~/.kiro/agents` не содержит профилей `architect`, `spec-check`, `spec-oracle` (листинг каталога);
   в `opencode.jsonc` роль `architect` есть (строка 39, модель `plusvibe/claude-sonnet-5.5`).
5. Замер: `opencode run --standalone --agent no-such-agent-xyz --auto --model plusvibe/deepseek-v4.1-flash-1017 "say ok"`
   → stderr `Error: Agent not found: "no-such-agent-xyz"`, код 1, модель не запущена. `opencode run --help`
   показывает флаги `--agent`, `--standalone`, `--auto`.
6. `Invoke-Native` (383–405) возвращает `code`, `out` (stdout) и `err` (stderr) раздельно; stderr
   собирается из `ErrorRecord`.
7. Журнал `harness.db` видит только OpenCode-сессии; Kiro-вызовы в нём не отражены (это мотив записи,
   см. Goal в `requirements.md`).
8. `Get-KiroAgentProfile` без `-Agent` возвращает `none` (~1820); предупреждение «profile missing» (~3572)
   срабатывает только для `missing`, поэтому сегодня `spec` без `-Agent` предупреждения не печатает.
9. `architect` объявлен `mode: "all"` с `edit: allow` (`opencode.jsonc:41-46`), его prompt велит самому
   исправлять блокеры; `spec-check` (`opencode.jsonc:67`) — read-only. Это определяет, под каким профилем
   безопасно запускать гейт на OpenCode.
10. Замер: `opencode run --standalone --agent spec-check --auto --model plusvibe/deepseek-v4.1-flash-1017 "<prompt>"`
    → код 0, баннер `spec-check · deepseek-v4.1-flash-1017`, агент ответил. Значит, `run --agent` применяет
    агента с `mode: "subagent"`.
11. Профиля `spec-check` в `~/.kiro/agents` нет (`Get-KiroAgentProfile` → `none`/`missing`), новые профили Kiro
    запрещены Non-Goals: read-only на Kiro держится на тексте brief, а не на правах инструментов.

## Новая запись: `harness-role-calls.jsonl`

Файл `$StateDir\harness-role-calls.jsonl`; `$StateDir = Split-Path $StatePath -Parent` (133), поэтому
`ORCA_ORCH_STATE` переносит и журнал: тест указывает временный `ORCA_ORCH_STATE` и не трогает живой.
Одна строка JSON на вызов команды, append-only. Пример ниже — вызов с явным `-Role architect`
(`role` заполнено только потому, что роль названа явно; вызов без роли пишет `role=null`):

```json
{"at":"2026-11-28T04:12:33.4810000Z","kind":"spec","role":"architect",
 "caller":"conductor","runtime":"opencode","model":"plusvibe/deepseek-v4.1-flash-1017",
 "dir":"E:\\my-projects\\harness-dashboard","spec":null,
 "exit":0,"status":"ok","verdict":"APPROVED","credits":null,"rub":null,
 "tokensIn":null,"tokensOut":null,"cacheRead":null,
 "durationSec":48,"sessionId":"ses_abc","fallback":null}
```

| Поле | Источник | `null` когда |
|---|---|---|
| `at` | `Get-NowIso` в момент записи | никогда |
| `kind` | константа `spec` | никогда |
| `role` | эффективная роль (`-Role` ?? `-Agent`), только явная; профиль запуска `architect` на OpenCode сюда не пишется | роль не задана явно, на обоих runtime |
| `caller` | `-Caller`, затем `ORCA_ORCH_CALLER`, затем `unknown` | никогда |
| `runtime` | `kiro` или `opencode` | `auto`, где нет ни одного runtime |
| `model` | итоговый id (правило префикса ниже) | отказ до выбора модели |
| `dir` | `(Resolve-Path $dir).Path` | никогда |
| `spec` | `-Spec` | `-Spec` не передан |
| `exit` | `$r.code` процесса модели, число | модель не запускалась (в т. ч. `Agent not found`, хотя процесс `opencode` вышел с 1) |
| `status` | таблица ниже | никогда |
| `verdict` | `Get-VerdictFromText` по stdout модели | модель не запускалась или вердикта нет |
| `credits` | `$cr.credits` из `Get-KiroCredits` (Kiro) | OpenCode, несостоявшийся вызов, Kiro не вернул |
| `rub`, `tokensIn`, `tokensOut`, `cacheRead` | — | всегда (вне границ спеки) |
| `durationSec` | `[int][Math]::Round($sw.Elapsed.TotalSeconds)` вокруг `Invoke-Native` | модель не запускалась |
| `sessionId` | `$env:OPENCODE_SESSION_ID` вызывающего; сессия, запущенная скриптом, не записывается | переменная пуста |
| `fallback` | `kiro-missing` / `kiro-unauthorized` при фолбэке `auto` | иначе |

### `status`

| Значение | Условие | `exit` | Код процесса `spec` |
|---|---|---|---|
| `ok` | модель отработала, `$r.code -eq 0` | 0 | 0 |
| `failed` | `$r.code -ne 0` и не `unauthorized`; либо отказ `role-profile-missing` | число / `null` | 0 / 1 |
| `runtime-unavailable` | нужного runtime нет, модель не запускалась | `null` | 2 |
| `unauthorized` | Kiro: `$r.code -ne 0` и `$r.err` совпал с маркером | число | 0 |

Код процесса при `failed`/`unauthorized` остаётся 0, как сегодня: кондуктор читает `verdict`.

### Детектор `unauthorized`

- Поверхность — только `$r.err` (stderr Kiro), и только при `$r.code -ne 0`. `$r.out` и ответ модели не
  сканируются никогда.
- Маркеры — закрытая константа в скрипте, регистр не учитывается:
  `not logged in`, `please log in`, `login required`, `unauthorized`, `authentication failed`,
  `authentication required`, `no credits`, `out of credits`, `credit limit`.
  Список — исходный набор: точный текст ошибки Kiro на сбое авторизации в этой сессии не наблюдался
  (**assumption**). Исполнитель не расширяет его словами из ответов модели.
- Если Kiro пишет отказ в stdout, вызов получит `failed`, а не `unauthorized`: ошибка идёт в безопасную
  сторону (Kiro не отключается по ложному срабатыванию).

### Пауза `auto`

Выбор Kiro для `auto`: резолвер вернул существующий файл **и** (последняя читаемая строка журнала с
`runtime=kiro` не имеет `status=unauthorized` **или** её `at` старше 30 минут от `Get-NowIso`). Строки,
которые не разбираются как JSON или с неразбираемым `at`, пропускаются. Иначе — OpenCode с
`fallback=kiro-unauthorized`. Пауза снимается сама по времени; раньше её снимает только явный
`-Runtime kiro`, чья запись с другим статусом становится «последней строкой kiro». Внутри одной команды
вызов после `unauthorized` на OpenCode не повторяется (одна команда — одна строка).

## Порядок действий `Invoke-Spec`

1. `-Brief` пуст → `Fail bad-args` (как сегодня), без записи. (Брифа-файла, которого нет, здесь ещё не
   видно: он читается на шаге 5.)
2. Разбор аргументов (до любого побочного эффекта), все отказы `Fail bad-args`, без записи:
   - `-Runtime`: `$script:RuntimeGiven` ложно → `auto`; иначе только `auto|kiro|opencode`;
   - `-Caller` по шаблону `^(owner|conductor|unknown|agent:[A-Za-z0-9._-]+)$`;
   - `-Role` и `-Agent` оба заданы и различаются.
   Эффективная роль: `-Role`, иначе `-Agent`, иначе пусто.
3. `dir`: `-Scope` или текущий; нет → `dir-not-found` (как сегодня).
4. Механический этап `Invoke-SpecMechanical` и `spec-invalid` — как сегодня.
5. Если роль непуста — `Assert-AgentAllowed <роль> <resolved dir>` (как сегодня; `agent-replaced` без записи).
   Затем `$briefText = Resolve-Text $Brief`: **до выбора runtime**. Нечитаемый brief (`-Brief @<файл>`, файла
   нет) — `Fail file-not-found` (код `Resolve-Text`, не меняется; код процесса 1), без записи: ни резолверы
   runtime, ни модель не запускаются. Сегодня `Resolve-Text` стоит после `Assert-AgentAllowed` и перед
   `Get-KiroExe` (3569–3570), так что порядок «brief, затем runtime» сохраняется; запись со `status=failed`
   пишется только для вызова, у которого модель стартовала (или отказ `role-profile-missing` после выбора
   runtime).
6. Выбор runtime (`Find-RoleKiroExe`, `Find-RoleOpencodeExe`, пауза) → `runtime` и `fallback`; если
   запрошенного нет → запись `runtime-unavailable` и `Exit-Json` с кодом 2.
7. Профиль роли и запуск:
   - **Kiro:** если роль непуста, `Get-KiroAgentProfile` должен вернуть `applied`, иначе запись
     (`exit=null`, `status=failed`) + `Fail role-profile-missing`; профиль проверяется до запуска модели.
     Если роль пуста — как сегодня: `agentProfile=none`, профиль не применяется, предупреждения нет,
     `role=null`. Далее код ветки без изменений: `--model`, `--effort`, brief-файл, `Get-KiroCredits`.
   - **OpenCode:** `opencode run --standalone --agent <роль или architect> --auto --model <id> "<prompt>"`
     в `$dir` с тем же brief-файлом и prompt, что у Kiro; без явной роли профиль запуска `architect`
     (stdout `agent=architect`), а в записи `role=null`. `$r.code -ne 0` и `$r.err` содержит
     `Agent not found` → запись (`exit=null`, `durationSec=null`: модель не стартовала) +
     `Fail role-profile-missing`; это верно и для профиля запуска `architect`, если его вдруг нет.
      Без явной роли до запуска модели — одна строка stderr `implicit-role: running under architect
      (edit: allow), pass -Role spec-check for a read-only gate`; на Kiro такой строки нет.
8. Классификация `status`, запись строки, вывод JSON, нормальное завершение (код 0).

## Роль и `-Agent`

`-Agent` существует и остаётся: он питает `Assert-AgentAllowed`, `Get-KiroAgentProfile` и `--agent`, и
виден в stdout как `agent`/`agentProfile`. `-Role` — синоним того же значения для вызова роли. Один
параметр уходит в `--agent` на каждом runtime — эффективная роль; при расхождении `bad-args`.
`Assert-AgentAllowed` не заменяется.

Явная роль без профиля — отказ (`role-profile-missing`), а не подмена: запись и вывод не выдают вызов
под чужим профилем за роль. Неявная роль на Kiro остаётся сегодняшним поведением: профиля `architect`
у Kiro нет (факт 4), и отказ сломал бы сегодняшний гейт.

**Роль и профиль запуска.** `role` в записи — то, что вызывающий назвал явно. Профиль запуска — то, под
чем реально стартовал `--agent`: явная роль, а на OpenCode без неё `architect`. Они расходятся только в
этом случае; расхождение видно в stdout (`role=null`, `agent=architect`) и скрыто от метрик намеренно.
Решение принято в пользу `role=null` (а не нового поля `roleSource`): схема записи не растёт, метрики
роли по `role != null` не смешивают авторство спеки и гейты.

**Изменение для существующих вызывающих:** `spec -Agent <имя без профиля Kiro>` раньше шёл под профилем по
умолчанию с предупреждением, теперь падает `role-profile-missing`. Это касается и `spec -Agent backend`
на Kiro: `Get-KiroAgentProfile` для него возвращает `none`, поэтому он тоже падает
`role-profile-missing`. Вызовов `spec` с `-Agent` в AGENTS.md нет; гейты зовут `spec` без `-Agent`.

**Эффект фолбэка на OpenCode для гейта.** Гейт, ушедший с Kiro на OpenCode без `-Role`, запускается под
профилем `architect` (`edit: allow`) и перестаёт быть read-only, хотя на Kiro он без профиля. Поэтому гейт,
идущий на OpenCode, вызывается с явным `-Role spec-check` вместе с явным `-Runtime opencode`; правило
фиксирует AGENTS.md (требование 1.10) и относится **только к ветке OpenCode**. На Kiro роль не применяется:
профиля `spec-check` нет (факт 11), и `-Role spec-check` дал бы `role-profile-missing` на рабочем Kiro,
поэтому гейт на `auto` роли не передаёт (`role=null`, отказа нет — сегодняшнее поведение). Остаточный риск:
`auto`-гейт, ушедший фолбэком на OpenCode, идёт под `architect`; он виден по `implicit-role` в stderr и по
`fallback` в записи, а вызывающий, знающий о недоступности Kiro, повторяет форму `-Runtime opencode -Role spec-check`.

## Выбор модели

- Kiro: `$Model`, иначе `claude-sonnet-4.5` (без изменений).
- OpenCode: `$Model`, иначе `plusvibe/deepseek-v4.1-flash-1017`; если `$Model` задан без `/`, к нему
  добавляется `plusvibe/` — гейт `spec -Model claude-opus-5.5` при фолбэке уходит как
  `plusvibe/claude-opus-5.5`. Неизвестный id приводит к обычному `failed` (**assumption**: каталог
  PlusVibe содержит id с тем же написанием, что у Kiro; проверено только для `claude-opus-5.5` и
  `claude-sonnet-5.5` по `opencode.jsonc`).

## Новые функции скрипта

- `Find-RoleKiroExe` → путь или `$null`: если задана `ORCA_ORCH_KIRO_EXE` — только она (файл есть →
  путь, иначе `$null`, без перехода к `PATH`); иначе `PATH` (`kiro-cli`), затем `$KiroDefaultExe`.
- `Find-RoleOpencodeExe` → путь или `$null`: та же логика, что `Get-OpencodeExe` (686–693), но без `Fail`.
- `Exit-Json($Obj, [int]$Code)`: `Write-Json $Obj 5`, затем `exit $Code`. Форма вывода при коде 2 — как у
  `Write-Failure` (365–379) плюс поля вызова:
  `{"ok":false,"error":"…","code":"runtime-unavailable","hint":"…","role":…,"runtime":…,"caller":"…","status":"runtime-unavailable","fallback":…,"writeFailed":false}`
  (ключи именно в этом порядке; `writeFailed` — `true`, если запись строки не удалась; `warnings` добавляет
  `Write-Json` в конец, только если `Add-Warning` что-то добавил).
- `Write-RoleCall` → `$true`/`$false` (успех записи): собирает `[ordered]` с полями выше, одну попытку
  повторяет, ловит любое исключение, печатает `role-call-write-failed: <причина>` в stderr.
- `Read-LastKiroCall` → последняя читаемая строка журнала с `runtime=kiro` (разобрана как JSON, `at`
  разбирается; остальные пропускаются) или `$null`. Это та же формулировка, что в требовании 1.5 и в разделе
  «Пауза `auto`».

`Get-KiroExe` и `Get-OpencodeExe` не меняются: их читают другие команды, и `ORCA_ORCH_KIRO_EXE` на них
не влияет (это сознательно).

## Контракт stdout

`Invoke-Spec` печатает один JSON. Сегодняшние ключи остаются, переименование запрещено:
`kind`, `dir`, `model`, `agent`, `agentProfile`, `effort`, `exitCode`, `mechanical`, `credits`,
`creditsConfidence`, `creditsSource`, `verdict`, `tail`. Добавляются: `role`, `runtime`, `caller`,
`status`, `fallback`, `writeFailed`. Ключа `spec` в stdout нет и он не добавляется: поле `spec` — только
в записи. `role` в stdout равен полю `role` записи (`null` без явной роли). В ветке OpenCode:
`agent` — профиль запуска (без явной роли `architect`), `agentProfile = "applied"`, `effort`, `credits`, `creditsConfidence`,
`creditsSource` — `null`, остальные ключи те же. Отказ `role-profile-missing` идёт обычным выводом
`Write-Failure` с `Extra` (точная форма ниже, «Отказ `role-profile-missing`»). `exitCode` в stdout — тот же `$r.code`, что поле `exit` в записи; единственное исключение —
`Agent not found`: там запись `exit=null` (модель не стартовала), а stdout `exitCode=1` (код процесса `opencode`).

### Отказ `role-profile-missing` (stdout, ключ за ключом)

Вызов: сначала `Write-RoleCall` (результат — `$wf = -not $ok`), затем
`Fail 'role-profile-missing' <message> <hint> @{ role = <роль>; runtime = <runtime>; status = 'failed'; writeFailed = $wf }`.
`Write-Failure` (365–379) строит `[ordered]`: `ok`, `error`, `code`, `hint`, затем ключи `Extra` в порядке
`role`, `runtime`, `status`, `writeFailed` (ни один из них не совпадает с уже существующим ключом, поэтому
ничего не отбрасывается), затем `warnings` — только если `Add-Warning` что-то добавил. Итог, ровно:

```json
{"ok":false,"error":"role profile 'no-such-role' is not available on opencode","code":"role-profile-missing","hint":"declare the profile (opencode.jsonc agent, or ~/.kiro/agents for kiro) or call without -Role","role":"no-such-role","runtime":"opencode","status":"failed","writeFailed":false}
```

`error` — строка `role profile '<роль>' is not available on <runtime>`, `hint` — строка выше дословно;
`role` — непустая эффективная роль (отказ бывает только для явной роли); `runtime` — `kiro` или
`opencode`; `status` — всегда `failed`; `writeFailed` — `true`, если запись строки не удалась. Ключей
`caller`, `fallback`, `model`, `exitCode` в этом выводе нет (они — в записи). Код процесса 1.

Отказ `runtime-unavailable` (код 2) идёт через `Exit-Json`, не через `Write-Failure`; его ключи перечислены
в разделе «Новые функции скрипта».

## Clarifications

- **Открытых вопросов нет.** Единственное прежнее допущение — берёт ли `opencode run --agent` агента с
  `mode: "subagent"` — проверено 28.11.2026 на этой машине:
  `opencode run --standalone --agent spec-check --auto --model plusvibe/deepseek-v4.1-flash-1017 "<prompt>"`
  → код 0, баннер `spec-check · deepseek-v4.1-flash-1017`, агент ответил (факт 10). Приёмка задачи 1
  (шаг 11) подтверждает то же через сам `spec`: запись со `role=spec-check`.
- Остальные неизвестные вынесены в раздел `## Assumptions` ниже.

## Assumptions

Допущения, не проверенные на этой машине; ни одно не блокирует одобрение.

1. **Список маркеров `unauthorized`** — исходный набор (раздел «Детектор `unauthorized`»); точный текст
   ошибки Kiro при сбое авторизации не наблюдался. Риск переделки: если реальный текст другой, Kiro-вызов
   получит `failed`, а не `unauthorized`, и пауза не включится; правка — один массив констант в
   `Invoke-Spec`, схема записи и контракт stdout не меняются.
2. **Написание id моделей PlusVibe** — каталог содержит id с тем же написанием, что у Kiro (проверено только
   для `claude-opus-5.5` и `claude-sonnet-5.5` по `opencode.jsonc`). Риск переделки: для непроверенного id
   правило префикса `plusvibe/` даёт `failed`; правка — таблица соответствий в одном месте выбора модели,
   остальной контракт не меняется.

3. **Словарь `caller`** — решение принято здесь, реализация — в `role-calls-ingest`. Писатель хранит
   `owner | conductor | agent:<name> | unknown` (`-Caller`, `ORCA_ORCH_CALLER`). Существующий резолвер
   `caller_of` (`harness/views/sessions.py:165-187`) печатает `owner`, `conductor`, `automation`, `probe`,
   `unknown`, `owner (via <agent>)`, `<agent> (role call)`. Соответствие записи → сессии, живущее в ingest
   (код ingest, не писателя и не `views`): `owner`→`owner`, `conductor`→`conductor`, `unknown`→`unknown`,
   `agent:<name>`→`<name> (role call)`. `automation` и `probe` — значения `origin` сессии: писатель их не
   порождает (`-Caller automation|probe` — `bad-args`), соответствия для них нет и ingest не изобретает его;
   `owner (via <agent>)` получается разбором родителя сессии, а не из записи. Риск переделки: если ingest
   решит иначе, меняется одна таблица в нём; схема записи и stdout не меняются.

## Отложено

- **Ingest в `dispatches`:** `dispatches.task_key` `NOT NULL` (`schema.py:37`), колонки `caller` нет,
  писатель — `commands.py` (требует `--task`).
- **Источник `hbm matrix` / `views/agents.py`:** там `session_facts`; `views/agents.py:39-44` фиксирует
  отсутствие читателя `roleCalls`.
- **Цена вызова:** для OpenCode считается из `sessions` отдельной спекой; поэтому `rub`/токены — `null`.

## Риски

- **Профиль Kiro:** неявная роль на Kiro остаётся без профиля; метрики роли для таких строк строятся по
  `role != null`. На OpenCode неявная роль тоже даёт `role=null`, так что строки без роли одинаковы на
  обоих runtime.
- **Фолбэк-гейт под редактирующим профилем (протокол, не метрика):** Opus-гейт без `-Role`, ушедший на
  OpenCode, идёт под `architect` с `edit: allow` и теряет read-only. Смягчение — явный `-Role spec-check`
  в вызове (только для ветки OpenCode, см. «Эффект фолбэка») и правило в `AGENTS.md`; сама команда роль не
  подменяет. `run --agent` принимает агента с `mode: "subagent"` — это измеренный факт 10, не допущение;
  остаётся `auto`-гейт без роли, который виден по `implicit-role` и `fallback`.
- **Префикс `plusvibe/`:** правило «id без `/`» не покрывает каталожные id с вендором
  (`google/gemini-4-argon`, `z-ai/glm-5.3`, `deepseek/deepseek-v4-pro-0813`): такой `-Model` уйдёт без
  префикса и даст `failed`; вызывающий пишет `plusvibe/…` сам. Сознательно не расширяется.
- **Детектор `unauthorized`** опирается на неподтверждённый список маркеров (assumption выше); цена
  промаха — `failed` вместо паузы.
- **Файл вне git:** `orca-orch.ps1` не версионируется; исполнитель сохраняет копию до правок, а отчёт
  содержит фрагменты изменённых функций.
- **Параллельная запись:** `AppendAllText` не атомарна между двумя одновременными вызовами; строка
  короткая, одна повторная попытка покрывает `IOException`, но смешение строк теоретически возможно.
- **`opencode` без `Agent not found`:** детектор привязан к измеренному тексту; если версия CLI изменит
  его, вызов под несуществующей ролью станет обычным `failed`, а не `role-profile-missing`.

## Приёмка (общая)

Все проверки идут под временным состоянием, живой журнал не трогается:

```powershell
$env:ORCA_ORCH_STATE = "$env:TEMP\rc\orca-orch.json"
New-Item -ItemType Directory -Force "$env:TEMP\rc" | Out-Null
"Reply with exactly one line: APPROVED. Do not read or edit any file." | Set-Content "$env:TEMP\rc\b.txt"
$o = 'C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1'; $repo = 'E:\my-projects\harness-dashboard'
$j = "$env:TEMP\rc\harness-role-calls.jsonl"
```

Скрипт запускается **дочерним процессом**, а не из той же сессии PowerShell:
`cmd /c "powershell -NoProfile -File $o spec … 2>$env:TEMP\rc\err.txt"` (код — `$LASTEXITCODE` после
`cmd /c`: `cmd` оказывается в цепочке, и `$LASTEXITCODE` равен коду дочернего `powershell` только когда
сам `cmd` отработал — исполнитель проверяет, что `err.txt` не содержит сообщений `cmd` вроде
`is not recognized`, а код не `9009`/`1` от самого `cmd`) либо `Start-Process powershell -ArgumentList … -RedirectStandardError
"$env:TEMP\rc\err.txt" -RedirectStandardOutput "$env:TEMP\rc\out.txt" -Wait -PassThru`, код берётся из `.ExitCode`.
Запуск `powershell … 2> err.txt` прямо из родительского PowerShell 5.1 не используется: он заворачивает stderr
потомка в `ErrorRecord` и дописывает к первой строке префикс `powershell.exe : ` и блок `CategoryInfo`; с
`cmd /c` и с `Start-Process` этого префикса в `err.txt` быть не должно (его появление — ошибка способа запуска, а не
скрипта). Причина дочернего процесса: `Add-Warning` пишет через `[Console]::Error.WriteLine`, и `2> file` внутри того
же процесса PowerShell 5.1 этот поток не перехватывает; дочерний процесс к тому же делает код выхода честным. Все
проверки stderr (шаги 2, 8, 11, 12) читают `$env:TEMP\rc\err.txt`; записи `harness-role-calls.jsonl` не зависят
от способа запуска.

Подробные команды и ожидания — в задаче 1 в `tasks.md`.
