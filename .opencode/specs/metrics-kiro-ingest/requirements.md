# Requirements: metrics-kiro-ingest

Scope: одна единица — Kiro-сессии и спаны в журнале, с ролью и кредитами из тех анкоров, которые существуют в сторе.

## Goal

Адаптер `harness/sources/runtimes/kiro.py` умеет читать `~/.kiro/sessions`, но ingest его не вызывает: в журнале ноль строк `runtime='kiro'`, при 352 сессиях и 2550 кредитах за 30 дней на диске (замер 27.11.2026). Роль Kiro-сессии берётся из `agentMode` («vibe»), а не из профиля. Нужно: вбирать сессии и спаны, ставить роль из маркера диспатча, брать кредиты из реального анкора и делать это инкрементально и идемпотентно.

## Non-Goals

- Reconcile статусов OpenCode-диспатчей — спека `metrics-reconcile`.
- Поле `caller` — спека `metrics-caller`.
- Новые секции payload — спека `metrics-sections`.
- Пересчёт кредитов в рубли: это `summary.credits`/`costs`.

## Requirements

### Requirement 1: Сессии Kiro в журнале

#### Acceptance Criteria

1. Ingest пишет строку `sessions` с `id = 'kiro:' + <session.json id>`, `session_id = <session.json id>` (голый id, без префикса — колонка `NOT NULL`, и ключ идемпотентности `runtime:session_id` строится на ней), `runtime='kiro'`, `models_json = [modelId]` (колонки `model` в `sessions` нет), `started_at` из `createdAt`, `ended_at` из `lastModifiedAt`, `purpose` из заголовка сессии (`title`), `capability='transcript'`.
2. `origin` определяется существующим join: `joined['dispatch_id']` заполнен → `dispatch`, иначе `interactive`; второго пути (по заголовку сессии) не добавляется.
3. `agent` и `role`: при наличии маркера `agent = marker.agent`, `role = marker.role`; без маркера `agent = agentMode`, `role = NULL`. `attrs_json.agentSource` = `marker` | `agentMode`. Значение `agentMode` никогда не выдаётся за профиль.
4. `credits` берётся из анкора `creditSplit.main` (последнее значение в `messages.jsonl`), при его отсутствии — сумма `payload.promptTurnSummaries[].usage`; `credit_kind='measured'` в обоих случаях (так его возвращает `_kiro_events.credits`), а различие источников видно только в `attrs_json.credit_source` (`creditSplit` | `usageSummary` | `none`).
5. Запись `attrs_json` — слияние по ключам, а не замена блоба: `tables.upsert` заменяет колонку целиком, поэтому простая запись `{kiroModifiedAt, credit_source}` стёрла бы ключи, добавленные другими читателями журнала.
6. Повторный ingest неизменённой сессии не создаёт вторую строку (ключ `runtime:session_id`) и не меняет существующую.
7. Сессия, изменённая после последнего ingest (`lastModifiedAt` новее сохранённого), перечитывается целиком; неизменённая не читается.
8. Отсутствие каталога `~/.kiro/sessions` не ломает ingest: пишется warning `kiro-store-missing`, остальные источники обрабатываются.

### Requirement 2: Спаны Kiro

#### Acceptance Criteria

1. Для каждой ingected сессии пишется span `kind='turn'` на каждый `turn_start` её `messages.jsonl`, с `started_at`, равным времени события, и `session_id` вида `kiro:<id>`; сессия без `turn_start` получает ноль turn-спанов и запись в `kiro-spans-empty:<n>`, ошибкой это не считается.
2. Число turn-спанов сессии равно числу `turn_start` в её `messages.jsonl`; расхождение фиксируется warning `kiro-spans-mismatch:<id>` и попадает в отчёт selftest.
3. Спаны инструментов пишутся с `tool_name` и `tool_ok` из события; спаны без `tool_name` не создаются.
4. Повторный ingest не дублирует спаны: ключ спана стабилен (`span_id` из адаптера).
5. Поле `spans.max(started_at)` по `runtime='kiro'` **и** `kind='turn'` после ingest равно максимуму `turn_start` среди всех ingected сессий; писатель обязан заполнять `spans.runtime='kiro'`, иначе выборка не работает.

### Requirement 3: Сверка кредитов

#### Acceptance Criteria

1. Сумма `sessions.credits` по `runtime='kiro'` и `attrs_json.credit_source='creditSplit'` за окно 30 дней (по `started_at`) отличается от независимого пересчёта того же анкора по `messages.jsonl` не более чем на 1%.
2. Независимый пересчёт в selftest не вызывает `_kiro_events.credits`: он читает последнее значение `creditSplit.main` собственной реализацией теста. Обе стороны ограничены `credit_source='creditSplit'`; сессии с `usageSummary` в дельту не входят и публикуются отдельным счётчиком `usageSummarySessions`.
3. Анкор назван явно: `creditSplit.main`; смешивать два анкора в одной сумме запрещено.
4. Сессии с `credit_source='none'` не считаются нулём в сверке: они попадают в счётчик `unpriced` и warning `kiro-credits-unmeasured:<n>`.
5. Отчёт сверки доступен в selftest-группе `kiro` числами `journal`, `anchor`, `delta%`, `unpriced`.