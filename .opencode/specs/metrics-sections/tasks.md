# Implementation Plan: metrics-sections

Mode: stabilise

_Tests: mvp_

## Overview

Сначала место в `summary.py` и два размеченных чтения (`profiles`, `journalSessions`), затем три секции — каждая вместе со своей записью в реестре и своей дельтой golden, чтобы база после каждой задачи оставалась зелёной. Задача 5 закрывает документы, переключение бота, негативный тест и бюджет `--selftest`.

## Tasks

- [x] 1. Место в `summary.py` и размеченные чтения (волна 0)
  - Файлы: `harness/views/summary.py`, `harness/views/frame.py` (или существующий модуль для `limits`/`_iso_week_start`), `harness/sources/profiles.py`, `harness/sources/journal.py`, `harness/app/service.py`/`SectionSpec.sources`, `tests/test_module_budget.py`, `tests/test_layering.py`.
  - Вынести `_iso_week_start` и блок `limits` из `summary.py` (цель ≤390 строк); добавить чтение профилей с меткой `profiles` и чтение строк журнала `sessions` с меткой `journalSessions` (поле `Snapshot.journal_sessions`); секции пока не публикуются.
  - Проверка: `tests/test_module_budget.py` и `tests/test_layering.py` зелёные; `summary.py` ≤390 строк; payload без новых ключей; `--selftest` зелёный.
  - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 2. Секция `summary.agents` + реестр + golden (волна 1)
  - Предусловие: задача 2 спеки `metrics-caller` слита (нужен `views/sessions.caller_of`).
  - Файлы: `harness/views/agents.py`, `harness/views/summary.py` (+1 ключ), `harness/views/sections.py` (запись `summary.agents`, не `lazy`), `harness/selftest/agents.py`, `tests/test_views_agents.py`, `tests/test_sections.py`, `tests/test_state_parity.py`, `tests/fixtures/**` (дельта только по `summary.agents`).
  - Форма из design; вход — `session_facts` + `sessions_view.caller_of` + `snapshot.journal_sessions`; профили из метки `profiles`; p50/p90 только по завершённым; `failed` — только явные провалы; флаги с условиями (`G` при `total≥1`, `D` только файловые); `calls` из файла с меткой `roleCalls`.
  - Проверка: фикстура трёх ролей даёт ожидаемые флаги и причины; добавка к построению измерена отдельной командой (`serve.py --dump-state` до/после) и ≤2.0 с; `test_sections` и `test_state_parity` зелёные **в этой же задаче**.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 4.1, 4.3_

- [x] 3. Секция `summary.stall` + реестр + golden (волна 2)
  - Файлы: `harness/views/stall.py`, `harness/views/summary.py`, `harness/views/sections.py` (запись `summary.stall`, не `lazy`), `harness/selftest/stall.py`, `tests/test_views_stall.py`, `tests/test_sections.py`, `tests/test_state_parity.py`, `tests/fixtures/**`.
  - Алгоритм design; 15 минут для строк без `finished_at` и для `status='unknown'`; порядок провалов; `stuckRunning` старше 6 ч; окно 7 дней.
  - Проверка: фикстура интервалов совпадает с ручным пересчётом; проверка `stuckRunning` — только на фикстуре; равные провалы упорядочены по началу; `test_sections` и `test_state_parity` зелёные в этой же задаче.
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 4.1, 4.3_

- [x] 4. Секция `summary.kiro` + реестр + golden (волна 3)
  - Файлы: `harness/views/kiro.py`, `harness/views/summary.py`, `harness/views/sections.py` (запись `summary.kiro`, `lazy`), `harness/selftest/kiro_section.py` (новый; группа `kiroSection` — отдельный файл от `selftest/kiro.py` спеки `metrics-kiro-ingest`), `tests/test_views_kiro.py`, `tests/test_sections.py`, `tests/test_state_parity.py`, `tests/fixtures/**`.
  - Чтение `snapshot.journal_sessions` (не `sources`), `failed` по `dispatch_id` → `dispatches` с `exit_code IS NOT NULL AND exit_code != 0`, `ungraded` для сессий без диспатча, группы по `purpose`/модели/дню, builder получает блок `credits` параметром, `note`, пустой журнал → `kiro-empty`.
  - Проверка: фикстура трёх видов даёт три группы, `failed`/`ungraded` разделены, строка `unknown` с пустым `exit_code` в `failed` не попала; курс выбран по правилу и путь `credits.valuation.rateRefs` подтверждён живым `--dump-state`; пустой журнал не падает; живая проверка регулярки `purpose` показывает ≥1 группу `spec` и ≥1 `dispatch`; `test_sections` и `test_state_parity` зелёные в этой же задаче.
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 4.1, 4.3_

- [x] 5. Документы, бот и негативный тест контракта (волна 4)
  - Файлы: `README.md`/`docs/`, `tests/test_state_parity.py` (негативный тест), `C:\Users\alex4\.orca\bots\harness-boss\memory\hbm-cli.md`.
  - Документ «какая секция что публикует»; бот переключён на секции; негативный тест «старый golden → падение»; проверка бюджета `--selftest`.
  - Проверка: негативный тест падает на старом golden и проходит на новом; `--dump-state --sections summary.agents` содержит только секцию + `revision`/`generatedAt`; `hbm sections` показывает три записи; `--selftest` ≤60 с.
  - _Requirements: 4.2, 4.4, 4.5_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] },
    { "id": 3, "tasks": ["4"] },
    { "id": 4, "tasks": ["5"] }
  ]
}
```

## Notes

- Каждая из задач 2–4 несёт свою запись в `SECTION_REGISTRY` и свою дельту golden: база после каждой задачи зелёная, как и в `metrics-caller`.
- Порядок между спеками: **задача 1 этой спеки сливается раньше задачи 1 `metrics-caller`** (она создаёт `Snapshot.journal_sessions`/метку `journalSessions`, на которую ссылается caller); затем идут задачи 1–2 `metrics-caller`, затем задачи 2–5 этой спеки. Тогда `"spec metrics-caller идёт первой"` верно только для своей задачи 2.
- `journalSessions` — единственное чтение строк журнала `sessions`: им пользуются `summary.kiro` и `summary.sessions` (в caller источники переключаются на `("sessionFacts", "journalSessions")`), поэтому второго чтения и второй метки не появляется.
- `calls` в `agents` мягко зависит от отложенной `role-invocations`: нет файла — пустой список.
- Метка `profiles` не совпадает с меткой `agents` верхнего уровня `summary` в `sections.py`: `agents` — имя payload-ключа, `profiles` — имя чтения.

- Converge 2026-11-28: two runs on the same range disagreed - the first reported GAPS 1 without a recoverable finding, the second CONVERGED with FINDINGS: none. Recorded as unresolved rather than bought again: a third run needs a reason.
