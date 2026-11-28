# Implementation Plan: role-invocations

Mode: stabilise

_Tests: mvp_

## Overview

Одна механика: `orca-orch.ps1 spec` получает выбор runtime и записывает каждый вызов в
`harness-role-calls.jsonl`. Две задачи: сама команда (файл вне git) и правило выбора runtime в
`AGENTS.md`. Ingest в `dispatches`, переключение источника `hbm`/`views` и цена вызова сознательно вне
этой спеки — причины в Non-Goals `requirements.md` и в разделе «Отложено» `design.md`.

`_Tests: mvp` означает: тестов на PowerShell-скрипт вне репозитория не пишем, приёмка — команды и их
вывод. Поэтому у обеих задач стоит `_Tests: no` с причиной, а не молчание.

Исполнитель задачи 1 до правок сохраняет копию: `Copy-Item $o "$env:TEMP\rc\orca-orch.before.ps1"`.
Брифы исполнителя запрещают `orca-orch`, самопроверку и самогейт.

## Tasks

- [x] 1. `spec`: выбор runtime и запись вызова
  - Файлы: `C:\Users\alex4\.config\opencode\scripts\orca-orch.ps1` — только `param()` (добавить
    `[string]$Role`, `[string]$Caller`; умолчание `[string]$Runtime = 'opencode'` и `$Model` не трогать),
    строка `$script:RuntimeGiven = $PSBoundParameters.ContainsKey('Runtime')` рядом со строкой
    `$script:BaseGiven`, `function Invoke-Spec` и новые функции `Find-RoleKiroExe`,
    `Find-RoleOpencodeExe`, `Exit-Json`, `Write-RoleCall`, `Read-LastKiroCall` (других новых функций нет). Все
    остальные функции скрипта, кроме `Invoke-Spec`, не меняются ни на символ — включая общий код `Fail`,
    `Write-Failure`, `Get-VerdictFromText`, `Invoke-Native`, `Get-KiroCredits`, `Assert-AgentAllowed`,
    `Get-KiroAgentProfile`, `New-Dispatch`, `Get-KiroExe`, `Get-OpencodeExe`, `Invoke-Converge`, `Invoke-Start`,
    `Invoke-Gate`, `Invoke-Close` (тела целиком, включая `Fail 'spec-deferred'` внутри `Invoke-Start` и
    `Invoke-Converge`), верхнеуровневый `catch` с `exit 1` и ветки `switch ($Command)` для `start`, `gate`,
    `close`, `converge`. Код `role-profile-missing` получается без правки `Assert-AgentAllowed` и
    `Get-KiroAgentProfile`: проверка профиля делается внутри `Invoke-Spec`.
  - Контракт дословно — `design.md`: таблица полей записи, таблица `status`, детектор `unauthorized`
    (только `$r.err`, закрытый список маркеров), пауза 30 минут, порядок действий `Invoke-Spec`,
    правило префикса `plusvibe/`, «Контракт stdout». Код 2 — только через `Exit-Json`; `role-profile-missing` —
    `Fail` с кодом 1 после записи строки. Код процесса `spec` при `failed`/`unauthorized` остаётся 0.
  - Приёмка (команды из «Приёмка (общая)» в `design.md`; `spec` запускается дочерним процессом
    `cmd /c "powershell -NoProfile -File $o spec … 2>$env:TEMP\rc\err.txt"` (код из `$LASTEXITCODE`) или
    `Start-Process … -RedirectStandardError … -Wait -PassThru` (код из `.ExitCode`); прямой `powershell … 2> err.txt`
    из родительского PowerShell 5.1 не используется — префикс `powershell.exe : ` и `CategoryInfo` в `err.txt` при
    допустимой форме не ожидаются; stderr-проверки читают этот файл; затем строго в этом порядке: каждый шаг
    опирается на состояние `$j` после предыдущих; заглушки и шаги с явным `-Runtime` не зависят от паузы):
    1. `$env:ORCA_ORCH_KIRO_EXE='Z:\nope\kiro-cli.exe'`, затем дочерний процесс
        `cmd /c "powershell -NoProfile -File $o spec -Brief @$env:TEMP\rc\b.txt -Scope $repo -Runtime kiro 2>$env:TEMP\rc\err.txt"`
       → `$LASTEXITCODE -eq 2`, JSON `code: runtime-unavailable`; последняя строка `$j`:
       `status=runtime-unavailable`, `exit=null`, `runtime=kiro`.
    2. `Remove-Item Env:ORCA_ORCH_KIRO_EXE`, затем дочерний процесс
        `cmd /c "powershell -NoProfile -File $o spec -Brief @$env:TEMP\rc\b.txt -Scope $repo -Runtime opencode -Caller owner -Model plusvibe/deepseek-v4.1-flash-1017 2>$env:TEMP\rc\err.txt"`
       → код 0, строка: `runtime=opencode`, `caller=owner`, **`role=null`**, `exit=0`, `rub=null`;
       в stdout `agent=architect`, `role=null`, `agentProfile=applied` (профиль запуска виден только там);
        stderr содержит ровно одну строку `implicit-role:`.
    3. `-Runtime opencode -Role no-such-role` → код 1, `code: role-profile-missing`, строка со `status=failed`,
       `exit=null`, `durationSec=null`; stdout этого отказа — ровно восемь ключей в порядке `ok`, `error`, `code`, `hint`,
       `role`, `runtime`, `status`, `writeFailed` (`design.md`, «Отказ `role-profile-missing`»; без `caller`/`fallback`;
       `warnings` последним только если он был); `-Role architect -Agent backend` → код 1, `code: bad-args`, число строк
       в `$j` не выросло; `-Brief @$env:TEMP\rc\nope.txt` (файла нет) → код 1, `code: file-not-found`, число строк в
       `$j` не выросло, `ORCA_ORCH_KIRO_EXE` на несуществующий путь при этом не приводит к `runtime-unavailable`
       (brief читается до выбора runtime).
    4. `ORCA_ORCH_KIRO_EXE` на несуществующий путь, `-Runtime` не передан → `runtime=opencode`,
       `fallback=kiro-missing`, `role=null`.
    5. Пауза (реальный Kiro, один дешёвый вызов): дописать в `$j` строку с `runtime=kiro`,
       `status=unauthorized`, `at=[DateTime]::UtcNow.ToString('o')` (ровно тот формат, что даёт `Get-NowIso`, строка 782
        скрипта; в родительской сессии функция недоступна) и запустить без флагов при доступном Kiro →
       `runtime=opencode`, `fallback=kiro-unauthorized`; заменить `at` на момент 31 минуту назад →
       `runtime=kiro`, `fallback=null`.
    6. Заглушки Kiro (без оплаты), **оба вызова с явным `-Runtime kiro`**: после первой заглушки последняя
       kiro-строка — `unauthorized`, и вызов без `-Runtime` ушёл бы на OpenCode по паузе. Путь заглушки —
       `ORCA_ORCH_KIRO_EXE`. (a) `.cmd`, пишущий `Error: not logged in` в stderr и выходящий с 1 →
       `status=unauthorized`, `runtime=kiro`, код процесса `spec` 0; (b) `.cmd`, пишущий `unauthorized` в
       stdout и выходящий с 0 → `status=ok` (не `unauthorized`), `runtime=kiro`, код 0;
       (c) отдельная заглушка `stub-marker.cmd` (не (a) и не (b)), которая при запуске пишет файл-маркер
        `$env:TEMP\rc\stub-ran.txt` и **заканчивается строкой `exit /b 0`** (иначе `status=ok` во втором
        вызове шага 12 ни на чём не держится), плюс
       `-Runtime kiro -Role no-such-role` → код 1, `code: role-profile-missing`, строка со `status=failed`,
       `exit=null`, `runtime=kiro`; маркер не создан (модель не стартовала: профиль проверен до запуска).
       Поле `credits` в этом шаге не проверяется: `Get-KiroCredits` может подхватить параллельную живую
       сессию в том же каталоге.
    7. Два вызова подряд (`-Runtime opencode`) → в `$j` на две строки больше, хеш первой строки не изменился.
    8. Ошибка записи: `New-Item -ItemType Directory "$env:TEMP\rc\harness-role-calls.jsonl"` до вызова
       (`-Runtime opencode`) → stderr `role-call-write-failed:`, JSON `writeFailed: true`, код 0, результат
       вызова сохранён.
    9. Регресс: `Select-String -Path $o -Pattern "\[string\]\$Runtime = 'opencode'"` находит строку;
        `[Parser]::ParseFile` — ноль ошибок; механически, и **именно это сравнение, а не список hunk'ов, решает
        требование 1.12**: (a) через `FindAll(…, $true)` по `FunctionDefinitionAst` берутся ВСЕ функции из
        `$env:TEMP\rc\orca-orch.before.ps1` кроме `Invoke-Spec`. **Имена в скрипте не уникальны**:
        `Resolve-DispatchModel` объявлена дважды (в `before` строки 1207 и 1925), и словарь по имени хранит только
        последнюю, поэтому правка первой копии прошла бы проверку. Функции поэтому сопоставляются по паре
        **(имя, порядковый номер вхождения)**, где номер — позиция среди одноимённых функций, отсортированных по
        `StartLineNumber`; для каждого имени число вхождений в `before` и в `$o` должно совпасть (для
        `Invoke-Spec` — одно и там и там; любая лишняя или пропавшая копия — нарушение). Каждая пара должна
        иметь `.Extent.Text`, посимвольно равный `before` — в том числе общий код, от которого зависят `start`, `gate`,
        `close` и сам `spec`: `Fail`, `Write-Failure`, `Get-VerdictFromText`, `Invoke-Native`, `Get-KiroCredits`,
        `Assert-AgentAllowed`, `Get-KiroAgentProfile`, `New-Dispatch`, `Get-KiroExe`, `Get-OpencodeExe`,
        `Invoke-Converge`, `Invoke-Start`, `Invoke-Gate`, `Invoke-Close` (имена — примеры, проверка идёт по всему
        списку функций `before`, а не по ним); (b) в `$o` допустимы только новые имена функций из пяти, которые
        добавляет задача: `Find-RoleKiroExe`, `Find-RoleOpencodeExe`, `Exit-Json`, `Write-RoleCall`,
        `Read-LastKiroCall` (предупреждение `implicit-role` выводит существующий `Add-Warning`, отдельной функции
        под него нет); любое другое новое имя — нарушение; вложенные функции внутри `Invoke-Spec` и других функций **не
         объявляются** (`FindAll` рекурсивен и посчитает их новым именем); (c) верхнеуровневый `catch` с `exit 1` в конце скрипта
        (в `before` строки 4269–4271) и четыре ветки `switch ($Command)` — `'start' { Invoke-Start }`,
        `'gate' { Invoke-Gate }`, `'close' { Invoke-Close }` (в `before` строки 4178, 4203, 4207) и
        `'converge' { Invoke-Converge }` (4218) — в `before` и в `$o` совпадают слово в слово (логика `start`,
        `gate`, `close` живёт в функциях, а `Fail 'spec-deferred'` — внутри `Invoke-Start` и `Invoke-Converge`,
        поэтому отдельной ветки `spec-deferred` в `switch` нет); (d) **верхнеуровневые операторы**: каждый элемент
          `EndBlock.Statements` корневого `ScriptBlockAst` (в `before` их 18 верхнеуровневых, не считая функций; исполнитель
          сверяет **имена**, а не число; порядок и строки в `before` проверены `Parser.ParseFile`: 1 `$ErrorActionPreference = 'Stop'` (123);
          2 `try` смены консольной кодировки (126); 3 `if ($env:ORCA_ORCH_STATE) … else …` для `$StatePath` (131);
          4 `$StateDir` (133); 5 `$DispatchRoot` (134); 6 `$LockPath` (135); 7 `$KiroDefaultExe` (136);
          8 `$HarnessDbCli` (139); 9 `$Utf8NoBom` (140); 10 `$Utf8Bom` (141); 11 `$script:Warnings` (142);
          12 `$script:BaseGiven` (144); 13 `$script:StateMigrated` (145); 14 `$script:HarnessDbPython` (414);
          15 `$script:HarnessDbReady` (415); 16 `$script:HarnessDbTasks` (417); 17 `$script:RunBound` (1733);
          18 завершающий `try`/`catch` (4162; он покрыт пунктом (c), остальные 17 — этим пунктом), который не
         функция и не завершающий `try`/`catch` (его покрывает (c)), в `$o` должен совпасть по `.Extent.Text` с
         `before`, оператор за оператором в порядке следования; число таких операторов в `$o` равно числу в
         `before` плюс ровно один (счёт без завершающего `try`/`catch`: 17 в `before`, 18 в `$o`) — присваивание `$script:RuntimeGiven = …`; любое другое добавление, удаление или
         правка — нарушение (от них зависят `start`, `gate`, `close`, `converge`); (e) **блок `param()`**: для каждого
         параметра, кроме двух новых — `$Role` и `$Caller`, — имя, атрибуты, тип и значение по умолчанию (включая
         `$Model`, которое заморожено требованием 1.12) в `$o` посимвольно равны `before` (сравнивается
         `.Extent.Text` каждого `ParameterAst`); новых параметров ровно два, других нет. Отчёт содержит (i) для
         КАЖДОЙ функции из (a) строки `StartLineNumber`–`EndLineNumber` в `before` и в `$o` и результат сравнения
         `Extent.Text` (`равны`/`различаются`), полученные через `FindAll`, а не со слов исполнителя, — в том числе
         **обе** `Resolve-DispatchModel` с их строками (вхождения 1 и 2) и вердиктом по каждой; (ii) список имён
         новых функций в `$o`; (iii) текст четырёх веток `switch` и блока `catch` из `before` и из `$o` рядом;
         (iv) список сравнённых операторов из (d) (номер, первая строка текста, строка в `before`, `равны`/`различаются`)
         и единственный добавленный; (v) таблицу параметров из (e): имя, `before`, `$o`, вердикт, и два новых;
         слово «не затрагивает» без этих данных не принимается. Номера строк изменённых hunk'ов (`git diff --no-index --unified=0 <before> $o`, старая
        сторона) отчёт тоже приводит, но они лишь справка: при расхождении с (a)–(c) верно сравнение
        `Extent.Text`; диапазоны берутся из `before`, а не из изменённого файла.
    10. `Remove-Item $j -Recurse -Force` (файл остался от шагов 1–8, плюс каталог-ловушка шага 8), затем
        `Remove-Item Env:ORCA_ORCH_KIRO_EXE`; без флагов, при доступном Kiro и `-Brief` на `b.txt` →
        `runtime=kiro`, `role=null`, `fallback=null`; в `$j` ровно одна строка (поведение Kiro-ветки сохранено,
        предупреждения о профиле нет, `agentProfile=none`); вызов НЕ падает `role-profile-missing`, stderr не
         содержит `implicit-role` (на Kiro неявная роль — сегодняшнее поведение; доказывает требование 1.4:
         сегодняшний вызов без роли не ломается).
    11. OpenCode, явная read-only роль (факт 10 в `design.md` измерен напрямую, здесь — через `spec`):
         `-Runtime opencode -Role spec-check -Caller conductor` на `b.txt` → код 0, строка `$j`: `role=spec-check`,
         `runtime=opencode`, `exit=0`; stdout `agent=spec-check`, `role=spec-check`, `agentProfile=applied`; stderr
         БЕЗ `implicit-role`. Отчёт содержит stdout `agent`, `agentProfile`, `exitCode`, stderr дословно и строку из `$j`.
     12. Граница Kiro (требования 1.4 и 1.9): заглушка `stub-marker.cmd` (с `exit /b 0`, см. шаг 6) через `ORCA_ORCH_KIRO_EXE`,
         `-Runtime kiro -Role spec-check` → код 1, `role-profile-missing`, маркер не создан (роль на Kiro не
         применяется, поэтому AGENTS.md не велит передавать её на `auto`); тот же вызов без `-Role` →
         `status=ok`, `role=null`, код 0, stderr без `implicit-role` и без `role-profile-missing`.
         Если на шагах 11–12 stderr покажет неожиданный отказ или подмену агента — исполнитель не правит
         спеку, а сообщает это вопросом.
  - _Type: backend_
  - _Tests: no_ (скрипт вне git, раннера тестов для него нет; приёмка — вывод команд из списка выше).
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 1.11, 1.12, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11_

- [x] 2. Правило выбора runtime в AGENTS.md
  - Файлы: `C:\Users\alex4\.config\opencode\AGENTS.md` — таблица «Implementation runtime» и один
    абзац под ней.
  - Строка: авторство спеки и гейт исполняются на Kiro; при недоступном Kiro (или паузе 30 минут после
    `unauthorized`) — на OpenCode с моделью из `-Model` (по умолчанию `plusvibe/deepseek-v4.1-flash-1017`;
    id без `/` получает префикс `plusvibe/`); бриф и требования к вердикту не меняются; роль без `-Role`: на Kiro — без профиля, на OpenCode — профиль `architect` с правом правки (в записи `role=null`), поэтому эффективный профиль при фолбэке меняется, а гейт, идущий на OpenCode, обязан вызываться с явным `-Runtime opencode -Role spec-check` (read-only), иначе он теряет read-only (команда печатает stderr-предупреждение `implicit-role`); правило относится только к ветке OpenCode: на Kiro роль не применяется (профиля `spec-check` нет), гейт на `auto` роли не передаёт, а `-Role spec-check` на Kiro дал бы `role-profile-missing`; явный
    `-Runtime kiro` не подменяется и падает кодом 2 `runtime-unavailable`; явная роль без профиля —
    код 1 `role-profile-missing`, а не вызов под чужим профилем; каждый вызов дописывается в
    `harness-role-calls.jsonl` в каталоге состояния.
  - Приёмка: формулировка совпадает с поведением задачи 1; названы оба кода (`2` и `1`), пауза, префикс (и что `google/…`, `z-ai/…` id префикс не получают), правило `-Runtime opencode -Role spec-check` для гейта только на OpenCode (и явно — что на Kiro роль не передаётся)
    и путь файла записей.
  - _Type: docs_
  - _Tests: no_ (документ).
  - _Requirements: 1.10_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"], "dependsOn": [0] }
  ]
}
```

## Notes

- Задача 1 меняет файл вне git-репозитория, поэтому диф прикладывается фрагментами функций в отчёте.
- Шаги приёмки с запуском модели: 2, 4, 5, 7, 10, 11 — по одному короткому вызову (OpenCode на flash — копейки,
  Kiro в шагах 5 и 10 — доли кредита); шаги 1, 3, 6, 8, 9, 12 идут на заглушках или отказываются до запуска
  модели.
- Порог «Kiro недоступен» держится на `status=unauthorized` в последней kiro-строке не старше 30 минут;
  обычный `failed` Kiro не отключает, иначе один сетевой сбой сжёг бы оплаченный runtime.
- Шаг 5 — единственный шаг приёмки, которому нужен настоящий платный вызов Kiro. Если Kiro недоступен, приёмка
  **останавливается** и сообщает об этом владельцу; шаг не заменяется заглушкой (заглушки шага 6 проверяют
  другое — классификацию `status`, а не выбор по паузе при реальном бинарнике).
- Разбор `cmd /c "… 2> err.txt"`: `cmd` стоит в цепочке, `$LASTEXITCODE` равен коду дочернего `powershell` только
  когда сам `cmd` отработал; исполнитель проверяет, что `err.txt` не содержит сообщений `cmd` (`is not recognized`),
  а код не `9009` от самого `cmd`.
- Словарь `caller` записи (`owner | conductor | agent:<name> | unknown`) не совпадает с `caller_of`
  (`harness/views/sessions.py:165-187`); соответствие (`agent:<name>` → `<name> (role call)`, остальные как есть;
  `automation`/`probe` писатель не порождает) записывает ingest — `requirements.md` 2.5, `design.md` Assumptions 3.
- История гейтов: T3 Opus принял дизайн пять раз; последние два раунда касались текста приёмки и словаря. Владелец
  закрыл цикл без финального гейта 2026-11-28; контроль — глубокий diff-гейт, который обязан проверить
  доказательство нетронутого кода из шага 9 и соответствие `caller` (словарь писателя и таблица для ingest).
- Ingest и метрики вынесены в следующую спеку: `dispatches.task_key` (`NOT NULL`), отсутствующая
  колонка `caller` и писатель `commands.py` требуют решения до маппинга.
- **Converge 2026-11-28:** verdict `CONVERGED`, gaps 0. Task 1 was accepted by the deep diff gate (`reviewer-deep`, OpenCode sonnet-5.5, `d-20261128145234039-cccbbd`, APPROVED): the untouched-code proof passed - 147 functions byte-equal except `Invoke-Spec`, exactly the five new names, one added top-level statement, two added parameters - and the `caller` vocabulary was checked against `harness/views/sessions.py:165-187`. Task 2 went through the same gate: the routine reviewer could not judge a diff outside git (it ran `git diff` and stopped) and was escalated; its three wording defects were fixed before approval. Acceptance steps 5 and 10 (a real paid Kiro call) were NOT run: Kiro is unavailable (`ServerConnectionResetError`), so the acceptance stops there, as this spec requires.
