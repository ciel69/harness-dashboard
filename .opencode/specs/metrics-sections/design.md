# Design: metrics-sections

## Принцип

Секции публикуют то, что ingest уже положил в журнал. Единственное исключение — профили ролей: они читаются файлами, но через размеченный источник `Snapshot`, а не импортом `harness.sources` во `views`.

## Слои и место

- `views/agents.py`, `views/stall.py`, `views/kiro.py` — новые builder'ы, каждый ≤400 строк.
- `sources/profiles.py` — читатель профилей, вызывается из `Snapshot`; в `SectionSpec.sources` добавляется метка `profiles`, чтобы сборка и тесты видели, откуда пришли данные.
- `views/summary.py` (399 строк) **уменьшается** в первой задаче: `_iso_week_start` и блок `limits` переезжают в модули, цель ≤390; три новых ключа добавляют ~9 строк.

```python
"agents": agents_view.build_block(snapshot, rows, sessions_view, now),
"stall": stall_view.build_block(snapshot, rows, now),
"kiro": kiro_view.build_block(snapshot, credits, now),
```

`agents` и `stall` — не `lazy`; `kiro` — `lazy` (читает таблицы журнала, но их объём сопоставим с `overhead`).

## `summary.agents`

Вход: `rows` (диспатчи), `snapshot.session_facts` и `sessions_view.caller_of` (спека `metrics-caller` — её задача 2 должна быть слита раньше), `snapshot.gates`, профили из `sources.profiles`. `snapshot.sessions` для вызывающего не годится: там денежное чтение.

```json
{
  "windowDays": 30,
  "roles": [{
    "name": "backend",
    "profiles": [{"source": "opencode", "path": "opencode.jsonc:agent.backend",
                  "model": "plusvibe/deepseek-v4.1-flash-1017", "bytes": 900,
                  "skills": [], "description": "Primary executor: ..."}],
    "models": {"profile": "...", "used": "plusvibe/deepseek-v4.1-flash-1017", "all": ["..."]},
    "dispatches": 601, "failed": 6, "p50Minutes": 10.4, "p90Minutes": 27.5,
    "rub": 2342.79, "credits": 226.08, "tasks": 351, "merged": 177,
    "gates": {"approved": 0, "total": 0, "verdicts": {}},
    "toolErrorsPerSession": 0.7, "lastUsed": "2026-11-27T06:58:13Z",
    "flags": ["T"], "reasons": ["0.70 tool errors per session"],
    "calls": [{"model": "plusvibe/deepseek-v4.1-flash-1017", "caller": "conductor",
               "calls": 5, "failed": 1, "rub": 12.4, "credits": null}]
  }]
}
```

Профили: блок `agent` — канонический ключ конфига; в этом чекауте рядом лежит `agents` с описаниями и системными промптами, и читается он первым, `agent` добирает модель-оверрайды. `~/.kiro/agents/*.json`: промпт по `file://` резолвится в реальный файл, байты считаются по нему. Кэш — один раз на сборку (`snapshot`), иначе 60+ файлов читаются на каждый запрос.

`p50/p90`: только диспатчи с реальным завершением. Строки `unknown` (закрытые reconcile) исключены: их `finished_at` — оценка, а не факт.

Гейты: `approved/total` из `gates`; `G` ставится только при `total ≥ 1`.

Флаг `D`: только профили-файлы (`agents/*.md`, `.kiro/agents/*.json`); встроенные агенты блока `agent` описания не имеют по определению.

## `summary.stall`

1. интервал: `[started_at, finished_at]`; без `finished_at` — `[started_at, +15 мин]`; строка `status='unknown'` — то же ограничение 15 минут;
2. обрезка окном, объединение пересечений по репозиторию;
3. провал ≥0.5 ч; сортировка по длительности, при равенстве — по началу;
4. `openTasks` — задачи, созданные до начала провала и не завершённые к нему;
5. `stuckRunning` — `running` старше 6 ч.

## `summary.kiro`

Вход: строки `snapshot.journal_sessions` (метка `journalSessions`, задача 1 — поле `Snapshot`, которым пользуется и `metrics-caller`), поля `models_json`, `purpose`, `credits`, `started_at`, `dispatch_id`), `dispatches` для `failed`, курс из `credits.valuation.rateRefs` (builder получает блок `credits` параметром, а не читает его из `summary`).

```json
{
  "windowDays": 30,
  "totalSessions": 352, "totalCredits": 2550.97, "rubEstimated": 4195.2,
  "estimated": true, "method": "purpose",
  "groups": [{"kind": "spec", "model": "claude-opus-5.5", "sessions": 9,
              "failed": 8, "ungraded": 0, "credits": 0.0, "rubEstimated": 0.0}],
  "days": [{"date": "2026-11-23", "sessions": 19, "failed": 16, "credits": 0.0}],
  "note": "Kiro credits are separate from cost.creditsRub; never add them"
}
```

Курс: `rateRef` с максимальным `credits`, при равенстве — по возрастанию `rateRef`; `ratePerCredit = rub / credits`; без `rateRefs` — 1.6446 и `estimated=true`. Вид вызова — по `purpose` (ingest кладёт туда `title`); `method='purpose'` честно называет источник. `failed` считается по `dispatch_id` → `dispatches`: `exit_code IS NOT NULL AND exit_code != 0` или `status` из `failed`/`crashed`; сессии без `dispatch_id` — `ungraded`. Пустой `exit_code` у reconciled-строки провалом не считается.

## Стоимость

База: `--dump-state` 19.7 с, `--selftest` 21.9 с. Бюджет: `agents` +≤2 с, `--selftest` ≤60 с; замер — отдельная задача с командой и объёмом входа.

## Риски

- **Переполнение `summary.py`**: вынос `_iso_week_start`/`limits` обязателен до добавления ключей; цель ≤390.
- **Слои**: `views` не импортирует `sources`; профили приходят меткой `profiles` в `Snapshot`.
- **Оценка вместо факта**: `unknown`-строки не попадают в p50/p90 и считаются 15 минутами в `stall`.
- **Смешение кредитов**: `note` в `summary.kiro` — часть контракта.

## Проверка

1. Фикстура трёх ролей → ожидаемые флаги (`G` при `total=0` не ставится, `D` у встроенного агента нет), `calls` пуст без файла.
2. Фикстура интервалов → busy/idle и пять провалов совпадают с ручным пересчётом; `unknown`-строки считаются 15 минутами; равные провалы упорядочены по началу.
3. Фикстура журнала Kiro → три группы по `purpose`, курс из `rateRefs` по правилу, пустой журнал → `kiro-empty`.
4. `--dump-state --sections summary.agents` содержит только секцию + `revision`/`generatedAt`.
5. `test_module_budget`, `test_layering`, `test_sections`, `test_state_parity`, `test_readonly` зелёные; `--selftest` ≤60 с.
