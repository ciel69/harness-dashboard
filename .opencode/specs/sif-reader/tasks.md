# Implementation Plan: sif-reader

Mode: stabilize

## Overview

Одна задача, одна волна. Задача заводит источник, метку чтения и тест; коллектор и атрибуция — в `sif-block`, который стартует только после этой спеки, потому что читает её метку.

## Tasks

- [~] 1. Читатель `harness-role-calls.jsonl` и метка чтения `roleCalls`
  - Файлы: `harness/sources/role_calls.py` (**новый**), `harness/app/blocks/reads.py`, `harness/views/state.py` (только поле `role_calls` в `Snapshot`), `tests/test_sources_role_calls.py` (**новый**).
  - Шаг 1. Источник `harness/sources/role_calls.py`: `ROLE_CALLS_FILE = "harness-role-calls.jsonl"`, `fingerprint` по образцу других файловых меток, `load_role_calls(cache, path)` → `(rows, problems)` и `read_role_calls(cache, path)` → `SourceResult` с `{"rows", "warnings"}` и `present`. Текст читается через `cache.read_text` (`harness/sources/cache.py:90-102`), а не своим `open`+мемо: кэш уже ключует по `(mtime_ns, size)`, образец — `load_spec_runs` (`harness/sources/spec_runs.py:85-108`). Отсутствие файла — пустой список и `present: false`, без проблемы.
  - Шаг 2. Нормализация до канона `sif-writer` R1.1 с его типами: `at`, `kind`, `role`, `caller`, `spec`, `verdict`, `gaps`, `status`, `exit`, `model`, `runtime`, `durationSec` (**целое**), `dir` — и вычисляемый `specName` (каталог над `tasks.md`). `caller` переносится **как записан** и не переводится: словарь у поля один — `owner | conductor | unknown | agent:<name>` (`sif-writer` R1.4, `orca-orch.ps1:3759`), — а `caller_of` (`views/sessions.py:165-187`) рисует `<agent> (role call)` для другого поля, и `role-invocations/requirements.md:18-22` запрещает смешивать наборы. Значение вне словаря сохраняется как факт, не переписывается. У строк, не несущих `gaps`, он равен `null`; незнакомые поля файла (`credits`, `rub`, `tokensIn`, `tokensOut`, `cacheRead`, `sessionId`, `fallback`) отбрасываются осознанно. Мусорная строка → `problem` с номером строки, остальные читаются (D-2).
  - Шаг 3. Читатель **не** извлекает `repo` (D-3): `dir` и `spec` отдаются сырыми, потому что репозиторий восстанавливает коллектор `sif-block` чтением `repos`. Восстанавливать здесь нечем: загрузчик `_FILE_SOURCES` получает только кэш и путь (`reads.py:386-405`).
  - Шаг 4. Метка чтения: `roleCalls` в `LABELS` (`reads.py:50-53`), путь в `resolved_paths()` (`:153-161`) по образцу `specRuns`, запись в `_FILE_SOURCES` рядом с `specRuns` (`:403-404`). `DEPENDS` (`:58`) не трогается: читатель `repos` не читает (R2.3). Имя метки — то, которое уже требует `metrics-sections/requirements.md:27`.
  - Шаг 4a. **Доставка до потребителя по обеим поверхностям** (R2.2, D-3a): (а) коллектор читает `ctx.reads.read("roleCalls").data` (`guarded.py:82-84`), как `collectors/sessions.py:29` читает `journalSessions`; (б) вид получает поле `Snapshot.role_calls` — объявить его в `harness/views/state.py` рядом с `spec_runs` (`:145-149`) и заполнить в `Reads.snapshot()` строкой `role_calls=data.get("roleCalls") or {"rows": [], "warnings": []}` рядом с `spec_runs` (`reads.py:376`). Подписки `reads["roleCalls"]` нет: у `Reads` нет `__getitem__`, а снимок собирается по фиксированному списку (`reads.py:353-377`) — без поля значение молча выбрасывалось бы, и блок печатал бы `missing` без красного теста. Список полей расширяется **одним** полем (Non-Goal 6): ни других полей, ни их порядка не трогать. Тест: на фикстуре с файлом строки видны и через `Reads.read("roleCalls").data`, и через `Snapshot.role_calls`.
  - Шаг 5. Тест `tests/test_sources_role_calls.py`: нормализация известной строки; мусорная строка не роняет загрузку и попадает в `problems`; отсутствующий файл = пустой список; `kind: "spec"` без `spec` даёт `specName: null`; `converge` с `GAPS 3` даёт `verdict: "GAPS"`, `gaps: 3`; строка с незнакомыми полями читается без них; строка с незнакомым `kind` (`kind: "future"`) читается и не отбрасывается; `caller: "agent:backend"` доходит без изменений; доставка по обеим поверхностям R2.2 (R3.1, R3.2).
  - Проверки: `py -3 tests/test_sources_role_calls.py` код 0; `py -3 -m harness --selftest` код 0; `py -3 tests/test_blocks_registry.py` код 0.
  - Не делать: правку `harness-role-calls.jsonl`, добавление стоимости/латентности (это `role-invocations`), чтение файла из `views/`, второй кэш или второе мемо, извлечение `repo` в читателе, любое расширение `Snapshot` сверх одного поля `role_calls`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3_
  - _Type: backend_
  - _Tests: mvp_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"], "dependsOn": ["sif-writer"] }
  ]
}
```

`dependsOn` называет спеку, а не волну этого файла, и это ребро по контракту: читатель нормализует строку к канону, который фиксирует `sif-writer` R1.1 (D-1). Файлы при этом не пересекаются — писатель лежит вне репозитория, — но без формы строки читателю нечего читать.

## Notes

- **Опубликовано на домашней ветке `work/specs`.** Текст влит туда 30.11.2026, отдельного PR у текста нет.
- **База задач — `work/specs`.** Ворктри режется от головы `work/specs`; `feature/`-ветка не заводится.
- **Порядок ревью: `sif-writer` → `sif-reader` → `sif-block` → `sif-cards`.** Эта спека вторая: она читает форму, которую задал `sif-writer`, и её метку использует `sif-block`.
- **Один PR на всю пачку.** Четыре спеки вырезаны из `specs-in-flight`; ревью и мерж одной пачкой.
- **`needs` коллектора считает не эта спека.** Здесь только метка; объявлять `repos` в `needs` будет `sif-block`, потому что он единственный, кто восстанавливает репозиторий (D-3).
