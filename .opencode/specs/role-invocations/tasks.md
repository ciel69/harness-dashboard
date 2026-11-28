# Implementation Plan: role-invocations

Status: deferred (owner decision 2026-11-27) — do not gate or dispatch until the owner asks; the
metric half already exists in the bot (`hbm matrix`, `calls` in `hbm agent`), and what remains needs
`orca-orch` and dashboard changes plus a paid Kiro route. Tracked as item 9.

Mode: stabilise

_Tests: mvp_

## Overview

Сначала контракт и запись (одна функция, пишущая JSONL при любом исходе), затем ingest в `dispatches`, затем метрики и документация правил. Ветка Kiro остаётся рабочей: при её возврате `-Runtime auto` снова выбирает её без ручного вмешательства.

## Tasks

- [ ] 1. CLI и запись вызова
  - Файлы: `~/.config/opencode/scripts/orca-orch.ps1`.
  - Добавить `-Role`, `-Runtime auto|kiro|opencode`, `-Model`, `-Caller` к `spec`; `-Runtime auto` = Kiro при доступном бинарнике и последней kiro-записи без `kiro-unauthorized`, иначе OpenCode с `fallback=kiro-unavailable`; явный `-Runtime kiro` при недоступном Kiro = `exit 2`, код `runtime-unavailable`, подсказка `-Runtime opencode`.
  - Вызов OpenCode-ветки: `opencode run --agent <role> --model <id> --file <briefFile>`; если `--agent` не поддерживается установленной версией — warning `agent-flag-missing` и вызов с `--model`, роль не подменяется.
  - Функция `Write-RoleCall` дописывает одну строку в `~/.config/opencode/state/harness-role-calls.jsonl` по контракту из design.md при успехе, ошибке модели и ошибке runtime; `caller` обязателен в каждой строке: `-Caller`, иначе `ORCA_ORCH_CALLER`, иначе `unknown`; `owner` ставится для интерактивного запуска, даже если сессия работала под `build`/`conductor`.
  - Проверка: `orca-orch.ps1 spec -Runtime kiro -Brief @b.md` при отключённом Kiro даёт `exit 2` и строку в JSONL; `-Runtime opencode -Caller owner` даёт строку с `runtime=opencode` и `caller=owner`; повторный запуск не перезаписывает предыдущие строки; ни одна строка не содержит `caller=null` или пустой `caller`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 4.1, 4.2, 4.3_

- [ ] 2. Ingest записей в журнал
  - Файлы: `harness/journal_writer/backfill.py`, `tests/test_ingest.py`.
  - Читатель `role-calls`: маппинг строки в `dispatches` (`id = "role:" + sha1(at+role+runtime+model)[0:16]`, `role='spec'`, `agent=role`, `started_at=at`, `finished_at=at+durationSec`, `status` из `exit`, `credits`, `cost_rub=rub`), `INSERT OR REPLACE`; событие `events.kind='role-call'`.
  - Тест на фикстуре из трёх строк (успех, провал, `unknown` caller): три строки `dispatches`, повторный ingest — те же три.
  - Проверка: `py -3 serve.py --selftest` зелёный; `tests/test_ingest.py` зелёный.
  - _Requirements: 3.1, 3.5_

- [ ] 3. Метрики роли в боте
  - Файлы: `C:\Users\alex4\.orca\bots\harness-boss\bin\hbm.py`, `memory\hbm-cli.md`.
  - `hbm agent <role>` добавляет блок `calls` из `harness-role-calls.jsonl` (по модели и вызывающему) — читается напрямую, работает до ingest; `hbm matrix` остаётся источником после ingest.
  - `hbm matrix <role> --pipeline` оставляет только роль-вызовы (`conductor`, `agent:<name>`); полный вывод помечает интерактивные строки `owner*` и никогда не суммирует их с пайплайном; каждый агрегат несёт разбивку по вызывающему.
  - Проверка: `hbm agent architect` на реальном файле печатает ≥1 группу; `hbm matrix architect --pipeline` не содержит строк `owner*`; `hbm matrix architect` показывает `owner`, `owner (via X)` и `X (role call)` разными строками; `py -3 bin\test_hbm.py` → `SMOKE ok`.
  - _Requirements: 3.2, 3.3, 3.4, 3.6, 3.7, 3.8_

- [ ] 4. Правила выбора runtime
  - Файлы: `~/.config/opencode/AGENTS.md`.
  - В таблицу «Implementation runtime» добавить строку: spec authoring/гейт исполняются на Kiro, при недоступном Kiro — на OpenCode с моделью из `-Model` (по умолчанию `plusvibe/deepseek-v4.1-flash-1017`), роль и требования к вердикту не меняются; явный `-Runtime kiro` не подменяется.
  - Проверка: раздел описывает `auto` и явный выбор, совпадает с поведением задачи 1.
  - _Requirements: 4.1, 4.2, 4.3_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3", "4"] }
  ]
}
```

## Notes

- Задача 1 меняет файл вне git-репозитория (`~/.config/opencode/scripts`), поэтому диф задачи 1 прикладывается как файл целиком в отчёт, а не как `git diff`.
- Порог «Kiro недоступен» держится на последней записи JSONL с `runtime=kiro`; ручной флаг `-Runtime` всегда главнее автоматики.
- Двойной счёт стоимости (сессия OpenCode + запись вызова) — известный риск, зафиксирован в design.md; в задаче 2 строки с `sessionId` помечаются, чтобы `hbm cost` мог их исключать.
