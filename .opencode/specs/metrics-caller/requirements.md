# Requirements: metrics-caller

Scope: одна единица — резолв вызывающего в представлении сессий и его публикация в `summary.sessions`.

## Goal

`summary.sessions` не говорит, кто начал сессию: `byOrigin` различает только `interactive`/`dispatch`/`subagent`, а родитель не резолвится, потому что `parent` — голый `ses_x`, а строка лежит под `opencode:ses_x` (замер 27.11.2026: 16 из 24 сессий `architect` теряли родителя). Каждый потребитель выводит вызывающего сам и по-разному. Нужно: один резолвер в одном месте и аддитивная публикация `byCaller` рядом с `byOrigin`.

## Non-Goals

- Новые секции `summary.agents`/`stall`/`kiro` — спека `metrics-sections`.
- Резолв роли Kiro — спека `metrics-kiro-ingest`.
- Запись чего-либо в стор OpenCode или в журнал: и факты, и строки журнала только читаются.
- Изменение `summary.sessions.byOrigin` и `summary.sessions.warnings`: `byCaller` и `callerStats` добавляются рядом.

## Requirements

### Requirement 1: Один резолвер

#### Acceptance Criteria

1. Резолв выполняется **только** в `harness/views/sessions.py` (функции `resolve_parent` и `caller_of`); `sources/session_facts.py` не добавляет новых полей и не резолвит ничего — он отдаёт сырой `parent_session_id`, как сейчас.
2. Индекс строится из фактов одного чтения (полная и короткая формы id); строки журнала того же `Snapshot` (`snapshot.journal_sessions`) добавляются только в индекс полного id — короткая форма от них не строится, чтобы не смешать рантаймы.
3. Короткая форма хранится как `short_id -> set(full_id)`: поиск по полному id всегда выигрывает; если по короткому id найдено больше одного кандидата, родитель не резолвится (Requirement 2.3 даёт `unknown`), а счётчик `callerStats.ambiguous` увеличивается на 1. Выбор «первого попавшегося» запрещён.
4. Если родитель не найден, `callerStats.missing` увеличивается на 1; отдельного warning на каждую сессию нет.
5. Чтение остаётся read-only: `tests/test_readonly.py` зелёный.
6. Секция получает строки журнала: `SectionSpec("sessions", ("sessionFacts", "journalSessions"))`, а `build_sessions_block` принимает `(facts, journal_rows)`; вызов в `views/summary.py` меняется на месте, без новых строк (файл уже 399 из 400).

### Requirement 2: Публикация `caller`

#### Acceptance Criteria

1. `summary.sessions` получает два аддитивных ключа: `byCaller: { "<caller>": <count> }` и `callerStats: { "missing": <?int>, "ambiguous": <?int> }`; прочие ключи секции не меняются.
2. Значения `caller` покрывают все `ORIGINS`: `interactive` → `owner`; `dispatch` → `conductor`; `subagent` → правило 3; `automation` → `automation`; `probe` → `probe`; отсутствующий или неизвестный origin → `unknown`.
3. Для `subagent`: родитель интерактивный → `owner (via <parent_agent>)`; родитель не интерактивный → `<parent_agent> (role call)`; родитель не резолвится или его `agent` пуст → `unknown` (строка `None (role call)` недопустима).
4. Сумма значений `byCaller` равна `summary.sessions.count` на любом наборе, включая сессии без origin и без agent.
5. Ключ `unknown` присутствует всегда, даже при нуле; `automation` и `probe` тоже присутствуют при нуле.
6. `unknown` не сливается ни с `owner`, ни с `conductor`.

### Requirement 3: Совместимость

#### Acceptance Criteria

1. `tests/test_state_parity.py` меняется ровно двумя добавленными ключами секции — `byCaller` и `callerStats`; `summary.sessions.byOrigin` и `summary.sessions.warnings` совпадают со старым golden побайтово.
2. `tests/test_sections.py` зелёный: `summary.sessions` остаётся секцией реестра.
3. `py -3 serve.py --selftest` зелёный; на живом сторе `byCaller` содержит минимум три разных значения и обязательно ключ `unknown`.
