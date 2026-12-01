# Implementation Plan: agents-presence

Mode: stabilize

## Overview

Одна задача, одна волна. Это та самая задача 1 спеки `agents-live`, уже исполняемая воркером: содержимое не меняется, уточнён только источник строк (R2) — чтение `journalSessions` расширяется шестью колонками вместо перехода на широкое `journal`, потому что так опубликована таблица блоков и так её сверяет `test_blocks_complete`.

## Tasks

- [x] 1. Блок `agents.presence`: сессии, возраст, матрица «агент × проект»
  - Файлы: `harness/views/presence.py` (**новый**), `harness/app/blocks/collectors/presence.py` (**новый**), `harness/sources/journal.py` (только `SESSION_COLUMNS`), `harness/app/blocks/registry.py`, `harness/views/volatile.py`, `tests/test_views_presence.py` (**новый**), `tests/test_blocks_complete.py`, `tests/test_http.py`, `tests/fixtures/golden/state.json`, `tests/fixtures/golden/selftest.txt`. Строка `agents.presence` в таблице `.opencode/specs/live-dashboard/design.md` в файлы задачи **не входит**: её пишет architect, она уже лежит на ветке сразу после `agents.summary` и здесь служит ожиданием теста.
  - Шаг 0. **Расширить чтение, а не сменить его** (R2.2, D-2): в `harness/sources/journal.py` добавить в `SESSION_COLUMNS` (`:57-61`) шесть имён — `last_event_at`, `liveness`, `repo`, `spec`, `task_key`, `parent_session_id`. Колонки в таблице `sessions` есть (`harness/journal_writer/schema.py`), это выбор колонок, а не миграция. Второго чтения той же таблицы не заводить.
  - Шаг 1. Вид `presence.py`: из `ctx.reads.read("journalSessions").data["sessions"]` собрать `rows[]` по контракту `design.md` (`agent`, `role`, `runtime`, `models`, `repo` или `(catalog)`, `spec`, `taskKey`, `ageMinutes`, `active`, `subagent`, `parentSessionId`, `liveness`) и `matrix[]` (`agent`, `repo`, `sessions`, `live`). Берутся все строки с известным `last_event_at`, включая простаивающие. Возраст — из `last_event_at` и переданного `now`; порог — аргумент с дефолтом 10 (R1.3). Живость не пересчитывается: `liveness` печатается как есть (R1.4, D-3). Отрицательный возраст (метка впереди `now`) даёт `active: false` и прочерк вместо минут, а не «-5 мин» (R1.2, D-6).
  - Шаг 2. Субагент: `parent_session_id` непустой → `subagent: true` и `parentSessionId`; в `matrix[]` он учитывается как обычная сессия (R1.5, D-4).
  - Шаг 3. Порядок строк: `ageMinutes` по возрастанию (без возраста — последними), затем `agent`, затем `id` (R1.6).
  - Шаг 4. Коллектор `collectors/presence.py` по образцу `collectors/tasks.py`: `BlockDescriptor(id="agents.presence", carries=("summary.presence",), needs=("journalSessions",), clock="minute")`; данные — `{"summary": {"presence": {"thresholdMinutes", "rows", "matrix"}}}`, предупреждения — `BlockResult.warnings`. Путь — `summary.presence`, **не** `summary.agents.presence` (R4.1, D-1). `needs` — именно `journalSessions`: это значение опубликовано в таблице (`live-dashboard/design.md:148`), а `test_blocks_complete.py:144` сверяет `list(descriptor.needs)` с ней буквально; `journal` — диспатчи и гейты, и чтение вне замыкания даёт `UndeclaredRead` (`guarded.py:73-75`). `Snapshot` не расширять: данные берутся как `ctx.reads.read("journalSessions").data` (R2.3).
  - Шаг 5. `views/volatile.py`: в **`HASH_MASKS`** добавить три пути — `summary.presence.rows[].ageMinutes`, `summary.presence.rows[].active`, `summary.presence.matrix[].live`. `VOLATILE` **не трогать** (R4.3, D-5): снимок снимается с замороженным `--now`, такие поля в нём воспроизводятся, и в `VOLATILE` значение осталось бы `<volatile>` навсегда. Прецеденты — `volatile.py:106` и `:110`. `liveness` не маскируется. Тест масок (`tests/test_http.py`) дополнить фикстурой блока и утверждением, что каждый из трёх путей замаскирован.
  - Шаг 6. Реестр: `"presence"` в `COLLECTOR_MODULES` **сразу после `"agents"`** и `EXPECTED["presence"] = ("agents.presence",)` (`registry.py:37-58`). Строка `agents.presence` в таблице уже стоит в этой позиции — переставлять её нельзя. Перечень 20 → 21 (20 зарегистрированных блоков после мержа `sif-block`), столбцы `carries`/`needs`/`clock`/`slow`/`inline` сверяются с таблицей (`test_blocks_complete.py:129-154`). Измеренная база ветки: `py -3 tests/test_blocks_complete.py` даёт `FAILED (failures=4)` — счёт строк, сверка порядка `registry.ids()` и два дескриптора (`specs.in-flight` от `sif-block` и `agents.presence`); задача делает их зелёными, а не подгоняет таблицу под код.
  - Шаг 7. Золотой снимок: `py -3 tests/fixtures/refresh_golden.py`, затем `py -3 tests/test_state_parity.py`; diff снимка в отчёт построчно (новый блок и его переменные пути — законное изменение; всё остальное — вопрос).
  - Шаг 8. Тесты `tests/test_views_presence.py` (R5.1, R5.2): 9 минут → `active: true`, 11 минут → `active: false` при точном `ageMinutes: 11`; субагент помечен и несёт родителя; `repo` пуст → `(catalog)`; `ageMinutes` отсутствует → `null` и `active: false`; метка впереди `now` → `active: false` и прочерк; `agent`/`role` = `null` не ломают строку; `matrix[]` совпадает с `rows[]` по счёту; два прогона с переставленным входом дают тот же порядок; ни одной сессии → пустой блок без исключения; `liveness` равен журнальному значению, а не пересчитан.
  - Проверки: `py -3 tests/test_views_presence.py`, `py -3 tests/test_blocks_registry.py`, `py -3 tests/test_blocks_complete.py`, `py -3 tests/test_http.py`, `py -3 tests/test_state_parity.py` — код 0; `py -3 -m harness --selftest` код 0.
  - Не делать: пересчёт продуктовых чисел роли, чтение Prometheus, новую колонку в `harness.db` (только выбор существующих в `SESSION_COLUMNS`), правку `views/agents.py`, правку `web/**` (это `agents-page`), поле в `Snapshot`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 2.3, 3.1, 3.2, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2_
  - _Type: backend_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["sif-block"] }
  ]
}
```

`dependsOn` называет спеку, а не волну: `sif-block` кладёт строку `specs.in-flight` в ту же таблицу и правит те же пять файлов (`registry.py`, `views/volatile.py`, `test_blocks_complete.py`, `test_http.py`, золотые), поэтому идёт первой. Параллельно эти две спеки работать не могут.

## Notes

- **Опубликовано на домашней ветке `work/specs`.** Текст влит туда 30.11.2026, отдельного PR у текста нет.
- **База задач — `work/specs`.** Ворктри режется от головы `work/specs`. Задача уже исполняется воркером под прежним именем спеки: номер и содержимое не менялись, изменился только шаг 0 (расширение `SESSION_COLUMNS`) и `needs`.
- **Порядок ревью: `sif-block` → `agents-presence` → `agents-page`.** `agents-page` потребляет `summary.presence`, поэтому идёт после.
- **Один PR на пачку.** Две спеки вырезаны из `agents-live` (владелец остановил её текст после двух раундов гейта) и ревьюятся одной пачкой.
- **Почему `journalSessions`, а не `journal`.** Опубликованная строка таблицы (`live-dashboard/design.md:148`) называет `journalSessions`, а `test_blocks_complete.py:144` сверяет `needs` буквально; расширение `SESSION_COLUMNS` — выбор колонок, а не второй читатель. Широкое `journal` тоже содержит эти строки (`SELECT *`), но брать тяжёлое чтение ради одной таблицы незачем.
