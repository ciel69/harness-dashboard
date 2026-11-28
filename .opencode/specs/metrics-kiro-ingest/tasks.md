# Implementation Plan: metrics-kiro-ingest

Mode: stabilise

_Tests: mvp_

## Overview

Подключение существующего адаптера к ingest, атрибуция роли и кредитов из реальных анкоров, спаны и сверка. Второго парсера стора не появляется: всё через `sources/runtimes/kiro.py`.

## Tasks

- [x] 1. Сессии Kiro в ingest (волна 0)
  - Файлы: `harness/journal_writer/backfill.py`, `harness/sources/runtimes/kiro.py`, `tests/test_ingest.py`.
  - Строка сессии по таблице design: `id='kiro:<id>'`, `runtime='kiro'`, `models_json=[modelId]`, `purpose` из `title`, `origin` из join, `started_at`/`ended_at`; ключ идемпотентности `runtime:session_id`; warning `kiro-store-missing` при отсутствии стора.
  - Проверка: фикстура с двумя сессиями даёт две строки, у обеих `session_id` — голый id (без `kiro:`), `id` — с префиксом; повторный ingest **не увеличивает число строк**; отсутствие стора не падает.
  - _Requirements: 1.1, 1.2, 1.6, 1.8_

- [x] 2. Роль, кредиты и слияние `attrs_json` (волна 1)
  - Файлы: `harness/sources/runtimes/kiro.py`, `harness/journal_writer/tables.py`, `harness/journal_writer/backfill.py`, `tests/test_adapter_kiro.py`, `tests/test_ingest.py`.
  - `agent`/`role` из маркера с `agentSource='marker'` (без маркера — `agentMode`, `role=NULL`); `credits` из `creditSplit.main` с фолбэком на сумму `usage_summary`; `credit_kind` из `_kiro_events.credits`; `attrs_json` — слияние по ключам; инкрементальность по `lastModifiedAt` в `attrs_json.kiroModifiedAt`.
  - Проверка: «с маркером» и «без маркера» дают разные `agentSource` и `role`; тест «чужой ключ выжил после ingest»; изменённый `messages.jsonl` перечитывается, неизменённый — `updated_at` строки не меняется (пропуск по `kiroModifiedAt`).
  - _Requirements: 1.3, 1.4, 1.5, 1.7_

- [x] 3. Спаны Kiro (волна 2)
  - Файлы: `harness/journal_writer/backfill.py`, `harness/sources/runtimes/kiro.py`, `tests/test_adapter_kiro.py`.
  - `turn`-спаны на каждый `turn_start`, `tool`-спаны с `tool_name`, `spans.runtime='kiro'`, стабильный `span_id`, `INSERT OR REPLACE`; `kiro-spans-empty:<n>` для сессий без `turn_start`, `kiro-spans-mismatch:<id>` при расхождении.
  - Проверка: число turn-спанов равно числу `turn_start` на фикстуре; сессия без `turn_start` даёт ноль спанов и запись в `kiro-spans-empty`; повторная запись не дублирует; `max(started_at)` по `runtime='kiro' AND kind='turn'` совпадает с последним `turn_start`.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

- [x] 4. Сверка кредитов и selftest-группа (волна 3)
  - Файлы: `harness/selftest/kiro.py` (новый), `harness/selftest/__init__.py`, `tests/test_selftest_groups.py`.
  - Окно 30 дней по `started_at`; обе стороны ограничены `credit_source='creditSplit'`; независимый пересчёт последнего `creditSplit.main` собственной реализацией теста; отчёт `journal`, `anchor`, `delta%`, `usageSummarySessions`, `unpriced`; warning `kiro-credits-unmeasured:<n>`.
  - Проверка: `py -3 serve.py --selftest` зелёный, `delta%` ≤ 1 на живом сторе, `usageSummarySessions` назван числом.
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] }
  ]
}
```

## Notes

- Задача 2 опирается на существующие `marker`/`join_of`: файл `.harness/dispatch.json` пишет launcher, и это единственный путь, где роль сохранена.
- Задача 3 не переписывает спан-билдеры: только подключает их к записи.
- `usageSummary` и `creditSplit` не смешиваются в одной сумме — иначе допуск 1% проверяет другое число.

- Converge 2026-11-28: CONVERGED, 0 gaps (range base..master, spec-converge on Flash).
