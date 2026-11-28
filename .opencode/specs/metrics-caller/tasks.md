# Implementation Plan: metrics-caller

Mode: stabilise

_Tests: mvp_

## Overview

Один резолвер в `views/sessions.py` (индекс `full id -> (agent, origin)` плюс `short -> set`), аддитивные `byCaller` и `callerStats`, тесты на фикстуре, коллизии и паритет. `sources/session_facts.py` не меняется.

## Tasks

- [x] 1. Резолвер в представлении сессий (волна 0)
  - Предусловие: задача 1 спеки `metrics-sections` слита — она создаёт `Snapshot.journal_sessions` (метка `journalSessions`), без неё строки журнала недоступны.
  - Файлы: `harness/views/sessions.py`, `harness/views/summary.py` (вызов на месте), `harness/views/sections.py` (`("sessionFacts", "journalSessions")` в источниках `sessions`), `tests/test_views_sessions.py` (новый, ≤400 строк).
  - `resolve_parent` и `caller_of` по design (поле факта — `parent_session_id`); индекс по полной и короткой форме (полный id выигрывает, короткая — `set` и только из фактов), добор строк журнала в индекс полного id; `callerStats.missing` и `.ambiguous`; `agent=None` у родителя → `unknown`; `byOrigin` не пересчитывается; `summary.py` не растёт (вызов меняется на месте).
  - Проверка: фикстура «родитель интерактивный / родитель dispatch / родителя нет / коллизия / `agent=None`» даёт `owner (via build)`, `<agent> (role call)`, `unknown` + `missing=1`, `unknown` + `ambiguous=1`, `unknown`; `tests/test_readonly.py` зелёный; `tests/test_module_budget.py` зелёный.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.2, 2.3_

- [x] 2. `byCaller` и `callerStats` в `summary.sessions` (волна 1)
  - Файлы: `harness/views/sessions.py`, `tests/test_state_parity.py`.
  - Оба ключа аддитивны; покрытие всех `ORIGINS`; нулевые `automation`/`probe`/`unknown` присутствуют всегда; сумма `byCaller` равна `count`.
  - Проверка: фикстура с пятью origin'ами даёт сумму `count`; `unknown` присутствует при нуле; `byOrigin` и `warnings` побайтово равны старому golden.
  - _Requirements: 2.1, 2.2, 2.4, 2.5, 2.6, 3.1_

- [x] 3. Совместимость и живой прогон (волна 2)
  - Файлы: `tests/test_sections.py`, `README.md`/`docs/`.
  - Проверка: `py -3 serve.py --selftest` зелёный; `--dump-state --sections summary.sessions` содержит `byCaller` с ≥3 значениями и ключом `unknown`; `tests/test_sections.py` зелёный.
  - _Requirements: 3.2, 3.3_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3"] }
  ]
}
```

## Notes

- Факты сессий читаются из стора на каждый запрос; резолв живёт в представлении, чтобы `summary.agents` использовал те же правила.
- `callerStats` вместо `warnings`: паритет меняется только двумя добавленными ключами.

- Converge 2026-11-28: CONVERGED, 0 gaps (range base..master, spec-converge on Flash).
