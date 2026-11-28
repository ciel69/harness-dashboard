# Implementation Plan: metrics-reconcile

Mode: stabilise

_Tests: mvp_

## Overview

Одна функция reconcile в ingest, порог импортом из `views/sync.py`, отчёт в selftest. Новых секций нет: число `summary.sync.runningDispatches` начинает совпадать с журналом.

## Tasks

- [x] 1. Reconcile в ingest (волна 0)
  - Файлы: `harness/journal_writer/backfill.py`, `harness/journal_writer/tables.py`, `tests/test_reconcile.py`, `tests/test_ingest.py`.
  - Правила из design: `unknown` для `merged`/`closed`/`stale`, `finished_at = max(started_at, min(задача, started_at + 3600s))`, `COALESCE(finished_at, ?)` и «`finished_at` не перезаписывается», строка без `started_at` не тронута, событие при `rowcount=1`.
  - Список живых терминалов **инжектируется параметром** (тест подаёт его напрямую), продакшн-путь берёт `orca terminal list --json` -> `result.terminals[].title`; формат подтверждается один раз и вписывается в design примером; до подтверждения продакшн-путь отключает правило по возрасту.
  - Проверка: `tests/test_reconcile.py` — фикстура «merged + closed + живая 59 мин + мёртвая 61 мин + строка с настоящим `finished_at` + строка без `started_at` + пост-мердж-строка» даёт ровно четыре изменения и четыре события (merged, closed, stale, пост-мердж); повторный **полный ingest** — ноль изменений и ноль событий (страж `upsert` не возвращает `running`); отрицательных длительностей нет (`finished_at ≥ started_at`).
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 3.1, 3.2, 3.3, 3.4_

- [x] 2. Единая константа и четыре случая границы (волна 1)
  - Файлы: `harness/views/sync.py` (docstring), `harness/journal_writer/backfill.py` (импорт), `tests/test_reconcile.py`.
  - Docstring константы с единицами и ссылкой на спеку; тест проверяет таблицу четырёх случаев из Requirement 2.3 (59/61 мин × есть/нет терминал) и фиксирует ожидаемое расхождение в последней строке.
  - Проверка: тест зелёный; поиск по репозиторию не находит второго определения возраста диспатча.
  - _Requirements: 2.1, 2.2, 2.3, 2.4_

- [x] 3. Отчёт reconcile в selftest (волна 2)
  - Файлы: `harness/selftest/reconcile.py` (новый), `harness/selftest/__init__.py`, `tests/test_selftest_groups.py`.
  - Группа печатает `before/after` числа `running` по репозиториям, число закрытых по каждой причине (`task-merged`, `task-closed`, `stale`) и порог; на живом сторе число `harness-dashboard` зафиксировано в отчёте как факт, без заданного потолка.
  - Проверка: `py -3 serve.py --selftest` зелёный, в выводе есть строка `reconcile` с тремя счётчиками причин.
  - _Requirements: 1.9_

- [x] 4. Записать подтверждённый формат подписи терминала в design (волна 3)
  - Файл: `.opencode/specs/metrics-reconcile/design.md`, раздел «Живые терминалы». Заменить спекуляцию «лаунчер подписывает терминал полным id диспатча» на подтверждённую по коду пару-пример (`harness-dashboard :: backend d-<utc>-<rand>` → тот же `d-<utc>-<rand>`) и явно записать правило `_claims_an_id` в `harness/journal_writer/backfill.py`: id распознаётся только как токен `d-` + 17 цифр + 6 hex; человеческие ярлыки дают `terminals-unverifiable` и возрастное правило не применяют.
  - Приёмка: в разделе есть строка-пример «title → dispatch id» и правило `_claims_an_id` описано текстом; `node ~/.config/opencode/skills/kiro-specs/scripts/check-spec.mjs .opencode/specs/metrics-reconcile` = 0.
  - _Requirements: 3.2_
  - _Type: docs_
  - _Tests: no_

- [x] 5. Одно определение возраста и точное сопоставление id терминала (волна 4)
  - Файлы: `harness/util/dispatch_age.py` (новый), `harness/views/sync.py`, `harness/journal_writer/backfill.py`, `tests/test_dispatch_reconcile.py`.
  - Единственное определение `DISPATCH_AGE_SECONDS = 3600` переезжает в `harness/util/dispatch_age.py` (докстринг с единицей и ссылкой на спеку); `views/sync.py` реэкспортирует его под именем `SYNC_LIVE_DISPATCH_AGE_SECONDS`; `backfill.py` импортирует тот же объект из `harness/util/dispatch_age.py` и больше не содержит числового литерала возраста. Слой `journal_writer` по-прежнему импортирует только `util`/`sources`/`journal_writer`.
  - Правило `stale` сравнивает id как **целый токен**: подпись заявляет id только токеном `d-` + 17 цифр + `-` + 6 hex, сравнение — равенство токенов, не подстрока.
  - Приёмка: `py -3 -m unittest tests.test_dispatch_reconcile tests.test_layering tests.test_module_budget tests.test_ingest tests.test_reconcile` зелёный; `rg "3600" harness/journal_writer/backfill.py` не находит определения возраста; `py -3 serve.py --selftest` = 0. Новые проверки: заголовок, содержащий id-подобный фрагмент чужого id, не считается заявкой; реэкспорт равен единственному определению.
  - _Requirements: 2.1, 2.2, 2.4_
  - _Type: backend_
  - _Tests: yes_

- [x] 6. Не выдумывать `finished_at`, когда у задачи нет отметки (волна 5)
  - Файлы: `harness/journal_writer/backfill.py`, `tests/test_dispatch_reconcile.py`.
  - Requirement 1.2: при `merged`/`closed` без `merged_at`/`closed_at` `finished_at` остаётся пустым, а строка переходит в `unknown`. Сейчас `_decision` подставляет `now` вместо `None`; docstring `reconcile` и тест `test_a_task_stamp_missing_settles_the_row_at_now` закрепляют это неверное поведение.
  - Приёмка: тест проверяет `status == "unknown"` и `finished_at IS NULL`; `tests.test_dispatch_reconcile tests.test_ingest tests.test_reconcile` зелёные.
  - _Requirements: 1.2_
  - _Type: backend_
  - _Tests: yes_

- [x] 7. Писать маркер `terminals-unverifiable:<n>` в отчёт прохода (волна 5)
  - Файлы: `harness/telemetry/ingest.py`, `tests/test_ingest.py`.
  - Design «Что публикуется» и Requirement 1.9 называют маркер `terminals-unverifiable:<n>`; сейчас ingest отдаёт только ключ `reconcileUnverifiable`, а selftest — фразу без маркера. Добавить строку в `problems` при `reconcileUnverifiable > 0`.
  - Приёмка: тест «список без заявки на id → маркер в problems, счётчик в summary»; `tests.test_ingest tests.test_selftest_groups` зелёные.
  - _Requirements: 1.9_
  - _Type: backend_
  - _Tests: yes_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] },
    { "id": 5, "tasks": ["6", "7"] }
  ]
}
```

## Notes

- Порог 3600 с берётся существующий; менять значение не нужно, менять можно только docstring.
- `tasks.updated_at` и `dispatches.updated_at` как `finished_at` запрещены: писатель обновляет их при каждой записи.
- До подтверждения формата подписи терминала правило по возрасту отключено — это осознанно консервативный выбор, а не забытая ветка.

- Converge 2026-11-28: CONVERGED, 0 gaps (range base..master, spec-converge on Flash).
