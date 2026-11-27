# Design: metrics-kiro-ingest

## Где живёт

`harness/journal_writer/backfill.py` вызывает `KiroAdapter.sessions()` и `KiroAdapter.spans()` из `harness/sources/runtimes/kiro.py` — адаптер уже реализует чтение стора, join по `.harness/dispatch.json` (`runtimes/join.py:86–118`) и спан-билдеры (`_turn_spans`, `_tool_spans`, `_interaction_spans`). Новый код — только подключение и запись; второй парсер стора не создаётся.

## Сессия

| поле | источник |
|---|---|
| `id` | `'kiro:' + session_row.id` |
| `session_id` | `session_row.id` (голый id; ключ идемпотентности `runtime:session_id`) |
| `runtime` | `'kiro'` |
| `models_json` | `[session_row.modelId]` (колонки `model` в `sessions` нет) |
| `purpose` | `session_row.title` (нужен секции `summary.kiro` для вида вызова) |
| `origin` | `joined['dispatch_id']` есть → `dispatch`, иначе `interactive` |
| `agent` | `marker['agent']` при наличии маркера, иначе `session_row.agentMode` |
| `role` | `marker['role']` при наличии маркера, иначе `NULL` |
| `attrs_json.agentSource` | `marker` \| `agentMode` |
| `credits` | `creditSplit.main` (последний) → `usageSummary` → `none` |
| `credit_kind` | `measured` в обоих случаях (так его возвращает `_kiro_events.credits`); источник различается только `credit_source` |
| `attrs_json.credit_source` | `creditSplit` \| `usageSummary` \| `none` |
| `started_at` / `ended_at` | `createdAt` / `lastModifiedAt` |

`agentMode` — это режим (`vibe`/`spec`), а не роль, поэтому имя профиля берётся только из маркера диспатча: launcher пишет `agent` и `role` в `.harness/dispatch.json` (`New-Dispatch`). Прямой `kiro-cli chat --agent x` роль не сохраняет — такие сессии честно помечаются `agentSource='agentMode'`.

`attrs_json` пишется слиянием по ключам, а не заменой блоба: `tables.upsert` заменяет колонку целиком, и простая запись `{kiroModifiedAt, credit_source}` стёрла бы ключи, которые в ту же строку кладут другие читатели журнала. Слияние покрыто тестом «чужой ключ выжил».

Спаны пишутся с `spans.runtime='kiro'`: выборка «последний turn» идёт по `runtime` и `kind`, а не по префиксу id.

Кредиты: `_kiro_events.credits` (`runtimes/_kiro_events.py:139–174`) берёт последний `creditSplit.main` как монотонный running total, и только без него суммирует `usage_summary`; `usage_summary` в `creditSplit` не входит. Сверка обязана использовать тот же анкор, иначе допуск 1% бессмыслен.

## Спаны

`spans` пишутся теми же билдерами адаптера; `session_id` — `kiro:<id>`; `spans.runtime='kiro'`; `span_id` стабилен по построению (`span_id(session_id, kind, *identity)`), поэтому повторная запись — `INSERT OR REPLACE`, дублей нет.

Проверяемое «нет отставания»: `SELECT max(started_at) FROM spans WHERE runtime='kiro' AND kind='turn'` равно максимуму `turn_start` по всем ingected сессиям. Фильтр по `kind='turn'` обязателен: tool-спаны начинаются позже последнего `turn_start` и сломали бы равенство; фильтр по `session_id LIKE 'kiro:%'` не годится по той же причине. Курсора ingest в схеме нет, поэтому относительный тест («один цикл ingest») заменён на это равенство.

## Инкрементальность

`lastModifiedAt` сохраняется в `attrs_json.kiroModifiedAt`; при следующем прогоне сессия с тем же значением пропускается без чтения `messages.jsonl`. Файл, изменённый позже, перечитывается целиком: он ограничен десятками килобайт, частичное чтение не окупается.

## Риски

- **Двойной счёт кредитов**: сессия Kiro видна и в `sessions`, и в `summary.overhead.credits`. Сверка в Requirement 3 меряет только `sessions` против стора; объединять с `cost.creditsRub` в одной сумме запрещено (записано в `metrics-sections`).
- **Маркер отсутствует** (ручной запуск): `agentSource='agentMode'`, метрика по ролям такие сессии не приписывает профилю — это видимо, а не спрятано.
- **Большой стор**: 465 сессий, ~70 МБ `messages.jsonl`; первый прогон читает всё, последующие — только изменённое.

## Проверка

1. Фикстура с двумя сессиями (одна с маркером, одна без) → две строки, `agentSource` разный, `models_json` содержит модель, `purpose` заполнен, кредиты из ожидаемых анкоров.
2. Тест слияния `attrs_json`: строка уже несёт чужой ключ → после ingest он на месте, добавлены `kiroModifiedAt` и `credit_source`.
3. Повторный ingest — ноль новых строк и ноль новых спанов.
4. `SELECT max(started_at) FROM spans WHERE runtime='kiro' AND kind='turn'` == максимум `turn_start` на фикстуре; сессия без `turn_start` даёт `kiro-spans-empty`.
5. Сверка кредитов на живом сторе за 30 дней: `delta%` ≤ 1 против независимого чтения `creditSplit.main`, только по `credit_source='creditSplit'`; `usageSummarySessions` и `unpriced` названы числами.
